const forecastMetrics = ['MAE', 'RMSE', 'WAPE_pct', 'Peak_MAE'];
const runResultSpecs = {
  'graph-gru': {table: 'pooled_metrics.csv', keys: ['model', 'split', 'seed'], metrics: forecastMetrics,
    files: ['weekly_metrics.csv', 'tuning_report.json']},
  'phase-wma': {table: 'pooled_metrics.csv', keys: ['model', 'split', 'seed'], metrics: forecastMetrics,
    files: ['weekly_metrics.csv', 'fusion_weights.csv', 'paired_contrasts.csv']},
  'residual-wma': {table: 'pooled_metrics.csv', keys: ['model', 'split', 'lead'], metrics: forecastMetrics,
    files: ['fold_metrics.csv', 'paired_contrasts.csv']},
  spatial: {table: 'metrics.csv', keys: ['method', 'split', 'radius_km', 'seed'],
    metrics: ['coverage_rate', 'global_weighted_distance_km', 'covered_weighted_distance_km', 'max_distance_km'],
    files: ['selected_sites.csv', 'summary.json']},
  siting: {table: 'comparison.csv', keys: ['run'],
    metrics: ['sites', 'chargers', 'cost', 'coverage', 'distance_km', 'grid_violation_kw', 'common_coverage', 'common_distance_km', 'topsis'],
    files: ['recommended_sites.csv', 'plan_ranking.csv', 'topsis_preferences.csv']},
  publish: {report: 'manifest.json', keys: ['model'], metrics: ['forecast_kwh'], files: ['weekly_totals.csv', 'manifest.json']},
  capacity: {report: 'summary.json', keys: ['percentile'], metrics: ['pile_kwh', 'station_kwh'], files: ['per-station-throughput.csv', 'summary.json']},
  'thesis-figures': {files: ['thesis.pdf', 'thesis-delivery-preview.pdf', 'reviewed-thesis.pdf', 'thesis-figures-and-tables.zip', 'thesis-delivery.zip']}
};
const runResultLabels = {
  model: '模型', method: '方法', split: '数据集划分', seed: '随机种子', lead: '预测步长', radius_km: '半径（km）',
  run: '需求方案', percentile: '分位数', forecast_kwh: '预测总量（kWh）', pile_kwh: '单桩日吞吐量（kWh）',
  station_kwh: '单站日吞吐量（kWh）', MAE: 'MAE', RMSE: 'RMSE', WAPE_pct: 'WAPE（%）', Peak_MAE: '峰时 MAE', coverage_rate: '覆盖率',
  global_weighted_distance_km: '全局加权距离（km）', covered_weighted_distance_km: '覆盖区加权距离（km）',
  max_distance_km: '最大距离（km）', sites: '模型入选点数', chargers: '模型配桩数', cost: '模型成本（元）', coverage: '各自需求下的覆盖代理',
  distance_km: '各自需求下的模型距离（km）', grid_violation_kw: '简化接入超限（kW）', common_coverage: '共同融合需求下的覆盖代理',
  common_distance_km: '共同融合需求下的模型距离（km）', topsis: '仅用于本方案集的 TOPSIS 得分',
  forecast_horizon: '规划情景', capacity_weekly_per_charger_kwh: '单桩周服务量（kWh）',
  test_start: '测试起点', test_end: '测试终点', start: '预测起点', end: '预测终点',
  valid_stations_for_throughput: '有效站点数', included_zone_count: '纳入分区数', candidate_count: '候选点数'
};
const resultColumn = key => runResultLabels[key] || key;
const artifactUrl = (id, file) => `/api/runs/${encodeURIComponent(id)}/file?name=${encodeURIComponent(file)}`;
const resultNumberFormat = new Intl.NumberFormat('zh-CN', {maximumFractionDigits: 5});
const resultPercentFormat = new Intl.NumberFormat('zh-CN', {style: 'percent', maximumFractionDigits: 3});
function resultValue(value, key) {
  if (value == null || value === '') return '—';
  if (key === 'seed' && String(value) === '-1') return '基线';
  if (key === 'run' || key === 'model') return ({graph_gru: '图-GRU', phase_fusion: '融合预测', same_hour_wma: '同小时 WMA',
    legacy: '旧档案（周需求／日容量，不作公平对照）', archived_corrected: '旧轻量预测（统一周容量）'})[value] || value;
  if (key === 'split') return ({test: '测试', val: '验证', tune: '调参', planning: '规划'})[value] || value;
  if (['coverage', 'coverage_rate', 'common_coverage'].includes(key) && Number.isFinite(Number(value)))
    return resultPercentFormat.format(Number(value));
  if (Object.hasOwn(runResultLabels, key) && !['model', 'method', 'run', 'percentile', 'lead'].includes(key) && Number.isFinite(Number(value)))
    return resultNumberFormat.format(Number(value));
  return typeof value === 'object' ? JSON.stringify(value) : String(value);
}

// The final experiment exports use one record per physical line, including quoted fields.
function resultCsv(text) {
  const [header, ...lines] = text.replace(/^﻿/, '').trim().split(/\r?\n/).filter(line => line.trim());
  if (!header) return [];
  const fields = line => line.split(/,(?=(?:[^"]*"[^"]*")*[^"]*$)/).map(value =>
    value.startsWith('"') && value.endsWith('"') ? value.slice(1, -1).replaceAll('""', '"') : value);
  const columns = fields(header);
  return lines.map(line => {
    const values = fields(line);
    if (values.length !== columns.length) throw new Error('结果表包含列数不一致的记录');
    return Object.fromEntries(columns.map((key, index) => [key, values[index]]));
  });
}

async function loadRunResult(run, files) {
  const spec = runResultSpecs[run.kind];
  const data = {kind: run.kind, rows: [], keys: spec?.keys || [], metrics: [], context: {}, files: [], errors: [], notes: []};
  if (!spec) return data;
  const usesSummary = ['capacity', 'spatial', 'siting'].includes(run.kind);
  const reportFile = `artifacts/${usesSummary ? 'summary.json' : 'manifest.json'}`;
  const tableFile = `artifacts/${spec.table}`;
  const finalNames = new Set([spec.table, spec.report, ...spec.files]);
  data.files = files.filter(file => file.startsWith('artifacts/') && finalNames.has(file.split('/').at(-1)));
  const read = async (file, format, fallback) => {
    if (!files.includes(file)) return fallback;
    try {
      const response = await fetch(artifactUrl(run.id, file));
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      return await response[format]();
    } catch (error) {
      data.errors.push(`${fileLabel(file)}：${error.message}`);
      return fallback;
    }
  };
  const [rawReport, csv] = await Promise.all([read(reportFile, 'json', {}), read(tableFile, 'text', '')]);
  const report = rawReport || {};
  try { data.rows = resultCsv(csv); }
  catch (error) { data.errors.push(error.message); }
  if (data.rows.some(row => row.split === 'test')) data.rows = data.rows.filter(row => row.split === 'test');
  if (run.kind === 'publish') {
    data.rows = Object.entries(report.forecast_sums || {}).map(([model, forecast_kwh]) => ({model, forecast_kwh}));
  }
  if (run.kind === 'capacity') {
    const pile = report.per_pile_daily_throughput_kwh || {};
    const station = report.per_station_daily_throughput_kwh || {};
    data.rows = [...new Set([...Object.keys(pile), ...Object.keys(station)])].map(percentile =>
      ({percentile, pile_kwh: pile[percentile], station_kwh: station[percentile]}));
  }
  data.keys = data.keys.filter(key => data.rows.some(row => Object.hasOwn(row, key)));
  data.metrics = (spec.metrics || []).filter(key => data.rows.some(row => Object.hasOwn(row, key)));
  for (const key of ['test_start', 'test_end', 'start', 'end', 'valid_stations_for_throughput', 'included_zone_count', 'candidate_count',
    'forecast_horizon', 'capacity_weekly_per_charger_kwh']) {
    if (report[key] != null) data.context[key] = report[key];
  }
  if (run.kind === 'siting') {
    data.notes.push('模型生成的候选点用于方案比选；点位来源标签、用地和简化接入参数不代表已通过现场核查。',
      '各自需求和共同融合需求下的指标分列。覆盖是距离衰减代理，不进行共享容量分配，也不扣除既有网络供给；TOPSIS 得分仅用于本方案集。');
    if (report.observed_future === false) data.notes.push('该预测周无同期观测，以下为规划情景，不是预测误差或实际覆盖。');
    const values = parameters(run).values || {};
    const radius = report.optimizer?.coverage_radius_km;
    const decay = report.scenario === true ? values.decayPower : report.scenario == null && report.archived_reproduced === true ? 10 : null;
    const uncovered = report.scenario === true ? values.uncoveredMultiplier : report.scenario == null && report.archived_reproduced === true ? 20 : null;
    const isHash = value => typeof value === 'string' && /^[a-f0-9]{64}$/i.test(value);
    const weights = report.topsis_weights || {};
    const demandChoice = report.scenario === true ? String(values.demand ?? '') : 'all';
    if (report.observed_future === false && isHash(report.forecast_hash) && isHash(report.candidate_hash) &&
        [radius, decay, uncovered].every(value => Number.isFinite(value) && value > 0) &&
        typeof report.common_scenario === 'string' && report.common_scenario.trim()) {
      data.scenarioKey = JSON.stringify([report.forecast_hash.toLowerCase(), report.candidate_hash.toLowerCase(),
        report.common_scenario, radius, decay, uncovered, demandChoice,
        weights.cost, weights.coverage, weights.distance]);
    }
  }
  if (run.kind === 'publish') data.notes.push('这些数值是发布需求情景；没有同期标签时不计算预测误差。');
  if (['graph-gru', 'phase-wma'].includes(run.kind)) {
    data.peakQuantile = Number.isFinite(report.peak_quantile) ? report.peak_quantile : null;
    data.notes.push('逐种子指标与先集成预测再计分属于不同汇总口径；高需求误差取决于高需求样本定义。');
  }
  return data;
}

function sharesSitingScenario(current, baseline) {
  return !!current.scenarioKey && current.scenarioKey === baseline.scenarioKey;
}

function runComparisonNotes(current, baseline) {
  if (!current || !baseline) return [];
  if (current.kind === 'siting') return [
    '不同方案集的 TOPSIS 得分不可横比，已从对照中隐藏。旧单位口径也不参与对照。',
    sharesSitingScenario(current, baseline)
      ? '已核对共同需求指纹、候选池和空间评价参数。各自需求下的指标仅并列展示。'
      : '共同需求、候选池或空间评价口径不同或未核验；仅并列展示数值，不标记指标变化。'
  ];
  return ['graph-gru', 'phase-wma'].includes(current.kind) &&
    (current.peakQuantile == null || current.peakQuantile !== baseline.peakQuantile)
    ? ['高需求分位数不同或缺少记录，峰时 MAE 不参与比较。'] : [];
}

function compareRunResults(current, baseline) {
  if (!current || !baseline) return [];
  const siting = current.kind === 'siting';
  const identity = [...new Set([...current.keys, ...baseline.keys])];
  const omitPeak = ['graph-gru', 'phase-wma'].includes(current.kind) &&
    (current.peakQuantile == null || current.peakQuantile !== baseline.peakQuantile);
  const metrics = [...new Set([...current.metrics, ...baseline.metrics])].filter(field =>
    !(siting && field === 'topsis') && !(omitPeak && field === 'Peak_MAE'));
  const groups = new Map();
  // Group by named dimensions, not row order. Keep duplicate keys separate rather than silently overwriting them.
  for (const [side, report] of [['current', current], ['baseline', baseline]]) {
    for (const row of report.rows) {
      if (siting && row.run === 'legacy') continue;
      const key = JSON.stringify(identity.map(field => String(row[field] ?? '')));
      if (!groups.has(key)) groups.set(key, {current: [], baseline: []});
      groups.get(key)[side].push(row);
    }
  }
  return [...groups.values()].flatMap(({current: left, baseline: right}) => {
    const label = identity.map(field => resultValue((left[0] || right[0])[field], field)).join(' · ');
    const ambiguous = left.length > 1 || right.length > 1;
    return metrics.filter(field => [...left, ...right].some(row => Object.hasOwn(row, field))).map(field => {
      const cell = rows => rows.length > 1 ? rows.map(row => resultValue(row[field], field)).join(' / ') : resultValue(rows[0]?.[field], field);
      return {label, metric: resultColumn(field), current: cell(left), baseline: cell(right),
        changed: !ambiguous && left[0]?.[field] != null && right[0]?.[field] != null && left[0][field] !== right[0][field] &&
          (!siting || sharesSitingScenario(current, baseline))};
    });
  });
}
