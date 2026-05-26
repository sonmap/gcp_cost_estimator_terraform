# GCP Cost Estimator Terraform

이 패키지는 **CSV/Excel 기반으로 GCP 비용계산 자동화 시스템 자원**을 Terraform으로 생성하는 기본 골격입니다.

## 핵심 구조

- `data/*.csv`: 사람이 관리하는 자원 원장
- `locals.tf`: CSV를 `csvdecode(file(...))`로 읽어서 Terraform local 변수로 변환
- `main.tf`: CSV 내용을 기반으로 GCP 자원 생성
- `schemas/*.json`: BigQuery 테이블 schema
- `gcp_cost_estimator_resources.xlsx`: CSV 원장을 사람이 보기 좋게 만든 Excel 파일

## 실행 순서

```bash
cd gcp_cost_estimator_terraform

# 1. CSV 수정
vi data/project_config.csv

# 2. Terraform 초기화
terraform init

# 3. 계획 확인
terraform plan

# 4. 적용
terraform apply
```

## 반드시 수정할 값

`data/project_config.csv`

```csv
project_id,YOUR_GCP_PROJECT_ID,대상 GCP 프로젝트 ID
```

`data/cloud_run_services.csv`

초기에는 Cloud Run 샘플 이미지가 들어 있습니다.

```csv
us-docker.pkg.dev/cloudrun/container/hello
```

실제 배포 시 Artifact Registry에 올린 이미지 경로로 변경하세요.

예:

```text
asia-northeast3-docker.pkg.dev/PROJECT_ID/cost-estimator/api:latest
```

## 주의사항

- Terraform은 `.xlsx`를 직접 읽지 않습니다. 실제 변수 입력은 `data/*.csv`를 사용합니다.
- Excel은 관리 편의용 원장입니다.
- 운영환경에서는 `backend "gcs"`를 활성화하여 tfstate를 GCS에 저장하세요.
- Cloud Billing Pricing API 호출 로직은 애플리케이션 코드 영역입니다. Terraform은 그 API를 사용할 기반 자원을 생성합니다.

  <img width="1628" height="1513" alt="image" src="https://github.com/user-attachments/assets/5799092d-ea2e-40f5-8d0a-420a45dcbee7" />

