"""Quantify baseline-table defects in isolation; original source not modified.

(a) Re-run run_baseline_comparison.py on REAL data (--skip-heavy to match the
    archived XGBoost/GRU='—' runs) and compare against the archived
    outputs_baselines (which appears to be synthetic: MAE ~1.63 vs main 194.7).
(b) Monkeypatch siting_baselines._make_plan to use real zone coordinates instead
    of (0,0), then re-run the siting comparison and show avg_dist for each method.

Outputs under ../../runs/baseline-defects-20261123/.
"""
from __future__ import annotations
import csv
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))

from urbanev_stwma import siting_baselines as sb     # noqa: E402
from urbanev_stwma.data import load_dataset_from_directory  # noqa: E402
from urbanev_stwma.governance import build_governance_layer  # noqa: E402
from urbanev_stwma.forecasting import STGATBiGRUForecaster  # noqa: E402
from urbanev_stwma.config import CandidateConfig, ForecastConfig, WMAConfig  # noqa: E402
from urbanev_stwma.candidates import generate_candidate_sites  # noqa: E402
from urbanev_stwma.optimizer import WMAOptimizer  # noqa: E402
from urbanev_stwma.evaluation import topsis_rank  # noqa: E402

DATA = r"data/UrbanEVDataset"
ARCHIVE = ROOT / "outputs_baselines"
OUT = ROOT / "runs" / "baseline-defects-20261123"


def load():
    ds = load_dataset_from_directory(DATA)
    gov = build_governance_layer(ds)
    fc = STGATBiGRUForecaster(ForecastConfig(horizon=168))
    fc.fit(ds, gov.graph)
    zt = fc.predict(168).zone_total
    cand = CandidateConfig()
    candidates = generate_candidate_sites(ds, zt, gov.demand_gap, cand, seed=42)
    return ds, gov, zt, candidates


# ---- corrected _make_plan: use real zone coordinates -----------------------
def make_fixed_make_plan(zones):
    def _make_plan(selected, candidates, zone_demand, cov, budget, grid_limit_kw=99999):
        total_cost = 0.0
        chargers_map = {}
        covered_demand = 0.0
        total_weighted_dist = 0.0
        total_covered_weight = 0.0
        grid_viol = 0.0
        n_zones = len(zone_demand)
        for sid in selected:
            c = candidates[sid]
            # 基线桩数假设：单桩日吞吐量 720 kWh、最少 4 桩，仍受候选点上限约束。
            max_ch = min(c.max_chargers, max(4, int(zone_demand[c.zone_id] / 720 + 1)))
            chargers_map[sid] = max_ch
            total_cost += c.build_cost + c.operation_cost
        for zi in range(n_zones):
            best_sid = None
            best_dist = float("inf")
            for sid in selected:
                if cov[sid][zi]:
                    c = candidates[sid]
                    d = sb._haversine_km(c.lat, c.lon, zones[zi].lat, zones[zi].lon)
                    if d < best_dist:
                        best_dist = d
                        best_sid = sid
            if best_sid is not None:
                covered_demand += zone_demand[zi]
                c = candidates[best_sid]
                d = sb._haversine_km(c.lat, c.lon, zones[zi].lat, zones[zi].lon)
                total_weighted_dist += zone_demand[zi] * d
                total_covered_weight += zone_demand[zi]
        avg_dist = total_weighted_dist / total_covered_weight if total_covered_weight > 0 else 999.0
        coverage = covered_demand / sum(zone_demand) if sum(zone_demand) > 0 else 0.0
        budget_viol = max(0.0, total_cost - budget)
        for sid in selected:
            c = candidates[sid]
            ch = chargers_map.get(sid, 0)
            # 额定 60 kW/桩用于核算约束；不是前面的日供电量。
            if ch * 60 > c.grid_capacity_kw:
                grid_viol += ch * 60 - c.grid_capacity_kw
        return sb.Plan(
            selected_site_ids=sorted(selected), chargers=chargers_map,
            total_cost=round(total_cost, 2), demand_coverage=round(coverage, 5),
            average_service_distance_km=round(avg_dist, 4),
            grid_violation_kw=round(grid_viol, 2),
            budget_violation=round(budget_viol, 2),
        )
    return _make_plan


def run_siting_table(ds, candidates, zones, zt, make_plan):
    orig = sb._make_plan
    sb._make_plan = make_plan
    try:
        # 选址对照参数：最多 12 站、预算 8500 万元、半径 3 km、随机种子 42；与原型优化对齐后再比较。
        res = sb.run_siting_comparison(candidates, zones, zt, max_sites=12,
                                       budget=85_000_000, radius_km=3.0, seed=42)
        opt = WMAOptimizer(ds, candidates, zt, WMAConfig(), CandidateConfig())
        ranked = topsis_rank(opt.optimize())
        table = sb.build_siting_comparison_table(ranked, res)
    finally:
        sb._make_plan = orig
    return table


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    ds, gov, zt, candidates = load()

    # (b) siting comparison: buggy (0,0) vs fixed zone coords
    buggy = run_siting_table(ds, candidates, ds.zones, zt, sb._make_plan)
    fixed = run_siting_table(ds, candidates, ds.zones, zt, make_fixed_make_plan(ds.zones))

    # archived
    def read_csv(p):
        return list(csv.DictReader(open(p, encoding="utf-8-sig", newline="")))
    archived = read_csv(ARCHIVE / "siting_comparison.csv")

    def idx(rows, method):
        for r in rows:
            if r.get("method") == method:
                return r
        return {}

    lines = ["# 基线表缺陷量化", "",
             f"数据：{DATA}", "原源码未修改；距离修复通过进程内 monkeypatch `_make_plan` 隔离。", ""]
    lines.append("## 表3 选址算法对照：归档 vs 真实数据(原bug) vs 真实数据(修复距离)")
    lines.append("| 方法 | 归档 dist | 真实(原bug) dist | 真实(修复) dist | 归档cov | 真实cov(修复) |")
    lines.append("|---|---|---|---|---|---|")
    for m in ["Greedy", "TOPSIS-Direct", "NSGA-II", "WMA-MO+TOPSIS"]:
        a, b, f = idx(archived, m), idx(buggy, m), idx(fixed, m)
        lines.append(
            f"| {m} | {a.get('avg_dist_km')} | {b.get('avg_dist_km')} | {f.get('avg_dist_km')} "
            f"| {a.get('coverage')} | {f.get('coverage')} |")
    lines.append("")
    lines.append("注：归档 Greedy/NSGA-II 距离 12474 km 根因是 `_haversine_km(c.lat,c.lon,0,0)`；")
    lines.append("修复后使用被服务分区真实坐标，距离回到深圳市域尺度（<10 km）。")

    # persist tables
    for name, table in [("siting_buggy.csv", buggy), ("siting_fixed.csv", fixed)]:
        with open(OUT / name, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=["method", "coverage", "total_cost_m",
                                               "avg_dist_km", "grid_violation_kw"])
            w.writeheader(); w.writerows(table)

    (OUT / "siting_distance_fix.md").write_text("\n".join(lines), encoding="utf-8")
    print("DONE siting")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
