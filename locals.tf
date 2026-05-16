locals {
  project_config_rows = csvdecode(file("${path.module}/${var.data_dir}/project_config.csv"))
  config              = { for row in local.project_config_rows : row.key => row.value }

  default_labels = merge({
    app         = local.config.app_name
    environment = local.config.environment
    owner       = local.config.owner
    managed_by  = "terraform"
  }, var.labels)

  apis = {
    for row in csvdecode(file("${path.module}/${var.data_dir}/apis.csv")) :
    row.service => row
  }

  service_accounts = {
    for row in csvdecode(file("${path.module}/${var.data_dir}/service_accounts.csv")) :
    row.account_id => row
  }

  buckets = {
    for row in csvdecode(file("${path.module}/${var.data_dir}/buckets.csv")) :
    row.name_suffix => row
  }

  bq_datasets = {
    for row in csvdecode(file("${path.module}/${var.data_dir}/bigquery_datasets.csv")) :
    row.dataset_id => row
  }

  bq_tables = {
    for row in csvdecode(file("${path.module}/${var.data_dir}/bigquery_tables.csv")) :
    "${row.dataset_id}.${row.table_id}" => row
  }

  artifact_repositories = {
    for row in csvdecode(file("${path.module}/${var.data_dir}/artifact_registry.csv")) :
    row.repository_id => row
  }

  cloud_run_services = {
    for row in csvdecode(file("${path.module}/${var.data_dir}/cloud_run_services.csv")) :
    row.name => row
  }

  scheduler_jobs = {
    for row in csvdecode(file("${path.module}/${var.data_dir}/scheduler_jobs.csv")) :
    row.name => row
  }

  secrets = {
    for row in csvdecode(file("${path.module}/${var.data_dir}/secrets.csv")) :
    row.secret_id => row
  }

  iam_project_bindings = {
    for idx, row in csvdecode(file("${path.module}/${var.data_dir}/iam_project_bindings.csv")) :
    "${idx}-${row.principal}-${row.role}" => row
  }
}
