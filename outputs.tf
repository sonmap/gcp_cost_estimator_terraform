output "project_id" {
  value = local.config.project_id
}

output "cloud_run_urls" {
  value = {
    for name, svc in google_cloud_run_v2_service.services :
    name => svc.uri
  }
}

output "buckets" {
  value = {
    for name, b in google_storage_bucket.buckets :
    name => b.name
  }
}

output "bigquery_dataset_ids" {
  value = {
    for name, ds in google_bigquery_dataset.datasets :
    name => ds.dataset_id
  }
}

output "artifact_registry_repositories" {
  value = {
    for name, repo in google_artifact_registry_repository.repos :
    name => repo.name
  }
}
