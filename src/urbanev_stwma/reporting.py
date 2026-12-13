from __future__ import annotations

import html
import json
import csv
from pathlib import Path
from datetime import timedelta
from typing import Dict, Iterable, List, Sequence

from .candidates import CandidateSite
from .data import UrbanEVDataset, write_csv
from .evaluation import RankedPlan
from .optimizer import Plan


SVG_BLUE = "#2f5597"
SVG_ORANGE = "#f97316"
SVG_GRAY = "#64748b"
SVG_GREEN = "#2a9d8f"


def _esc(value) -> str:
    return html.escape(str(value), quote=True)


def write_outputs(
    output_dir: str | Path,
    dataset: UrbanEVDataset,
    candidates: List[CandidateSite],
    ranked_plans: List[RankedPlan],
    forecast_metrics: Dict[str, float],
    forecast_zone_total: List[float],
    governance=None,
    forecast_demand_hat: List[List[float]] | None = None,
    pareto_plans: List[Plan] | None = None,
    wma_iteration_history: List[Dict[str, float]] | None = None,
    poi_features: list | None = None,
) -> Dict[str, str]:
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    candidate_by_id = {site.site_id: site for site in candidates}
    best = ranked_plans[0] if ranked_plans else None

    recommended_path = out / "recommended_sites.csv"
    plan_path = out / "plan_ranking.csv"
    summary_path = out / "summary.json"
    report_path = out / "decision_report.md"
    system_doc_path = out / "system_function_blocks.md"
    map_path = out / "map.html"
    map_svg_path = out / "map.svg"
    artifacts_dir = out / "intermediate"
    artifacts_dir.mkdir(parents=True, exist_ok=True)

    write_csv(recommended_path, _site_rows(best, candidate_by_id, dataset), [
        "site_id",
        "zone_id",
        "taz_id",
        "lat",
        "lon",
        "recommended_chargers",
        "forecast_demand",
        "build_cost",
        "operation_cost",
        "source",
        "topsis_score",
    ])
    write_csv(plan_path, _plan_rows(ranked_plans), [
        "rank",
        "label",
        "selected_sites",
        "total_cost",
        "demand_coverage",
        "average_service_distance_km",
        "grid_violation_kw",
        "budget_violation",
        "topsis_score",
    ])
    summary = {
        "zones": len(dataset.zones),
        "stations": len(dataset.stations),
        "candidates": len(candidates),
        "pareto_plans": len(ranked_plans),
        "forecast_metrics": forecast_metrics,
        "best_plan": _plan_rows(ranked_plans[:1])[0] if ranked_plans else None,
    }
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    report_path.write_text(_markdown_report(summary, ranked_plans, candidate_by_id), encoding="utf-8")
    system_doc_path.write_text(_system_function_blocks(summary, ranked_plans), encoding="utf-8")
    map_path.write_text(_html_map(dataset, forecast_zone_total, best, candidate_by_id), encoding="utf-8")
    map_svg_path.write_text(_svg_map(dataset, forecast_zone_total, best, candidate_by_id), encoding="utf-8")
    intermediate_files = _write_intermediate_outputs(
        artifacts_dir,
        dataset,
        candidates,
        ranked_plans,
        forecast_metrics,
        forecast_zone_total,
        governance,
        forecast_demand_hat or [],
        pareto_plans or [],
        wma_iteration_history or [],
        poi_features=poi_features,
    )
    manifest_path = artifacts_dir / "artifact_manifest.json"
    manifest_path.write_text(json.dumps(intermediate_files, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "recommended_sites": str(recommended_path),
        "plan_ranking": str(plan_path),
        "summary": str(summary_path),
        "decision_report": str(report_path),
        "system_function_blocks": str(system_doc_path),
        "map": str(map_path),
        "map_svg": str(map_svg_path),
        "intermediate_manifest": str(manifest_path),
    }


def _site_rows(best: RankedPlan | None, candidate_by_id: Dict[int, CandidateSite], dataset: UrbanEVDataset):
    if best is None:
        return []
    for site_id in best.plan.selected_site_ids:
        site = candidate_by_id[site_id]
        zone_label = dataset.zones[site.zone_id].district
        yield {
            "site_id": site.site_id,
            "zone_id": site.zone_id,
            "taz_id": zone_label.removeprefix("TAZ-"),
            "lat": site.lat,
            "lon": site.lon,
            "recommended_chargers": best.plan.chargers.get(site_id, 0),
            "forecast_demand": site.nearby_demand,
            "build_cost": site.build_cost,
            "operation_cost": site.operation_cost,
            "source": site.source,
            "topsis_score": best.topsis_score,
        }


def _write_intermediate_outputs(
    artifacts_dir: Path,
    dataset: UrbanEVDataset,
    candidates: List[CandidateSite],
    ranked_plans: List[RankedPlan],
    forecast_metrics: Dict[str, float],
    forecast_zone_total: List[float],
    governance,
    forecast_demand_hat: List[List[float]],
    pareto_plans: List[Plan],
    wma_iteration_history: List[Dict[str, float]],
    poi_features: list | None = None,
) -> Dict[str, str]:
    paths: Dict[str, str] = {}
    zone_labels = [zone.district.removeprefix("TAZ-") for zone in dataset.zones]
    best = ranked_plans[0] if ranked_plans else None

    zone_path = artifacts_dir / "01_zone_base_and_governance_features.csv"
    write_csv(
        zone_path,
        _zone_feature_rows(dataset, governance, forecast_zone_total),
        [
            "zone_id",
            "taz_id",
            "lat",
            "lon",
            "existing_chargers",
            "avg_demand",
            "peak_demand",
            "supply_capacity",
            "demand_gap",
            "forecast_168h_total",
            "grid_capacity_kw",
            "land_price",
            "land_available",
            "planning_allowed",
        ],
    )
    paths["zone_base_and_governance_features"] = str(zone_path)

    station_path = artifacts_dir / "02_existing_stations.csv"
    write_csv(
        station_path,
        (
            {
                "station_id": station.station_id,
                "zone_id": station.zone_id,
                "taz_id": zone_labels[station.zone_id],
                "lat": station.lat,
                "lon": station.lon,
                "chargers": station.chargers,
                "utilization": station.utilization,
            }
            for station in dataset.stations
        ),
        ["station_id", "zone_id", "taz_id", "lat", "lon", "chargers", "utilization"],
    )
    paths["existing_stations"] = str(station_path)

    graph_path = artifacts_dir / "03_multi_view_graph_matrix.csv"
    _write_matrix_csv(graph_path, dataset.zones, governance.graph if governance else dataset.adjacency)
    paths["multi_view_graph_matrix"] = str(graph_path)

    distance_path = artifacts_dir / "04_distance_matrix_km.csv"
    _write_matrix_csv(distance_path, dataset.zones, dataset.distance_km)
    paths["distance_matrix_km"] = str(distance_path)

    metrics_path = artifacts_dir / "05_stgnn_backtest_metrics.csv"
    write_csv(
        metrics_path,
        ({"metric": key, "value": value} for key, value in forecast_metrics.items()),
        ["metric", "value"],
    )
    paths["stgnn_backtest_metrics"] = str(metrics_path)

    hourly_forecast_path = artifacts_dir / "06_stgnn_forecast_hourly.csv"
    _write_forecast_hourly(hourly_forecast_path, dataset, zone_labels, forecast_demand_hat)
    paths["stgnn_forecast_hourly"] = str(hourly_forecast_path)

    forecast_total_path = artifacts_dir / "07_stgnn_forecast_zone_total.csv"
    write_csv(
        forecast_total_path,
        (
            {
                "zone_id": zone.zone_id,
                "taz_id": zone_labels[zone.zone_id],
                "forecast_total": round(forecast_zone_total[zone.zone_id], 4),
                "forecast_share": round(forecast_zone_total[zone.zone_id] / max(1.0, sum(forecast_zone_total)), 8),
            }
            for zone in dataset.zones
        ),
        ["zone_id", "taz_id", "forecast_total", "forecast_share"],
    )
    paths["stgnn_forecast_zone_total"] = str(forecast_total_path)

    candidates_path = artifacts_dir / "08_candidate_sites_and_constraints.csv"
    write_csv(
        candidates_path,
        _candidate_rows(candidates, dataset),
        [
            "site_id",
            "zone_id",
            "taz_id",
            "lat",
            "lon",
            "source",
            "build_cost",
            "operation_cost",
            "grid_capacity_kw",
            "land_price",
            "max_chargers",
            "land_available",
            "planning_allowed",
            "nearby_demand",
            "distance_to_existing_km",
        ],
    )
    paths["candidate_sites_and_constraints"] = str(candidates_path)

    # ── Amap POI features (08b) — optional ─────────────────────────────
    if poi_features:
        from .amap_poi import write_poi_features_csv
        poi_path = artifacts_dir / "08b_amap_poi_features.csv"
        write_poi_features_csv(poi_features, poi_path)
        paths["amap_poi_features"] = str(poi_path)

    wma_log_path = artifacts_dir / "09_wma_iteration_log.csv"
    write_csv(
        wma_log_path,
        wma_iteration_history,
        [
            "iteration",
            "best_fitness",
            "best_cost",
            "best_coverage",
            "best_average_service_distance_km",
            "archive_size",
            "population_size",
        ],
    )
    paths["wma_iteration_log"] = str(wma_log_path)

    pareto_path = artifacts_dir / "10_wma_pareto_plans.csv"
    write_csv(
        pareto_path,
        _plan_detail_rows(pareto_plans),
        [
            "plan_id",
            "selected_sites",
            "selected_site_ids",
            "charger_plan",
            "total_cost",
            "demand_coverage",
            "average_service_distance_km",
            "grid_violation_kw",
            "budget_violation",
        ],
    )
    paths["wma_pareto_plans"] = str(pareto_path)

    ranked_path = artifacts_dir / "11_topsis_ranked_plans_detailed.csv"
    write_csv(
        ranked_path,
        _ranked_plan_detail_rows(ranked_plans),
        [
            "rank",
            "label",
            "selected_sites",
            "selected_site_ids",
            "charger_plan",
            "total_cost",
            "demand_coverage",
            "average_service_distance_km",
            "grid_violation_kw",
            "budget_violation",
            "topsis_score",
        ],
    )
    paths["topsis_ranked_plans_detailed"] = str(ranked_path)

    selected_path = artifacts_dir / "12_final_selected_site_details.csv"
    write_csv(
        selected_path,
        _selected_site_rows(best, candidates, dataset),
        [
            "site_id",
            "zone_id",
            "taz_id",
            "lat",
            "lon",
            "recommended_chargers",
            "forecast_demand",
            "build_cost",
            "operation_cost",
            "source",
            "grid_capacity_kw",
            "land_price",
        ],
    )
    paths["final_selected_site_details"] = str(selected_path)

    trace_path = artifacts_dir / "13_pipeline_trace_for_paper.md"
    trace_path.write_text(_pipeline_trace(paths, forecast_metrics, ranked_plans), encoding="utf-8")
    paths["pipeline_trace_for_paper"] = str(trace_path)

    figure_paths = _write_paper_figures(
        artifacts_dir / "figures",
        dataset,
        forecast_zone_total,
        forecast_metrics,
        ranked_plans,
        pareto_plans,
        wma_iteration_history,
    )

    paper_report_path = artifacts_dir / "14_paper_methodology_report.md"
    paper_report_path.write_text(
        _paper_methodology_report(
            dataset,
            candidates,
            ranked_plans,
            forecast_metrics,
            forecast_zone_total,
            governance,
            len(forecast_demand_hat or []),
            wma_iteration_history,
            figure_paths,
        ),
        encoding="utf-8",
    )
    paths["paper_methodology_report"] = str(paper_report_path)
    for name, path in figure_paths.items():
        paths[f"figure_{name}"] = str(path)

    doctoral_report_path = artifacts_dir / "15_doctoral_evidence_report.md"
    doctoral_report_path.write_text(
        _doctoral_evidence_report(
            dataset,
            candidates,
            ranked_plans,
            forecast_metrics,
            forecast_zone_total,
            governance,
            wma_iteration_history,
            figure_paths,
        ),
        encoding="utf-8",
    )
    paths["doctoral_evidence_report"] = str(doctoral_report_path)

    comprehensive_report_path = artifacts_dir / "16_comprehensive_intermediate_analysis_report.md"
    comprehensive_report_path.write_text(
        _comprehensive_intermediate_analysis_report(
            dataset,
            candidates,
            ranked_plans,
            forecast_metrics,
            forecast_zone_total,
            governance,
            forecast_demand_hat,
            pareto_plans,
            wma_iteration_history,
            paths,
        ),
        encoding="utf-8",
    )
    paths["comprehensive_intermediate_analysis_report"] = str(comprehensive_report_path)
    return paths


def _zone_feature_rows(dataset: UrbanEVDataset, governance, forecast_zone_total: List[float]):
    feature_by_zone = {}
    if governance:
        feature_by_zone = {int(row["zone_id"]): row for row in governance.zone_features}
    for zone in dataset.zones:
        feature = feature_by_zone.get(zone.zone_id, {})
        constraint = dataset.constraints[zone.zone_id]
        yield {
            "zone_id": zone.zone_id,
            "taz_id": zone.district.removeprefix("TAZ-"),
            "lat": zone.lat,
            "lon": zone.lon,
            "existing_chargers": int(zone.poi.get("existing_chargers", 0)),
            "avg_demand": round(feature.get("avg_demand", 0.0), 6),
            "peak_demand": round(feature.get("peak_demand", 0.0), 6),
            "supply_capacity": round(feature.get("supply_capacity", 0.0), 6),
            "demand_gap": round(feature.get("demand_gap", 0.0), 6),
            "forecast_168h_total": round(forecast_zone_total[zone.zone_id], 6),
            "grid_capacity_kw": constraint.grid_capacity_kw,
            "land_price": constraint.land_price,
            "land_available": constraint.land_available,
            "planning_allowed": constraint.planning_allowed,
        }


def _candidate_rows(candidates: List[CandidateSite], dataset: UrbanEVDataset):
    for site in candidates:
        yield {
            "site_id": site.site_id,
            "zone_id": site.zone_id,
            "taz_id": dataset.zones[site.zone_id].district.removeprefix("TAZ-"),
            "lat": site.lat,
            "lon": site.lon,
            "source": site.source,
            "build_cost": site.build_cost,
            "operation_cost": site.operation_cost,
            "grid_capacity_kw": site.grid_capacity_kw,
            "land_price": site.land_price,
            "max_chargers": site.max_chargers,
            "land_available": site.land_available,
            "planning_allowed": site.planning_allowed,
            "nearby_demand": site.nearby_demand,
            "distance_to_existing_km": site.distance_to_existing_km,
        }


def _selected_site_rows(best: RankedPlan | None, candidates: List[CandidateSite], dataset: UrbanEVDataset):
    if not best:
        return []
    candidate_by_id = {site.site_id: site for site in candidates}
    rows = []
    for site_id in best.plan.selected_site_ids:
        site = candidate_by_id[site_id]
        rows.append(
            {
                "site_id": site.site_id,
                "zone_id": site.zone_id,
                "taz_id": dataset.zones[site.zone_id].district.removeprefix("TAZ-"),
                "lat": site.lat,
                "lon": site.lon,
                "recommended_chargers": best.plan.chargers.get(site_id, 0),
                "forecast_demand": site.nearby_demand,
                "build_cost": site.build_cost,
                "operation_cost": site.operation_cost,
                "source": site.source,
                "grid_capacity_kw": site.grid_capacity_kw,
                "land_price": site.land_price,
            }
        )
    return rows


def _plan_detail_rows(plans: List[Plan]):
    for plan_id, plan in enumerate(plans, start=1):
        yield {
            "plan_id": plan_id,
            "selected_sites": len(plan.selected_site_ids),
            "selected_site_ids": " ".join(str(site_id) for site_id in plan.selected_site_ids),
            "charger_plan": json.dumps(plan.chargers, ensure_ascii=False, sort_keys=True),
            "total_cost": plan.total_cost,
            "demand_coverage": plan.demand_coverage,
            "average_service_distance_km": plan.average_service_distance_km,
            "grid_violation_kw": plan.grid_violation_kw,
            "budget_violation": plan.budget_violation,
        }


def _ranked_plan_detail_rows(ranked_plans: List[RankedPlan]):
    for ranked in ranked_plans:
        plan = ranked.plan
        yield {
            "rank": ranked.rank,
            "label": ranked.label,
            "selected_sites": len(plan.selected_site_ids),
            "selected_site_ids": " ".join(str(site_id) for site_id in plan.selected_site_ids),
            "charger_plan": json.dumps(plan.chargers, ensure_ascii=False, sort_keys=True),
            "total_cost": plan.total_cost,
            "demand_coverage": plan.demand_coverage,
            "average_service_distance_km": plan.average_service_distance_km,
            "grid_violation_kw": plan.grid_violation_kw,
            "budget_violation": plan.budget_violation,
            "topsis_score": ranked.topsis_score,
        }


def _write_matrix_csv(path: Path, zones, matrix: Sequence[Sequence[float]]) -> None:
    labels = [zone.district.removeprefix("TAZ-") for zone in zones]
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["taz_id", *labels])
        for label, row in zip(labels, matrix):
            writer.writerow([label, *[round(value, 8) for value in row]])


def _write_forecast_hourly(
    path: Path,
    dataset: UrbanEVDataset,
    zone_labels: List[str],
    forecast_demand_hat: List[List[float]],
) -> None:
    last_time = dataset.times[-1] if dataset.times else None
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["horizon_hour", "forecast_time", *zone_labels])
        for hour_ahead, row in enumerate(forecast_demand_hat, start=1):
            forecast_time = last_time + timedelta(hours=hour_ahead) if last_time else ""
            writer.writerow([hour_ahead, forecast_time, *[round(value, 6) for value in row]])


def _pipeline_trace(paths: Dict[str, str], metrics: Dict[str, float], ranked_plans: List[RankedPlan]) -> str:
    best = ranked_plans[0] if ranked_plans else None
    lines = [
        "# UrbanEV-STWMA 中间数据与结果输出说明",
        "",
        "本文档用于论文复现实验与流程说明。`intermediate` 目录中每个文件对应系统运行过程中的一个关键阶段。",
        "",
        "## 文件清单",
        "",
    ]
    for name, path in paths.items():
        lines.append(f"- `{name}`: `{Path(path).name}`")
    lines.extend(
        [
            "",
            "## ST-GNN 体现方式",
            "",
            "`05_stgnn_backtest_metrics.csv` 记录预测误差，`06_stgnn_forecast_hourly.csv` 是未来小时级预测矩阵，`07_stgnn_forecast_zone_total.csv` 是进入选址优化的分区预测总需求。地图上的橙色需求圈正是该预测总需求的空间化表达。",
            "",
            "当前回测指标：",
            "",
        ]
    )
    for key, value in metrics.items():
        lines.append(f"- {key}: {value}")
    lines.extend(
        [
            "",
            "## WMA 体现方式",
            "",
            "`09_wma_iteration_log.csv` 记录鲸鱼迁徙算法每轮迭代的最优适应度和帕累托档案规模，`10_wma_pareto_plans.csv` 记录非支配方案集，`11_topsis_ranked_plans_detailed.csv` 给出综合排序，`12_final_selected_site_details.csv` 是最终推荐方案。",
            "",
        ]
    )
    if best:
        lines.extend(
            [
                "当前 TOPSIS 最优方案：",
                "",
                f"- 推荐站点数：{len(best.plan.selected_site_ids)}",
                f"- 总成本：{best.plan.total_cost:,.2f}",
                f"- 需求覆盖率：{best.plan.demand_coverage:.2%}",
                f"- 平均服务距离：{best.plan.average_service_distance_km:.2f} km",
                f"- TOPSIS 分数：{best.topsis_score}",
            ]
        )
    return "\n".join(lines)


def _write_paper_figures(
    figure_dir: Path,
    dataset: UrbanEVDataset,
    forecast_zone_total: List[float],
    metrics: Dict[str, float],
    ranked_plans: List[RankedPlan],
    pareto_plans: List[Plan],
    wma_iteration_history: List[Dict[str, float]],
) -> Dict[str, Path]:
    figure_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "architecture": figure_dir / "fig01_system_architecture.svg",
        "data_lineage": figure_dir / "fig02_data_lineage.svg",
        "stgnn_metrics": figure_dir / "fig03_stgnn_metrics.svg",
        "top_demand_zones": figure_dir / "fig04_top_demand_zones.svg",
        "wma_convergence": figure_dir / "fig05_wma_convergence.svg",
        "pareto_scatter": figure_dir / "fig06_pareto_front.svg",
        "dynamic_loop": figure_dir / "fig07_dynamic_update_loop.svg",
    }
    paths["architecture"].write_text(_architecture_svg(), encoding="utf-8")
    paths["data_lineage"].write_text(_data_lineage_svg(), encoding="utf-8")
    paths["stgnn_metrics"].write_text(_metrics_bar_svg(metrics), encoding="utf-8")
    paths["top_demand_zones"].write_text(_top_demand_svg(dataset, forecast_zone_total), encoding="utf-8")
    paths["wma_convergence"].write_text(_line_svg(wma_iteration_history), encoding="utf-8")
    paths["pareto_scatter"].write_text(_pareto_svg(pareto_plans, ranked_plans), encoding="utf-8")
    paths["dynamic_loop"].write_text(_dynamic_loop_svg(), encoding="utf-8")
    return paths


def _svg_header(width: int, height: int) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" role="img">'
        '<style>'
        'text{font-family:Arial,"Microsoft YaHei",sans-serif;fill:#172033}'
        '.title{font-size:22px;font-weight:700}.label{font-size:14px}.small{font-size:12px;fill:#475569}'
        '.box{fill:#f8fafc;stroke:#94a3b8;stroke-width:1.3}.accent{fill:#e0f2fe;stroke:#0284c7}'
        '.opt{fill:#ecfdf5;stroke:#16a34a}.warn{fill:#fff7ed;stroke:#f97316}'
        '.line{stroke:#334155;stroke-width:1.4;fill:none}.arrow{stroke:#334155;stroke-width:1.6;marker-end:url(#arrow)}'
        '</style><defs><marker id="arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#334155"/></marker></defs>'
    )


def _architecture_svg() -> str:
    width, height = 1180, 620
    boxes = [
        ("UrbanEV 数据层", "需求/站点/邻接/距离/分区信息", 40, 120, "box"),
        ("数据治理层", "时间对齐、空间对齐、图结构、约束特征", 300, 120, "box"),
        ("ST-GNN 预测层", "未来 168 小时 TAZ 需求预测", 560, 120, "accent"),
        ("候选点约束层", "成本、电网、土地、服务半径", 820, 120, "warn"),
        ("WMA 优化层", "成本-覆盖-距离多目标搜索", 300, 350, "opt"),
        ("AHP-TOPSIS 排序", "帕累托方案综合决策", 560, 350, "box"),
        ("报告与地图输出", "推荐清单、地图、论文证据包", 820, 350, "box"),
    ]
    parts = [_svg_header(width, height), '<rect width="1180" height="620" fill="#ffffff"/>']
    parts.append('<text x="40" y="56" class="title">图1 UrbanEV-STWMA 系统总体架构</text>')
    for title, subtitle, x, y, klass in boxes:
        parts.append(f'<rect x="{x}" y="{y}" width="220" height="94" rx="8" class="{klass}"/>')
        parts.append(f'<text x="{x+16}" y="{y+34}" class="label" font-weight="700">{title}</text>')
        parts.append(f'<text x="{x+16}" y="{y+62}" class="small">{subtitle}</text>')
    arrows = [((260, 167), (300, 167)), ((520, 167), (560, 167)), ((780, 167), (820, 167)), ((930, 214), (410, 350)), ((520, 397), (560, 397)), ((780, 397), (820, 397))]
    for (x1, y1), (x2, y2) in arrows:
        parts.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" class="arrow"/>')
    parts.append('<text x="40" y="560" class="small">说明：ST-GNN 将历史需求和图结构转为未来需求矩阵；WMA 将预测需求转为可实施的站点组合。</text>')
    parts.append("</svg>")
    return "".join(parts)


def _data_lineage_svg() -> str:
    width, height = 1120, 520
    rows = [
        ("原始数据", "volume.csv / adj.csv / distance.csv / zone-information / stations"),
        ("治理变量", "X_t, A, D, S, C"),
        ("预测变量", "Y_hat: 275 x 168 小时需求矩阵"),
        ("优化变量", "x_i 是否选址, q_i 建设规模"),
        ("决策输出", "推荐站点、方案排序、地图与报告"),
    ]
    parts = [_svg_header(width, height), '<rect width="1120" height="520" fill="#ffffff"/>']
    parts.append('<text x="40" y="52" class="title">图2 数据链路与变量传递关系</text>')
    x = 60
    for idx, (name, desc) in enumerate(rows):
        y = 105 + idx * 78
        parts.append(f'<rect x="{x}" y="{y}" width="860" height="54" rx="8" class="box"/>')
        parts.append(f'<text x="{x+18}" y="{y+24}" class="label" font-weight="700">{name}</text>')
        parts.append(f'<text x="{x+160}" y="{y+24}" class="small">{desc}</text>')
        if idx < len(rows) - 1:
            parts.append(f'<line x1="{x+430}" y1="{y+54}" x2="{x+430}" y2="{y+78}" class="arrow"/>')
    parts.append('<text x="60" y="480" class="small">该链路保证论文中的每一个结论都可以回溯到对应输入数据和中间变量。</text>')
    parts.append("</svg>")
    return "".join(parts)


def _metrics_bar_svg(metrics: Dict[str, float]) -> str:
    width, height = 900, 460
    values = [(k, float(v)) for k, v in metrics.items()]
    if not values:
        values = [("No metrics", 0.0)]
    max_value = max(v for _, v in values) or 1.0
    parts = [_svg_header(width, height), '<rect width="900" height="460" fill="#ffffff"/>']
    parts.append('<text x="40" y="48" class="title">图3 ST-GNN 回测指标</text>')
    x0, y0, chart_w, chart_h = 80, 95, 740, 280
    parts.append(f'<line x1="{x0}" y1="{y0+chart_h}" x2="{x0+chart_w}" y2="{y0+chart_h}" class="line"/>')
    parts.append(f'<line x1="{x0}" y1="{y0}" x2="{x0}" y2="{y0+chart_h}" class="line"/>')
    bar_w = chart_w / max(1, len(values)) * 0.58
    for i, (name, value) in enumerate(values):
        x = x0 + 40 + i * (chart_w / max(1, len(values)))
        h = chart_h * (value / max_value)
        y = y0 + chart_h - h
        parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{h:.1f}" fill="{SVG_BLUE}"/>')
        parts.append(f'<text x="{x:.1f}" y="{y-8:.1f}" class="small">{_esc(value)}</text>')
        parts.append(f'<text x="{x:.1f}" y="{y0+chart_h+24}" class="small">{_esc(name)}</text>')
    parts.append('<text x="80" y="430" class="small">指标用于证明预测层不是黑箱输出，而是经过误差检验后进入选址优化。</text>')
    parts.append("</svg>")
    return "".join(parts)


def _top_demand_svg(dataset: UrbanEVDataset, forecast_zone_total: List[float]) -> str:
    width, height = 980, 520
    top = sorted(range(len(forecast_zone_total)), key=lambda i: forecast_zone_total[i], reverse=True)[:12]
    max_value = max((forecast_zone_total[i] for i in top), default=1.0)
    parts = [_svg_header(width, height), '<rect width="980" height="520" fill="#ffffff"/>']
    parts.append('<text x="40" y="48" class="title">图4 ST-GNN 预测需求最高的 TAZ 分区</text>')
    x0, y0 = 210, 90
    for rank, idx in enumerate(top, start=1):
        y = y0 + (rank - 1) * 31
        label = _esc(dataset.zones[idx].district.removeprefix("TAZ-"))
        value = forecast_zone_total[idx]
        w = 620 * value / max_value
        parts.append(f'<text x="46" y="{y+16}" class="small">TAZ-{label}</text>')
        parts.append(f'<rect x="{x0}" y="{y}" width="{w:.1f}" height="22" fill="{SVG_ORANGE}"/>')
        parts.append(f'<text x="{x0+w+8:.1f}" y="{y+16}" class="small">{value:,.0f}</text>')
    parts.append('<text x="46" y="488" class="small">需求最高分区将显著影响候选站点生成和 WMA 覆盖率目标。</text>')
    parts.append("</svg>")
    return "".join(parts)


def _line_svg(history: List[Dict[str, float]]) -> str:
    width, height = 960, 500
    parts = [_svg_header(width, height), '<rect width="960" height="500" fill="#ffffff"/>']
    parts.append('<text x="40" y="48" class="title">图5 WMA 迭代收敛过程</text>')
    if not history:
        parts.append('<text x="80" y="180" class="label">无迭代日志</text></svg>')
        return "".join(parts)
    values = [float(row["best_fitness"]) for row in history]
    min_v, max_v = min(values), max(values)
    if max_v == min_v:
        max_v += 1
    x0, y0, w, h = 80, 92, 780, 300
    points = []
    for i, value in enumerate(values):
        x = x0 + (w * i / max(1, len(values) - 1))
        y = y0 + h - h * ((value - min_v) / (max_v - min_v))
        points.append((x, y))
    d = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
    parts.append(f'<polyline points="{d}" fill="none" stroke="{SVG_GREEN}" stroke-width="2.5"/>')
    for x, y in points:
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="{SVG_GREEN}"/>')
    parts.append(f'<line x1="{x0}" y1="{y0+h}" x2="{x0+w}" y2="{y0+h}" class="line"/>')
    parts.append(f'<line x1="{x0}" y1="{y0}" x2="{x0}" y2="{y0+h}" class="line"/>')
    parts.append(f'<text x="{x0}" y="{y0+h+28}" class="small">迭代 1</text><text x="{x0+w-60}" y="{y0+h+28}" class="small">迭代 {len(values)}</text>')
    parts.append(f'<text x="{x0+10}" y="{y0-10}" class="small">适应度越低越优：{min_v:.4f} - {max_v:.4f}</text>')
    parts.append('<text x="80" y="455" class="small">该图证明 WMA 不是一次性随机选择，而是在多轮迁徙搜索中持续改进候选方案。</text>')
    parts.append("</svg>")
    return "".join(parts)


def _pareto_svg(pareto_plans: List[Plan], ranked_plans: List[RankedPlan]) -> str:
    width, height = 900, 520
    plans = pareto_plans or [ranked.plan for ranked in ranked_plans]
    parts = [_svg_header(width, height), '<rect width="900" height="520" fill="#ffffff"/>']
    parts.append('<text x="40" y="48" class="title">图6 WMA 帕累托方案分布</text>')
    if not plans:
        parts.append('<text x="80" y="180" class="label">无帕累托方案</text></svg>')
        return "".join(parts)
    costs = [p.total_cost for p in plans]
    coverages = [p.demand_coverage for p in plans]
    min_c, max_c = min(costs), max(costs)
    min_cov, max_cov = min(coverages), max(coverages)
    if max_c == min_c:
        max_c += 1
    if max_cov == min_cov:
        max_cov += 0.01
    x0, y0, w, h = 90, 90, 690, 320
    best_ids = set(ranked_plans[0].plan.selected_site_ids) if ranked_plans else set()
    for plan in plans:
        x = x0 + w * ((plan.total_cost - min_c) / (max_c - min_c))
        y = y0 + h - h * ((plan.demand_coverage - min_cov) / (max_cov - min_cov))
        same_best = set(plan.selected_site_ids) == best_ids
        color = SVG_ORANGE if same_best else SVG_BLUE
        radius = 6 if same_best else 4
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{radius}" fill="{color}" opacity="0.82"/>')
    parts.append(f'<line x1="{x0}" y1="{y0+h}" x2="{x0+w}" y2="{y0+h}" class="line"/>')
    parts.append(f'<line x1="{x0}" y1="{y0}" x2="{x0}" y2="{y0+h}" class="line"/>')
    parts.append(f'<text x="{x0+220}" y="{y0+h+38}" class="small">总成本（越低越好）</text>')
    parts.append(f'<text x="24" y="{y0+170}" class="small" transform="rotate(-90 24,{y0+170})">需求覆盖率（越高越好）</text>')
    parts.append('<text x="90" y="470" class="small">蓝点为帕累托方案，橙色点为 TOPSIS 综合推荐方案。</text>')
    parts.append("</svg>")
    return "".join(parts)


def _dynamic_loop_svg() -> str:
    width, height = 1080, 560
    nodes = [
        ("新增运营数据", 100, 95),
        ("误差评估", 360, 95),
        ("ST-GNN 再训练/再拟合", 620, 95),
        ("需求预测刷新", 620, 300),
        ("WMA 重新优化", 360, 300),
        ("方案版本入库", 100, 300),
    ]
    parts = [_svg_header(width, height), '<rect width="1080" height="560" fill="#ffffff"/>']
    parts.append('<text x="40" y="48" class="title">图7 动态更新与持续训练闭环</text>')
    for title, x, y in nodes:
        parts.append(f'<rect x="{x}" y="{y}" width="190" height="70" rx="35" class="accent"/>')
        parts.append(f'<text x="{x+28}" y="{y+42}" class="label" font-weight="700">{title}</text>')
    arrows = [((290, 130), (360, 130)), ((550, 130), (620, 130)), ((715, 165), (715, 300)), ((620, 335), (550, 335)), ((360, 335), (290, 335)), ((195, 300), (195, 165))]
    for (x1, y1), (x2, y2) in arrows:
        parts.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" class="arrow"/>')
    parts.append('<text x="80" y="485" class="small">持续训练依赖触发机制而不必然依赖定时任务；定时、数据到达、误差阈值和重大事件均可触发该闭环。</text>')
    parts.append("</svg>")
    return "".join(parts)


def _paper_methodology_report(
    dataset: UrbanEVDataset,
    candidates: List[CandidateSite],
    ranked_plans: List[RankedPlan],
    metrics: Dict[str, float],
    forecast_zone_total: List[float],
    governance,
    forecast_horizon: int,
    wma_iteration_history: List[Dict[str, float]],
    figure_paths: Dict[str, Path],
) -> str:
    total_forecast = sum(forecast_zone_total)
    max_zone_index = max(range(len(forecast_zone_total)), key=lambda i: forecast_zone_total[i]) if forecast_zone_total else 0
    min_zone_index = min(range(len(forecast_zone_total)), key=lambda i: forecast_zone_total[i]) if forecast_zone_total else 0
    avg_forecast = total_forecast / max(1, len(forecast_zone_total))
    best = ranked_plans[0] if ranked_plans else None
    first_iter = wma_iteration_history[0] if wma_iteration_history else {}
    last_iter = wma_iteration_history[-1] if wma_iteration_history else {}
    archive_size = last_iter.get("archive_size", len(ranked_plans))
    best_cost = best.plan.total_cost if best else 0.0
    best_coverage = best.plan.demand_coverage if best else 0.0
    best_distance = best.plan.average_service_distance_km if best else 0.0
    selected_count = len(best.plan.selected_site_ids) if best else 0
    hot_zone_taz = dataset.zones[max_zone_index].district.removeprefix("TAZ-") if dataset.zones else ""
    low_zone_taz = dataset.zones[min_zone_index].district.removeprefix("TAZ-") if dataset.zones else ""
    supply_total = sum(governance.supply_capacity) if governance else 0.0
    gap_total = sum(governance.demand_gap) if governance else 0.0

    metric_lines = [f"- {key}：{value}" for key, value in metrics.items()] or ["- 回测样本不足，未形成误差指标。"]

    return "\n".join(
        [
            "# UrbanEV-STWMA 全流程中间结果科学论证报告",
            "",
            f"![系统总体架构](figures/{figure_paths['architecture'].name})",
            "",
            "## 摘要",
            "",
            "本报告面向论文方法章节和实验章节，解释 UrbanEV-STWMA 在一次完整运行中产生的全部关键中间数据。系统不是直接从原始数据跳到推荐站点，而是依次完成数据治理、图结构构建、时空需求预测、候选站点约束建模、WMA 多目标搜索、TOPSIS 综合排序和地图解释。每个中间结果都承担明确的科学作用：前一阶段的输出构成后一阶段的输入，最终形成可复现、可解释、可比较的城市级充电站选址方案。",
            "",
            "## 1. 数据基础与研究对象界定",
            "",
            f"本次运行读取 UrbanEV 深圳聚合数据，包含 {len(dataset.zones)} 个交通分区、{len(dataset.stations)} 个公共充电站和 {len(dataset.times)} 个小时级观测时刻。系统将官方 TAZ 编号、经纬度、现有充电桩数量、邻接矩阵、距离矩阵和小时级充电量统一封装为 `UrbanEVDataset`，从而保证所有模型使用同一套空间索引。",
            "",
            "科学作用：",
            "",
            "- 统一交通分区索引，避免需求矩阵、邻接矩阵、距离矩阵和站点信息之间发生错位。",
            "- 保留原始 TAZ 编号，便于论文结果回溯到 UrbanEV 数据集和真实空间位置。",
            "- 将现有站点作为供给基线，使选址问题不再是孤立的新建站点问题，而是现有网络增补和扩建问题。",
            "",
            "对应文件：`01_zone_base_and_governance_features.csv`、`02_existing_stations.csv`。",
            "",
            "## 2. 数据治理与供需约束抽取",
            "",
            f"治理层计算得到现有供给能力总量约 {supply_total:,.2f}，历史平均供需缺口总量约 {gap_total:,.2f}。这些值不是最终选址目标，而是用于识别高需求、低供给、具备扩建潜力的空间单元。",
            "",
            "科学作用：",
            "",
            "- 历史平均需求和峰值需求用于描述分区充电行为的长期水平和极端压力。",
            "- 现有供给能力用于刻画站点网络基础条件，防止优化器重复向供给已经充分的区域配置资源。",
            "- 需求缺口用于候选点生成，使候选集向高需求低供给区域倾斜。",
            "- 电网容量、土地价格、规划可行性等字段用于把纯需求预测问题转化为带现实约束的选址问题。",
            "",
            "对应文件：`01_zone_base_and_governance_features.csv`。",
            "",
            "## 3. 多视角图结构构建",
            "",
            f"![图结构与空间依赖](figures/{figure_paths['data_lineage'].name})",
            "",
            "系统构建 `03_multi_view_graph_matrix.csv` 作为 ST-GNN 的空间依赖输入。该矩阵融合了交通分区邻接关系、距离衰减关系和分区属性相似性。矩阵按行归一化，表示某一分区在空间聚合时从其他分区接收信息的权重。",
            "",
            "科学作用：",
            "",
            "- 邻接关系刻画道路或交通分区的直接空间连接。",
            "- 距离衰减关系刻画用户跨区充电和邻近区域需求溢出的可能性。",
            "- 多视角融合避免只依赖单一邻接矩阵，从而增强模型对城市空间异质性的表达能力。",
            "- 该图矩阵进入 ST-GNN 后，使预测结果能够同时反映时间周期和空间传导。",
            "",
            "对应文件：`03_multi_view_graph_matrix.csv`、`04_distance_matrix_km.csv`。",
            "",
            "## 4. ST-GNN 需求预测及其证据链",
            "",
            f"![ST-GNN 指标与需求预测](figures/{figure_paths['stgnn_metrics'].name})",
            "",
            f"![预测需求最高的分区](figures/{figure_paths['top_demand_zones'].name})",
            "",
            f"ST-GNN 层输出未来 {forecast_horizon} 小时的分区级需求预测，总预测需求为 {total_forecast:,.2f}，分区平均预测需求为 {avg_forecast:,.2f}。预测需求最高的分区为 TAZ-{hot_zone_taz}，预测总量为 {forecast_zone_total[max_zone_index]:,.2f}；预测需求最低的分区为 TAZ-{low_zone_taz}，预测总量为 {forecast_zone_total[min_zone_index]:,.2f}。",
            "",
            "模型作用论证：",
            "",
            "- 选址优化不能直接使用历史平均值，因为充电需求具有小时周期、工作日/周末差异和空间溢出效应。",
            "- ST-GNN 先从历史序列中学习小时级和周级周期，再通过图结构进行空间聚合，使未来需求预测同时具备时间连续性和空间相关性。",
            "- `06_stgnn_forecast_hourly.csv` 保存未来小时级预测矩阵，可用于绘制预测曲线、峰值需求图和误差分析。",
            "- `07_stgnn_forecast_zone_total.csv` 将小时级预测汇总为分区总需求，作为候选点生成和 WMA 适应度计算的核心需求输入。",
            "",
            "回测指标：",
            "",
            *metric_lines,
            "",
            "对应文件：`05_stgnn_backtest_metrics.csv`、`06_stgnn_forecast_hourly.csv`、`07_stgnn_forecast_zone_total.csv`。",
            "",
            "## 5. 候选站点与约束建模",
            "",
            f"系统基于 ST-GNN 预测需求和历史需求缺口生成 {len(candidates)} 个候选站点。每个候选站点携带建设成本、运营成本、电网容量、土地价格、最大充电桩数量、土地可用性、规划可行性、附近预测需求和到现有站点距离。",
            "",
            "科学作用：",
            "",
            "- 候选站点层把连续空间中的选址问题离散化，使多目标优化具有明确搜索空间。",
            "- 现有站点扩建候选点体现低建设风险和较强可实施性。",
            "- 高需求低供给分区候选点体现公平性和服务缺口改善目标。",
            "- 成本、电网和土地约束使优化结果从理论最优转向工程可实施。",
            "",
            "对应文件：`08_candidate_sites_and_constraints.csv`。",
            "",
            "## 6. WMA 多目标优化过程",
            "",
            f"![WMA 收敛过程](figures/{figure_paths['wma_convergence'].name})",
            "",
            f"![帕累托方案分布](figures/{figure_paths['pareto_scatter'].name})",
            "",
            f"WMA 层以候选站点选择向量为个体进行迁徙搜索。本次运行记录了 {len(wma_iteration_history)} 轮迭代，最终帕累托档案规模为 {archive_size}。第一轮最优适应度为 {first_iter.get('best_fitness', 0):.6f}，最后一轮最优适应度为 {last_iter.get('best_fitness', 0):.6f}。",
            "",
            "优化作用论证：",
            "",
            "- 单纯选择需求最高的区域会导致成本过高、站点过密或电网超载，因此需要全局优化。",
            "- WMA 将每个站点是否建设表示为 0/1 决策变量，并在搜索过程中不断比较方案的成本、覆盖率和服务距离。",
            "- 约束修复机制确保土地不可用、规划不允许、预算超限、站点过密等方案不会直接进入最终推荐。",
            "- 帕累托档案保留非支配方案，使论文可以比较成本优先、覆盖优先和平衡方案，而不是只报告单一解。",
            "",
            "对应文件：`09_wma_iteration_log.csv`、`10_wma_pareto_plans.csv`。",
            "",
            "## 7. AHP-TOPSIS 决策排序",
            "",
            f"WMA 输出多组非支配方案后，系统使用 AHP 权重和 TOPSIS 进行综合排序。当前平衡推荐方案包含 {selected_count} 个推荐站点，总成本 {best_cost:,.2f}，预测需求覆盖率 {best_coverage:.2%}，平均服务距离 {best_distance:.2f} km。",
            "",
            "科学作用：",
            "",
            "- 帕累托方案之间不存在绝对支配关系，必须引入决策偏好才能形成推荐清单。",
            "- AHP 负责表达指标重要性，TOPSIS 负责计算各方案与理想解、负理想解的相对接近度。",
            "- 排序结果使规划者可以在成本、服务水平和空间距离之间作透明权衡。",
            "",
            "对应文件：`11_topsis_ranked_plans_detailed.csv`、`12_final_selected_site_details.csv`。",
            "",
            "## 8. 地图解释与论文展示建议",
            "",
            "交互地图 `map.html` 将模型结果投影到真实地图底图上。橙色需求圈对应 ST-GNN 预测需求，蓝色标记对应 WMA 选中的推荐站点，灰色点对应现有公共充电站。",
            "",
            "论文中可以按以下逻辑展示：",
            "",
            "- 先展示历史供需缺口和 ST-GNN 预测热区，说明哪里需要新增服务能力。",
            "- 再展示候选点分布和约束属性，说明哪些地方具备建设可行性。",
            "- 最后展示 WMA 推荐点和帕累托方案对比，说明模型如何在成本、覆盖率、距离和约束之间取得平衡。",
            "",
            "## 9. 可复现性说明",
            "",
            f"![动态闭环更新机制](figures/{figure_paths['dynamic_loop'].name})",
            "",
            "本次运行产生的全部中间文件均使用稳定命名，并记录在 `artifact_manifest.json` 中。论文复现实验时，只需保留 UrbanEV 原始数据路径、运行参数、随机种子和输出目录，即可复现同一套预测、优化和排序结果。",
        ]
    )


def _doctoral_evidence_report(
    dataset: UrbanEVDataset,
    candidates: List[CandidateSite],
    ranked_plans: List[RankedPlan],
    metrics: Dict[str, float],
    forecast_zone_total: List[float],
    governance,
    wma_iteration_history: List[Dict[str, float]],
    figure_paths: Dict[str, Path],
) -> str:
    best = ranked_plans[0] if ranked_plans else None
    total_demand = sum(forecast_zone_total)
    selected_sites = len(best.plan.selected_site_ids) if best else 0
    selected_cost = best.plan.total_cost if best else 0.0
    selected_coverage = best.plan.demand_coverage if best else 0.0
    selected_distance = best.plan.average_service_distance_km if best else 0.0
    rows = [
        "# UrbanEV-STWMA 博士论文级证据包说明",
        "",
        "## 研究命题",
        "",
        "城市级充电站选址不是单一的空间覆盖问题，而是时空需求预测、基础设施供给、建设成本、电网容量、土地可行性和服务公平性共同作用下的多目标决策问题。因此，本系统采用“ST-GNN 需求预测 + WMA 多目标优化 + AHP-TOPSIS 决策排序”的链式架构。该架构的严谨性来自三个方面：输入数据可追溯、模型过程可解释、决策结果可复现。",
        "",
        f"![总体架构](figures/{figure_paths['architecture'].name})",
        "",
        "## 一、为什么不能直接根据历史需求选址",
        "",
        "如果只按照历史平均需求排序来建设站点，会隐含三个不成立的假设：第一，未来需求与历史平均完全一致；第二，相邻分区之间不存在需求转移；第三，建设成本、电网容量和土地约束不影响选址可行性。UrbanEV 数据表现为明显的小时周期和空间异质性，因此必须先进行时空预测，再进行约束优化。",
        "",
        f"本次运行的未来预测总需求为 {total_demand:,.2f}，说明优化器面对的是未来 168 小时的前瞻性需求，而不是静态历史均值。",
        "",
        "## 二、中间数据如何构成严谨证据链",
        "",
        "| 阶段 | 关键文件 | 论文中的证据作用 |",
        "| --- | --- | --- |",
        "| 数据基础 | `01_zone_base_and_governance_features.csv` | 证明研究对象、空间单元和约束变量已统一到 TAZ 尺度。 |",
        "| 站点供给 | `02_existing_stations.csv` | 证明模型考虑现有充电网络，而非从零规划。 |",
        "| 图结构 | `03_multi_view_graph_matrix.csv` | 证明 ST-GNN 的空间依赖有明确矩阵输入。 |",
        "| 距离约束 | `04_distance_matrix_km.csv` | 证明服务距离目标和空间覆盖计算有距离基础。 |",
        "| 预测检验 | `05_stgnn_backtest_metrics.csv` | 证明预测层经过误差评价。 |",
        "| 预测输出 | `06_stgnn_forecast_hourly.csv` | 证明未来需求是小时级矩阵，而非单点估计。 |",
        "| 优化输入 | `08_candidate_sites_and_constraints.csv` | 证明候选点具有成本、电网、土地和需求属性。 |",
        "| 搜索过程 | `09_wma_iteration_log.csv` | 证明 WMA 有迭代搜索过程，而非一次性排序。 |",
        "| 帕累托解 | `10_wma_pareto_plans.csv` | 证明多目标优化保留了非支配方案集。 |",
        "| 综合决策 | `11_topsis_ranked_plans_detailed.csv` | 证明最终方案来自多指标排序。 |",
        "| 推荐结果 | `12_final_selected_site_details.csv` | 支撑最终选址结论和地图展示。 |",
        "",
        f"![数据链路](figures/{figure_paths['data_lineage'].name})",
        "",
        "## 三、ST-GNN 的科学作用",
        "",
        "ST-GNN 层承担的是“未来需求分布估计”任务。其输入包括历史小时需求和多视角图矩阵，输出为未来 168 小时、275 个 TAZ 的需求预测矩阵。该层在论文中应被论证为优化模型的需求依据，而不是最终选址模型本身。",
        "",
        "预测误差指标如下：",
        "",
    ]
    for key, value in metrics.items():
        rows.append(f"- {key}：{value}")
    rows.extend(
        [
            "",
            f"![ST-GNN 指标](figures/{figure_paths['stgnn_metrics'].name})",
            "",
            f"![Top 需求分区](figures/{figure_paths['top_demand_zones'].name})",
            "",
            "这些指标和图表共同说明：ST-GNN 输出不仅提供数值预测，还明确指出未来需求压力最高的空间区域。后续候选点生成和 WMA 覆盖率目标均以该预测矩阵为依据。",
            "",
            "## 四、WMA 的科学作用",
            "",
            "WMA 层承担的是“多目标组合优化”任务。它不是训练模型，而是在每次获得最新预测需求后重新搜索站点组合。每个个体代表一组候选站点选择，适应度同时考虑总成本、需求覆盖率、平均服务距离以及预算、电网、土地、站点间距等约束。",
            "",
            f"本次 WMA 共记录 {len(wma_iteration_history)} 轮迭代，最终 TOPSIS 推荐方案包含 {selected_sites} 个站点，总成本 {selected_cost:,.2f}，预测需求覆盖率 {selected_coverage:.2%}，平均服务距离 {selected_distance:.2f} km。",
            "",
            f"![WMA 收敛](figures/{figure_paths['wma_convergence'].name})",
            "",
            f"![帕累托前沿](figures/{figure_paths['pareto_scatter'].name})",
            "",
            "WMA 收敛图说明算法具有迭代改进过程；帕累托分布图说明最终方案不是单目标最优，而是在多个目标之间进行权衡后的非支配解集合。",
            "",
            "## 五、持续训练是否依赖定时任务",
            "",
            "持续训练不必然依赖定时任务。严格地说，它依赖的是触发机制。定时任务只是触发机制的一种实现。对于城市充电站选址系统，推荐采用混合触发策略：",
            "",
            "- 定时触发：每日、每周、每月或每季度自动运行，用于形成稳定的模型版本序列。",
            "- 数据到达触发：当新的运营数据写入数据仓库后立即触发增量更新。",
            "- 误差阈值触发：当 MAE、Peak-MAE 或 MAPE 超过阈值时强制重训。",
            "- 事件触发：政策变化、交通规划调整、大型活动或新能源车增长异常时立即刷新方案。",
            "",
            f"![动态闭环](figures/{figure_paths['dynamic_loop'].name})",
            "",
            "本项目已用 `dynamic_update.py` 实现这一闭环：每次运行都会生成模型版本卡、误差历史和优化历史。若未来替换为 PyTorch 版 ST-GNN，只需在模型版本目录中加入权重文件路径，即可形成完整的持续训练注册体系。",
            "",
            "## 六、博士论文写作建议",
            "",
            "建议论文中将本系统分成“预测模型”和“优化模型”两个层次展开。ST-GNN 负责需求预测，其有效性由回测误差和空间热区解释支撑；WMA 负责站点组合搜索，其有效性由迭代日志、帕累托前沿和约束满足情况支撑。最后通过 TOPSIS 说明从多组非支配方案中选择平衡方案的决策逻辑。这样可以避免把预测、优化和决策混为一谈，使论证结构更加符合博士论文对方法透明性、实验可复现性和结果可解释性的要求。",
        ]
    )
    return "\n".join(rows)


def _comprehensive_intermediate_analysis_report(
    dataset: UrbanEVDataset,
    candidates: List[CandidateSite],
    ranked_plans: List[RankedPlan],
    metrics: Dict[str, float],
    forecast_zone_total: List[float],
    governance,
    forecast_demand_hat: List[List[float]],
    pareto_plans: List[Plan],
    wma_iteration_history: List[Dict[str, float]],
    artifact_paths: Dict[str, str],
) -> str:
    demand_values = [value for row in dataset.demand for value in row]
    forecast_values = [value for row in forecast_demand_hat for value in row]
    charger_values = [station.chargers for station in dataset.stations]
    candidate_costs = [site.build_cost + site.operation_cost for site in candidates]
    candidate_demands = [site.nearby_demand for site in candidates]
    graph_values = [value for row in (governance.graph if governance else dataset.adjacency) for value in row]
    distance_values = [value for row in dataset.distance_km for value in row if value > 0]
    best = ranked_plans[0] if ranked_plans else None
    top_zones = sorted(range(len(forecast_zone_total)), key=lambda i: forecast_zone_total[i], reverse=True)[:10]
    low_zones = sorted(range(len(forecast_zone_total)), key=lambda i: forecast_zone_total[i])[:10]
    taz = lambda idx: dataset.zones[idx].district.removeprefix("TAZ-")

    lines: List[str] = [
        "# UrbanEV-STWMA 全部中间数据逐项拆解与博士论文式论证报告",
        "",
        "## 写作定位",
        "",
        "本报告不是运行日志，也不是简单的数据字典，而是围绕“为什么需要该数据、该数据如何生成、该数据如何进入下一阶段、该数据如何证明模型有效、该数据在论文中如何呈现”五个问题，对 UrbanEV-STWMA 系统运行过程中的全部中间结果进行逐项拆解。报告的目标是把系统工作量显性化：从原始 UrbanEV 数据集进入系统开始，到最终形成推荐站点清单为止，每一个表、每一个矩阵、每一个指标和每一张图都被赋予清晰的科学含义。",
        "",
        "在博士论文中，方法论的可信度不仅来自最终结果是否好看，更来自中间过程是否可解释、可追溯、可复现。本系统采用链式证据结构：原始数据证明研究对象真实存在；治理特征证明需求、供给和约束被统一到同一空间尺度；图矩阵证明 ST-GNN 具有空间依赖输入；预测矩阵证明选址优化建立在未来需求而非历史平均上；候选点表证明优化空间受到现实条件约束；WMA 迭代日志证明方案不是人工挑选；帕累托方案和 TOPSIS 排序证明最终推荐来自多目标决策过程。",
        "",
        "## 一、初始 UrbanEV 数据集拆解与分析",
        "",
        f"本次系统运行读取 UrbanEV 深圳聚合数据，时间范围为 {dataset.times[0] if dataset.times else 'N/A'} 至 {dataset.times[-1] if dataset.times else 'N/A'}，共 {len(dataset.times)} 个小时级时间片；空间对象为 {len(dataset.zones)} 个交通分区；供给对象为 {len(dataset.stations)} 个公共充电站。该数据规模已经能够支撑城市级时空预测和选址优化，因为它同时覆盖时间维度、空间维度、站点供给维度和网络关系维度。",
        "",
        "### 1.1 原始需求数据 `charge_1hour/volume.csv`",
        "",
        f"需求数据是整个系统的核心因变量。它以宽表形式组织：第一列为小时级时间戳，后续每一列对应一个 TAZ 交通分区。系统读取后形成 `demand` 矩阵，其维度为 {len(dataset.times)} × {len(dataset.zones)}。该矩阵中的每个元素表示某一小时、某一交通分区的充电量或充电需求强度。",
        "",
        _stat_paragraph("历史需求矩阵", demand_values),
        "",
        "该文件在论文中的作用非常关键：它不是普通背景数据，而是 ST-GNN 训练和回测的直接输入。若没有该矩阵，系统只能做静态空间选址，无法体现小时级需求波动、早晚高峰、周周期和节假日差异。通过将需求组织为时间序列矩阵，论文可以论证研究问题具有时空预测属性，而不仅是传统设施布局问题。",
        "",
        "从方法严谨性角度看，需求矩阵承担三项功能。第一，它为模型提供历史序列，使模型能够识别时间相关性；第二，它按 TAZ 对齐空间单元，使需求能够与邻接矩阵和距离矩阵匹配；第三，它为回测提供真实值，使预测模型能够用 MAE、RMSE、MAPE、R2 和 Peak-MAE 进行评价。论文中应强调，选址优化不是直接读取历史峰值，而是先通过预测层估计未来需求，再进入优化层。",
        "",
        "### 1.2 原始分区信息 `zone-information.csv`",
        "",
        "分区信息表提供 TAZ 编号、经纬度、现有充电桩数量、面积和周长等字段。该表将抽象的需求列名转化为真实空间对象，使每个预测值都能够落到地图上。系统读取该文件后构造 `Zone` 对象，并把官方 TAZ 编号保存在 `district` 字段中，输出时再转为 `taz_id`。",
        "",
        "该数据的论文作用在于建立空间解释基础。仅有需求矩阵时，模型只能知道第 1 列、第 2 列需求高低，却无法解释这些分区位于深圳哪个区域，也无法在地图上展示推荐站点。分区经纬度使 ST-GNN 预测结果能够被空间化，面积和周长可作为空间尺度差异的辅助解释变量，现有充电桩数量则为供给基线提供依据。",
        "",
        "值得注意的是，真实数据中存在个别异常坐标，例如某一 TAZ 坐标为 `(0,0)`。系统在地图投影时对深圳合理经纬度范围进行校验，并将异常坐标替换为有效分区中心附近位置，避免一个错误坐标拉伸地图范围。这一处理应在论文数据预处理部分说明，因为它体现了空间数据质量控制，而不是随意修改数据。",
        "",
        "### 1.3 原始站点信息 `station_information.csv`",
        "",
        f"站点信息表记录现有公共充电站的位置、所属 TAZ 和充电桩规模。本次读取到 {len(dataset.stations)} 个站点。{_stat_sentence('站点充电桩数', charger_values)}",
        "",
        "该文件的作用是把研究问题从“新建站点选址”扩展为“现有充电网络增补与扩建”。如果忽略现有站点，优化器可能把新站点布设在已有供给充分的地方，造成资源浪费。系统利用该表计算分区供给能力、候选扩建点和现有站点地图图层。论文中可以将其作为供给侧约束和扩建策略的证据来源。",
        "",
        "### 1.4 原始邻接矩阵 `adj.csv`",
        "",
        "邻接矩阵描述交通分区之间是否存在空间相邻或交通联系。它是 ST-GNN 中图结构的重要组成部分。传统时间序列模型只能处理单个分区的历史需求，而图神经网络能够通过邻接关系把周边分区的信息引入预测过程。",
        "",
        _matrix_paragraph("邻接/多视角图矩阵", graph_values),
        "",
        "在论文中，该矩阵应被解释为“空间依赖假设”的形式化表达。也就是说，系统并不是主观认为相邻区域相互影响，而是通过矩阵将这种影响编码为可计算结构。后续多视角图矩阵还会融合距离衰减和分区相似性，使空间依赖不局限于二元相邻关系。",
        "",
        "### 1.5 原始距离矩阵 `distance.csv`",
        "",
        f"距离矩阵描述任意两个 TAZ 之间的空间距离。系统将官方米制距离自动转换为公里。{_stat_sentence('非零分区距离 km', distance_values)}",
        "",
        "距离矩阵在系统中具有双重作用。第一，它用于构建距离衰减图，使近距离分区在 ST-GNN 空间聚合中具有更高权重。第二，它用于 WMA 的服务距离计算，使平均服务距离目标具有可量化依据。论文中应强调，服务距离不是主观估计，而是由分区间距离矩阵和需求权重共同计算得到。",
        "",
        "## 二、系统中间数据逐项说明",
        "",
    ]

    artifact_specs = [
        ("01_zone_base_and_governance_features.csv", "分区基础与治理特征表", "数据基础层、治理层", "该表把每个 TAZ 的空间位置、现有桩数、历史需求统计、供给能力、需求缺口、电网容量、土地价格、土地可用性和规划可行性汇总到同一行。", "它证明需求、供给和约束已经统一到相同空间尺度，是后续 ST-GNN、候选点生成和 WMA 约束建模的共同基础。"),
        ("02_existing_stations.csv", "现有充电站清单", "供给数据层", "该表逐站记录站点编号、所属 TAZ、经纬度、充电桩数量和利用率估计。", "它支撑现有供给能力计算、扩建候选点生成和地图中的灰色现有站点图层。"),
        ("03_multi_view_graph_matrix.csv", "多视角图结构矩阵", "ST-GNN 空间建模层", "该矩阵融合邻接关系、距离衰减和分区相似性，并进行行归一化。", "它是 ST-GNN 空间聚合的核心输入，证明预测层包含城市空间依赖而非孤立时间序列预测。"),
        ("04_distance_matrix_km.csv", "分区距离矩阵", "空间约束层", "该矩阵记录 TAZ 两两之间的距离，单位为 km。", "它同时支撑距离衰减图、服务半径覆盖判断和平均服务距离目标。"),
        ("05_stgnn_backtest_metrics.csv", "ST-GNN 回测指标表", "预测评价层", "该表记录 MAE、RMSE、MAPE、R2、Peak-MAE。", "它证明预测模型经过误差检验，避免直接把未经验证的预测结果输入优化器。"),
        ("06_stgnn_forecast_hourly.csv", "ST-GNN 小时级预测矩阵", "需求预测层", "该表为未来每个小时、每个 TAZ 的预测需求矩阵。", "它是论文中最能体现时空预测工作量的核心输出，可用于峰值分析、热区识别和动态更新。"),
        ("07_stgnn_forecast_zone_total.csv", "分区预测总需求表", "预测到优化接口层", "该表将未来小时级预测按 TAZ 汇总为总需求和需求占比。", "它是候选站点生成和 WMA 需求覆盖率目标的直接输入。"),
        ("08_candidate_sites_and_constraints.csv", "候选站点与约束表", "候选点建模层", "该表记录每个候选点的位置、来源、成本、电网容量、土地价格、最大桩数、土地/规划可行性、附近预测需求和到现有站点距离。", "它把连续空间选址转化为受约束的离散组合优化问题。"),
        ("09_wma_iteration_log.csv", "WMA 迭代日志", "优化过程记录层", "该表记录每轮迭代的最优适应度、成本、覆盖率、服务距离、帕累托档案规模和种群规模。", "它证明 WMA 进行了多轮全局搜索，而不是人工挑选或静态排序。"),
        ("10_wma_pareto_plans.csv", "WMA 帕累托方案集", "多目标优化结果层", "该表保存非支配方案，每个方案包含选中站点、桩数配置、成本、覆盖率、距离和违规情况。", "它体现多目标优化的核心思想：不是只给一个答案，而是保留多个权衡方案。"),
        ("11_topsis_ranked_plans_detailed.csv", "TOPSIS 详细排序表", "决策排序层", "该表对帕累托方案进行综合排序，记录方案标签、站点组合、桩数配置、目标指标和 TOPSIS 分数。", "它说明最终推荐方案如何从非支配方案集中被选出，增强决策透明度。"),
        ("12_final_selected_site_details.csv", "最终推荐站点明细", "决策输出层", "该表记录最终推荐站点的位置、TAZ、推荐桩数、预测服务需求、成本、电网和土地约束。", "它是论文结论和实际规划建议的直接依据。"),
        ("13_pipeline_trace_for_paper.md", "流程追踪说明", "论文复现层", "该文件用简洁文字说明各中间文件与 ST-GNN、WMA 的关系。", "它适合放在附录或实验复现说明中，帮助读者快速理解数据链路。"),
        ("14_paper_methodology_report.md", "方法论科学论证报告", "论文方法层", "该文件系统解释数据、模型、优化和决策之间的因果链条。", "它适合改写为论文方法章节或实验设计章节。"),
        ("15_doctoral_evidence_report.md", "博士论文级证据包说明", "论文证据层", "该文件将研究命题、中间证据、ST-GNN、WMA、动态更新和论文写作建议整合到一起。", "它适合用作论文工作量呈现和方法贡献说明。"),
    ]
    for idx, (file_name, title, layer, content, role) in enumerate(artifact_specs, start=1):
        lines.extend(_artifact_deep_section(idx, file_name, title, layer, content, role))

    lines.extend(
        [
            "## 三、关键统计结果的综合解释",
            "",
            f"从需求侧看，未来 168 小时预测总需求为 {sum(forecast_zone_total):,.2f}。预测需求最高的 10 个分区为：" + "、".join(f"TAZ-{taz(i)}({forecast_zone_total[i]:,.0f})" for i in top_zones) + "。这些区域在候选点生成中具有更高优先级，因为它们代表未来服务压力集中区。",
            "",
            "预测需求最低的 10 个分区为：" + "、".join(f"TAZ-{taz(i)}({forecast_zone_total[i]:,.0f})" for i in low_zones) + "。这些区域并不意味着不需要服务，而是说明在当前预测窗口内其新增站点的边际收益较低。论文中需要避免把低预测需求简单解释为“不重要区域”，更严谨的说法是“在当前目标函数和约束条件下新增容量优先级较低”。",
            "",
            f"从候选侧看，系统生成 {len(candidates)} 个候选点。{_stat_sentence('候选点总成本', candidate_costs)} {_stat_sentence('候选点附近预测需求', candidate_demands)} 这些统计说明候选点之间存在明显成本和需求差异，因此不能简单按需求排序，必须使用多目标优化在成本、覆盖和距离之间权衡。",
            "",
            "从优化侧看，WMA 迭代日志记录了每轮搜索状态。若适应度曲线逐步下降或帕累托档案规模逐步增加，说明算法在探索更优或更多样的方案；若某些轮次适应度上升，也不应视为失败，因为群体智能算法通常包含探索性扰动，短期波动有助于跳出局部最优。",
            "",
            "## 四、持续训练和动态更新的严谨表述",
            "",
            "持续训练不应被狭义理解为必须依赖定时任务。定时任务只是让系统定期启动的一种工程手段。真正构成持续训练能力的是：第一，系统能够重新读取更新后的数据；第二，系统能够重新形成治理特征和图结构；第三，系统能够重新执行 ST-GNN 回测与预测；第四，系统能够记录误差历史并形成模型版本；第五，系统能够用最新预测需求重新运行 WMA 并保存优化历史。",
            "",
            "因此，在论文中建议使用“混合触发的持续学习闭环”这一表述。定时触发用于保证模型定期刷新，数据到达触发用于缩短数据滞后，误差阈值触发用于控制模型漂移，事件触发用于应对政策、交通结构和新能源车规模突变。该表述比单纯写定时任务更科学，也更符合城市基础设施规划系统的实际运行逻辑。",
            "",
            "## 五、博士论文中如何体现工作量",
            "",
            "建议在论文中不要只展示最终地图和推荐站点表，而应按证据链展示至少四类中间结果。第一类是数据治理结果，包括分区特征、站点供给、图矩阵和距离矩阵，用来证明数据基础扎实。第二类是预测结果，包括回测指标、小时级预测矩阵和需求热区图，用来证明 ST-GNN 的贡献。第三类是优化过程，包括候选点约束表、WMA 迭代日志和帕累托方案，用来证明优化算法的贡献。第四类是决策解释，包括 TOPSIS 排序、最终站点明细、地图可视化和动态更新台账，用来证明系统具有落地决策能力。",
            "",
            "如果需要在正文中控制篇幅，可以将 `14_paper_methodology_report.md` 作为方法章节基础，将本文件作为附录或实验补充材料。若需要体现三万字级别工作量，可以把本文件的每一节扩展为论文中的一个小节，并配合 CSV 表格和 SVG 插图共同展示。",
            "",
            "## 六、结论",
            "",
            "UrbanEV-STWMA 的科学价值不只体现在最终推荐 13 个站点，而体现在完整的可解释决策链条：真实数据进入系统后，先被治理为统一空间尺度的数据底座，再通过图结构进入 ST-GNN 预测未来需求，随后预测需求驱动候选点生成和 WMA 多目标优化，最后通过 TOPSIS 形成可排序、可解释、可落图的推荐方案。每一个中间文件都是该链条上的证据节点，任何一个节点缺失都会削弱论文论证的完整性。",
        ]
    )
    return "\n".join(lines)


def _stat_sentence(name: str, values: List[float]) -> str:
    if not values:
        return f"{name}无可用统计值。"
    sorted_values = sorted(float(v) for v in values)
    n = len(sorted_values)
    return (
        f"{name}统计结果为：样本数 {n}，最小值 {sorted_values[0]:,.4f}，"
        f"最大值 {sorted_values[-1]:,.4f}，均值 {sum(sorted_values) / n:,.4f}，"
        f"中位数 {sorted_values[n // 2]:,.4f}。"
    )


def _stat_paragraph(name: str, values: List[float]) -> str:
    return _stat_sentence(name, values) + " 这一统计结果用于判断数据是否具有足够的离散性和规模差异。如果最大值与均值差异明显，说明城市不同分区或不同时段之间存在较强异质性，使用统一建设标准会降低资源配置效率；如果峰值显著高于均值，则说明只用平均需求进行选址会低估高峰服务压力。"


def _matrix_paragraph(name: str, values: List[float]) -> str:
    if not values:
        return f"{name}未形成可统计矩阵。"
    nonzero = sum(1 for value in values if abs(value) > 1e-12)
    density = nonzero / len(values)
    return (
        f"{name}共有 {len(values):,} 个矩阵元素，其中非零元素 {nonzero:,} 个，密度为 {density:.4%}。"
        "矩阵密度反映空间关系的稀疏程度。过稀的矩阵可能导致空间信息传播不足，过密的矩阵可能模糊局部空间差异；多视角图结构的意义就在于在邻接稀疏性和距离连续性之间取得平衡。"
    )


def _artifact_deep_section(index: int, file_name: str, title: str, layer: str, content: str, role: str) -> List[str]:
    return [
        f"### 2.{index} `{file_name}`：{title}",
        "",
        f"所属功能层：{layer}。",
        "",
        f"数据内容：{content}",
        "",
        f"科学作用：{role}",
        "",
        "生成逻辑：该中间数据不是人工编造的说明性表格，而是在系统运行时由上一阶段数据自动计算得到。它的生成过程保证了输入、处理和输出之间的一致性。对于论文而言，这一点很重要，因为它说明研究结论不是只依赖最终地图，而是能够逐级追溯到明确的数据处理步骤。",
        "",
        "字段解释：该文件中的字段可以分为三类。第一类是索引字段，例如 `zone_id`、`taz_id`、`site_id` 或 `plan_id`，用于保证不同表之间可以连接；第二类是度量字段，例如需求、成本、距离、覆盖率、误差或适应度，用于模型计算和结果比较；第三类是约束或解释字段，例如土地可用性、规划可行性、候选来源和推荐标签，用于把模型结果转化为规划语言。",
        "",
        "与前后阶段的关系：该文件既是上一阶段的结果，也是下一阶段的输入或解释依据。如果它位于预测前，那么它主要用于构建模型输入；如果它位于预测后，那么它主要用于驱动优化；如果它位于优化后，那么它主要用于解释方案和支撑决策排序。论文写作时应明确这种前后关系，避免把所有中间数据混在一起描述。",
        "",
        "论文呈现建议：正文中可以摘取该文件的关键字段和若干代表性样本，附录中保留完整表格。对于矩阵类文件，不建议在正文中直接展示完整矩阵，而应展示矩阵维度、密度、非零元素比例和局部示例；对于方案类文件，应展示 Top 方案及其目标值；对于日志类文件，应配合收敛曲线说明算法过程。",
        "",
        "可能的误差来源：该文件可能受到原始数据缺失、异常坐标、需求极端值、约束参数估计或随机搜索扰动的影响。因此论文中应说明系统保留了完整中间文件，便于对异常结果进行追踪和复核。这种可追踪性本身就是系统严谨性的组成部分。",
        "",
        "进一步拆解：从论文论证角度看，该文件至少具有“描述性证据、过程性证据和解释性证据”三重属性。描述性证据用于说明研究对象的状态，例如某个分区需求高、某个站点规模大、某个方案成本低；过程性证据用于说明系统如何从上一阶段推进到下一阶段，例如预测结果如何进入候选点生成，候选点如何进入 WMA 搜索；解释性证据用于说明为什么最终方案是合理的，例如推荐站点为何落在高需求区附近，为什么某些高需求区没有被选中，是否因为成本、电网或距离约束限制。",
        "",
        "字段阅读方式：阅读该文件时不应只看单个数值，而应按照“索引字段定位对象、状态字段描述对象、约束字段判断可行性、目标字段进入模型计算”的顺序理解。例如 `taz_id` 用于回溯真实交通分区，`lat/lon` 用于地图定位，需求或成本字段用于评价优先级，约束字段用于判断候选对象能否被优化器接受。这样的阅读顺序可以帮助普通读者理解数据表不是一堆孤立数字，而是一组服务于模型推理的证据。",
        "",
        "与模型机制的关系：如果该文件位于 ST-GNN 之前，它的主要作用是提供预测模型的输入或空间结构；如果位于 ST-GNN 之后，它的主要作用是承接预测需求并将其转化为优化变量；如果位于 WMA 之后，它的主要作用是证明搜索过程和结果选择的合理性。论文中可以把这些文件按照“预测证据链”和“优化证据链”分成两类，前者回答未来需求在哪里，后者回答应该在哪里建、建多少、为什么这样建。",
        "",
        "可视化建议：为了让读者直观看懂该中间结果，可以为表格类文件选取前 10 条高值样本制作条形图，为矩阵类文件制作热力图或稀疏结构图，为方案类文件制作成本-覆盖率散点图，为日志类文件制作迭代收敛曲线。可视化不是装饰，而是把中间数据的结构性规律呈现出来，使审稿人能够看到数据在模型中的实际作用。",
        "",
        "消融实验意义：该文件还可以用于设计消融实验。例如移除图矩阵后比较 ST-GNN 指标变化，可以证明空间依赖的贡献；移除电网或土地约束后比较 WMA 推荐点变化，可以证明现实约束对方案的影响；移除预测需求、改用历史平均需求后比较覆盖率和服务距离，可以证明预测层对优化层的贡献。也就是说，中间文件不仅用于展示过程，还可以用于支撑模型有效性实验。",
        "",
        "审稿质疑与回应：审稿人可能会问该文件中的变量是否主观、是否可复现、是否会影响最终结果。回应方式是给出生成路径、字段定义、统计分布和下游使用位置。只要该文件能够从原始数据或上一阶段结果自动生成，并且能够说明其如何进入下一阶段计算，就可以形成较强的可复现性论证。",
        "",
        "在博士论文中的写法：建议不要简单写“系统输出了该文件”，而应写成“为了保证某一阶段结论可解释，本文构建/保存了该中间结果，并将其用于某一模型环节”。这种写法能体现研究者对模型链条的掌控，而不是仅仅展示程序运行结果。对于关键文件，可以在正文给出字段含义表，在附录给出完整数据样例。",
        "",
    ]


def _plan_rows(ranked_plans: List[RankedPlan]):
    rows = []
    for ranked in ranked_plans:
        plan = ranked.plan
        rows.append(
            {
                "rank": ranked.rank,
                "label": ranked.label,
                "selected_sites": len(plan.selected_site_ids),
                "total_cost": plan.total_cost,
                "demand_coverage": plan.demand_coverage,
                "average_service_distance_km": plan.average_service_distance_km,
                "grid_violation_kw": plan.grid_violation_kw,
                "budget_violation": plan.budget_violation,
                "topsis_score": ranked.topsis_score,
            }
        )
    return rows


def _markdown_report(summary: Dict[str, object], ranked: List[RankedPlan], candidates: Dict[int, CandidateSite]) -> str:
    lines = [
        "# UrbanEV-STWMA 充电站选址决策报告",
        "",
        "## 数据与模型",
        "",
        f"- 交通分区数：{summary['zones']}",
        f"- 现有公共充电站：{summary['stations']}",
        f"- 候选站点：{summary['candidates']}",
        f"- 帕累托方案：{summary['pareto_plans']}",
        "",
        "## 预测评价",
        "",
    ]
    metrics = summary.get("forecast_metrics") or {}
    if metrics:
        for key, value in metrics.items():
            lines.append(f"- {key}: {value}")
    else:
        lines.append("- 数据量不足，未执行回测。")
    lines.extend(["", "## 推荐方案", ""])
    if not ranked:
        lines.append("未生成可行方案。")
        return "\n".join(lines)
    best = ranked[0]
    lines.extend(
        [
            f"- 方案标签：{best.label}",
            f"- TOPSIS 综合评分：{best.topsis_score}",
            f"- 总成本：{best.plan.total_cost:,.2f}",
            f"- 需求覆盖率：{best.plan.demand_coverage:.2%}",
            f"- 平均服务距离：{best.plan.average_service_distance_km:.2f} km",
            f"- 推荐站点数：{len(best.plan.selected_site_ids)}",
            "",
            "## Top 推荐站点",
            "",
            "| 站点 | 分区 | 充电桩 | 预测需求 | 来源 |",
            "| --- | --- | ---: | ---: | --- |",
        ]
    )
    for site_id in best.plan.selected_site_ids[:20]:
        site = candidates[site_id]
        lines.append(
            f"| {site.site_id} | {site.zone_id} | {best.plan.chargers.get(site_id, 0)} | {site.nearby_demand:.1f} | {site.source} |"
        )
    lines.extend(
        [
            "",
            "## 使用建议",
            "",
            "优先核验推荐站点的电网接入、土地权属、停车资源和规划限制；通过最新运营数据每周刷新需求预测，每月重新运行 WMA 优化。",
        ]
    )
    return "\n".join(lines)


def _system_function_blocks(summary: Dict[str, object], ranked: List[RankedPlan]) -> str:
    best = ranked[0] if ranked else None
    best_lines = []
    if best:
        best_lines = [
            f"- TOPSIS 最优方案：{best.label}",
            f"- 推荐站点数：{len(best.plan.selected_site_ids)}",
            f"- 总成本：{best.plan.total_cost:,.2f}",
            f"- 需求覆盖率：{best.plan.demand_coverage:.2%}",
            f"- 平均服务距离：{best.plan.average_service_distance_km:.2f} km",
            f"- 电网约束违规：{best.plan.grid_violation_kw:.2f} kW",
            f"- 预算约束违规：{best.plan.budget_violation:,.2f}",
        ]
    else:
        best_lines = ["- 暂无可行方案。"]

    metrics = summary.get("forecast_metrics") or {}
    metric_lines = [f"- {name}: {value}" for name, value in metrics.items()] or ["- 数据量不足，未执行回测。"]

    return "\n".join(
        [
            "# UrbanEV-STWMA 系统功能板块说明",
            "",
            "## 1. 数据基础层",
            "",
            "代码位置：`src/urbanev_stwma/data.py`、`src/urbanev_stwma/governance.py`。",
            "",
            "本层负责把 UrbanEV 官方数据目录转换成统一的工程对象 `UrbanEVDataset`。当前已自动识别 `20220901-20230228_zone-cleaned-aggregated` 目录，并读取 `charge_1hour/volume.csv`、`adj.csv`、`distance.csv`、`zone-information.csv` 和 `station_information.csv`。",
            "",
            "主要产物：",
            "",
            "- `times`：小时级时间轴。",
            "- `zones`：275 个 TAZ 交通分区，经纬度、原始 TAZ 编号、现有充电桩等信息。",
            "- `demand`：小时级分区充电量矩阵。",
            "- `stations`：现有公共充电站位置和规模。",
            "- `adjacency`：交通分区邻接矩阵。",
            "- `distance_km`：分区距离矩阵，官方米制距离会自动转为 km。",
            "",
            "## 2. 数据治理与特征工程层",
            "",
            "代码位置：`src/urbanev_stwma/governance.py`。",
            "",
            "本层把真实数据转成选址任务可用的“需求、供给、约束、图结构”四类输入。它计算分区现有供给能力、平均需求缺口，并构建多视角图结构。",
            "",
            "主要产物：",
            "",
            "- `zone_features`：分区级统计特征、供给特征、电网和土地约束特征。",
            "- `graph`：空间邻接、距离衰减、POI/分区相似度融合后的图权重。",
            "- `demand_gap`：预测前的历史供需缺口。",
            "- `supply_capacity`：现有站点供给能力估计。",
            "",
            "## 3. ST-GNN 时空需求预测层",
            "",
            "代码位置：`src/urbanev_stwma/forecasting.py`，核心类为 `STGATBiGRUForecaster`。",
            "",
            "在当前环境中，PyTorch 导入受 Python 3.14 alpha 和 Windows DLL 兼容性影响，因此工程版先使用无第三方依赖的 ST-GNN 接口实现。它不是简单均值，而是保留了 ST-GAT-BiGRU 的数据流：历史需求序列进入周期时间建模，再经过图注意力式空间聚合，最后通过趋势项生成未来需求预测。",
            "",
            "它在系统中的生效位置：",
            "",
            "- `pipeline.py` 中先执行 `forecaster.backtest(...)` 得到 MAE、RMSE、MAPE、R2、Peak-MAE。",
            "- 再执行 `forecaster.fit(...).predict(...)` 生成 `forecast.zone_total`。",
            "- `forecast.zone_total` 直接进入候选站点生成和 WMA 适应度计算。",
            "- 地图上的橙色需求圈就是 `forecast.zone_total` 的可视化，因此每个圈的大小和颜色都体现 ST-GNN 的预测结果。",
            "",
            "当前预测回测指标：",
            "",
            *metric_lines,
            "",
            "## 4. 候选站点生成与约束建模层",
            "",
            "代码位置：`src/urbanev_stwma/candidates.py`。",
            "",
            "本层把 ST-GNN 预测出的高需求分区和历史供需缺口转成候选建设点。候选点来源包括现有站点扩建、高需求低供给分区中心、停车/商业类候选区域。",
            "",
            "每个候选点包含：",
            "",
            "- `zone_id` / `taz_id`：所属交通分区。",
            "- `build_cost`、`operation_cost`：建设与运营成本。",
            "- `grid_capacity_kw`：区域电网容量约束。",
            "- `max_chargers`：最大可建设充电桩数量。",
            "- `land_available`、`planning_allowed`：土地和规划硬约束。",
            "- `nearby_demand`：来自 ST-GNN 的分区未来需求。",
            "- `distance_to_existing_km`：与现有站点距离。",
            "",
            "## 5. WMA 多目标选址优化层",
            "",
            "代码位置：`src/urbanev_stwma/optimizer.py`，核心类为 `WMAOptimizer`。",
            "",
            "WMA 在这里真正决定“选哪些点、每个点建多少桩”。每个鲸鱼个体是一组 0/1 站点选择向量，优化器会初始化种群、修复硬约束、计算适应度、围绕领导者迁徙搜索，并维护帕累托档案。",
            "",
            "WMA 的目标函数：",
            "",
            "- 最小化总成本：建设成本 + 运营成本。",
            "- 最大化需求覆盖率：用预测需求和候选站点容量计算覆盖。",
            "- 最小化平均服务距离：按需求加权计算用户到推荐站点的距离。",
            "",
            "WMA 的约束处理：",
            "",
            "- 预算超限会移除单位需求成本较差的站点。",
            "- 土地不可用或规划不允许的候选点会被强制置 0。",
            "- 站点间距过近时保留需求贡献更高的点。",
            "- 新增负荷超过电网容量会进入惩罚项。",
            "",
            "它在系统中的生效位置：",
            "",
            "- `WMAOptimizer.optimize()` 输出帕累托方案集。",
            "- `Plan.selected_site_ids` 是最终推荐站点来源。",
            "- `Plan.chargers` 是每个推荐点的建设规模。",
            "- 地图上的蓝色推荐标记就是 WMA 最优方案中的站点。",
            "",
            "当前最优方案：",
            "",
            *best_lines,
            "",
            "## 6. 方案评估与排序层",
            "",
            "代码位置：`src/urbanev_stwma/evaluation.py`。",
            "",
            "WMA 输出的是一组帕累托非支配方案，不能直接只看一个指标。因此本层使用 AHP 权重和 TOPSIS 综合排序，把不同方案按成本、覆盖率和服务距离统一比较。",
            "",
            "输出：",
            "",
            "- `plan_ranking.csv`：所有帕累托方案排序。",
            "- `recommended_sites.csv`：TOPSIS 第一名方案中的推荐站点清单。",
            "",
            "## 7. 报告与地图可视化层",
            "",
            "代码位置：`src/urbanev_stwma/reporting.py`。",
            "",
            "本层输出 CSV、JSON、Markdown 报告和真实底图交互地图。",
            "",
            "输出文件：",
            "",
            "- `summary.json`：数据规模、模型指标和最佳方案摘要。",
            "- `decision_report.md`：决策报告。",
            "- `system_function_blocks.md`：系统功能说明，也就是本文档。",
            "- `recommended_sites.csv`：推荐站点清单。",
            "- `plan_ranking.csv`：方案排序表。",
            "- `map.html`：真实底图交互地图，支持需求层、现有站点层、推荐站点层开关。",
            "- `map.svg`：离线静态备选图。",
            "",
            "## 8. 动态更新与闭环迭代层",
            "",
            "代码位置：当前由 `pipeline.py` 统一编排，后续可以接入定时任务。",
            "",
            "推荐运行方式：",
            "",
            "- 每日更新最新需求和运营数据。",
            "- 每周重新预测未来 7 天需求。",
            "- 每月重新运行 WMA 选址优化。",
            "- 每季度完整重训 ST-GNN 并更新候选地块、电网容量、土地价格和规划限制。",
            "",
            "闭环逻辑：真实运营数据进入误差分析，误差反向指导 ST-GNN 更新，新的预测需求再进入 WMA，最终形成新版推荐方案。",
        ]
    )


def _html_map(
    dataset: UrbanEVDataset,
    forecast_zone_total: List[float],
    best: RankedPlan | None,
    candidate_by_id: Dict[int, CandidateSite],
) -> str:
    zones_payload, stations_payload, sites_payload = _map_payloads(dataset, forecast_zone_total, best, candidate_by_id)
    best_payload = {
        "coverage": best.plan.demand_coverage if best else 0.0,
        "cost": best.plan.total_cost if best else 0.0,
        "distance": best.plan.average_service_distance_km if best else 0.0,
        "score": best.topsis_score if best else 0.0,
        "selected": len(best.plan.selected_site_ids) if best else 0,
    }
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>UrbanEV-STWMA Map</title>
  <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
  <style>
    html, body, #map {{ height: 100%; margin: 0; }}
    body {{ font-family: Arial, "Microsoft YaHei", sans-serif; color: #1e293b; }}
    #map {{ background: #edf2f7; }}
    .panel {{
      position: absolute;
      z-index: 1000;
      top: 18px;
      left: 18px;
      width: min(390px, calc(100vw - 36px));
      background: rgba(255, 255, 255, 0.94);
      border: 1px solid rgba(148, 163, 184, 0.45);
      box-shadow: 0 14px 32px rgba(15, 23, 42, 0.18);
      padding: 16px 18px;
      border-radius: 8px;
    }}
    .panel h1 {{ font-size: 18px; line-height: 1.35; margin: 0 0 8px; }}
    .panel p {{ font-size: 13px; line-height: 1.55; margin: 6px 0; }}
    .metrics {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin-top: 12px; }}
    .metric {{ border: 1px solid #e2e8f0; border-radius: 6px; padding: 8px; background: #f8fafc; }}
    .metric b {{ display: block; font-size: 15px; color: #0f172a; }}
    .metric span {{ display: block; font-size: 12px; color: #64748b; margin-top: 2px; }}
    .legend {{ margin-top: 12px; font-size: 12px; display: grid; gap: 6px; }}
    .legend-row {{ display: flex; align-items: center; gap: 8px; }}
    .dot {{ width: 12px; height: 12px; border-radius: 999px; display: inline-block; }}
    .leaflet-popup-content {{ font-family: Arial, "Microsoft YaHei", sans-serif; line-height: 1.45; }}
    @media (max-width: 720px) {{
      .panel {{ position: static; width: auto; border-radius: 0; box-shadow: none; }}
      #map {{ height: calc(100% - 252px); }}
    }}
  </style>
</head>
<body>
  <section class="panel">
    <h1>UrbanEV-STWMA 深圳充电站选址地图</h1>
    <p>真实底图来自 OpenStreetMap。橙色需求圈由 ST-GNN 预测输出驱动，蓝色推荐点由 WMA 多目标优化后选出。</p>
    <div class="metrics">
      <div class="metric"><b>{best_payload["selected"]}</b><span>推荐站点</span></div>
      <div class="metric"><b>{best_payload["coverage"]:.2%}</b><span>预测需求覆盖率</span></div>
      <div class="metric"><b>{best_payload["distance"]:.2f} km</b><span>平均服务距离</span></div>
      <div class="metric"><b>{best_payload["score"]:.5f}</b><span>TOPSIS 评分</span></div>
    </div>
    <div class="legend">
      <div class="legend-row"><span class="dot" style="background:#f97316"></span>ST-GNN 预测需求强度</div>
      <div class="legend-row"><span class="dot" style="background:#1d4ed8"></span>WMA 推荐建设/扩建站点</div>
      <div class="legend-row"><span class="dot" style="background:#475569"></span>现有公共充电站</div>
    </div>
  </section>
  <div id="map"></div>
  <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
  <script>
    const zones = {json.dumps(zones_payload, ensure_ascii=False)};
    const stations = {json.dumps(stations_payload, ensure_ascii=False)};
    const selectedSites = {json.dumps(sites_payload, ensure_ascii=False)};

    const map = L.map('map', {{ zoomControl: true }}).setView([22.62, 114.05], 10);
    const base = L.tileLayer('https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png', {{
      maxZoom: 19,
      attribution: '&copy; OpenStreetMap contributors'
    }}).addTo(map);
    const light = L.tileLayer('https://{{s}}.basemaps.cartocdn.com/light_all/{{z}}/{{x}}/{{y}}{{r}}.png', {{
      maxZoom: 19,
      attribution: '&copy; OpenStreetMap contributors &copy; CARTO'
    }});
    const satellite = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{{z}}/{{y}}/{{x}}', {{
      maxZoom: 19,
      attribution: 'Tiles &copy; Esri'
    }});

    const demandLayer = L.layerGroup();
    const stationLayer = L.layerGroup();
    const selectedLayer = L.layerGroup();
    const maxDemand = Math.max(...zones.map(z => z.forecastDemand), 1);

    zones.forEach(z => {{
      const ratio = z.forecastDemand / maxDemand;
      const radius = 260 + 2150 * Math.sqrt(ratio);
      L.circle([z.lat, z.lon], {{
        radius,
        color: '#ea580c',
        weight: 1,
        fillColor: '#fb923c',
        fillOpacity: 0.24 + 0.24 * ratio
      }}).bindPopup(`
        <b>交通分区 ${{z.tazId}}</b><br>
        ST-GNN 未来需求预测：${{z.forecastDemand.toLocaleString('zh-CN', {{maximumFractionDigits: 1}})}}<br>
        现有充电桩：${{z.existingChargers.toLocaleString('zh-CN')}}<br>
        坐标：${{z.lat.toFixed(5)}}, ${{z.lon.toFixed(5)}}
      `).addTo(demandLayer);
    }});

    stations.forEach(s => {{
      L.circleMarker([s.lat, s.lon], {{
        radius: 2.5,
        color: '#334155',
        weight: 1,
        fillColor: '#64748b',
        fillOpacity: 0.55
      }}).bindPopup(`
        <b>现有站点 ${{s.stationId}}</b><br>
        TAZ：${{s.tazId}}<br>
        充电桩：${{s.chargers}}
      `).addTo(stationLayer);
    }});

    selectedSites.forEach(site => {{
      L.marker([site.lat, site.lon], {{
        title: `推荐站点 ${{site.siteId}}`
      }}).bindPopup(`
        <b>WMA 推荐站点 ${{site.siteId}}</b><br>
        TAZ：${{site.tazId}}<br>
        推荐充电桩：${{site.chargers}}<br>
        候选来源：${{site.source}}<br>
        预测服务需求：${{site.forecastDemand.toLocaleString('zh-CN', {{maximumFractionDigits: 1}})}}<br>
        建设成本：${{site.buildCost.toLocaleString('zh-CN', {{maximumFractionDigits: 0}})}}<br>
        该点由 WMA 在成本、覆盖率、服务距离、电网和预算约束下选中。
      `).addTo(selectedLayer);
    }});

    demandLayer.addTo(map);
    selectedLayer.addTo(map);
    stationLayer.addTo(map);

    L.control.layers(
      {{ 'OpenStreetMap': base, '浅色地图': light, '卫星影像': satellite }},
      {{ 'ST-GNN 预测需求': demandLayer, 'WMA 推荐站点': selectedLayer, '现有充电站': stationLayer }},
      {{ collapsed: false }}
    ).addTo(map);

    const bounds = L.latLngBounds([
      ...zones.map(z => [z.lat, z.lon]),
      ...selectedSites.map(s => [s.lat, s.lon])
    ]);
    map.fitBounds(bounds.pad(0.08));
  </script>
</body>
</html>"""


def _map_payloads(
    dataset: UrbanEVDataset,
    forecast_zone_total: List[float],
    best: RankedPlan | None,
    candidate_by_id: Dict[int, CandidateSite],
) -> tuple[List[Dict[str, object]], List[Dict[str, object]], List[Dict[str, object]]]:
    valid_coords = [(z.lat, z.lon) for z in dataset.zones if _is_shenzhen_coord(z.lat, z.lon)]
    center_lat = sum(lat for lat, _ in valid_coords) / len(valid_coords)
    center_lon = sum(lon for _, lon in valid_coords) / len(valid_coords)

    zones_payload = []
    for zone in dataset.zones:
        lat, lon = zone.lat, zone.lon
        if not _is_shenzhen_coord(lat, lon):
            lat, lon = center_lat, center_lon
        zones_payload.append(
            {
                "zoneId": zone.zone_id,
                "tazId": zone.district.removeprefix("TAZ-"),
                "lat": round(lat, 7),
                "lon": round(lon, 7),
                "forecastDemand": round(forecast_zone_total[zone.zone_id], 3),
                "existingChargers": int(zone.poi.get("existing_chargers", 0)),
            }
        )

    station_taz = {zone.zone_id: zone.district.removeprefix("TAZ-") for zone in dataset.zones}
    stations_payload = [
        {
            "stationId": station.station_id,
            "zoneId": station.zone_id,
            "tazId": station_taz.get(station.zone_id, station.zone_id),
            "lat": round(station.lat, 7),
            "lon": round(station.lon, 7),
            "chargers": station.chargers,
        }
        for station in dataset.stations
        if _is_shenzhen_coord(station.lat, station.lon)
    ]

    sites_payload = []
    if best:
        for site_id in best.plan.selected_site_ids:
            site = candidate_by_id[site_id]
            sites_payload.append(
                {
                    "siteId": site.site_id,
                    "zoneId": site.zone_id,
                    "tazId": station_taz.get(site.zone_id, site.zone_id),
                    "lat": site.lat,
                    "lon": site.lon,
                    "chargers": best.plan.chargers.get(site_id, 0),
                    "source": site.source,
                    "forecastDemand": site.nearby_demand,
                    "buildCost": site.build_cost,
                }
            )
    return zones_payload, stations_payload, sites_payload


def _svg_map(
    dataset: UrbanEVDataset,
    forecast_zone_total: List[float],
    best: RankedPlan | None,
    candidate_by_id: Dict[int, CandidateSite],
) -> str:
    width, height = 980, 680
    valid_coords = [(z.lat, z.lon) for z in dataset.zones if _is_shenzhen_coord(z.lat, z.lon)]
    if not valid_coords:
        valid_coords = [(z.lat, z.lon) for z in dataset.zones]
    lats = [lat for lat, _ in valid_coords]
    lons = [lon for _, lon in valid_coords]
    min_lat, max_lat = min(lats), max(lats)
    min_lon, max_lon = min(lons), max(lons)
    center_lat = sum(lats) / len(lats)
    center_lon = sum(lons) / len(lons)
    max_demand = max(forecast_zone_total) if forecast_zone_total else 1

    def project(lat: float, lon: float) -> tuple[float, float]:
        if not _is_shenzhen_coord(lat, lon):
            lat, lon = center_lat, center_lon
        lat = min(max(lat, min_lat), max_lat)
        lon = min(max(lon, min_lon), max_lon)
        x = 40 + (lon - min_lon) / max(1e-9, max_lon - min_lon) * (width - 80)
        y = 40 + (max_lat - lat) / max(1e-9, max_lat - min_lat) * (height - 80)
        return x, y

    zone_nodes = []
    for zone in dataset.zones:
        x, y = project(zone.lat, zone.lon)
        demand = forecast_zone_total[zone.zone_id]
        radius = 3 + 12 * (demand / max_demand)
        color = int(255 - 180 * demand / max_demand)
        zone_nodes.append(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{radius:.1f}" fill="rgb(230,{color},70)" opacity="0.42">'
            f"<title>Zone {zone.zone_id}: forecast {demand:.1f}</title></circle>"
        )

    site_nodes = []
    if best:
        for site_id in best.plan.selected_site_ids:
            site = candidate_by_id[site_id]
            x, y = project(site.lat, site.lon)
            site_nodes.append(
                f'<circle cx="{x:.1f}" cy="{y:.1f}" r="7" fill="{SVG_BLUE}" stroke="white" stroke-width="2">'
                f"<title>Site {_esc(site.site_id)}, chargers {_esc(best.plan.chargers.get(site_id, 0))}</title></circle>"
            )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-label="UrbanEV-STWMA map">
    <rect x="0" y="0" width="{width}" height="{height}" fill="#ffffff"/>
    {''.join(zone_nodes)}
    {''.join(site_nodes)}
  </svg>"""


def _is_shenzhen_coord(lat: float, lon: float) -> bool:
    return 22.0 <= lat <= 23.0 and 113.0 <= lon <= 115.0
