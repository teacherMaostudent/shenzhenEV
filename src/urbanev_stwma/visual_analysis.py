from __future__ import annotations

import csv
import html
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Sequence


Color = str


@dataclass(frozen=True)
class FigureRecord:
    figure_id: str
    file: str
    title: str
    thesis_role: str
    interpretation: str


PALETTE = {
    "ink": "#172033",
    "muted": "#64748b",
    "grid": "#d9e2ec",
    "panel": "#f8fafc",
    "orange": "#f97316",
    "blue": "#2f5597",
    "green": "#2a9d8f",
    "red": "#c2410c",
    "purple": "#64748b",
    "amber": "#d97706",
    "teal": "#0f766e",
}


def generate_visual_analysis(output_dir: str | Path = "outputs_full_system", state_dir: str | Path = "dynamic_state") -> Dict[str, object]:
    out = Path(output_dir)
    figures_dir = out / "visual_analysis" / "figures"
    figures_dir.mkdir(parents=True, exist_ok=True)

    inventory = read_csv_dicts(out / "00_dataset_inventory.csv")
    zones = read_csv_dicts(out / "intermediate" / "01_zone_base_and_governance_features.csv")
    forecast = read_csv_dicts(out / "intermediate" / "06_stgnn_forecast_hourly.csv")
    zone_total = read_csv_dicts(out / "intermediate" / "07_stgnn_forecast_zone_total.csv")
    candidates = read_csv_dicts(out / "intermediate" / "08_candidate_sites_and_constraints.csv")
    ranked = read_csv_dicts(out / "intermediate" / "11_topsis_ranked_plans_detailed.csv")
    selected = read_csv_dicts(out / "intermediate" / "12_final_selected_site_details.csv")
    wma = read_csv_dicts(out / "intermediate" / "09_wma_iteration_log.csv")
    error_history = read_csv_dicts(Path(state_dir) / "error_history.csv")
    manifest = read_json(out / "full_system_execution_manifest.json")

    records: List[FigureRecord] = []
    writers = [
        ("图8", "fig08_dataset_scale.svg", "UrbanEV 原始数据规模与结构", dataset_scale_svg(inventory), "初始数据拆解", "展示 station-raw、zone-aggregated、空间供给表等数据的文件数和体量，证明实验并非单表演示，而是多源异构数据治理。"),
        ("图9", "fig09_supply_demand_gap_scatter.svg", "分区供需缺口与供给能力关系", supply_demand_gap_svg(zones), "数据治理有效性", "以供给能力为横轴、平均需求为纵轴、需求缺口为颜色，直观呈现哪些交通分区存在高需求低供给问题。"),
        ("图10", "fig10_forecast_heatmap_top_zones.svg", "ST-GNN 预测热区 48 小时热力矩阵", forecast_heatmap_svg(forecast, zone_total), "时空预测结果", "选择预测总需求最高的分区展示未来 48 小时热度，说明 ST-GNN 输出的是可进入优化的时空需求矩阵。"),
        ("图11", "fig11_forecast_daily_cycle.svg", "未来 7 天全市预测需求曲线", forecast_daily_curve_svg(forecast), "时间规律解释", "展示 168 小时全市预测总需求的波动，帮助论文解释日周期、峰谷变化和优化需求窗口。"),
        ("图12", "fig12_candidate_source_cost.svg", "候选站点来源与平均成本对比", candidate_source_svg(candidates), "候选空间构建", "对比扩建点、停车/商业候选点等来源的数量和成本水平，说明候选集并非随机生成。"),
        ("图13", "fig13_candidate_cost_demand_scatter.svg", "候选站点成本-需求关系与最终选中点", candidate_cost_demand_svg(candidates, selected), "约束驱动选址", "把候选点的附近需求与总成本放在同一图中，并高亮最终选中站点，展示 WMA 如何在高需求和成本之间权衡。"),
        ("图14", "fig14_topsis_parallel_coordinates.svg", "TOPSIS 前十方案多指标平行坐标", topsis_parallel_svg(ranked), "多指标决策排序", "同时展示成本、覆盖率、服务距离和 TOPSIS 得分，说明最终方案来自综合权衡，而非单一指标最优。"),
        ("图15", "fig15_wma_tradeoff_bubble.svg", "WMA 帕累托方案成本-覆盖率权衡", wma_tradeoff_svg(ranked), "多目标优化权衡", "以成本和覆盖率为坐标、服务距离为气泡大小，直观展示帕累托方案之间的取舍关系。"),
        ("图16", "fig16_dynamic_error_history.svg", "动态闭环模型误差历史", dynamic_error_svg(error_history), "持续训练证据", "展示多次动态更新中 MAE、RMSE、Peak-MAE 的变化，为持续训练和模型漂移监测提供图形证据。"),
        ("图17", "fig17_artifact_evidence_chain.svg", "系统证据链与数据产品关系", evidence_chain_svg(manifest), "系统成果闭环", "把数据盘点、治理特征、预测矩阵、WMA 档案、最终推荐、MySQL 和动态模型版本串成证据链。"),
    ]

    for figure_id, filename, title, svg, role, interpretation in writers:
        target = figures_dir / filename
        target.write_text(svg, encoding="utf-8")
        records.append(
            FigureRecord(
                figure_id=figure_id,
                file=str(target),
                title=title,
                thesis_role=role,
                interpretation=interpretation,
            )
        )

    index_path = out / "visual_analysis" / "figure_index.csv"
    write_figure_index(index_path, records)
    report_path = out / "visual_analysis" / "visual_analysis_report.md"
    report_path.write_text(build_visual_report(records), encoding="utf-8")
    manifest_path = out / "visual_analysis" / "visual_analysis_manifest.json"
    manifest_payload = {
        "figures": [record.__dict__ for record in records],
        "figure_index": str(index_path),
        "visual_analysis_report": str(report_path),
    }
    manifest_path.write_text(json.dumps(manifest_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest_payload


def read_csv_dicts(path: Path) -> List[Dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def read_json(path: Path) -> Dict[str, object]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def write_figure_index(path: Path, records: Sequence[FigureRecord]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["figure_id", "file", "title", "thesis_role", "interpretation"])
        writer.writeheader()
        for record in records:
            writer.writerow(record.__dict__)


def svg_shell(width: int, height: int, title: str, subtitle: str, body: str) -> str:
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="{esc(title)}">
  <rect width="{width}" height="{height}" fill="#ffffff"/>
  <text x="34" y="40" font-family="Arial, Microsoft YaHei, sans-serif" font-size="24" font-weight="700" fill="{PALETTE['ink']}">{esc(title)}</text>
  <text x="34" y="66" font-family="Arial, Microsoft YaHei, sans-serif" font-size="13" fill="{PALETTE['muted']}">{esc(subtitle)}</text>
  {body}
</svg>"""


def dataset_scale_svg(rows: List[Dict[str, str]]) -> str:
    width, height = 1040, 560
    chart_x, chart_y, chart_w, row_h = 300, 112, 620, 58
    max_bytes = max([to_float(r.get("bytes")) for r in rows] or [1])
    max_files = max([to_float(r.get("files")) for r in rows] or [1])
    parts = []
    for i, row in enumerate(rows):
        y = chart_y + i * row_h
        name = row.get("group", "")
        files = to_float(row.get("files"))
        size = to_float(row.get("bytes"))
        byte_w = chart_w * safe_ratio(size, max_bytes)
        file_w = chart_w * safe_ratio(files, max_files)
        parts.append(f'<text x="34" y="{y + 18}" class="label">{esc(name)}</text>')
        parts.append(f'<rect x="{chart_x}" y="{y}" width="{chart_w}" height="16" rx="3" fill="#edf2f7"/>')
        parts.append(f'<rect x="{chart_x}" y="{y}" width="{byte_w:.1f}" height="16" rx="3" fill="{PALETTE["blue"]}"/>')
        parts.append(f'<rect x="{chart_x}" y="{y + 22}" width="{chart_w}" height="16" rx="3" fill="#fff7ed"/>')
        parts.append(f'<rect x="{chart_x}" y="{y + 22}" width="{file_w:.1f}" height="16" rx="3" fill="{PALETTE["orange"]}"/>')
        parts.append(f'<text x="{chart_x + chart_w + 14}" y="{y + 13}" class="small">{human_bytes(size)}</text>')
        parts.append(f'<text x="{chart_x + chart_w + 14}" y="{y + 35}" class="small">{int(files)} files</text>')
    body = style_block() + "".join(parts) + legend(34, 500, [("数据体量", PALETTE["blue"]), ("文件数量", PALETTE["orange"])])
    return svg_shell(width, height, "图8 UrbanEV 原始数据规模与结构", "文件数量与字节体量共同说明研究对象的数据复杂度", body)


def supply_demand_gap_svg(rows: List[Dict[str, str]]) -> str:
    width, height = 920, 620
    plot = PlotBox(82, 105, 710, 430)
    xs = [to_float(r.get("supply_capacity")) for r in rows]
    ys = [to_float(r.get("avg_demand")) for r in rows]
    gaps = [to_float(r.get("demand_gap")) for r in rows]
    max_gap = max(gaps or [1])
    parts = [style_block(), axes(plot, xs, ys, "供给能力", "平均需求")]
    for row, x, y, gap in zip(rows, xs, ys, gaps):
        px, py = plot.scale(x, y, xs, ys)
        ratio = safe_ratio(gap, max_gap)
        color = interpolate("#fff7ed", PALETTE["orange"], ratio)
        radius = 3.0 + 7.0 * ratio
        parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="{radius:.1f}" fill="{color}" opacity="0.72"><title>TAZ {esc(row.get("taz_id", ""))}: gap={gap:.2f}</title></circle>')
    parts.append(legend(610, 560, [("缺口较低", "#fff7ed"), ("缺口较高", PALETTE["orange"])]))
    parts.append('<text x="82" y="575" class="note">解释：点越靠左上，越可能表现为“需求较高但供给不足”；橙色越深表示治理层计算出的需求缺口越大。</text>')
    return svg_shell(width, height, "图9 分区供需缺口与供给能力关系", "数据治理层把需求、供给和缺口压缩到同一交通分区尺度", "".join(parts))


def forecast_heatmap_svg(forecast: List[Dict[str, str]], zone_total: List[Dict[str, str]]) -> str:
    width, height = 1120, 640
    top = sorted(zone_total, key=lambda r: to_float(r.get("forecast_total")), reverse=True)[:16]
    labels = [r.get("taz_id", "") for r in top]
    hours = forecast[:48]
    values: List[List[float]] = []
    for label in labels:
        values.append([to_float(row.get(label)) for row in hours])
    flat = [v for row in values for v in row]
    mn, mx = min(flat or [0]), max(flat or [1])
    cell_w, cell_h = 18, 22
    x0, y0 = 145, 115
    parts = [style_block()]
    for i, label in enumerate(labels):
        y = y0 + i * cell_h
        parts.append(f'<text x="98" y="{y + 15}" text-anchor="end" class="small">TAZ-{esc(label)}</text>')
        for j, value in enumerate(values[i]):
            x = x0 + j * cell_w
            color = interpolate("#e0f2fe", "#b91c1c", safe_ratio(value - mn, mx - mn))
            parts.append(f'<rect x="{x}" y="{y}" width="{cell_w - 1}" height="{cell_h - 1}" fill="{color}"><title>TAZ-{esc(label)}, hour {j + 1}: {value:.2f}</title></rect>')
    for j in range(0, 49, 6):
        x = x0 + j * cell_w
        parts.append(f'<text x="{x}" y="{y0 - 10}" class="tiny" text-anchor="middle">{j}h</text>')
    parts.append('<text x="145" y="595" class="note">解释：横轴为未来小时，纵轴为预测总需求最高的分区；颜色越深表示该时段预测充电需求越高。</text>')
    parts.append(legend(790, 560, [("低预测需求", "#e0f2fe"), ("高预测需求", "#b91c1c")]))
    return svg_shell(width, height, "图10 ST-GNN 预测热区 48 小时热力矩阵", "从预测矩阵中抽取高需求分区，展示需求在空间和时间上的共同变化", "".join(parts))


def forecast_daily_curve_svg(forecast: List[Dict[str, str]]) -> str:
    width, height = 940, 560
    totals = []
    for row in forecast:
        values = [to_float(v) for k, v in row.items() if k not in {"horizon_hour", "forecast_time"}]
        totals.append(sum(values))
    plot = PlotBox(70, 110, 760, 330)
    xs = list(range(1, len(totals) + 1))
    parts = [style_block(), axes(plot, xs, totals, "未来小时", "全市预测需求")]
    for day in range(7):
        x1 = plot.x + plot.w * (day * 24) / max(1, len(totals) - 1)
        x2 = plot.x + plot.w * ((day + 1) * 24) / max(1, len(totals) - 1)
        fill = "#f8fafc" if day % 2 == 0 else "#eef6ff"
        parts.append(f'<rect x="{x1:.1f}" y="{plot.y}" width="{x2 - x1:.1f}" height="{plot.h}" fill="{fill}" opacity="0.7"/>')
        parts.append(f'<text x="{(x1 + x2) / 2:.1f}" y="{plot.y + plot.h + 30}" class="tiny" text-anchor="middle">Day {day + 1}</text>')
    parts.append(polyline(plot, xs, totals, xs, totals, PALETTE["blue"], 2.3))
    parts.append('<text x="70" y="505" class="note">解释：该曲线把 275 个分区的 ST-GNN 预测求和，显示选址优化所面对的未来 7 天总体需求强度。</text>')
    return svg_shell(width, height, "图11 未来 7 天全市预测需求曲线", "把分区预测矩阵压缩为时间曲线，用于解释峰谷和优化窗口", "".join(parts))


def candidate_source_svg(candidates: List[Dict[str, str]]) -> str:
    width, height = 880, 540
    groups: Dict[str, List[Dict[str, str]]] = {}
    for row in candidates:
        groups.setdefault(row.get("source", "unknown"), []).append(row)
    names = sorted(groups, key=lambda k: len(groups[k]), reverse=True)
    counts = [len(groups[name]) for name in names]
    avg_costs = [
        sum(to_float(r.get("build_cost")) + to_float(r.get("operation_cost")) for r in groups[name]) / max(1, len(groups[name]))
        for name in names
    ]
    max_count, max_cost = max(counts or [1]), max(avg_costs or [1])
    x0, y0 = 260, 120
    parts = [style_block()]
    for i, name in enumerate(names):
        y = y0 + i * 78
        count_w = 420 * safe_ratio(counts[i], max_count)
        cost_w = 420 * safe_ratio(avg_costs[i], max_cost)
        parts.append(f'<text x="42" y="{y + 18}" class="label">{esc(name)}</text>')
        parts.append(f'<rect x="{x0}" y="{y}" width="{count_w:.1f}" height="18" rx="4" fill="{PALETTE["green"]}"/>')
        parts.append(f'<rect x="{x0}" y="{y + 26}" width="{cost_w:.1f}" height="18" rx="4" fill="{PALETTE["amber"]}"/>')
        parts.append(f'<text x="{x0 + count_w + 10:.1f}" y="{y + 14}" class="small">{counts[i]} sites</text>')
        parts.append(f'<text x="{x0 + cost_w + 10:.1f}" y="{y + 40}" class="small">avg {avg_costs[i] / 1_000_000:.2f}M</text>')
    parts.append(legend(580, 460, [("候选数量", PALETTE["green"]), ("平均成本", PALETTE["amber"])]))
    parts.append('<text x="42" y="500" class="note">解释：候选点来源和成本结构共同决定 WMA 搜索空间，避免候选集被解释为任意撒点。</text>')
    return svg_shell(width, height, "图12 候选站点来源与平均成本对比", "展示候选点构成和成本差异，为约束建模提供可视证据", "".join(parts))


def candidate_cost_demand_svg(candidates: List[Dict[str, str]], selected: List[Dict[str, str]]) -> str:
    width, height = 940, 620
    selected_ids = {row.get("site_id") for row in selected}
    xs = [to_float(r.get("nearby_demand")) for r in candidates]
    ys = [to_float(r.get("build_cost")) + to_float(r.get("operation_cost")) for r in candidates]
    plot = PlotBox(85, 105, 720, 410)
    parts = [style_block(), axes(plot, xs, ys, "附近预测需求", "建设+运营成本")]
    colors = {"existing_station_expansion": PALETTE["blue"], "parking_or_commercial": PALETTE["green"], "demand_gap_center": PALETTE["orange"]}
    for row, x, y in zip(candidates, xs, ys):
        selected_flag = row.get("site_id") in selected_ids
        color = colors.get(row.get("source", ""), "#94a3b8")
        px, py = plot.scale(x, y, xs, ys)
        r = 7 if selected_flag else 3.5
        stroke = "#111827" if selected_flag else "none"
        parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="{r}" fill="{color}" opacity="{0.92 if selected_flag else 0.45}" stroke="{stroke}" stroke-width="1.8"><title>site {esc(row.get("site_id", ""))}, demand={x:.1f}, cost={y:.1f}</title></circle>')
    parts.append(legend(580, 555, [("扩建候选", PALETTE["blue"]), ("停车/商业候选", PALETTE["green"]), ("最终选中点", "#111827")]))
    parts.append('<text x="85" y="565" class="note">解释：黑色描边为最终推荐点；图中可以观察推荐点是否集中于高需求、可承受成本的候选区域。</text>')
    return svg_shell(width, height, "图13 候选站点成本-需求关系与最终选中点", "把需求收益和建设代价放到同一坐标系中解释 WMA 的选择逻辑", "".join(parts))


def topsis_parallel_svg(ranked: List[Dict[str, str]]) -> str:
    width, height = 980, 600
    rows = ranked[:10]
    keys = [
        ("total_cost", "成本", False),
        ("demand_coverage", "覆盖率", True),
        ("average_service_distance_km", "距离", False),
        ("topsis_score", "TOPSIS", True),
    ]
    x_positions = [140, 360, 580, 800]
    y0, y1 = 120, 485
    parts = [style_block()]
    for x, (_, label, _) in zip(x_positions, keys):
        parts.append(f'<line x1="{x}" y1="{y0}" x2="{x}" y2="{y1}" stroke="{PALETTE["grid"]}" stroke-width="1.2"/>')
        parts.append(f'<text x="{x}" y="{y0 - 18}" class="label" text-anchor="middle">{label}</text>')
    for idx, row in enumerate(rows):
        points = []
        for x, (key, _, higher_better) in zip(x_positions, keys):
            values = [to_float(r.get(key)) for r in rows]
            norm = normalize_value(to_float(row.get(key)), values)
            if not higher_better:
                norm = 1 - norm
            y = y1 - norm * (y1 - y0)
            points.append((x, y))
        color = PALETTE["orange"] if idx == 0 else PALETTE["blue"]
        opacity = 0.95 if idx == 0 else 0.28
        path = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
        parts.append(f'<polyline points="{path}" fill="none" stroke="{color}" stroke-width="{3.0 if idx == 0 else 1.7}" opacity="{opacity}"><title>rank {row.get("rank")}: score={row.get("topsis_score")}</title></polyline>')
        parts.append(f'<text x="35" y="{points[0][1] + 4:.1f}" class="tiny" fill="{color}">R{row.get("rank")}</text>')
    parts.append('<text x="95" y="545" class="note">解释：除覆盖率和 TOPSIS 外，成本和距离均按“越小越好”归一化；橙色线为最终推荐方案。</text>')
    return svg_shell(width, height, "图14 TOPSIS 前十方案多指标平行坐标", "将方案的多目标权衡压缩到一张可比较的综合决策图中", "".join(parts))


def wma_tradeoff_svg(ranked: List[Dict[str, str]]) -> str:
    width, height = 900, 600
    xs = [to_float(r.get("total_cost")) for r in ranked]
    ys = [to_float(r.get("demand_coverage")) for r in ranked]
    ds = [to_float(r.get("average_service_distance_km")) for r in ranked]
    plot = PlotBox(82, 105, 690, 400)
    parts = [style_block(), axes(plot, xs, ys, "总成本", "需求覆盖率")]
    max_d = max(ds or [1])
    for i, row in enumerate(ranked):
        x, y, d = to_float(row.get("total_cost")), to_float(row.get("demand_coverage")), to_float(row.get("average_service_distance_km"))
        px, py = plot.scale(x, y, xs, ys)
        radius = 5 + 16 * safe_ratio(d, max_d)
        color = PALETTE["orange"] if i == 0 else PALETTE["blue"]
        parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="{radius:.1f}" fill="{color}" opacity="{0.82 if i == 0 else 0.42}" stroke="#111827" stroke-width="{1.5 if i == 0 else 0}"><title>rank {row.get("rank")}, distance={d:.2f}, score={row.get("topsis_score")}</title></circle>')
        parts.append(f'<text x="{px + radius + 2:.1f}" y="{py + 4:.1f}" class="tiny">R{row.get("rank")}</text>')
    parts.append('<text x="82" y="550" class="note">解释：气泡越大表示服务距离越长。理想方案应同时靠近低成本、高覆盖率和小气泡区域。</text>')
    return svg_shell(width, height, "图15 WMA 帕累托方案成本-覆盖率权衡", "展示多目标优化中的经济性、覆盖性和服务距离三方取舍", "".join(parts))


def dynamic_error_svg(rows: List[Dict[str, str]]) -> str:
    width, height = 940, 560
    rows = rows[-12:]
    x = list(range(1, len(rows) + 1))
    mae = [to_float(r.get("MAE")) for r in rows]
    rmse = [to_float(r.get("RMSE")) for r in rows]
    peak = [to_float(r.get("Peak-MAE")) for r in rows]
    all_values = mae + rmse + peak
    plot = PlotBox(78, 110, 720, 330)
    parts = [style_block(), axes(plot, x, all_values, "动态版本序号", "误差值")]
    if rows:
        parts.append(polyline(plot, x, mae, x, all_values, PALETTE["green"], 2.4))
        parts.append(polyline(plot, x, rmse, x, all_values, PALETTE["blue"], 2.4))
        parts.append(polyline(plot, x, peak, x, all_values, PALETTE["orange"], 2.4))
    else:
        parts.append('<text x="160" y="270" class="label">暂无动态误差历史</text>')
    parts.append(legend(610, 480, [("MAE", PALETTE["green"]), ("RMSE", PALETTE["blue"]), ("Peak-MAE", PALETTE["orange"])]))
    parts.append('<text x="78" y="515" class="note">解释：动态更新不只是重新跑程序，而是保留模型误差序列，用于判断模型漂移和重训必要性。</text>')
    return svg_shell(width, height, "图16 动态闭环模型误差历史", "将持续训练效果转化为可追踪的模型版本证据", "".join(parts))


def evidence_chain_svg(manifest: Dict[str, object]) -> str:
    width, height = 1120, 520
    steps = [
        ("原始数据盘点", manifest.get("inventory", "")),
        ("治理特征", "intermediate/01_zone_base..."),
        ("ST-GNN 预测", "intermediate/06_forecast..."),
        ("WMA 帕累托档案", "intermediate/10_pareto..."),
        ("TOPSIS 推荐", "recommended_sites.csv"),
        ("MySQL 血缘", (manifest.get("mysql_result") or {}).get("run_id", "")),
        ("动态模型版本", (manifest.get("dynamic_result") or {}).get("model_version", "")),
    ]
    parts = [style_block()]
    x0, y, w, h, gap = 40, 150, 130, 96, 24
    for i, (title, detail) in enumerate(steps):
        x = x0 + i * (w + gap)
        color = [PALETTE["blue"], PALETTE["teal"], PALETTE["green"], PALETTE["purple"], PALETTE["orange"], PALETTE["amber"], PALETTE["red"]][i]
        parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{color}" opacity="0.92"/>')
        parts.append(f'<text x="{x + w / 2}" y="{y + 34}" text-anchor="middle" class="box-title">{esc(title)}</text>')
        parts.append(wrapped_text(str(detail), x + 12, y + 58, w - 24, "box-small"))
        if i < len(steps) - 1:
            ax = x + w + 2
            ay = y + h / 2
            parts.append(f'<line x1="{ax}" y1="{ay}" x2="{ax + gap - 6}" y2="{ay}" stroke="{PALETTE["ink"]}" stroke-width="1.8" marker-end="url(#arrow)"/>')
    defs = '<defs><marker id="arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 Z" fill="#172033"/></marker></defs>'
    parts.append(defs)
    parts.append('<text x="40" y="390" class="note">解释：每个矩形都是论文证据链中的一个“可落地文件或数据库记录”，用于证明系统从数据到模型、从模型到决策、从决策到动态更新的闭环完整性。</text>')
    return svg_shell(width, height, "图17 系统证据链与数据产品关系", "把算法模块、数据产品和动态版本记录组织成论文可解释的成果链", "".join(parts))


def build_visual_report(records: Sequence[FigureRecord]) -> str:
    lines = [
        "# UrbanEV-STWMA 图表分析补充报告",
        "",
        "本报告用于补强论文中的图表分析部分。每张图都对应系统链路中的一个证据节点，目的不是装饰，而是把数据治理、时空预测、多目标优化和动态闭环的作用以可视化方式呈现出来。",
        "",
        "## 图表总览",
        "",
        "| 图号 | 图名 | 论文作用 | 核心解释 |",
        "| --- | --- | --- | --- |",
    ]
    for record in records:
        rel = f"figures/{Path(record.file).name}"
        lines.append(f"| {record.figure_id} | [{record.title}]({rel}) | {record.thesis_role} | {record.interpretation} |")
    lines.extend(
        [
            "",
            "## 写作建议",
            "",
            "论文正文可以按“数据基础图、治理图、预测图、优化图、决策图、动态闭环图”的顺序组织。这样读者会先理解数据规模和数据结构，再理解模型输入如何形成，随后看到 ST-GNN 的预测结果如何进入 WMA，最后看到推荐方案如何被 TOPSIS 选出，以及系统如何通过动态误差历史实现持续更新。",
            "",
            "建议不要把所有图都放在同一小节。图8至图9适合放在数据与特征工程章节；图10至图11适合放在 ST-GNN 预测章节；图12至图15适合放在候选站点与 WMA 优化章节；图16至图17适合放在系统实现、动态更新或成果总结章节。",
            "",
            "## 单图分析与论文嵌入方式",
            "",
        ]
    )
    for record in records:
        rel = f"figures/{Path(record.file).name}"
        lines.extend(
            [
                f"### {record.figure_id} {record.title}",
                "",
                f"![{record.title}]({rel})",
                "",
                f"**图注建议：** {record.title}。该图用于{record.thesis_role}，{record.interpretation}",
                "",
                "**正文分析写法：**",
                "",
                paragraph_for_record(record),
                "",
            ]
        )
    return "\n".join(lines)


def paragraph_for_record(record: FigureRecord) -> str:
    templates = {
        "图8": "从图8可以看出，UrbanEV 数据并不是单一需求序列，而是由站点级高频运营数据、分区级聚合数据、空间关系数据和供给信息共同构成。该结构说明本文的数据治理环节具有必要性：只有先完成多源数据的统一管理，后续 ST-GNN 才能获得稳定的时空输入，WMA 才能获得可解释的供给与约束依据。",
        "图9": "图9将平均需求、供给能力和需求缺口放在同一坐标系中，能够直观识别高需求低供给分区。该图支撑了候选站点生成的科学性：候选点不是人工任意选择，而是优先从需求缺口显著、供给不足的分区中产生。",
        "图10": "图10展示了预测需求最高分区在未来 48 小时内的时空热度变化。该图说明 ST-GNN 输出不仅包含空间差异，也包含时间波动，因此后续选址优化面对的是未来需求分布，而不是静态历史均值。",
        "图11": "图11从全市尺度展示未来 7 天预测需求曲线。该曲线可以用于解释模型是否捕捉到峰谷规律，也可以作为选址优化中容量配置和服务覆盖分析的时间背景。",
        "图12": "图12展示候选站点来源和平均成本差异。该图说明候选空间具有结构性：现有站点扩建、停车或商业候选点在数量和成本上并不相同，WMA 的搜索过程实际上是在不同来源、不同成本、不同需求收益之间寻找平衡。",
        "图13": "图13把候选点的预测需求收益和建设运营成本同时展示，并对最终选中点进行高亮。该图可以解释为什么某些高需求点被选中，也可以解释为什么部分高需求点未必进入最终方案，因为选址结果受到成本和现实约束共同影响。",
        "图14": "图14把 TOPSIS 前十方案映射到成本、覆盖率、服务距离和综合得分四个维度。该图说明最终推荐方案并非单一目标最优，而是在多指标体系下更接近理想解的折中方案。",
        "图15": "图15展示 WMA 输出方案在成本、覆盖率和服务距离之间的权衡关系。该图适合用于证明本文采用多目标优化的必要性：不同方案之间存在互不支配关系，必须通过帕累托档案和综合决策方法进行排序。",
        "图16": "图16展示动态更新过程中的预测误差历史。该图是持续训练和闭环迭代的关键证据，说明系统能够记录每次模型更新的效果，并为后续误差阈值触发、模型漂移监测和再训练提供依据。",
        "图17": "图17把数据、模型、优化、数据库和动态版本连接成完整证据链。该图适合放在系统实现或论文总结章节，用于说明本文成果不是孤立算法，而是一个可运行、可追溯、可持续更新的城市级选址决策系统。",
    }
    return templates.get(record.figure_id, f"{record.interpretation} 该图可作为论文中“{record.thesis_role}”部分的结构性证据。")


class PlotBox:
    def __init__(self, x: float, y: float, w: float, h: float):
        self.x = x
        self.y = y
        self.w = w
        self.h = h

    def scale(self, x_value: float, y_value: float, xs: Sequence[float], ys: Sequence[float]) -> tuple[float, float]:
        min_x, max_x = min(xs or [0]), max(xs or [1])
        min_y, max_y = min(ys or [0]), max(ys or [1])
        pad_x = (max_x - min_x) * 0.06 or 1
        pad_y = (max_y - min_y) * 0.08 or 1
        min_x, max_x = min_x - pad_x, max_x + pad_x
        min_y, max_y = min_y - pad_y, max_y + pad_y
        px = self.x + safe_ratio(x_value - min_x, max_x - min_x) * self.w
        py = self.y + self.h - safe_ratio(y_value - min_y, max_y - min_y) * self.h
        return px, py


def axes(plot: PlotBox, xs: Sequence[float], ys: Sequence[float], xlabel: str, ylabel: str) -> str:
    parts = [
        f'<rect x="{plot.x}" y="{plot.y}" width="{plot.w}" height="{plot.h}" fill="#ffffff" stroke="{PALETTE["grid"]}"/>',
    ]
    for i in range(6):
        y = plot.y + i * plot.h / 5
        x = plot.x + i * plot.w / 5
        parts.append(f'<line x1="{plot.x}" y1="{y}" x2="{plot.x + plot.w}" y2="{y}" stroke="{PALETTE["grid"]}" stroke-width="0.8"/>')
        parts.append(f'<line x1="{x}" y1="{plot.y}" x2="{x}" y2="{plot.y + plot.h}" stroke="{PALETTE["grid"]}" stroke-width="0.8"/>')
    parts.append(f'<text x="{plot.x + plot.w / 2}" y="{plot.y + plot.h + 48}" class="axis-label" text-anchor="middle">{esc(xlabel)}</text>')
    parts.append(f'<text x="{plot.x - 50}" y="{plot.y + plot.h / 2}" class="axis-label" transform="rotate(-90 {plot.x - 50},{plot.y + plot.h / 2})" text-anchor="middle">{esc(ylabel)}</text>')
    return "".join(parts)


def polyline(plot: PlotBox, x_values: Sequence[float], y_values: Sequence[float], scale_xs: Sequence[float], scale_ys: Sequence[float], color: Color, width: float) -> str:
    points = []
    for x, y in zip(x_values, y_values):
        px, py = plot.scale(x, y, scale_xs, scale_ys)
        points.append(f"{px:.1f},{py:.1f}")
    circles = []
    for x, y in zip(x_values, y_values):
        px, py = plot.scale(x, y, scale_xs, scale_ys)
        circles.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="2.2" fill="{color}"/>')
    return f'<polyline points="{" ".join(points)}" fill="none" stroke="{color}" stroke-width="{width}" stroke-linejoin="round"/>' + "".join(circles)


def legend(x: float, y: float, items: Sequence[tuple[str, Color]]) -> str:
    parts = []
    for i, (label, color) in enumerate(items):
        yy = y + i * 22
        parts.append(f'<rect x="{x}" y="{yy - 12}" width="14" height="14" rx="3" fill="{color}"/>')
        parts.append(f'<text x="{x + 22}" y="{yy}" class="small">{esc(label)}</text>')
    return "".join(parts)


def wrapped_text(text: str, x: float, y: float, width: float, cls: str) -> str:
    words = list(text)
    lines: List[str] = []
    current = ""
    max_chars = max(6, int(width / 8))
    for ch in words:
        current += ch
        if len(current) >= max_chars:
            lines.append(current)
            current = ""
    if current:
        lines.append(current)
    return "".join(f'<text x="{x}" y="{y + i * 15}" class="{cls}">{esc(line)}</text>' for i, line in enumerate(lines[:2]))


def style_block() -> str:
    return f"""<style>
    .label{{font-family:Arial,'Microsoft YaHei',sans-serif;font-size:14px;fill:{PALETTE['ink']};font-weight:600}}
    .small{{font-family:Arial,'Microsoft YaHei',sans-serif;font-size:12px;fill:{PALETTE['muted']}}}
    .tiny{{font-family:Arial,'Microsoft YaHei',sans-serif;font-size:10px;fill:{PALETTE['muted']}}}
    .note{{font-family:Arial,'Microsoft YaHei',sans-serif;font-size:13px;fill:{PALETTE['ink']}}}
    .axis-label{{font-family:Arial,'Microsoft YaHei',sans-serif;font-size:13px;fill:{PALETTE['ink']};font-weight:600}}
    .box-title{{font-family:Arial,'Microsoft YaHei',sans-serif;font-size:14px;fill:#fff;font-weight:700}}
    .box-small{{font-family:Arial,'Microsoft YaHei',sans-serif;font-size:10.5px;fill:#fff}}
  </style>"""


def to_float(value) -> float:
    if value in (None, ""):
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def safe_ratio(value: float, denom: float) -> float:
    if abs(denom) < 1e-12:
        return 0.0
    return max(0.0, min(1.0, value / denom))


def normalize_value(value: float, values: Sequence[float]) -> float:
    mn, mx = min(values or [0]), max(values or [1])
    return safe_ratio(value - mn, mx - mn)


def interpolate(left: str, right: str, ratio: float) -> str:
    ratio = max(0.0, min(1.0, ratio))
    l = hex_to_rgb(left)
    r = hex_to_rgb(right)
    rgb = tuple(round(l[i] + (r[i] - l[i]) * ratio) for i in range(3))
    return f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def human_bytes(value: float) -> str:
    units = ["B", "KB", "MB", "GB", "TB"]
    size = float(value)
    for unit in units:
        if size < 1024 or unit == units[-1]:
            return f"{size:.2f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024
    return f"{size:.2f} TB"


def esc(value) -> str:
    return html.escape(str(value), quote=True)
