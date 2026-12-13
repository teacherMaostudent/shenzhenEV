from __future__ import annotations

import csv
import json
import zipfile
from pathlib import Path
from typing import Dict, Iterable, List, Sequence


def export_visual_chart_data(
    output_dir: str | Path = "outputs_full_system",
    state_dir: str | Path = "dynamic_state",
) -> Dict[str, object]:
    out = Path(output_dir)
    state = Path(state_dir)
    data_dir = out / "visual_analysis" / "source_data"
    data_dir.mkdir(parents=True, exist_ok=True)

    inventory = read_csv(out / "00_dataset_inventory.csv")
    zones = read_csv(out / "intermediate" / "01_zone_base_and_governance_features.csv")
    forecast = read_csv(out / "intermediate" / "06_stgnn_forecast_hourly.csv")
    zone_total = read_csv(out / "intermediate" / "07_stgnn_forecast_zone_total.csv")
    candidates = read_csv(out / "intermediate" / "08_candidate_sites_and_constraints.csv")
    ranked = read_csv(out / "intermediate" / "11_topsis_ranked_plans_detailed.csv")
    selected = read_csv(out / "intermediate" / "12_final_selected_site_details.csv")
    error_history = read_csv(state / "error_history.csv")
    manifest = read_json(out / "full_system_execution_manifest.json")

    files: List[Dict[str, str]] = []
    files.append(write_dataset(data_dir / "fig08_dataset_scale_data.csv", fig08_dataset_scale(inventory), "fig08", "UrbanEV raw dataset scale"))
    files.append(write_dataset(data_dir / "fig09_supply_demand_gap_scatter_data.csv", fig09_supply_demand_gap(zones), "fig09", "Zone demand-supply-gap scatter"))
    files.append(write_dataset(data_dir / "fig10_forecast_heatmap_top_zones_long.csv", fig10_forecast_heatmap_long(forecast, zone_total), "fig10", "Top-zone forecast heatmap long table"))
    files.append(write_dataset(data_dir / "fig10_forecast_heatmap_top_zones_wide.csv", fig10_forecast_heatmap_wide(forecast, zone_total), "fig10", "Top-zone forecast heatmap wide table"))
    files.append(write_dataset(data_dir / "fig11_citywide_forecast_curve.csv", fig11_citywide_forecast_curve(forecast), "fig11", "Citywide 168-hour forecast curve"))
    files.append(write_dataset(data_dir / "fig12_candidate_source_cost_summary.csv", fig12_candidate_source_summary(candidates), "fig12", "Candidate source count and cost summary"))
    files.append(write_dataset(data_dir / "fig13_candidate_cost_demand_scatter_data.csv", fig13_candidate_scatter(candidates, selected), "fig13", "Candidate cost-demand scatter with selected flag"))
    files.append(write_dataset(data_dir / "fig14_topsis_parallel_coordinates_data.csv", fig14_topsis_parallel(ranked), "fig14", "TOPSIS top-plan parallel coordinates data"))
    files.append(write_dataset(data_dir / "fig15_wma_tradeoff_bubble_data.csv", fig15_wma_bubble(ranked), "fig15", "WMA Pareto trade-off bubble data"))
    files.append(write_dataset(data_dir / "fig16_dynamic_error_history_data.csv", fig16_dynamic_error(error_history), "fig16", "Dynamic update error history"))
    files.append(write_dataset(data_dir / "fig17_evidence_chain_nodes_edges.csv", fig17_evidence_chain(manifest), "fig17", "Evidence-chain nodes and edges"))

    dictionary_path = data_dir / "chart_data_dictionary.md"
    dictionary_path.write_text(build_data_dictionary(files), encoding="utf-8-sig")
    manifest_path = data_dir / "chart_source_data_manifest.json"
    manifest_payload = {
        "source_data_dir": str(data_dir),
        "files": files,
        "data_dictionary": str(dictionary_path),
    }
    manifest_path.write_text(json.dumps(manifest_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    zip_path = out / "visual_analysis" / "chart_source_data_package.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in data_dir.rglob("*"):
            if path.is_file():
                archive.write(path, path.relative_to(data_dir.parent))

    return {
        "source_data_dir": str(data_dir),
        "zip_package": str(zip_path),
        "manifest": str(manifest_path),
        "data_dictionary": str(dictionary_path),
        "files": files,
    }


def fig08_dataset_scale(rows: List[Dict[str, str]]) -> List[Dict[str, object]]:
    max_bytes = max([to_float(row.get("bytes")) for row in rows] or [1.0])
    max_files = max([to_float(row.get("files")) for row in rows] or [1.0])
    output = []
    for row in rows:
        bytes_value = to_float(row.get("bytes"))
        files_value = to_float(row.get("files"))
        output.append(
            {
                "group": row.get("group", ""),
                "files": int(files_value),
                "bytes": int(bytes_value),
                "megabytes": round(bytes_value / 1024 / 1024, 6),
                "gigabytes": round(bytes_value / 1024 / 1024 / 1024, 6),
                "files_ratio_for_bar": round(files_value / max_files if max_files else 0, 8),
                "bytes_ratio_for_bar": round(bytes_value / max_bytes if max_bytes else 0, 8),
                "description": row.get("description", ""),
            }
        )
    return output


def fig09_supply_demand_gap(rows: List[Dict[str, str]]) -> List[Dict[str, object]]:
    output = []
    gaps = [to_float(row.get("demand_gap")) for row in rows]
    max_gap = max(gaps or [1.0])
    for row in rows:
        gap = to_float(row.get("demand_gap"))
        output.append(
            {
                "zone_id": row.get("zone_id", ""),
                "taz_id": row.get("taz_id", ""),
                "lat": to_float(row.get("lat")),
                "lon": to_float(row.get("lon")),
                "existing_chargers": to_float(row.get("existing_chargers")),
                "avg_demand": to_float(row.get("avg_demand")),
                "peak_demand": to_float(row.get("peak_demand")),
                "supply_capacity": to_float(row.get("supply_capacity")),
                "demand_gap": gap,
                "demand_gap_ratio_for_color": round(gap / max_gap if max_gap else 0, 8),
                "forecast_168h_total": to_float(row.get("forecast_168h_total")),
                "grid_capacity_kw": to_float(row.get("grid_capacity_kw")),
                "land_price": to_float(row.get("land_price")),
                "land_available": row.get("land_available", ""),
                "planning_allowed": row.get("planning_allowed", ""),
            }
        )
    return output


def fig10_forecast_heatmap_long(forecast: List[Dict[str, str]], zone_total: List[Dict[str, str]]) -> List[Dict[str, object]]:
    top = sorted(zone_total, key=lambda row: to_float(row.get("forecast_total")), reverse=True)[:16]
    output = []
    for rank, zone in enumerate(top, start=1):
        label = zone.get("taz_id", "")
        for row in forecast[:48]:
            horizon_hour = int(to_float(row.get("horizon_hour")))
            output.append(
                {
                    "zone_rank_by_168h_total": rank,
                    "zone_id": zone.get("zone_id", ""),
                    "taz_id": label,
                    "horizon_hour": horizon_hour,
                    "hour_in_day": (horizon_hour - 1) % 24,
                    "forecast_time": row.get("forecast_time", ""),
                    "forecast_demand": to_float(row.get(label)),
                    "zone_forecast_168h_total": to_float(zone.get("forecast_total")),
                    "zone_forecast_share": to_float(zone.get("forecast_share")),
                }
            )
    return output


def fig10_forecast_heatmap_wide(forecast: List[Dict[str, str]], zone_total: List[Dict[str, str]]) -> List[Dict[str, object]]:
    top = sorted(zone_total, key=lambda row: to_float(row.get("forecast_total")), reverse=True)[:16]
    labels = [zone.get("taz_id", "") for zone in top]
    output = []
    for row in forecast[:48]:
        new_row: Dict[str, object] = {
            "horizon_hour": int(to_float(row.get("horizon_hour"))),
            "forecast_time": row.get("forecast_time", ""),
        }
        for label in labels:
            new_row[f"TAZ_{label}"] = to_float(row.get(label))
        output.append(new_row)
    return output


def fig11_citywide_forecast_curve(forecast: List[Dict[str, str]]) -> List[Dict[str, object]]:
    output = []
    for row in forecast:
        values = [to_float(value) for key, value in row.items() if key not in {"horizon_hour", "forecast_time"}]
        values_sorted = sorted(values)
        total = sum(values)
        output.append(
            {
                "horizon_hour": int(to_float(row.get("horizon_hour"))),
                "forecast_time": row.get("forecast_time", ""),
                "day_index": int((to_float(row.get("horizon_hour")) - 1) // 24) + 1,
                "hour_in_day": int((to_float(row.get("horizon_hour")) - 1) % 24),
                "citywide_forecast_total": round(total, 6),
                "mean_zone_forecast": round(total / len(values), 6) if values else 0,
                "max_zone_forecast": round(max(values or [0]), 6),
                "p95_zone_forecast": round(percentile(values_sorted, 0.95), 6),
                "min_zone_forecast": round(min(values or [0]), 6),
            }
        )
    return output


def fig12_candidate_source_summary(candidates: List[Dict[str, str]]) -> List[Dict[str, object]]:
    groups: Dict[str, List[Dict[str, str]]] = {}
    for row in candidates:
        groups.setdefault(row.get("source", "unknown"), []).append(row)
    output = []
    for source, rows in sorted(groups.items(), key=lambda item: len(item[1]), reverse=True):
        total_costs = [to_float(row.get("build_cost")) + to_float(row.get("operation_cost")) for row in rows]
        output.append(
            {
                "source": source,
                "candidate_count": len(rows),
                "avg_build_cost": round(mean([to_float(row.get("build_cost")) for row in rows]), 6),
                "avg_operation_cost": round(mean([to_float(row.get("operation_cost")) for row in rows]), 6),
                "avg_total_cost": round(mean(total_costs), 6),
                "median_total_cost": round(percentile(sorted(total_costs), 0.5), 6),
                "avg_nearby_demand": round(mean([to_float(row.get("nearby_demand")) for row in rows]), 6),
                "avg_distance_to_existing_km": round(mean([to_float(row.get("distance_to_existing_km")) for row in rows]), 6),
                "land_available_count": sum(1 for row in rows if str(row.get("land_available")).lower() == "true"),
                "planning_allowed_count": sum(1 for row in rows if str(row.get("planning_allowed")).lower() == "true"),
            }
        )
    return output


def fig13_candidate_scatter(candidates: List[Dict[str, str]], selected: List[Dict[str, str]]) -> List[Dict[str, object]]:
    selected_ids = {row.get("site_id") for row in selected}
    output = []
    for row in candidates:
        total_cost = to_float(row.get("build_cost")) + to_float(row.get("operation_cost"))
        output.append(
            {
                "site_id": row.get("site_id", ""),
                "zone_id": row.get("zone_id", ""),
                "taz_id": row.get("taz_id", ""),
                "lat": to_float(row.get("lat")),
                "lon": to_float(row.get("lon")),
                "source": row.get("source", ""),
                "nearby_demand": to_float(row.get("nearby_demand")),
                "build_cost": to_float(row.get("build_cost")),
                "operation_cost": to_float(row.get("operation_cost")),
                "total_cost": total_cost,
                "grid_capacity_kw": to_float(row.get("grid_capacity_kw")),
                "land_price": to_float(row.get("land_price")),
                "max_chargers": to_float(row.get("max_chargers")),
                "distance_to_existing_km": to_float(row.get("distance_to_existing_km")),
                "is_selected": 1 if row.get("site_id") in selected_ids else 0,
            }
        )
    return output


def fig14_topsis_parallel(ranked: List[Dict[str, str]]) -> List[Dict[str, object]]:
    rows = ranked[:10]
    metrics = {
        "total_cost": [to_float(row.get("total_cost")) for row in rows],
        "demand_coverage": [to_float(row.get("demand_coverage")) for row in rows],
        "average_service_distance_km": [to_float(row.get("average_service_distance_km")) for row in rows],
        "topsis_score": [to_float(row.get("topsis_score")) for row in rows],
    }
    output = []
    for row in rows:
        cost_norm = 1 - normalize(to_float(row.get("total_cost")), metrics["total_cost"])
        coverage_norm = normalize(to_float(row.get("demand_coverage")), metrics["demand_coverage"])
        distance_norm = 1 - normalize(to_float(row.get("average_service_distance_km")), metrics["average_service_distance_km"])
        score_norm = normalize(to_float(row.get("topsis_score")), metrics["topsis_score"])
        output.append(
            {
                "rank": row.get("rank", ""),
                "label": row.get("label", ""),
                "selected_sites": to_float(row.get("selected_sites")),
                "total_cost": to_float(row.get("total_cost")),
                "demand_coverage": to_float(row.get("demand_coverage")),
                "average_service_distance_km": to_float(row.get("average_service_distance_km")),
                "topsis_score": to_float(row.get("topsis_score")),
                "cost_axis_normalized_higher_is_better": round(cost_norm, 8),
                "coverage_axis_normalized_higher_is_better": round(coverage_norm, 8),
                "distance_axis_normalized_higher_is_better": round(distance_norm, 8),
                "score_axis_normalized_higher_is_better": round(score_norm, 8),
                "selected_site_ids": row.get("selected_site_ids", ""),
            }
        )
    return output


def fig15_wma_bubble(ranked: List[Dict[str, str]]) -> List[Dict[str, object]]:
    distances = [to_float(row.get("average_service_distance_km")) for row in ranked]
    max_distance = max(distances or [1.0])
    output = []
    for row in ranked:
        distance = to_float(row.get("average_service_distance_km"))
        output.append(
            {
                "rank": row.get("rank", ""),
                "label": row.get("label", ""),
                "total_cost": to_float(row.get("total_cost")),
                "demand_coverage": to_float(row.get("demand_coverage")),
                "average_service_distance_km": distance,
                "selected_sites": to_float(row.get("selected_sites")),
                "topsis_score": to_float(row.get("topsis_score")),
                "grid_violation_kw": to_float(row.get("grid_violation_kw")),
                "budget_violation": to_float(row.get("budget_violation")),
                "bubble_size_by_service_distance": round(5 + 16 * distance / max_distance, 6) if max_distance else 5,
                "is_best_topsis": 1 if str(row.get("rank")) == "1" else 0,
            }
        )
    return output


def fig16_dynamic_error(rows: List[Dict[str, str]]) -> List[Dict[str, object]]:
    output = []
    for index, row in enumerate(rows, start=1):
        output.append(
            {
                "version_index": index,
                "run_id": row.get("run_id", ""),
                "model_version": row.get("model_version", ""),
                "trigger": row.get("trigger", ""),
                "created_at_utc": row.get("created_at_utc", ""),
                "MAE": to_float(row.get("MAE")),
                "RMSE": to_float(row.get("RMSE")),
                "MAPE": to_float(row.get("MAPE")),
                "R2": to_float(row.get("R2")),
                "Peak_MAE": to_float(row.get("Peak-MAE")),
            }
        )
    return output


def fig17_evidence_chain(manifest: Dict[str, object]) -> List[Dict[str, object]]:
    mysql = manifest.get("mysql_result") or {}
    dynamic = manifest.get("dynamic_result") or {}
    nodes = [
        ("node", 1, "raw_inventory", "原始数据盘点", manifest.get("inventory", "")),
        ("node", 2, "governance_features", "治理特征", "intermediate/01_zone_base_and_governance_features.csv"),
        ("node", 3, "stgnn_forecast", "ST-GNN预测矩阵", "intermediate/06_stgnn_forecast_hourly.csv"),
        ("node", 4, "wma_pareto", "WMA帕累托方案", "intermediate/10_wma_pareto_plans.csv"),
        ("node", 5, "recommended_sites", "最终推荐站点", "recommended_sites.csv"),
        ("node", 6, "mysql_lineage", "MySQL数据血缘", mysql.get("run_id", "")),
        ("node", 7, "dynamic_model_version", "动态模型版本", dynamic.get("model_version", "")),
    ]
    output = [
        {"record_type": record_type, "order": order, "id": node_id, "label": label, "artifact": artifact, "from_id": "", "to_id": ""}
        for record_type, order, node_id, label, artifact in nodes
    ]
    for left, right in zip(nodes, nodes[1:]):
        output.append(
            {
                "record_type": "edge",
                "order": "",
                "id": f"{left[2]}_to_{right[2]}",
                "label": "data_or_decision_flow",
                "artifact": "",
                "from_id": left[2],
                "to_id": right[2],
            }
        )
    return output


def write_dataset(path: Path, rows: List[Dict[str, object]], figure_id: str, description: str) -> Dict[str, str]:
    write_csv(path, rows)
    return {
        "figure_id": figure_id,
        "file": str(path),
        "rows": str(len(rows)),
        "description": description,
    }


def write_csv(path: Path, rows: List[Dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = list(rows[0].keys()) if rows else ["empty"]
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def read_csv(path: Path) -> List[Dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def read_json(path: Path) -> Dict[str, object]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def build_data_dictionary(files: Sequence[Dict[str, str]]) -> str:
    lines = [
        "# 图表作图源数据说明",
        "",
        "本目录保存图8至图17所需的作图源数据。所有 CSV 均使用 UTF-8 with BOM 编码，便于 Excel、Origin、SPSS、R、Python、Matlab 等工具直接读取。",
        "",
        "## 文件清单",
        "",
        "| 图号 | 文件 | 行数 | 用途 |",
        "| --- | --- | ---: | --- |",
    ]
    for item in files:
        lines.append(f"| {item['figure_id']} | `{Path(item['file']).name}` | {item['rows']} | {item['description']} |")
    lines.extend(
        [
            "",
            "## 关键字段解释",
            "",
            "- `fig08_dataset_scale_data.csv`：用于原始数据规模柱状图，`files_ratio_for_bar` 和 `bytes_ratio_for_bar` 是归一化作图比例。",
            "- `fig09_supply_demand_gap_scatter_data.csv`：用于分区供需散点图，横轴可用 `supply_capacity`，纵轴可用 `avg_demand`，颜色可用 `demand_gap_ratio_for_color`。",
            "- `fig10_forecast_heatmap_top_zones_long.csv`：用于热力图，横轴 `horizon_hour`，纵轴 `taz_id`，颜色 `forecast_demand`。",
            "- `fig10_forecast_heatmap_top_zones_wide.csv`：同一热力图的宽表版本，适合 Origin、Excel 条件格式或 Matlab heatmap。",
            "- `fig11_citywide_forecast_curve.csv`：用于 168 小时全市预测曲线，横轴 `horizon_hour`，纵轴 `citywide_forecast_total`。",
            "- `fig12_candidate_source_cost_summary.csv`：用于候选来源柱状图，可画数量和平均成本双轴图。",
            "- `fig13_candidate_cost_demand_scatter_data.csv`：用于候选点散点图，横轴 `nearby_demand`，纵轴 `total_cost`，颜色 `source`，高亮 `is_selected=1`。",
            "- `fig14_topsis_parallel_coordinates_data.csv`：用于平行坐标图，建议使用四个 `*_normalized_higher_is_better` 字段。",
            "- `fig15_wma_tradeoff_bubble_data.csv`：用于帕累托气泡图，横轴 `total_cost`，纵轴 `demand_coverage`，气泡大小 `bubble_size_by_service_distance`。",
            "- `fig16_dynamic_error_history_data.csv`：用于动态更新误差历史，横轴 `version_index`，纵轴可选 `MAE`、`RMSE`、`Peak_MAE`。",
            "- `fig17_evidence_chain_nodes_edges.csv`：用于流程图或网络图，`record_type=node` 是节点，`record_type=edge` 是边。",
        ]
    )
    return "\n".join(lines)


def to_float(value) -> float:
    if value in (None, ""):
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def percentile(sorted_values: Sequence[float], q: float) -> float:
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    pos = (len(sorted_values) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    frac = pos - lo
    return sorted_values[lo] * (1 - frac) + sorted_values[hi] * frac


def normalize(value: float, values: Sequence[float]) -> float:
    if not values:
        return 0.0
    mn, mx = min(values), max(values)
    if abs(mx - mn) < 1e-12:
        return 0.0
    return (value - mn) / (mx - mn)
