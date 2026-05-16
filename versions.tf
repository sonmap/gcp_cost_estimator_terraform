terraform {
  required_version = ">= 1.6.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 5.45"
    }
  }
}

# 운영 적용 시 backend.tf를 별도로 만들고 GCS backend를 사용하세요.
# terraform {
#   backend "gcs" {
#     bucket = "YOUR_TFSTATE_BUCKET"
#     prefix = "gcp-cost-estimator/dev"
#   }
# }
