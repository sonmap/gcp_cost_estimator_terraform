# 1. API 활성화
resource "google_project_service" "apis" {
  for_each = local.apis

  project            = local.config.project_id
  service            = each.value.service
  disable_on_destroy = lower(try(each.value.disable_on_destroy, "false")) == "true"
}

# 2. 서비스 계정
resource "google_service_account" "sa" {
  for_each = local.service_accounts

  project      = local.config.project_id
  account_id   = each.value.account_id
  display_name = each.value.display_name
  description  = each.value.description

  depends_on = [google_project_service.apis]
}

# 3. Cloud Storage 버킷
resource "google_storage_bucket" "buckets" {
  for_each = local.buckets

  project                     = local.config.project_id
  name                        = "${local.config.project_id}-${local.config.app_name}-${local.config.environment}-${each.value.name_suffix}"
  location                    = each.value.location
  storage_class               = each.value.storage_class
  uniform_bucket_level_access = lower(each.value.uniform_bucket_level_access) == "true"
  force_destroy               = true
  labels                      = local.default_labels

  versioning {
    enabled = lower(each.value.versioning) == "true"
  }

  lifecycle_rule {
    condition {
      age = try(tonumber(each.value.lifecycle_days), 180)
    }
    action {
      type = "Delete"
    }
  }

  depends_on = [google_project_service.apis]
}

# 4. BigQuery Dataset
resource "google_bigquery_dataset" "datasets" {
  for_each = local.bq_datasets

  project                    = local.config.project_id
  dataset_id                 = each.value.dataset_id
  location                   = each.value.location
  description                = each.value.description
  delete_contents_on_destroy = lower(each.value.delete_contents_on_destroy) == "true"
  labels                     = local.default_labels

  depends_on = [google_project_service.apis]
}

# 5. BigQuery Table
resource "google_bigquery_table" "tables" {
  for_each = local.bq_tables

  project    = local.config.project_id
  dataset_id = each.value.dataset_id
  table_id   = each.value.table_id
  schema     = file("${path.module}/${each.value.schema_file}")

  deletion_protection = false

  depends_on = [google_bigquery_dataset.datasets]
}

# 6. Artifact Registry
resource "google_artifact_registry_repository" "repos" {
  for_each = local.artifact_repositories

  project       = local.config.project_id
  location      = local.config.region
  repository_id = each.value.repository_id
  format        = each.value.format
  description   = each.value.description
  labels        = local.default_labels

  depends_on = [google_project_service.apis]
}

# 7. Secret Manager
resource "google_secret_manager_secret" "secrets" {
  for_each = local.secrets

  project   = local.config.project_id
  secret_id = each.value.secret_id
  labels    = local.default_labels

  replication {
    auto {}
  }

  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret_version" "secret_versions" {
  for_each = {
    for k, v in local.secrets : k => v
    if try(trimspace(v.initial_value), "") != ""
  }

  secret      = google_secret_manager_secret.secrets[each.key].id
  secret_data = try(each.value.initial_value, "")
}

# 8. Cloud Run Services
resource "google_cloud_run_v2_service" "services" {
  for_each = local.cloud_run_services

  project  = local.config.project_id
  name     = each.value.name
  location = local.config.region
  ingress  = each.value.ingress
  labels   = local.default_labels

  template {
    service_account = google_service_account.sa[try(each.value.service_account_id, each.value.service_account)].email

    scaling {
      min_instance_count = tonumber(each.value.min_instance_count)
      max_instance_count = tonumber(each.value.max_instance_count)
    }

    containers {
      image = each.value.image

      ports {
        container_port = tonumber(try(each.value.container_port, "8080"))
      }

      resources {
        limits = {
          cpu    = each.value.cpu
          memory = each.value.memory
        }
      }

      env {
        name  = "PROFILE"
        value = try(each.value.env_PROFILE, local.config.environment)
      }

      env {
        name  = "PROJECT_ID"
        value = local.config.project_id
      }

      env {
        name  = "BQ_DATASET"
        value = "cost_estimator"
      }
    }
  }

  depends_on = [
    google_project_service.apis,
    google_artifact_registry_repository.repos,
    google_service_account.sa
  ]
}

# 9. 공개 접근 허용이 필요한 Cloud Run만 allUsers Invoker 부여
resource "google_cloud_run_v2_service_iam_member" "public_invoker" {
  for_each = {
    for name, svc in local.cloud_run_services : name => svc
    if lower(svc.allow_unauthenticated) == "true"
  }

  project  = local.config.project_id
  location = local.config.region
  name     = google_cloud_run_v2_service.services[each.key].name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

# 10. 프로젝트 IAM 바인딩
resource "google_project_iam_member" "project_bindings" {
  for_each = local.iam_project_bindings

  project = local.config.project_id
  role    = each.value.role
  member  = each.value.principal_type == "serviceAccount" ? "serviceAccount:${google_service_account.sa[each.value.principal].email}" : each.value.principal

  depends_on = [google_service_account.sa]
}

# 11. Cloud Scheduler -> Cloud Run API 호출
resource "google_cloud_scheduler_job" "jobs" {
  for_each = local.scheduler_jobs

  project     = local.config.project_id
  region      = local.config.region
  name        = each.value.name
  description = each.value.description
  schedule    = each.value.schedule
  time_zone   = each.value.time_zone

  http_target {
    http_method = each.value.http_method
    uri         = "${google_cloud_run_v2_service.services[try(each.value.target_service_name, each.value.target_service)].uri}${try(each.value.path, "/jobs")}"

    body = base64encode(try(each.value.body, "{}"))

    oidc_token {
      service_account_email = google_service_account.sa["sa-cost-scheduler"].email
      audience              = google_cloud_run_v2_service.services[try(each.value.target_service_name, each.value.target_service)].uri
    }

    headers = {
      "Content-Type" = "application/json"
    }
  }

  depends_on = [
    google_cloud_run_v2_service.services,
    google_project_iam_member.project_bindings
  ]
}
