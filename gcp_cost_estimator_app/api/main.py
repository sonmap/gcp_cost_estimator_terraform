from __future__ import annotations

from datetime import datetime
from io import BytesIO
from io import BytesIO
from functools import lru_cache
import json
import os
import re
import uuid

import google.auth
from google.auth.transport.requests import AuthorizedSession
from google.cloud import bigquery, storage
from fastapi import FastAPI, File, HTTPException, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

app = FastAPI(title="GCP Cost Estimator API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

BILLING_API = "https://cloudbilling.googleapis.com/v1"
SERVICES = {
    "compute": "6F81-5844-456A",
    "networking": "E505-1604-58F8",
    "storage": "95FF-2EF5-5EA1",
    "cloud_sql": "9662-B51E-5089",
    "cloud_run": "152E-C115-5142",
    "gke": "CCD8-9BF1-090E",
    "bigquery": "24E6-581D-38E5",
}
DEFAULT_REGION = "asia-northeast3"
HOURS_PER_MONTH = 730
WEEKS_PER_MONTH = 52 / 12
COMMITMENT_FACTORS = {
    "none": 1.0,
    "on_demand": 1.0,
    "1y": 0.72,
    "1_year": 0.72,
    "3y": 0.55,
    "3_year": 0.55,
}
PROJECT_ID = os.getenv("PROJECT_ID", "i-crossbar-476902-j9")
BQ_DATASET = os.getenv("BQ_DATASET", "cost_estimator")
REPORTS_BUCKET = os.getenv("REPORTS_BUCKET", "i-crossbar-476902-j9-cost-estimator-dev-reports")
REPORTS_BUCKET = os.getenv("REPORTS_BUCKET", "i-crossbar-476902-j9-cost-estimator-dev-reports")


class EstimateResource(BaseModel):
    resource_type: str
    region: str = DEFAULT_REGION
    quantity: float = 1
    machine_type: str | None = None
    os: str = "linux"
    hours_per_month: float = HOURS_PER_MONTH
    disk_type: str = "pd-standard"
    size_gb: float | None = None
    disk_gb: float | None = None
    lb_type: str = "external_application"
    forwarding_rules: float = 1
    data_processed_gb: float = 0
    storage_class: str = "standard"
    operation: str | None = None
    gb_month: float | None = None
    query_tb: float | None = None
    active_storage_gb: float | None = None
    db_engine: str = "postgresql"
    vcpu: float | None = None
    ram_gb: float | None = None
    sql_server_edition: str = "standard"
    node_count: float = 1
    min_instances: float = 0
    requests_million: float = 0
    vcpu_seconds: float = 0
    memory_gb_seconds: float = 0
    nat_gateways: float = 0
    egress_gb: float = 0
    commitment_term: str = "none"
    operating_schedule: str = "always"
    business_hours_per_day: float = 8
    weekdays_per_week: float = 5


class EstimateRequest(BaseModel):
    text: str | None = None
    region: str = DEFAULT_REGION
    commitment_term: str = "none"
    operating_schedule: str = "always"
    business_hours_per_day: float = 8
    weekdays_per_week: float = 5
    resources: list[EstimateResource] = Field(default_factory=list)


def money_to_float(money: dict) -> float:
    return float(money.get("units", 0) or 0) + float(money.get("nanos", 0) or 0) / 1_000_000_000


@lru_cache(maxsize=1)
def authed_session() -> AuthorizedSession:
    credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    return AuthorizedSession(credentials)


@lru_cache(maxsize=1)
def bq_client() -> bigquery.Client:
    return bigquery.Client(project=PROJECT_ID)



@lru_cache(maxsize=1)
def storage_client() -> storage.Client:
    return storage.Client(project=PROJECT_ID)


def save_report_history(request_id: str, file_path: str) -> str:
    report_id = str(uuid.uuid4())
    insert_bq_row("report_history", {
        "report_id": report_id,
        "request_id": request_id,
        "file_path": file_path,
        "created_at": datetime.utcnow().isoformat(),
    })
    return report_id


def upload_report(request_id: str, extension: str, data: bytes, content_type: str) -> str:
    path = f"reports/{request_id}.{extension}"
    bucket = storage_client().bucket(REPORTS_BUCKET)
    blob = bucket.blob(path)
    blob.upload_from_string(data, content_type=content_type)
    return f"gs://{REPORTS_BUCKET}/{path}"


def build_xlsx(estimate: dict) -> bytes:
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Estimate"
    ws.append(["Request ID", estimate["request_id"]])
    ws.append(["Created At", estimate.get("created_at")])
    ws.append(["Monthly USD", estimate["monthly_cost_usd"]])
    ws.append(["Yearly USD", estimate["yearly_cost_usd"]])
    ws.append([])
    ws.append(["Resource Type", "Description", "Region", "Monthly USD", "Usage", "Unit Prices"])
    for item in estimate.get("details", {}).get("items", []):
        ws.append([
            item.get("resource_type"),
            item.get("description"),
            item.get("region"),
            item.get("monthly_cost_usd"),
            json.dumps(item.get("usage", {}), ensure_ascii=False),
            json.dumps(item.get("unit_prices", {}), ensure_ascii=False),
        ])
    for col in range(1, 7):
        ws.column_dimensions[chr(64 + col)].width = 24
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def build_pdf(estimate: dict) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    out = BytesIO()
    c = canvas.Canvas(out, pagesize=A4)
    width, height = A4
    y = height - 48
    c.setFont("Helvetica-Bold", 16)
    c.drawString(40, y, "GCP Cost Estimate")
    y -= 32
    c.setFont("Helvetica", 10)
    lines = [
        f"Request ID: {estimate['request_id']}",
        f"Monthly USD: {estimate['monthly_cost_usd']}",
        f"Yearly USD: {estimate['yearly_cost_usd']}",
        f"Created At: {estimate.get('created_at')}",
    ]
    for line in lines:
        c.drawString(40, y, line[:110])
        y -= 18
    y -= 10
    c.setFont("Helvetica-Bold", 11)
    c.drawString(40, y, "Items")
    y -= 20
    c.setFont("Helvetica", 9)
    for item in estimate.get("details", {}).get("items", []):
        line = f"- {item.get('resource_type')}: {item.get('description')} = ${item.get('monthly_cost_usd')}/month"
        c.drawString(40, y, line[:120])
        y -= 16
        if y < 60:
            c.showPage()
            y = height - 48
            c.setFont("Helvetica", 9)
    c.save()
    return out.getvalue()

def table_id(table: str) -> str:
    return f"{PROJECT_ID}.{BQ_DATASET}.{table}"


def insert_bq_row(table: str, row: dict) -> None:
    errors = bq_client().insert_rows_json(table_id(table), [row])
    if errors:
        raise HTTPException(status_code=500, detail={"table": table, "errors": errors})


def save_estimate(request_id: str, raw_input: str, created_at: str, estimate: dict) -> None:
    insert_bq_row("request_raw", {
        "request_id": request_id,
        "user_id": None,
        "input_type": "resources_json" if estimate.get("resources") else "text",
        "raw_text": raw_input,
        "file_path": None,
        "created_at": created_at,
    })
    insert_bq_row("estimate_result", {
        "request_id": request_id,
        "provider": "gcp",
        "monthly_cost": str(estimate["monthly_cost_usd"]),
        "yearly_cost": str(estimate["yearly_cost_usd"]),
        "details_json": json.dumps(estimate, ensure_ascii=False),
        "created_at": created_at,
    })


def load_estimate(request_id: str) -> dict | None:
    query = f"""
        SELECT r.request_id, r.raw_text AS input, r.created_at, e.provider,
               e.monthly_cost, e.yearly_cost, TO_JSON_STRING(e.details_json) AS details_json
        FROM `{table_id('request_raw')}` r
        JOIN `{table_id('estimate_result')}` e USING (request_id)
        WHERE r.request_id = @request_id
        LIMIT 1
    """
    job_config = bigquery.QueryJobConfig(
        query_parameters=[bigquery.ScalarQueryParameter("request_id", "STRING", request_id)]
    )
    rows = list(bq_client().query(query, job_config=job_config).result())
    if not rows:
        return None
    row = rows[0]
    details = json.loads(row.details_json) if row.details_json else {}
    return {
        "request_id": row.request_id,
        "status": "ready",
        "input": row.input,
        "provider": row.provider,
        "monthly_cost_usd": float(row.monthly_cost),
        "yearly_cost_usd": float(row.yearly_cost),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "details": details,
    }


@lru_cache(maxsize=512)
def list_skus(service_key: str, region: str) -> list[dict]:
    service_id = SERVICES[service_key]
    session = authed_session()
    skus: list[dict] = []
    page_token = None
    while True:
        params = {"currencyCode": "USD"}
        if page_token:
            params["pageToken"] = page_token
        response = session.get(f"{BILLING_API}/services/{service_id}/skus", params=params, timeout=30)
        if response.status_code != 200:
            raise HTTPException(status_code=502, detail=f"Cloud Billing API error: {response.text}")
        data = response.json()
        for sku in data.get("skus", []):
            regions = sku.get("serviceRegions", [])
            if region in regions or "global" in regions or "asia" in regions:
                skus.append(sku)
        page_token = data.get("nextPageToken")
        if not page_token:
            return skus


def first_unit_price(sku: dict) -> tuple[float, str | None]:
    info = sku.get("pricingInfo") or []
    if not info:
        return 0.0, None
    expr = info[0].get("pricingExpression", {})
    tiers = expr.get("tieredRates", [])
    if not tiers:
        return 0.0, expr.get("usageUnit")
    return money_to_float(tiers[0].get("unitPrice", {})), expr.get("usageUnit")


def find_sku(service_key: str, region: str, include: list[str], exclude: list[str] | None = None) -> tuple[float, dict, str | None]:
    exclude = exclude or []
    for sku in list_skus(service_key, region):
        desc = sku.get("description", "")
        dl = desc.lower()
        if all(w.lower() in dl for w in include) and not any(w.lower() in dl for w in exclude):
            price, unit = first_unit_price(sku)
            return price, sku, unit
    raise HTTPException(status_code=404, detail={"message": "SKU not found", "service": service_key, "include": include, "region": region})


def find_sku_or_default(
    service_key: str,
    region: str,
    include: list[str],
    exclude: list[str] | None,
    default_price: float,
    default_description: str,
) -> tuple[float, dict, str | None]:
    try:
        return find_sku(service_key, region, include, exclude)
    except HTTPException:
        return default_price, {"skuId": "fallback", "description": default_description}, "fallback"


def sku_ref(sku: dict, unit: str | None) -> dict:
    return {"skuId": sku.get("skuId"), "description": sku.get("description"), "usage_unit": unit}


def effective_monthly_hours(r: EstimateResource) -> float:
    schedule = (r.operating_schedule or "always").lower()
    if schedule in {"business_hours", "weekdays_business_hours", "work_hours"}:
        return round((r.business_hours_per_day or 8) * (r.weekdays_per_week or 5) * WEEKS_PER_MONTH, 2)
    if schedule in {"custom", "custom_hours"}:
        return float(r.hours_per_month or HOURS_PER_MONTH)
    return float(r.hours_per_month or HOURS_PER_MONTH)


def commitment_factor(r: EstimateResource) -> float:
    return COMMITMENT_FACTORS.get((r.commitment_term or "none").lower(), 1.0)


def pricing_policy(r: EstimateResource) -> dict:
    factor = commitment_factor(r)
    return {
        "commitment_term": r.commitment_term,
        "commitment_discount_pct": round((1 - factor) * 100, 2),
        "operating_schedule": r.operating_schedule,
        "effective_hours_per_month": effective_monthly_hours(r),
    }


def machine_shape(machine_type: str) -> tuple[int, int]:
    size = re.search(r"-(\d+)$", machine_type)
    vcpu = int(size.group(1)) if size else 1
    if "standard" in machine_type:
        return vcpu, vcpu * 4
    if "highmem" in machine_type:
        return vcpu, int(vcpu * 8)
    if "highcpu" in machine_type:
        return vcpu, max(1, int(vcpu * 0.9))
    return vcpu, vcpu * 4


def calc_vm(r: EstimateResource) -> list[dict]:
    machine = r.machine_type or "e2-standard-4"
    family = machine.split("-", 1)[0]
    vcpu, ram_gb = machine_shape(machine)
    cpu_price, cpu_sku, cpu_unit = find_sku("compute", r.region, [family, "instance core"], ["spot", "preemptible", "custom", "commitment", "committed"])
    ram_price, ram_sku, ram_unit = find_sku("compute", r.region, [family, "instance ram"], ["spot", "preemptible", "custom", "commitment", "committed"])
    hours = effective_monthly_hours(r)
    factor = commitment_factor(r)
    monthly = (cpu_price * vcpu + ram_price * ram_gb) * hours * r.quantity * factor
    return [{
        "resource_type": "vm",
        "description": f"{machine} {r.quantity:g}ea, {r.os}, {r.commitment_term}, {hours:g}h/mo",
        "region": r.region,
        "usage": {"quantity": r.quantity, "hours_per_month": hours, "vcpu": vcpu, "ram_gb": ram_gb, **pricing_policy(r)},
        "unit_prices": {"vcpu_hour_usd": cpu_price, "ram_gb_hour_usd": ram_price},
        "monthly_cost_usd": round(monthly, 2),
        "source_skus": {"cpu": sku_ref(cpu_sku, cpu_unit), "ram": sku_ref(ram_sku, ram_unit)},
    }]


def calc_disk(r: EstimateResource) -> list[dict]:
    size = r.size_gb if r.size_gb is not None else (r.disk_gb or 0)
    excludes = ["regional", "snapshot", "instant", "ssd", "balanced", "extreme"]
    include = ["storage pd capacity"]
    if r.disk_type in {"pd-ssd", "ssd"}:
        include = ["ssd backed pd capacity"]
        excludes = ["regional", "snapshot", "instant"]
    elif r.disk_type in {"pd-balanced", "balanced"}:
        include = ["balanced pd capacity"]
        excludes = ["regional", "snapshot", "instant"]
    price, sku, unit = find_sku("compute", r.region, include, excludes)
    monthly = price * size * r.quantity
    return [{
        "resource_type": "disk",
        "description": f"{r.disk_type} {size:g}GB x {r.quantity:g}",
        "region": r.region,
        "usage": {"size_gb": size, "quantity": r.quantity},
        "unit_prices": {"gb_month_usd": price},
        "monthly_cost_usd": round(monthly, 2),
        "source_skus": {"capacity": sku_ref(sku, unit)},
    }]


def calc_load_balancer(r: EstimateResource) -> list[dict]:
    if r.lb_type == "external_application":
        min_price, min_sku, min_unit = find_sku("networking", r.region, ["cloud load balancer forwarding rule minimum"], ["global"])
        data_price, data_sku, data_unit = find_sku("networking", r.region, ["external application load balancer inbound data processing"], [])
    else:
        min_price, min_sku, min_unit = find_sku("networking", r.region, ["cloud load balancer forwarding rule minimum"], ["global"])
        data_price, data_sku, data_unit = find_sku("networking", r.region, ["load balancer", "data processing"], [])
    monthly_rule = min_price * HOURS_PER_MONTH * r.forwarding_rules * r.quantity
    monthly_data = data_price * r.data_processed_gb
    return [{
        "resource_type": "load_balancer",
        "description": f"{r.lb_type} x {r.quantity:g}",
        "region": r.region,
        "usage": {"forwarding_rules": r.forwarding_rules, "data_processed_gb": r.data_processed_gb},
        "unit_prices": {"forwarding_rule_hour_usd": min_price, "data_processing_gb_usd": data_price},
        "monthly_cost_usd": round(monthly_rule + monthly_data, 2),
        "source_skus": {"forwarding_rule": sku_ref(min_sku, min_unit), "data_processing": sku_ref(data_sku, data_unit)},
    }]


def calc_cloud_storage(r: EstimateResource) -> list[dict]:
    gb = r.gb_month if r.gb_month is not None else (r.size_gb or 0)
    include = ["standard storage"] if r.storage_class == "standard" else [r.storage_class, "storage"]
    price, sku, unit = find_sku("storage", r.region, include, ["dual", "multi", "retrieval", "operations"])
    monthly = price * gb * r.quantity
    return [{
        "resource_type": "cloud_storage",
        "description": f"{r.storage_class} {gb:g}GB-month",
        "region": r.region,
        "usage": {"gb_month": gb, "quantity": r.quantity},
        "unit_prices": {"gb_month_usd": price},
        "monthly_cost_usd": round(monthly, 2),
        "source_skus": {"storage": sku_ref(sku, unit)},
    }]


def calc_bigquery(r: EstimateResource) -> list[dict]:
    items = []
    if r.query_tb:
        items.append({
            "resource_type": "bigquery_query",
            "description": f"BigQuery on-demand query {r.query_tb:g}TiB",
            "region": r.region,
            "usage": {"query_tb": r.query_tb},
            "unit_prices": {"tb_usd": 6.25},
            "monthly_cost_usd": round(r.query_tb * 6.25, 2),
            "source_skus": {"note": "MVP fallback rate; add BigQuery SKU matching next"},
        })
    if r.active_storage_gb:
        items.append({
            "resource_type": "bigquery_storage",
            "description": f"BigQuery active storage {r.active_storage_gb:g}GB",
            "region": r.region,
            "usage": {"active_storage_gb": r.active_storage_gb},
            "unit_prices": {"gb_month_usd": 0.02},
            "monthly_cost_usd": round(r.active_storage_gb * 0.02, 2),
            "source_skus": {"note": "MVP fallback rate; add BigQuery SKU matching next"},
        })
    return items


def calc_cloud_sql(r: EstimateResource) -> list[dict]:
    engine = r.db_engine.lower()
    vcpu = r.vcpu or 2
    ram_gb = r.ram_gb or 8
    storage_gb = r.size_gb or 100
    availability = "regional" if r.quantity > 1 else "zonal"
    cpu_price, cpu_sku, cpu_unit = find_sku_or_default(
        "cloud_sql", r.region, [f"cloud sql for {engine}", availability, "vcpu"], ["extended support"],
        0.082, f"Cloud SQL {engine} {availability} vCPU fallback",
    )
    ram_price, ram_sku, ram_unit = find_sku_or_default(
        "cloud_sql", r.region, [f"cloud sql for {engine}", availability, "ram"], ["extended support"],
        0.014, f"Cloud SQL {engine} {availability} RAM fallback",
    )
    storage_price, storage_sku, storage_unit = find_sku_or_default(
        "cloud_sql", r.region, [f"cloud sql for {engine}", availability, "standard storage"], ["hyperdisk", "iops", "throughput"],
        0.17, f"Cloud SQL {engine} standard storage fallback",
    )
    hours = HOURS_PER_MONTH
    factor = commitment_factor(r)
    monthly = ((cpu_price * vcpu) + (ram_price * ram_gb)) * hours * factor + storage_price * storage_gb
    return [{
        "resource_type": "cloud_sql",
        "description": f"Cloud SQL {engine} {availability}, {vcpu:g} vCPU, {ram_gb:g}GB RAM, {storage_gb:g}GB, {r.commitment_term}, {hours:g}h/mo",
        "region": r.region,
        "usage": {"engine": engine, "availability": availability, "vcpu": vcpu, "ram_gb": ram_gb, "storage_gb": storage_gb, "managed_resource": True, "operating_hours_discount_applied": False, **pricing_policy(r)},
        "unit_prices": {"vcpu_hour_usd": cpu_price, "ram_gb_hour_usd": ram_price, "storage_gb_month_usd": storage_price},
        "monthly_cost_usd": round(monthly, 2),
        "source_skus": {"cpu": sku_ref(cpu_sku, cpu_unit), "ram": sku_ref(ram_sku, ram_unit), "storage": sku_ref(storage_sku, storage_unit)},
    }]


def calc_gke(r: EstimateResource) -> list[dict]:
    machine = r.machine_type or "e2-standard-4"
    nodes = r.node_count or r.quantity or 1
    vm_items = calc_vm(EstimateResource(
        resource_type="vm",
        region=r.region,
        machine_type=machine,
        quantity=nodes,
        hours_per_month=HOURS_PER_MONTH,
        commitment_term=r.commitment_term,
        operating_schedule="custom_hours",
    ))
    control_plane_monthly = 0.10 * HOURS_PER_MONTH * max(1, r.quantity)
    item = vm_items[0]
    item["resource_type"] = "gke_nodes"
    item["description"] = f"GKE nodes {machine} x {nodes:g}"
    control = {
        "resource_type": "gke_control_plane",
        "description": f"GKE cluster management x {max(1, r.quantity):g}",
        "region": r.region,
        "usage": {"clusters": max(1, r.quantity), "hours_per_month": HOURS_PER_MONTH},
        "unit_prices": {"cluster_hour_usd": 0.10},
        "monthly_cost_usd": round(control_plane_monthly, 2),
        "source_skus": {"note": "GKE cluster management fallback rate"},
    }
    return [item, control]


def calc_cloud_run(r: EstimateResource) -> list[dict]:
    hours = HOURS_PER_MONTH
    factor = commitment_factor(r)
    vcpu_seconds = r.vcpu_seconds or ((r.vcpu or 1) * hours * 3600 * r.min_instances)
    memory_gb_seconds = r.memory_gb_seconds or ((r.ram_gb or 0.5) * hours * 3600 * r.min_instances)
    request_cost = r.requests_million * 0.40
    cpu_cost = vcpu_seconds * 0.000024 * factor
    memory_cost = memory_gb_seconds * 0.0000025 * factor
    monthly = cpu_cost + memory_cost + request_cost
    return [{
        "resource_type": "cloud_run",
        "description": f"Cloud Run {r.quantity:g} service(s), min instances {r.min_instances:g}, {r.commitment_term}, {hours:g}h/mo",
        "region": r.region,
        "usage": {"services": r.quantity, "min_instances": r.min_instances, "vcpu_seconds": vcpu_seconds, "memory_gb_seconds": memory_gb_seconds, "requests_million": r.requests_million, "managed_resource": True, "operating_hours_discount_applied": False, **pricing_policy(r)},
        "unit_prices": {"vcpu_second_usd": 0.000024, "memory_gb_second_usd": 0.0000025, "request_million_usd": 0.40},
        "monthly_cost_usd": round(monthly, 2),
        "source_skus": {"note": "Cloud Run CPU/memory/request fallback rate"},
    }]


def calc_nat(r: EstimateResource) -> list[dict]:
    gateways = r.nat_gateways or r.quantity or 1
    uptime_price, uptime_sku, uptime_unit = find_sku_or_default(
        "networking", r.region, ["nat gateway uptime"], [], 0.045, "Cloud NAT gateway uptime fallback",
    )
    data_price, data_sku, data_unit = find_sku_or_default(
        "networking", r.region, ["nat data processing"], [], 0.045, "Cloud NAT data processing fallback",
    )
    monthly = uptime_price * HOURS_PER_MONTH * gateways + data_price * r.data_processed_gb
    return [{
        "resource_type": "cloud_nat",
        "description": f"Cloud NAT gateways {gateways:g}, data {r.data_processed_gb:g}GB",
        "region": r.region,
        "usage": {"nat_gateways": gateways, "data_processed_gb": r.data_processed_gb},
        "unit_prices": {"gateway_hour_usd": uptime_price, "data_processing_gb_usd": data_price},
        "monthly_cost_usd": round(monthly, 2),
        "source_skus": {"gateway": sku_ref(uptime_sku, uptime_unit), "data": sku_ref(data_sku, data_unit)},
    }]


def calc_egress(r: EstimateResource) -> list[dict]:
    gb = r.egress_gb or r.data_processed_gb
    price, sku, unit = find_sku_or_default(
        "networking", r.region, ["network internet data transfer out", "apac"], [],
        0.12, "Network internet egress fallback",
    )
    return [{
        "resource_type": "network_egress",
        "description": f"Internet egress {gb:g}GB",
        "region": r.region,
        "usage": {"egress_gb": gb},
        "unit_prices": {"gb_usd": price},
        "monthly_cost_usd": round(price * gb, 2),
        "source_skus": {"egress": sku_ref(sku, unit)},
    }]


def calc_windows_os_license(r: EstimateResource) -> list[dict]:
    machine = r.machine_type or "e2-standard-4"
    vcpu, _ = machine_shape(machine)
    price, sku, unit = find_sku("compute", r.region, ["windows server 2019 standard edition", "on vm"], ["byol", "g1-small", "f1-micro"] )
    hours = effective_monthly_hours(r)
    monthly = price * vcpu * hours * r.quantity
    return [{
        "resource_type": "windows_os_license",
        "description": f"Windows Server license for {machine} {r.quantity:g}ea, {hours:g}h/mo",
        "region": r.region,
        "usage": {"quantity": r.quantity, "hours_per_month": hours, "vcpu": vcpu, **pricing_policy(r)},
        "unit_prices": {"vcpu_hour_usd": price},
        "monthly_cost_usd": round(monthly, 2),
        "source_skus": {"license": sku_ref(sku, unit)},
    }]


def calc_linux_os_license(r: EstimateResource) -> list[dict]:
    machine = r.machine_type or "e2-standard-4"
    vcpu, _ = machine_shape(machine)
    os_name = (r.os or "linux").lower()
    hours = effective_monthly_hours(r)
    prices = {
        "linux": 0.0,
        "ubuntu": 0.0,
        "debian": 0.0,
        "rocky": 0.0,
        "rhel": 0.06,
        "redhat": 0.06,
        "suse": 0.11,
        "sles": 0.11,
    }
    price = prices.get(os_name, 0.0)
    monthly = price * vcpu * hours * r.quantity
    label = "Linux OS included" if price == 0 else f"{os_name.upper()} OS license"
    return [{
        "resource_type": "linux_os_license",
        "description": f"{label} for {machine} {r.quantity:g}ea, {hours:g}h/mo",
        "region": r.region,
        "usage": {"os": os_name, "quantity": r.quantity, "hours_per_month": hours, "vcpu": vcpu, **pricing_policy(r)},
        "unit_prices": {"vcpu_hour_usd": price},
        "monthly_cost_usd": round(monthly, 2),
        "source_skus": {"note": "Standard Linux images are included. RHEL/SUSE use fallback license rates."},
    }]


def calc_mssql_license(r: EstimateResource) -> list[dict]:
    edition = (r.sql_server_edition or "standard").lower()
    vcpu = r.vcpu or machine_shape(r.machine_type or "e2-standard-4")[0]
    hours = effective_monthly_hours(r)
    prices = {
        "web": 0.011,
        "standard": 0.13,
        "enterprise": 0.47,
    }
    price = prices.get(edition, prices["standard"])
    monthly = price * vcpu * hours * r.quantity
    return [{
        "resource_type": "mssql_license",
        "description": f"MS SQL Server {edition} license, {vcpu:g} vCPU x {r.quantity:g}, {hours:g}h/mo",
        "region": r.region,
        "usage": {"edition": edition, "quantity": r.quantity, "hours_per_month": hours, "vcpu": vcpu, **pricing_policy(r)},
        "unit_prices": {"vcpu_hour_usd": price},
        "monthly_cost_usd": round(monthly, 2),
        "source_skus": {"note": "Fallback SQL Server license rate for VM-based SQL Server. Cloud SQL SQL Server SKUs can be matched separately."},
    }]


CALCULATORS = {
    "vm": calc_vm,
    "compute_engine_vm": calc_vm,
    "disk": calc_disk,
    "persistent_disk": calc_disk,
    "load_balancer": calc_load_balancer,
    "lb": calc_load_balancer,
    "cloud_storage": calc_cloud_storage,
    "storage": calc_cloud_storage,
    "bigquery": calc_bigquery,
    "cloud_sql": calc_cloud_sql,
    "sql": calc_cloud_sql,
    "gke": calc_gke,
    "kubernetes": calc_gke,
    "cloud_run": calc_cloud_run,
    "run": calc_cloud_run,
    "cloud_nat": calc_nat,
    "nat": calc_nat,
    "network_egress": calc_egress,
    "egress": calc_egress,
    "linux_os_license": calc_linux_os_license,
    "linux_license": calc_linux_os_license,
    "mssql_license": calc_mssql_license,
    "sql_server_license": calc_mssql_license,
    "windows_os_license": calc_windows_os_license,
    "windows_license": calc_windows_os_license,
}


def parse_text_to_resources(text: str, region: str) -> list[EstimateResource]:
    machine_match = re.search(r"\b(e2-[a-z]+-\d+|e2-[a-z]+|n2-[a-z]+-\d+|n1-[a-z]+-\d+)\b", text, re.I)
    machine = machine_match.group(1).lower() if machine_match else "e2-standard-4"
    rest = text.replace(machine_match.group(0), "") if machine_match else text
    count_match = re.search(r"(서버|vm|server|instance)s?\s*(\d+)", rest, re.I) or re.search(r"(\d+)\s*(대|개|ea|instances?|servers?)", rest, re.I)
    count = int(count_match.group(2) if count_match and count_match.lastindex and count_match.lastindex >= 2 and count_match.group(2).isdigit() else count_match.group(1)) if count_match else 1
    disk_match = re.search(r"(\d+)\s*(gb|기가)", rest, re.I)
    disk_gb = int(disk_match.group(1)) if disk_match else 0
    resources = [EstimateResource(resource_type="vm", region=region, machine_type=machine, quantity=count)]
    if disk_gb:
        resources.append(EstimateResource(resource_type="disk", region=region, disk_type="pd-standard", size_gb=disk_gb, quantity=count))
    if re.search(r"\b(lb|load balancer|로드밸런서)\b", text, re.I):
        tb_match = re.search(r"(\d+)\s*(tb|테라)", text, re.I)
        gb_match = re.search(r"(\d+)\s*(gb|기가).*?(traffic|트래픽)", text, re.I)
        traffic_gb = int(tb_match.group(1)) * 1000 if tb_match else (int(gb_match.group(1)) if gb_match else 0)
        resources.append(EstimateResource(resource_type="load_balancer", region=region, lb_type="external_application", quantity=1, data_processed_gb=traffic_gb))
    return resources


def apply_request_policy(resources: list[EstimateResource], request: EstimateRequest) -> list[EstimateResource]:
    normalized = []
    for resource in resources:
        data = resource.model_dump()
        if data.get("commitment_term") in {None, "", "none"}:
            data["commitment_term"] = request.commitment_term
        if data.get("operating_schedule") in {None, "", "always"}:
            data["operating_schedule"] = request.operating_schedule
        data["business_hours_per_day"] = data.get("business_hours_per_day") or request.business_hours_per_day
        data["weekdays_per_week"] = data.get("weekdays_per_week") or request.weekdays_per_week
        normalized.append(EstimateResource(**data))
    return normalized


def parse_number(value):
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return value
    text = str(value).strip().replace(",", "")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return value


def resources_from_workbook(data: bytes, default_region: str = DEFAULT_REGION) -> list[EstimateResource]:
    from openpyxl import load_workbook
    wb = load_workbook(BytesIO(data), data_only=True)
    ws = wb.active
    headers = [str(cell.value).strip() if cell.value is not None else "" for cell in next(ws.iter_rows(min_row=1, max_row=1))]
    resources = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        raw = {
            headers[i]: parse_number(row[i])
            for i in range(min(len(headers), len(row)))
            if headers[i] and parse_number(row[i]) is not None
        }
        if not raw or not raw.get("resource_type"):
            continue
        raw.setdefault("region", default_region)
        resources.append(EstimateResource(**raw))
    if not resources:
        raise HTTPException(status_code=400, detail="Excel file has no resource rows")
    return resources


def estimate_resources(resources: list[EstimateResource]) -> dict:
    items = []
    unsupported = []
    for resource in resources:
        key = resource.resource_type.lower()
        calculator = CALCULATORS.get(key)
        if not calculator:
            unsupported.append(resource.model_dump())
            continue
        items.extend(calculator(resource))
    monthly = round(sum(item["monthly_cost_usd"] for item in items), 2)
    return {
        "resources": [r.model_dump(exclude_none=True) for r in resources],
        "items": items,
        "unsupported_resources": unsupported,
        "monthly_cost_usd": monthly,
        "yearly_cost_usd": round(monthly * 12, 2),
    }


def persist_estimate(resources: list[EstimateResource], raw_input: str, input_text: str | None = None) -> dict:
    request_id = str(uuid.uuid4())
    created_at = datetime.utcnow().isoformat()
    estimate = estimate_resources(resources)
    save_estimate(request_id, raw_input, created_at, estimate)
    return {"request_id": request_id, "input": input_text, "created_at": created_at, **estimate}


@app.get("/health")
def health():
    return {"status": "ok", "service": "api"}


@app.post("/estimate")
def create_estimate(request: EstimateRequest):
    resources = request.resources or parse_text_to_resources(request.text or "", request.region)
    resources = apply_request_policy(resources, request)
    raw_input = json.dumps(request.model_dump(exclude_none=True), ensure_ascii=False)
    return persist_estimate(resources, raw_input, request.text)


@app.get("/estimate/template/xlsx")
def download_estimate_template():
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "resources"
    headers = [
        "resource_type", "region", "quantity", "machine_type", "os", "disk_type", "size_gb",
        "data_processed_gb", "gb_month", "query_tb", "active_storage_gb", "db_engine",
        "vcpu", "ram_gb", "sql_server_edition", "node_count", "min_instances", "requests_million",
        "nat_gateways", "egress_gb", "commitment_term", "operating_schedule",
        "business_hours_per_day", "weekdays_per_week", "hours_per_month",
    ]
    ws.append(headers)
    ws.append(["vm", DEFAULT_REGION, 10, "e2-standard-4", "linux", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "none", "weekdays_business_hours", 8, 5, ""])
    ws.append(["disk", DEFAULT_REGION, 10, "", "", "pd-standard", 100, "", "", "", "", "", "", "", "", "", "", "", "", "none", "always", "", "", ""])
    ws.append(["cloud_sql", DEFAULT_REGION, 1, "", "", "", 100, "", "", "", "", "postgresql", 2, 8, "", "", "", "", "", "1y", "always", "", "", ""])
    ws.append(["gke", DEFAULT_REGION, 1, "e2-standard-4", "", "", "", "", "", "", "", "", "", "", 3, "", "", "", "", "3y", "always", "", "", ""])
    for col in range(1, len(headers) + 1):
        ws.column_dimensions[chr(64 + col) if col <= 26 else "Z"].width = 18
    out = BytesIO()
    wb.save(out)
    return Response(
        content=out.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=estimate-input-template.xlsx"},
    )


@app.post("/estimate/xlsx")
async def create_estimate_from_xlsx(file: UploadFile = File(...)):
    if not file.filename.lower().endswith(".xlsx"):
        raise HTTPException(status_code=400, detail="Only .xlsx files are supported")
    data = await file.read()
    resources = resources_from_workbook(data)
    raw_input = json.dumps({"filename": file.filename, "resources": [r.model_dump(exclude_none=True) for r in resources]}, ensure_ascii=False)
    return persist_estimate(resources, raw_input, file.filename)


@app.get("/estimate/{request_id}")
def get_estimate(request_id: str):
    estimate = load_estimate(request_id)
    if not estimate:
        raise HTTPException(status_code=404, detail="estimate not found")
    return estimate


@app.get("/estimate/{request_id}/report/{fmt}")
def download_report(request_id: str, fmt: str):
    estimate = load_estimate(request_id)
    if not estimate:
        raise HTTPException(status_code=404, detail="estimate not found")
    if fmt == "xlsx":
        data = build_xlsx(estimate)
        content_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    elif fmt == "pdf":
        data = build_pdf(estimate)
        content_type = "application/pdf"
    else:
        raise HTTPException(status_code=400, detail="fmt must be xlsx or pdf")
    file_path = upload_report(request_id, fmt, data, content_type)
    save_report_history(request_id, file_path)
    return Response(
        content=data,
        media_type=content_type,
        headers={"Content-Disposition": f"attachment; filename=estimate-{request_id}.{fmt}", "X-Report-Path": file_path},
    )


@app.post("/jobs/sync-prices")
def sync_prices():
    list_skus.cache_clear()
    return {"status": "ok", "job": "sync-prices", "message": "pricing cache cleared"}


@app.post("/jobs/cleanup-reports")
def cleanup_reports():
    return {"status": "ok", "job": "cleanup-reports"}
