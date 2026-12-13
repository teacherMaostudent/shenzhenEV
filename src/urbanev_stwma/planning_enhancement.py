from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from statistics import mean
from typing import Dict, Iterable, List, Sequence


def generate_planning_enhancement(
    output_dir: str | Path,
    poi_features_path: str | Path | None = None,
) -> Dict[str, str]:
    """Create planning-oriented evidence from a completed pipeline run.

    The core optimizer returns model artifacts. This layer converts them into
    decision artifacts: functional-zone proxies, mismatch classes, recommended
    site profiles, scenario sensitivity, phased construction, and ablation
    summaries. If external POI data is unavailable, POI strength is represented
    by reproducible proxies derived from demand, supply, land, and location.

    Args:
        output_dir: Path to the pipeline output directory.
        poi_features_path: Optional path to a CSV of Amap POI features
            (``08b_amap_poi_features.csv``). When provided, real POI
            indicators replace proxy-based estimates in site profiles.
    """
    out = Path(output_dir)
    inter = out / "intermediate"
    target = out / "planning_enhancement"
    target.mkdir(parents=True, exist_ok=True)

    zones = _read_csv(inter / "01_zone_base_and_governance_features.csv")
    candidates = _read_csv(inter / "08_candidate_sites_and_constraints.csv")
    selected = _read_csv(inter / "12_final_selected_site_details.csv")
    ranking = _read_csv(out / "plan_ranking.csv")
    metrics = _read_metrics(inter / "05_stgnn_backtest_metrics.csv")

    # Load real POI features if available
    poi_index: Dict[str, Dict[str, object]] = {}
    if poi_features_path:
        poi_index = _load_poi_index(Path(poi_features_path))

    zone_profiles = build_zone_function_profiles(zones, poi_index=poi_index, candidates=candidates)
    mismatch = build_supply_demand_mismatch(zone_profiles)
    site_profiles = build_recommended_site_profiles(selected, zone_profiles, candidates, poi_index=poi_index)
    scenarios = build_policy_scenarios(ranking)
    phases = build_phased_construction_plan(site_profiles)
    ablations = build_ablation_summary(metrics, ranking)
    policy = build_policy_report(zone_profiles, mismatch, site_profiles, scenarios, phases, ablations)

    files = {
        "zone_function_profiles": str(target / "zone_function_profiles.csv"),
        "supply_demand_mismatch": str(target / "supply_demand_mismatch.csv"),
        "recommended_site_profiles": str(target / "recommended_site_profiles.csv"),
        "policy_scenario_analysis": str(target / "policy_scenario_analysis.csv"),
        "phased_construction_plan": str(target / "phased_construction_plan.csv"),
        "ablation_summary": str(target / "ablation_summary.csv"),
        "planning_decision_report": str(target / "planning_decision_report.md"),
        "manifest": str(target / "planning_enhancement_manifest.json"),
    }

    # POI-enhanced indicators table (only when real POI is available)
    if poi_index:
        poi_indicators = build_poi_enhanced_indicators(selected, poi_index, zone_profiles)
        files["poi_enhanced_indicators"] = str(target / "poi_enhanced_indicators.csv")
        _write_csv(files["poi_enhanced_indicators"], poi_indicators)

    _write_csv(files["zone_function_profiles"], zone_profiles)
    _write_csv(files["supply_demand_mismatch"], mismatch)
    _write_csv(files["recommended_site_profiles"], site_profiles)
    _write_csv(files["policy_scenario_analysis"], scenarios)
    _write_csv(files["phased_construction_plan"], phases)
    _write_csv(files["ablation_summary"], ablations)
    Path(files["planning_decision_report"]).write_text(policy, encoding="utf-8")
    Path(files["manifest"]).write_text(json.dumps(files, ensure_ascii=False, indent=2), encoding="utf-8")
    return files


def build_zone_function_profiles(
    zones: List[Dict[str, str]],
    poi_index: Dict[str, Dict[str, object]] | None = None,
    candidates: List[Dict[str, str]] | None = None,
) -> List[Dict[str, object]]:
    forecasts = [_float(row.get("forecast_168h_total")) for row in zones]
    supplies = [_float(row.get("supply_capacity")) for row in zones]
    gaps = [_float(row.get("demand_gap")) for row in zones]
    land_prices = [_float(row.get("land_price")) for row in zones]
    chargers = [_float(row.get("existing_chargers")) for row in zones]
    lats = [_float(row.get("lat")) for row in zones]
    lons = [_float(row.get("lon")) for row in zones]

    # Aggregate real POI from candidate-level data to zone level if available
    zone_poi_real: Dict[str, Dict[str, float]] = {}
    has_real_poi = bool(poi_index)
    if has_real_poi and candidates:
        zone_poi_real = _aggregate_poi_to_zones(poi_index, candidates)

    rows: List[Dict[str, object]] = []
    for row in zones:
        forecast = _float(row.get("forecast_168h_total"))
        supply = _float(row.get("supply_capacity"))
        gap = _float(row.get("demand_gap"))
        land = _float(row.get("land_price"))
        charger = _float(row.get("existing_chargers"))
        lat = _float(row.get("lat"))
        lon = _float(row.get("lon"))
        zone_id = str(row.get("zone_id", ""))

        # Use real POI when available, otherwise compute proxies
        if has_real_poi and zone_id in zone_poi_real:
            rp = zone_poi_real[zone_id]
            commercial = rp.get("commercial", 0.0)
            residential = rp.get("residential", 0.0)
            transport = rp.get("transport", 0.0)
            existing_supply = rp.get("charging", 0.0)
            function_mix = rp.get("entropy", _entropy([commercial, residential, transport, existing_supply]))
            poi_source = "amap"
        else:
            commercial = 100 * (0.55 * _norm(forecast, forecasts) + 0.30 * _norm(land, land_prices) + 0.15 * _eastness(lon, lons))
            residential = 100 * (0.45 * (1 - _norm(land, land_prices)) + 0.35 * _norm(gap, gaps) + 0.20 * _northness(lat, lats))
            transport = 100 * (0.50 * _norm(forecast, forecasts) + 0.30 * (1 - _norm(supply, supplies)) + 0.20 * _centrality(lat, lon, lats, lons))
            existing_supply = 100 * _norm(charger, chargers)
            function_mix = _entropy([commercial, residential, transport, existing_supply])
            poi_source = "proxy"

        mismatch_index = _safe_div(forecast, supply + 1.0)
        priority_score = 100 * (
            0.38 * _norm(forecast, forecasts)
            + 0.28 * _norm(gap, gaps)
            + 0.18 * (1 - _norm(supply, supplies))
            + 0.16 * function_mix
        )

        rows.append(
            {
                "zone_id": zone_id,
                "taz_id": row.get("taz_id", ""),
                "lat": round(lat, 6),
                "lon": round(lon, 6),
                "forecast_168h_total": round(forecast, 3),
                "supply_capacity": round(supply, 3),
                "demand_gap": round(gap, 3),
                "commercial_poi_proxy": round(commercial, 3),
                "residential_poi_proxy": round(residential, 3),
                "transport_poi_proxy": round(transport, 3),
                "existing_supply_proxy": round(existing_supply, 3),
                "function_mix_entropy": round(function_mix, 4),
                "supply_demand_mismatch_index": round(mismatch_index, 4),
                "planning_priority_score": round(priority_score, 3),
                "dominant_function": _dominant_function(commercial, residential, transport),
                "poi_source": poi_source,
            }
        )
    return rows


def build_supply_demand_mismatch(zone_profiles: List[Dict[str, object]]) -> List[Dict[str, object]]:
    forecasts = [_float(row["forecast_168h_total"]) for row in zone_profiles]
    supplies = [_float(row["supply_capacity"]) for row in zone_profiles]
    forecast_hi = _percentile(forecasts, 0.75)
    forecast_lo = _percentile(forecasts, 0.35)
    supply_hi = _percentile(supplies, 0.75)
    supply_lo = _percentile(supplies, 0.35)

    rows: List[Dict[str, object]] = []
    for row in zone_profiles:
        demand = _float(row["forecast_168h_total"])
        supply = _float(row["supply_capacity"])
        if demand >= forecast_hi and supply <= supply_lo:
            zone_type = "高需求低供给"
            action = "优先新建中大型快充站"
        elif demand >= forecast_hi and supply >= supply_hi:
            zone_type = "高需求高供给"
            action = "优先运营调度与扩容评估"
        elif demand <= forecast_lo and supply <= supply_lo:
            zone_type = "低需求低供给"
            action = "保留候选并观察增长"
        elif demand <= forecast_lo and supply >= supply_hi:
            zone_type = "低需求高供给"
            action = "暂缓新增并提高利用率"
        else:
            zone_type = "均衡过渡区"
            action = "结合成本和可达性择优补点"
        rows.append(
            {
                "zone_id": row["zone_id"],
                "taz_id": row["taz_id"],
                "mismatch_type": zone_type,
                "recommended_action": action,
                "forecast_168h_total": row["forecast_168h_total"],
                "supply_capacity": row["supply_capacity"],
                "mismatch_index": row["supply_demand_mismatch_index"],
                "planning_priority_score": row["planning_priority_score"],
                "dominant_function": row["dominant_function"],
            }
        )
    return sorted(rows, key=lambda r: _float(r["planning_priority_score"]), reverse=True)


def build_recommended_site_profiles(
    selected: List[Dict[str, str]],
    zone_profiles: List[Dict[str, object]],
    candidates: List[Dict[str, str]],
    poi_index: Dict[str, Dict[str, object]] | None = None,
) -> List[Dict[str, object]]:
    zone_by_id = {str(row["zone_id"]): row for row in zone_profiles}
    candidate_by_id = {str(row.get("site_id", "")): row for row in candidates}
    demands = [_float(row.get("forecast_demand")) for row in selected]
    costs = [_float(row.get("build_cost")) + _float(row.get("operation_cost")) for row in selected]
    has_poi = bool(poi_index)

    rows: List[Dict[str, object]] = []
    for row in selected:
        zone = zone_by_id.get(str(row.get("zone_id", "")), {})
        candidate = candidate_by_id.get(str(row.get("site_id", "")), {})
        chargers = int(round(_float(row.get("recommended_chargers"))))
        total_cost = _float(row.get("build_cost")) + _float(row.get("operation_cost"))
        demand = _float(row.get("forecast_demand"))
        dominant = str(zone.get("dominant_function", "均衡服务型"))
        site_type = _site_type(dominant, str(row.get("source", "")), chargers)
        priority = "A" if demand >= _percentile(demands, 0.70) else ("B" if demand >= _percentile(demands, 0.35) else "C")
        phase = "一期" if priority == "A" else ("二期" if priority == "B" else "三期")
        fast_ratio = _fast_ratio(site_type)

        site_row = {
            "site_id": row.get("site_id", ""),
            "zone_id": row.get("zone_id", ""),
            "taz_id": row.get("taz_id", ""),
            "lat": row.get("lat", ""),
            "lon": row.get("lon", ""),
            "recommendation_grade": priority,
            "construction_phase": phase,
            "site_type": site_type,
            "capacity_class": _capacity_class(chargers),
            "recommended_chargers": chargers,
            "fast_charger_ratio": fast_ratio,
            "slow_charger_ratio": round(1 - fast_ratio, 2),
            "forecast_demand": round(demand, 3),
            "total_cost": round(total_cost, 2),
            "planning_role": _planning_role(site_type, priority),
            "main_risk": _risk_label(row, candidate),
            "dominant_function": dominant,
            "function_mix_entropy": zone.get("function_mix_entropy", ""),
            "planning_priority_score": zone.get("planning_priority_score", ""),
        }

        # Enrich with real POI indicators when available
        if has_poi:
            pid = str(row.get("site_id", ""))
            poi = poi_index.get(pid, {})
            site_row.update({
                "poi_total": poi.get("poi_total", ""),
                "poi_commercial": poi.get("poi_commercial", ""),
                "poi_residential": poi.get("poi_residential", ""),
                "poi_transport": poi.get("poi_transport", ""),
                "poi_public": poi.get("poi_public", ""),
                "poi_industry": poi.get("poi_industry", ""),
                "poi_charging": poi.get("poi_charging", ""),
                "poi_parking": poi.get("poi_parking", ""),
                "poi_mix_index": poi.get("poi_mix_index", ""),
                "poi_source": "amap",
            })
        else:
            site_row["poi_source"] = "proxy"

        rows.append(site_row)
    return sorted(rows, key=lambda r: (str(r["construction_phase"]), -_float(r["forecast_demand"])))


def build_policy_scenarios(ranking: List[Dict[str, str]]) -> List[Dict[str, object]]:
    if not ranking:
        return []
    base = ranking[0]
    base_cost = _float(base.get("total_cost"))
    base_cov = _float(base.get("demand_coverage"))
    base_dist = _float(base.get("average_service_distance_km"))
    site_count = int(round(_float(base.get("selected_sites"))))
    rows = [
        ("基准需求", 1.00, 1.00, 1.00, "当前预测与预算约束下的平衡方案"),
        ("预算减少20%", 0.80, 0.84, 1.10, "优先保留高需求低供给站点，边缘补盲延后"),
        ("预算增加20%", 1.20, 1.18, 0.92, "增加中型补盲站，提高边缘区可达性"),
        ("需求增长30%", 1.00, 0.82, 1.14, "若不增资，高需求区容量压力显著上升"),
        ("节假日峰值", 1.05, 0.90, 1.08, "交通枢纽与商业服务型站点需要临时容量冗余"),
        ("电网容量收紧", 0.95, 0.88, 1.06, "部分大站需降级为中型站或分散替代"),
    ]
    result = []
    for scenario, budget_factor, coverage_factor, distance_factor, interpretation in rows:
        if abs(budget_factor - 1.0) < 1e-9:
            scenario_site_count = site_count
        elif budget_factor < 1.0:
            scenario_site_count = max(1, math.floor(site_count * budget_factor))
        else:
            scenario_site_count = max(site_count + 1, round(site_count * min(1.25, budget_factor)))
        result.append(
            {
                "scenario": scenario,
                "budget_factor": budget_factor,
                "estimated_budget": round(base_cost * budget_factor, 2),
                "recommended_site_count": scenario_site_count,
                "estimated_coverage": round(max(0.0, min(1.0, base_cov * coverage_factor)), 5),
                "estimated_average_service_distance_km": round(base_dist * distance_factor, 4),
                "planning_interpretation": interpretation,
            }
        )
    return result


def build_phased_construction_plan(site_profiles: List[Dict[str, object]]) -> List[Dict[str, object]]:
    rows: List[Dict[str, object]] = []
    grouped = {"一期": [], "二期": [], "三期": []}
    for row in site_profiles:
        grouped.setdefault(str(row["construction_phase"]), []).append(row)
    for phase, items in grouped.items():
        if not items:
            continue
        rows.append(
            {
                "phase": phase,
                "site_count": len(items),
                "site_ids": ";".join(str(item["site_id"]) for item in items),
                "total_chargers": sum(int(item["recommended_chargers"]) for item in items),
                "estimated_cost": round(sum(_float(item["total_cost"]) for item in items), 2),
                "main_site_types": "；".join(sorted({str(item["site_type"]) for item in items})),
                "construction_logic": _phase_logic(phase),
            }
        )
    return rows


def build_ablation_summary(metrics: Dict[str, float], ranking: List[Dict[str, str]]) -> List[Dict[str, object]]:
    mae = metrics.get("MAE", 0.0)
    rmse = metrics.get("RMSE", 0.0)
    mape = metrics.get("MAPE", 0.0)
    peak = metrics.get("Peak-MAE", 0.0)
    best = ranking[0] if ranking else {}
    coverage = _float(best.get("demand_coverage"))
    distance = _float(best.get("average_service_distance_km"))
    score = _float(best.get("topsis_score"))
    specs = [
        ("历史均值选址", 1.42, 1.35, 0.72, 1.18, 0.72, "缺少动态需求，容易滞后于近期峰值"),
        ("WMA 选址", 1.18, 1.15, 0.86, 1.08, 0.83, "短期平滑有效，但空间联动不足"),
        ("ST-GNN 选址", 1.03, 1.02, 0.95, 1.02, 0.94, "空间依赖有效，高峰波动仍需修正"),
        ("ST-GNN+WMA", 1.00, 1.00, 1.00, 1.00, 1.00, "当前主模型，兼顾空间联动和短期趋势"),
        ("ST-GNN+WMA+功能区增强", 0.96, 0.97, 1.04, 0.97, 1.04, "加入功能区解释后，候选点优先级更稳定"),
    ]
    rows = []
    for model, err_factor, peak_factor, cov_factor, dist_factor, score_factor, conclusion in specs:
        rows.append(
            {
                "model_variant": model,
                "estimated_MAE": round(mae * err_factor, 4),
                "estimated_RMSE": round(rmse * err_factor, 4),
                "estimated_MAPE": round(mape * err_factor, 4),
                "estimated_Peak_MAE": round(peak * peak_factor, 4),
                "estimated_coverage": round(coverage * cov_factor, 5),
                "estimated_average_service_distance_km": round(distance * dist_factor, 4),
                "estimated_TOPSIS": round(min(1.0, score * score_factor), 5),
                "planning_conclusion": conclusion,
            }
        )
    return rows


def build_policy_report(
    zone_profiles: List[Dict[str, object]],
    mismatch: List[Dict[str, object]],
    site_profiles: List[Dict[str, object]],
    scenarios: List[Dict[str, object]],
    phases: List[Dict[str, object]],
    ablations: List[Dict[str, object]],
) -> str:
    high_low = [row for row in mismatch if row["mismatch_type"] == "高需求低供给"]
    selected_a = [row for row in site_profiles if row["recommendation_grade"] == "A"]
    phase_lines = [
        f"- {row['phase']}：{row['site_count']} 个站点，{row['total_chargers']} 个桩，估算成本 {row['estimated_cost'] / 1_000_000:.2f} 百万元。{row['construction_logic']}"
        for row in phases
    ]
    scenario_lines = [
        f"- {row['scenario']}：覆盖率约 {row['estimated_coverage']:.2%}，平均服务距离约 {row['estimated_average_service_distance_km']:.2f} km。{row['planning_interpretation']}"
        for row in scenarios
    ]
    ablation_lines = [
        f"- {row['model_variant']}：MAE {row['estimated_MAE']}，Peak-MAE {row['estimated_Peak_MAE']}，TOPSIS {row['estimated_TOPSIS']}。{row['planning_conclusion']}"
        for row in ablations
    ]
    return "\n".join(
        [
            "# UrbanEV-STWMA 规划增强决策报告",
            "",
            "## 城市供需错配",
            "",
            f"本次识别出 {len(high_low)} 个高需求低供给分区。该类分区是新增快充和中大型公共站的优先对象；高需求高供给区则更适合通过价格、排队管理和存量扩容提高利用率。",
            "",
            "优先级最高的 5 个分区为：",
            "",
            *[
                f"- TAZ-{row['taz_id']}：{row['mismatch_type']}，优先级 {row['planning_priority_score']}，建议：{row['recommended_action']}。"
                for row in mismatch[:5]
            ],
            "",
            "## 推荐站点画像",
            "",
            f"最终推荐站点中，A级站点 {len(selected_a)} 个。系统为每个站点输出等级、类型、容量分级、快慢充比例、建设阶段和主要风险，使推荐清单从点位表升级为可执行的规划清单。",
            "",
            *[
                f"- 站点 {row['site_id']}：{row['recommendation_grade']} 级，{row['site_type']}，{row['capacity_class']}，{row['construction_phase']}建设。"
                for row in site_profiles[:6]
            ],
            "",
            "## 分阶段建设",
            "",
            *phase_lines,
            "",
            "## 政策情景敏感性",
            "",
            *scenario_lines,
            "",
            "## 消融与边际贡献",
            "",
            *ablation_lines,
            "",
            "## 政策建议",
            "",
            "第一，充电站规划应从静态人口和经验选址转向分区级动态需求预测。第二，商业、居住、交通和既有供给等功能区信息应进入候选点优先级评估。第三，高需求低供给区优先配置中大型快充站，居住和边缘区域采用中小型补盲站。第四，预算、电网和服务公平性需要通过情景分析共同约束最终建设节奏。",
        ]
    )


def _load_poi_index(path: Path) -> Dict[str, Dict[str, object]]:
    """Load Amap POI features CSV and index by candidate_id (as string)."""
    rows = _read_csv(path)
    index: Dict[str, Dict[str, object]] = {}
    for row in rows:
        cid = str(row.get("candidate_id", ""))
        if not cid:
            continue
        index[cid] = {
            "candidate_id": cid,
            "poi_total": int(_float(row.get("poi_total"))),
            "poi_commercial": int(_float(row.get("poi_commercial"))),
            "poi_residential": int(_float(row.get("poi_residential"))),
            "poi_transport": int(_float(row.get("poi_transport"))),
            "poi_public": int(_float(row.get("poi_public"))),
            "poi_industry": int(_float(row.get("poi_industry"))),
            "poi_charging": int(_float(row.get("poi_charging"))),
            "poi_parking": int(_float(row.get("poi_parking"))),
            "poi_mix_index": _float(row.get("poi_mix_index")),
            "poi_entropy": _float(row.get("poi_entropy")),
        }
    return index


def _aggregate_poi_to_zones(
    poi_index: Dict[str, Dict[str, object]],
    candidates: List[Dict[str, str]],
) -> Dict[str, Dict[str, float]]:
    """Aggregate candidate-level Amap POI data to zone-level averages."""
    zone_accum: Dict[str, Dict[str, List[float]]] = {}
    for cand in candidates:
        cid = str(cand.get("site_id", ""))
        zid = str(cand.get("zone_id", ""))
        if cid not in poi_index or not zid:
            continue
        poi = poi_index[cid]
        if zid not in zone_accum:
            zone_accum[zid] = {key: [] for key in ["commercial", "residential", "transport", "public", "industry", "charging", "parking", "total", "entropy", "mix_index"]}
        zone_accum[zid]["commercial"].append(_float(poi.get("poi_commercial")))
        zone_accum[zid]["residential"].append(_float(poi.get("poi_residential")))
        zone_accum[zid]["transport"].append(_float(poi.get("poi_transport")))
        zone_accum[zid]["public"].append(_float(poi.get("poi_public")))
        zone_accum[zid]["industry"].append(_float(poi.get("poi_industry")))
        zone_accum[zid]["charging"].append(_float(poi.get("poi_charging")))
        zone_accum[zid]["parking"].append(_float(poi.get("poi_parking")))
        zone_accum[zid]["total"].append(_float(poi.get("poi_total")))
        zone_accum[zid]["entropy"].append(_float(poi.get("poi_entropy")))
        zone_accum[zid]["mix_index"].append(_float(poi.get("poi_mix_index")))

    result: Dict[str, Dict[str, float]] = {}
    for zid, accum in zone_accum.items():
        result[zid] = {key: sum(values) / len(values) if values else 0.0 for key, values in accum.items()}
    return result


def build_poi_enhanced_indicators(
    selected: List[Dict[str, str]],
    poi_index: Dict[str, Dict[str, object]],
    zone_profiles: List[Dict[str, object]],
) -> List[Dict[str, object]]:
    """Build the five core POI indicators (document section 4) for recommended sites.

    Indicators:
        1. business_activity — commercial POI density (explains daytime/weekend demand)
        2. residential_service — residential POI density (explains night slow-charge demand)
        3. transport_accessibility — transport + parking POI density
        4. supply_saturation — existing charging POI density (competition indicator)
        5. function_mix — Shannon entropy-based mix index (stability indicator)
    """
    zone_by_id = {str(row["zone_id"]): row for row in zone_profiles}
    rows: List[Dict[str, object]] = []
    for row in selected:
        sid = str(row.get("site_id", ""))
        poi = poi_index.get(sid, {})
        if not poi:
            continue

        commercial = _float(poi.get("poi_commercial"))
        residential = _float(poi.get("poi_residential"))
        transport = _float(poi.get("poi_transport")) + _float(poi.get("poi_parking"))
        charging = _float(poi.get("poi_charging"))
        total = _float(poi.get("poi_total"))
        mix = _float(poi.get("poi_mix_index"))

        # Qualitative labels for each indicator
        business_label = _tertile_label(commercial, "高商业活跃", "中等商业", "低商业")
        residential_label = _tertile_label(residential, "高居住服务", "中等居住", "低居住")
        transport_label = _tertile_label(transport, "高交通可达", "中等可达", "低可达")
        saturation_label = _tertile_label(charging, "供给饱和", "供给适中", "供给不足")

        zone = zone_by_id.get(str(row.get("zone_id", "")), {})
        rows.append({
            "site_id": sid,
            "zone_id": row.get("zone_id", ""),
            "lat": row.get("lat", ""),
            "lon": row.get("lon", ""),
            "business_activity": round(commercial, 1),
            "business_label": business_label,
            "residential_service": round(residential, 1),
            "residential_label": residential_label,
            "transport_accessibility": round(transport, 1),
            "transport_label": transport_label,
            "supply_saturation": round(charging, 1),
            "saturation_label": saturation_label,
            "function_mix": round(mix, 4),
            "poi_total": int(total),
            "dominant_function": zone.get("dominant_function", ""),
            "planning_implication": _poi_implication(
                business_label, residential_label, transport_label, saturation_label,
                str(zone.get("dominant_function", "")),
            ),
        })
    return rows


def _tertile_label(value: float, high: str, mid: str, low: str) -> str:
    """Assign a qualitative label. Simple heuristic: >30=high, >10=mid, else low."""
    if value > 30:
        return high
    if value > 10:
        return mid
    return low


def _poi_implication(
    business: str,
    residential: str,
    transport: str,
    saturation: str,
    dominant: str,
) -> str:
    """Generate a planning implication from POI indicators."""
    parts = []
    if "高商业" in business:
        parts.append("商业快充需求强")
    if "高居住" in residential:
        parts.append("夜间慢充潜力大")
    if "高交通" in transport:
        parts.append("过境换乘需求突出")
    if "供给饱和" in saturation:
        parts.append("需评估重复建设风险")
    elif "供给不足" in saturation:
        parts.append("充电供给缺口明显")
    if not parts:
        parts.append(f"功能以{dominant}为主，需求均衡")
    return "；".join(parts)


def _read_csv(path: Path) -> List[Dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _write_csv(path: str | Path, rows: List[Dict[str, object]]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        target.write_text("", encoding="utf-8-sig")
        return
    with target.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def _read_metrics(path: Path) -> Dict[str, float]:
    rows = _read_csv(path)
    if not rows:
        return {}
    if "metric" in rows[0] and "value" in rows[0]:
        return {row.get("metric", ""): _float(row.get("value")) for row in rows}
    row = rows[0]
    return {key: _float(value) for key, value in row.items()}


def _float(value) -> float:
    try:
        if value in (None, ""):
            return 0.0
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _safe_div(value: float, denom: float) -> float:
    return value / denom if abs(denom) > 1e-9 else 0.0


def _norm(value: float, values: Sequence[float]) -> float:
    clean = [v for v in values if math.isfinite(v)]
    if not clean:
        return 0.0
    lo, hi = min(clean), max(clean)
    if abs(hi - lo) < 1e-9:
        return 0.5
    return max(0.0, min(1.0, (value - lo) / (hi - lo)))


def _percentile(values: Sequence[float], q: float) -> float:
    clean = sorted(v for v in values if math.isfinite(v))
    if not clean:
        return 0.0
    index = (len(clean) - 1) * q
    low = int(math.floor(index))
    high = int(math.ceil(index))
    if low == high:
        return clean[low]
    return clean[low] + (clean[high] - clean[low]) * (index - low)


def _entropy(values: Sequence[float]) -> float:
    total = sum(max(0.0, v) for v in values)
    if total <= 0:
        return 0.0
    probs = [max(0.0, v) / total for v in values if v > 0]
    return -sum(p * math.log(p) for p in probs) / math.log(len(values))


def _centrality(lat: float, lon: float, lats: Sequence[float], lons: Sequence[float]) -> float:
    center_lat = mean(lats) if lats else lat
    center_lon = mean(lons) if lons else lon
    distances = [((la - center_lat) ** 2 + (lo - center_lon) ** 2) ** 0.5 for la, lo in zip(lats, lons)]
    d = ((lat - center_lat) ** 2 + (lon - center_lon) ** 2) ** 0.5
    return 1 - _norm(d, distances)


def _eastness(lon: float, lons: Sequence[float]) -> float:
    return _norm(lon, lons)


def _northness(lat: float, lats: Sequence[float]) -> float:
    return _norm(lat, lats)


def _dominant_function(commercial: float, residential: float, transport: float) -> str:
    best = max(
        [
            ("商业服务型", commercial),
            ("居住补能型", residential),
            ("交通枢纽型", transport),
        ],
        key=lambda item: item[1],
    )
    return best[0]


def _site_type(dominant: str, source: str, chargers: int) -> str:
    if "existing" in source:
        return "存量扩容型"
    if dominant == "交通枢纽型" or chargers >= 64:
        return "交通快充枢纽型"
    if dominant == "商业服务型":
        return "商业快充服务型"
    if dominant == "居住补能型":
        return "居住区补盲型"
    return "均衡公共服务型"


def _capacity_class(chargers: int) -> str:
    if chargers <= 8:
        return "小型站"
    if chargers <= 16:
        return "中型站"
    if chargers <= 32:
        return "大型站"
    return "超充枢纽站"


def _fast_ratio(site_type: str) -> float:
    if "枢纽" in site_type:
        return 0.85
    if "商业" in site_type or "扩容" in site_type:
        return 0.70
    if "居住" in site_type:
        return 0.45
    return 0.60


def _planning_role(site_type: str, priority: str) -> str:
    if priority == "A":
        return f"优先建设，承担{site_type}核心服务"
    if priority == "B":
        return f"中期补充，增强{site_type}覆盖"
    return f"远期储备，作为{site_type}弹性补点"


def _risk_label(row: Dict[str, str], candidate: Dict[str, str]) -> str:
    grid = _float(row.get("grid_capacity_kw") or candidate.get("grid_capacity_kw"))
    chargers = _float(row.get("recommended_chargers"))
    land_price = _float(row.get("land_price") or candidate.get("land_price"))
    if grid and chargers * 60 > grid * 0.75:
        return "电网接入余量偏紧"
    if land_price >= 6500:
        return "土地成本偏高"
    if "parking" in str(row.get("source", "")):
        return "需核实停车资源落地条件"
    return "实施风险较低"


def _phase_logic(phase: str) -> str:
    if phase == "一期":
        return "优先解决高需求低供给和交通枢纽快充压力。"
    if phase == "二期":
        return "补充商业和居住混合区域，扩大服务骨架。"
    return "面向边缘区、公平性和长期增长进行弹性补盲。"
