#!/usr/bin/env bash
set -euo pipefail

terraform fmt -recursive
terraform init -backend=false
terraform validate
terraform plan -out=tfplan
terraform show -json tfplan > plan.json

echo "Validation completed. plan.json generated."
