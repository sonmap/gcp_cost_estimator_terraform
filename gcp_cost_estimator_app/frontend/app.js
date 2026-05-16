const API_URL = 'https://cost-estimator-api-uoz5myljta-du.a.run.app';
const $ = (id) => document.getElementById(id);
const usd = (n) => new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' }).format(n || 0);
let progressTimer = null;

const commitmentLabels = {
  none: '무약정',
  '1y': '1년 약정',
  '3y': '3년 약정',
};

const scheduleLabels = {
  always: '24시간 운영',
  weekdays_business_hours: '평일 업무시간',
  custom_hours: '직접 입력',
};

function effectiveHours(policy) {
  if (policy.operating_schedule === 'weekdays_business_hours') {
    return Math.round(policy.business_hours_per_day * policy.weekdays_per_week * (52 / 12) * 100) / 100;
  }
  if (policy.operating_schedule === 'custom_hours') return policy.hours_per_month;
  return 730;
}

function policySummary(payload) {
  const hours = effectiveHours(payload);
  return `${commitmentLabels[payload.commitment_term] || payload.commitment_term} / ${scheduleLabels[payload.operating_schedule] || payload.operating_schedule} / ${hours}시간/월`;
}

function setProgress(step, detail) {
  $('progressStep').textContent = step;
  $('progressDetail').textContent = detail;
}

function startProgress(payload, mode) {
  const started = Date.now();
  const steps = [
    ['요청 준비', '입력값과 약정/운영시간 조건을 정리합니다.'],
    ['가격 조회', 'GCP 가격 API와 내부 단가를 확인합니다.'],
    ['비용 계산', '리소스별 월 비용과 연 비용을 계산합니다.'],
    ['결과 저장', 'BigQuery 저장과 보고서 링크 생성을 준비합니다.'],
  ];
  let index = 0;
  $('estimateBtn').disabled = true;
  $('uploadExcelBtn').disabled = true;
  $('status').textContent = mode === 'excel' ? 'Excel 계산 요청 중...' : '견적 계산 요청 중...';
  $('conditionSummary').textContent = mode === 'excel' ? 'Excel 파일 조건 기준' : policySummary(payload);
  setProgress(steps[0][0], steps[0][1]);
  clearInterval(progressTimer);
  progressTimer = setInterval(() => {
    const elapsed = Math.floor((Date.now() - started) / 1000);
    index = Math.min(steps.length - 1, Math.floor(elapsed / 4));
    setProgress(steps[index][0], `${steps[index][1]} 경과 ${elapsed}초`);
  }, 1000);
}

function stopProgress(success, detail) {
  clearInterval(progressTimer);
  progressTimer = null;
  $('estimateBtn').disabled = false;
  $('uploadExcelBtn').disabled = false;
  setProgress(success ? '완료' : '오류', detail);
}

function buildResources() {
  const region = $('region').value || 'asia-northeast3';
  const policy = {
    commitment_term: $('commitmentTerm').value || 'none',
    operating_schedule: $('operatingSchedule').value || 'always',
    business_hours_per_day: Number($('businessHoursPerDay').value || 8),
    weekdays_per_week: Number($('weekdaysPerWeek').value || 5),
    hours_per_month: Number($('hoursPerMonth').value || 730),
  };
  const vmQty = Number($('vmQty').value || 0);
  const osType = $('osType').value || 'linux';
  const mssqlVcpu = Number($('mssqlVcpu').value || 0);
  const mssqlQty = Number($('mssqlQty').value || 0);
  const diskGb = Number($('diskGb').value || 0);
  const lbGb = Number($('lbGb').value || 0);
  const storageGb = Number($('storageGb').value || 0);
  const queryTb = Number($('queryTb').value || 0);
  const bqStorageGb = Number($('bqStorageGb').value || 0);
  const windowsQty = Number($('windowsQty').value || 0);
  const sqlVcpu = Number($('sqlVcpu').value || 0);
  const sqlRam = Number($('sqlRam').value || 0);
  const sqlStorage = Number($('sqlStorage').value || 0);
  const gkeNodes = Number($('gkeNodes').value || 0);
  const runMinInstances = Number($('runMinInstances').value || 0);
  const natGb = Number($('natGb').value || 0);
  const egressGb = Number($('egressGb').value || 0);
  const resources = [];
  if (vmQty > 0) {
    resources.push({ resource_type: 'vm', region, machine_type: $('machineType').value, os: osType, quantity: vmQty, ...policy });
    if (osType === 'windows') {
      resources.push({ resource_type: 'windows_os_license', region, machine_type: $('machineType').value, quantity: vmQty, ...policy });
    } else {
      resources.push({ resource_type: 'linux_os_license', region, machine_type: $('machineType').value, os: osType, quantity: vmQty, ...policy });
    }
  }
  if (mssqlVcpu > 0 && mssqlQty > 0) {
    resources.push({ resource_type: 'mssql_license', region, sql_server_edition: $('mssqlEdition').value, vcpu: mssqlVcpu, quantity: mssqlQty, ...policy });
  }
  if (diskGb > 0 && vmQty > 0) resources.push({ resource_type: 'disk', region, disk_type: 'pd-standard', size_gb: diskGb, quantity: vmQty });
  if (lbGb > 0) resources.push({ resource_type: 'load_balancer', region, lb_type: 'external_application', forwarding_rules: 1, data_processed_gb: lbGb });
  if (storageGb > 0) resources.push({ resource_type: 'cloud_storage', region, storage_class: 'standard', gb_month: storageGb });
  if (queryTb > 0 || bqStorageGb > 0) resources.push({ resource_type: 'bigquery', region, query_tb: queryTb, active_storage_gb: bqStorageGb });
  if (windowsQty > 0) resources.push({ resource_type: 'windows_os_license', region, machine_type: $('machineType').value, quantity: windowsQty, ...policy });
  if (sqlVcpu > 0 || sqlRam > 0 || sqlStorage > 0) resources.push({ resource_type: 'cloud_sql', region, db_engine: 'postgresql', vcpu: sqlVcpu || 2, ram_gb: sqlRam || 8, size_gb: sqlStorage || 100, quantity: 1, ...policy });
  if (gkeNodes > 0) resources.push({ resource_type: 'gke', region, machine_type: $('machineType').value, node_count: gkeNodes, quantity: 1, ...policy });
  if (runMinInstances > 0) resources.push({ resource_type: 'cloud_run', region, quantity: 1, min_instances: runMinInstances, vcpu: 1, ram_gb: 0.5, requests_million: 1, ...policy });
  if (natGb > 0) resources.push({ resource_type: 'cloud_nat', region, nat_gateways: 1, data_processed_gb: natGb });
  if (egressGb > 0) resources.push({ resource_type: 'network_egress', region, egress_gb: egressGb });
  return { region, ...policy, resources };
}

function withScenarioPolicy(payload, scenario) {
  const policy = {
    commitment_term: scenario.commitment_term,
    operating_schedule: scenario.operating_schedule,
    business_hours_per_day: payload.business_hours_per_day,
    weekdays_per_week: payload.weekdays_per_week,
    hours_per_month: payload.hours_per_month,
  };
  const resources = payload.resources.map((resource) => {
    const next = { ...resource };
  if (['vm', 'windows_os_license', 'linux_os_license', 'mssql_license'].includes(next.resource_type)) {
      Object.assign(next, policy);
    }
    return next;
  });
  return { region: payload.region, ...policy, resources };
}

function renderChart(results) {
  const max = Math.max(...results.map((item) => item.monthly_cost_usd), 1);
  const width = 760;
  const rowHeight = 54;
  const labelWidth = 150;
  const valueWidth = 110;
  const chartWidth = width - labelWidth - valueWidth - 32;
  const height = results.length * rowHeight + 20;
  const bars = results.map((item, index) => {
    const y = 18 + index * rowHeight;
    const barWidth = Math.max(8, (item.monthly_cost_usd / max) * chartWidth);
    return `
      <text x="0" y="${y + 19}" class="svg-label">${item.label}</text>
      <rect x="${labelWidth}" y="${y}" width="${chartWidth}" height="26" rx="5" class="svg-track"></rect>
      <rect x="${labelWidth}" y="${y}" width="${barWidth}" height="26" rx="5" class="svg-bar"></rect>
      <text x="${labelWidth + chartWidth + 16}" y="${y + 19}" class="svg-value">${usd(item.monthly_cost_usd)}</text>
    `;
  }).join('');
  $('costChart').innerHTML = `
    <svg class="cost-svg" viewBox="0 0 ${width} ${height}" role="img" aria-label="약정 및 운영시간 비용 비교 그래프">
      ${bars}
    </svg>
  `;
}

async function loadScenarioChart(payload) {
  const scenarios = [
    { label: '무약정 24시간', commitment_term: 'none', operating_schedule: 'always' },
    { label: '무약정 운영시간', commitment_term: 'none', operating_schedule: payload.operating_schedule },
    { label: '1년 약정', commitment_term: '1y', operating_schedule: payload.operating_schedule },
    { label: '3년 약정', commitment_term: '3y', operating_schedule: payload.operating_schedule },
  ];
  $('chartStatus').textContent = '비교 계산 중...';
  $('costChart').innerHTML = '<div class="empty-chart">비교 비용 계산 중...</div>';
  try {
    const results = [];
    for (const scenario of scenarios) {
      const res = await fetch(`${API_URL}/estimate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(withScenarioPolicy(payload, scenario)),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(JSON.stringify(data));
      results.push({ label: scenario.label, monthly_cost_usd: data.monthly_cost_usd });
    }
    renderChart(results);
    $('chartStatus').textContent = '월 비용 기준';
  } catch (err) {
    $('chartStatus').textContent = '비교 계산 오류';
    $('costChart').innerHTML = `<div class="empty-chart">오류: ${err.message}</div>`;
  }
}

function render(data) {
  $('monthly').textContent = usd(data.monthly_cost_usd);
  $('yearly').textContent = usd(data.yearly_cost_usd);
  $('status').textContent = `request_id: ${data.request_id}`;
  stopProgress(true, `계산 완료. request_id ${data.request_id}`);
  $('xlsxLink').href = `${API_URL}/estimate/${data.request_id}/report/xlsx`;
  $('pdfLink').href = `${API_URL}/estimate/${data.request_id}/report/pdf`;
  $('xlsxLink').classList.remove('disabled');
  $('pdfLink').classList.remove('disabled');
  const rows = (data.items || []).map((item) => `<tr><td>${item.resource_type}</td><td>${item.description || ''}</td><td>${usd(item.monthly_cost_usd)}</td></tr>`).join('');
  $('items').innerHTML = rows || '<tr><td colspan="3">결과 없음</td></tr>';
}

$('estimateForm').addEventListener('submit', async (event) => {
  event.preventDefault();
  const payload = buildResources();
  startProgress(payload, 'form');
  try {
    const res = await fetch(`${API_URL}/estimate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(JSON.stringify(data));
    render(data);
    loadScenarioChart(payload);
  } catch (err) {
    $('status').textContent = `오류: ${err.message}`;
    stopProgress(false, err.message);
  }
});

async function submitExcel() {
  const file = $('excelFile').files[0];
  if (!file) {
    $('status').textContent = '오류: Excel 파일을 선택하세요.';
    return;
  }
  startProgress({}, 'excel');
  try {
    const form = new FormData();
    form.append('file', file);
    const res = await fetch(`${API_URL}/estimate/xlsx`, {
      method: 'POST',
      body: form,
    });
    const data = await res.json();
    if (!res.ok) throw new Error(JSON.stringify(data));
    render(data);
    $('chartStatus').textContent = 'Excel 입력은 업로드 파일 조건으로 계산되었습니다.';
    $('costChart').innerHTML = '<div class="empty-chart">Excel 비교 그래프는 화면 입력 기준 계산에서 제공됩니다.</div>';
  } catch (err) {
    $('status').textContent = `오류: ${err.message}`;
    stopProgress(false, err.message);
  }
}

$('uploadExcelBtn').addEventListener('click', submitExcel);

$('sampleBtn').addEventListener('click', () => {
  $('commitmentTerm').value = 'none';
  $('operatingSchedule').value = 'weekdays_business_hours';
  $('businessHoursPerDay').value = '8';
  $('weekdaysPerWeek').value = '5';
  $('hoursPerMonth').value = '730';
  $('machineType').value = 'e2-standard-4';
  $('osType').value = 'linux';
  $('vmQty').value = '10';
  $('mssqlVcpu').value = '0';
  $('mssqlEdition').value = 'standard';
  $('mssqlQty').value = '0';
  $('diskGb').value = '100';
  $('lbGb').value = '2000';
  $('storageGb').value = '500';
  $('queryTb').value = '5';
  $('bqStorageGb').value = '100';
  $('windowsQty').value = '0';
  $('sqlVcpu').value = '2';
  $('sqlRam').value = '8';
  $('sqlStorage').value = '100';
  $('gkeNodes').value = '3';
  $('runMinInstances').value = '1';
  $('natGb').value = '500';
  $('egressGb').value = '1000';
});
