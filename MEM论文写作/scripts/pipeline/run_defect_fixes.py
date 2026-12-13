"""Quantify each source defect's effect on the main result, in isolation.

Original source under ../../src is NOT modified. Each variant monkeypatches the
relevant class methods in-process, runs the real-data pipeline to a fresh output
directory, and records summary/best-plan metrics. A final JSON + Markdown table
compares every variant against the archived (faithful rerun) baseline.

Variants:
  baseline        : faithful rerun (already produced; re-recorded here)
  fix_capacity    : weekly/daily unit fix in optimizer (demand/7 vs daily kWh)
  fix_backtest_h  : backtest horizon 168 instead of min(24,...)
  fix_both        : both fixes combined
"""
from __future__ import annotations
import copy
import csv
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))

from urbanev_stwma import optimizer as opt_mod        # noqa: E402
from urbanev_stwma import forecasting as fc_mod       # noqa: E402
from urbanev_stwma.pipeline import PipelineConfig, run_pipeline  # noqa: E402
from urbanev_stwma.config import (CandidateConfig, EvaluationConfig,  # noqa: E402
                                  ForecastConfig, WMAConfig)

DATA = r"data/UrbanEVDataset"
OUTBASE = ROOT / "runs" / "defect-fixes-20261123"
ARCHIVE = ROOT / "outputs_full_system"

# 容量换算天数须与 ForecastConfig 的预测小时数对应；该缺陷试验固定为 7 天。
DAYS_PER_HORIZON = 7   # forecast horizon 168h == 7 days


# ---- Defect 1: capacity week/day unit fix ---------------------------------
def make_fixed_evaluate():
    WMAOptimizer = opt_mod.WMAOptimizer
    CandidateConfig_cls = __import__("urbanev_stwma.config", fromlist=["CandidateConfig"])

    def evaluate(self, bits):
        CandidateConfig = self.candidate_config
        selected = [site for site, bit in zip(self.candidates, bits) if bit]
        chargers = {site.site_id: self._charger_count(site) for site in selected}
        total_cost = sum(site.build_cost + site.operation_cost for site in selected)
        total_demand_weekly = sum(self.forecast_zone_total) or 1.0
        total_demand_daily = total_demand_weekly / DAYS_PER_HORIZON
        covered_daily = 0.0
        weighted_distance = 0.0
        for zone in self.dataset.zones:
            demand_daily = self.forecast_zone_total[zone.zone_id] / DAYS_PER_HORIZON
            nearby_capacity = 0.0
            nearest_distance = 99.0
            for site in selected:
                dist = opt_mod.haversine_km(zone.lat, zone.lon, site.lat, site.lon)
                if dist <= self.config.coverage_radius_km:
                    decay = max(0.0, 1 - dist / self.config.coverage_radius_km)
                    nearby_capacity += chargers[site.site_id] * CandidateConfig.charger_daily_capacity_kwh * decay
                    nearest_distance = min(nearest_distance, dist)
            zone_covered = min(demand_daily, nearby_capacity)
            covered_daily += zone_covered
            weighted_distance += demand_daily * (
                nearest_distance if nearest_distance < 99
                else self.config.coverage_radius_km * 2
            )
        grid_violation = self._grid_violation(selected, chargers)
        budget_violation = max(0.0, total_cost - self.config.budget)
        coverage = covered_daily / total_demand_daily
        avg_distance = weighted_distance / total_demand_daily
        penalty = (budget_violation / max(1.0, self.config.budget)
                   + grid_violation / 10_000)
        return opt_mod.Plan(
            selected_site_ids=[site.site_id for site in selected],
            chargers=chargers,
            total_cost=round(total_cost, 2),
            demand_coverage=round(max(0.0, min(1.0, coverage - penalty)), 5),
            average_service_distance_km=round(avg_distance + penalty * 20, 5),
            grid_violation_kw=round(grid_violation, 3),
            budget_violation=round(budget_violation, 2),
            metadata={"selected_count": float(len(selected))},
        )
    return evaluate


def make_fixed_charger_count():
    def _charger_count(self, site):
        daily_demand = site.nearby_demand / DAYS_PER_HORIZON
        demand_based = max(4, int(daily_demand / max(1, self.candidate_config.charger_daily_capacity_kwh)))
        return max(4, min(site.max_chargers, demand_based))
    return _charger_count


# ---- Defect 6: backtest horizon fix ---------------------------------------
def make_fixed_backtest(orig_backtest):
    def backtest(self, dataset, graph, horizon=24):
        # ignore the caller-supplied 24h; use the configured forecast horizon
        return orig_backtest(self, dataset, graph, horizon=self.config.horizon)
    return backtest


# ---- runner ---------------------------------------------------------------
def run_variant(name, patches):
    # save originals
    saved = {}
    for target, attr, new in patches:
        saved[(target, attr)] = getattr(target, attr)
        setattr(target, attr, new)
    try:
        out = OUTBASE / name / "outputs_full_system"
        out.mkdir(parents=True, exist_ok=True)
        res = run_pipeline(PipelineConfig(
            data_dir=DATA,
            output_dir=str(out),
            random_seed=42,
            # 此旧原型对照配置覆盖了预测跨度、搜索次数、预算与种子；比较各补丁时要保持这些配置一致。
            forecast=ForecastConfig(horizon=168),
            candidate=CandidateConfig(),
            wma=WMAConfig(population_size=36, iterations=45, budget=85_000_000, random_seed=42),
            evaluation=EvaluationConfig(),
        ))
        summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    finally:
        for (target, attr), old in saved.items():
            setattr(target, attr, old)
    return summary


def best(summary):
    b = summary.get("best_plan") or {}
    return {
        "sites": b.get("selected_sites"),
        "cost": b.get("total_cost"),
        "coverage": b.get("demand_coverage"),
        "distance": b.get("average_service_distance_km"),
        "topsis": b.get("topsis_score"),
        "site_ids": b.get("selected_site_ids"),
    }


def chargers_sum(outdir):
    p = Path(outdir) / "recommended_sites.csv"
    if not p.exists():
        return None
    rows = list(csv.DictReader(open(p, encoding="utf-8-sig", newline="")))
    return sum(float(r["recommended_chargers"]) for r in rows)


def main():
    OUTBASE.mkdir(parents=True, exist_ok=True)
    results = {}

    # baseline: faithful (no patches)
    results["baseline"] = run_variant("baseline", [])

    orig_backtest = fc_mod.STGATBiGRUForecaster.backtest
    # 逐项补丁试验：容量单位修正、回测跨度修正及合用；不要把两种效果混为一个参数。
    variants = {
        "fix_capacity": [
            (opt_mod.WMAOptimizer, "evaluate", make_fixed_evaluate()),
            (opt_mod.WMAOptimizer, "_charger_count", make_fixed_charger_count()),
        ],
        "fix_backtest_h": [
            (fc_mod.STGATBiGRUForecaster, "backtest", make_fixed_backtest(orig_backtest)),
        ],
    }
    variants["fix_both"] = variants["fix_capacity"] + variants["fix_backtest_h"]

    for name, patches in variants.items():
        results[name] = run_variant(name, patches)

    # build comparison table
    archive_summary = json.loads((ARCHIVE / "summary.json").read_text(encoding="utf-8"))
    rows = []
    keys = ["baseline", "fix_capacity", "fix_backtest_h", "fix_both"]
    headers = ["metric", "archive", "baseline", "fix_capacity", "fix_backtest_h", "fix_both"]
    fm = archive_summary.get("forecast_metrics") or {}
    metric_keys = ["MAE", "RMSE", "MAPE", "R2", "Peak-MAE"]
    data = {}
    for k in keys:
        s = results[k]
        data[k] = {
            "MAE": (s.get("forecast_metrics") or {}).get("MAE"),
            "RMSE": (s.get("forecast_metrics") or {}).get("RMSE"),
            "MAPE": (s.get("forecast_metrics") or {}).get("MAPE"),
            "R2": (s.get("forecast_metrics") or {}).get("R2"),
            "Peak-MAE": (s.get("forecast_metrics") or {}).get("Peak-MAE"),
            "coverage": best(s)["coverage"],
            "distance": best(s)["distance"],
            "topsis": best(s)["topsis"],
            "cost": best(s)["cost"],
            "sites": best(s)["sites"],
            "chargers": chargers_sum(OUTBASE / k / "outputs_full_system"),
            "site_ids": best(s)["site_ids"],
        }
    data["archive"] = {
        "MAE": fm.get("MAE"), "RMSE": fm.get("RMSE"), "MAPE": fm.get("MAPE"),
        "R2": fm.get("R2"), "Peak-MAE": fm.get("Peak-MAE"),
        "coverage": best(archive_summary)["coverage"],
        "distance": best(archive_summary)["distance"],
        "topsis": best(archive_summary)["topsis"],
        "cost": best(archive_summary)["cost"],
        "sites": best(archive_summary)["sites"],
        "chargers": chargers_sum(ARCHIVE),
        "site_ids": best(archive_summary)["site_ids"],
    }

    out_rows = []
    for metric in ["MAE", "RMSE", "MAPE", "R2", "Peak-MAE",
                   "coverage", "distance", "topsis", "cost", "sites", "chargers"]:
        row = {"metric": metric}
        for col in ["archive", "baseline", "fix_capacity", "fix_backtest_h", "fix_both"]:
            row[col] = data[col].get(metric)
        out_rows.append(row)

    # deltas vs baseline
    delta_rows = []
    for metric in ["coverage", "distance", "topsis", "chargers", "MAE", "RMSE", "Peak-MAE"]:
        b = data["baseline"].get(metric)
        row = {"metric": metric, "baseline": b}
        for v in ["fix_capacity", "fix_backtest_h", "fix_both"]:
            val = data[v].get(metric)
            try:
                row[v] = round(float(val) - float(b), 6) if val is not None and b is not None else None
            except Exception:
                row[v] = None
        delta_rows.append(row)

    payload = {"data": data, "table": out_rows, "delta_vs_baseline": delta_rows}
    (OUTBASE / "comparison.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # markdown
    lines = ["# 缺陷修复影响量化（主结果）", "",
             f"数据：{DATA}", f"基线=忠实重跑（与归档逐位一致）；原源码未修改，变体通过进程内 monkeypatch 隔离。", ""]
    lines.append("## 各变体主指标")
    lines.append("| 指标 | 归档 | 基线(重跑) | +修复容量 | +修复回测窗口 | +两者 |")
    lines.append("|---|---|---|---|---|---|")
    for r in out_rows:
        lines.append("| " + " | ".join(str(r[c]) for c in headers) + " |")
    lines.append("")
    lines.append("## 相对基线的变化量")
    lines.append("| 指标 | 基线 | +修复容量 | +修复回测窗口 | +两者 |")
    lines.append("|---|---|---|---|---|")
    for r in delta_rows:
        lines.append(f"| {r['metric']} | {r['baseline']} | {r['fix_capacity']} | {r['fix_backtest_h']} | {r['fix_both']} |")
    lines.append("")
    lines.append("## 最优方案站点集合是否变化")
    base_ids = data["baseline"]["site_ids"]
    for v in ["fix_capacity", "fix_backtest_h", "fix_both"]:
        same = data[v]["site_ids"] == base_ids
        lines.append(f"- {v}: site_ids 与基线相同={same}")
    (OUTBASE / "comparison.md").write_text("\n".join(lines), encoding="utf-8")
    print("DONE")


if __name__ == "__main__":
    main()
