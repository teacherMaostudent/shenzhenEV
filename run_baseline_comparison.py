#!/usr/bin/env python
"""Run prediction and siting baseline comparisons and produce the three core tables.

Usage:
    python run_baseline_comparison.py [--data-dir PATH] [--output-dir DIR]

Outputs:
    outputs_baselines/prediction_comparison.csv       # Table 1
    outputs_baselines/prediction_ablation.csv          # Table 2a
    outputs_baselines/prediction_to_siting.csv         # Table 2b
    outputs_baselines/siting_comparison.csv            # Table 3
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
import time
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(_SCRIPT_DIR))

from src.urbanev_stwma.baselines import (
    GRUForecaster,
    HistoricalAverage,
    StandaloneSTGNN,
    WMAForecaster,
    XGBoostForecaster,
    backtest_forecaster,
    regression_metrics,
)
from src.urbanev_stwma.config import ForecastConfig
from src.urbanev_stwma.data import UrbanEVDataset, generate_synthetic_dataset, load_dataset_from_directory
from src.urbanev_stwma.forecasting import STGATBiGRUForecaster
from src.urbanev_stwma.governance import build_governance_layer
from src.urbanev_stwma.siting_baselines import build_siting_comparison_table, run_siting_comparison
from src.urbanev_stwma.candidates import generate_candidate_sites
from src.urbanev_stwma.config import CandidateConfig, WMAConfig
from src.urbanev_stwma.optimizer import WMAOptimizer
from src.urbanev_stwma.evaluation import topsis_rank


def main() -> None:
    parser = argparse.ArgumentParser(description="Baseline comparison runner")
    parser.add_argument("--data-dir", default=None, help="UrbanEV data directory")
    parser.add_argument("--output-dir", default="outputs_baselines", help="Output directory")
    parser.add_argument("--zones", type=int, default=275, help="Zones for synthetic data")
    parser.add_argument("--days", type=int, default=60, help="Days of synthetic data")
    parser.add_argument("--horizon", type=int, default=168, help="Forecast horizon")
    parser.add_argument("--withhold", type=int, default=24, help="Hours to withhold for backtest")
    parser.add_argument("--skip-heavy", action="store_true", help="Skip XGBoost and GRU (faster)")
    args = parser.parse_args()

    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)

    # ── Load or generate dataset ───────────────────────────────────────
    print("Loading dataset...")
    if args.data_dir:
        path = Path(args.data_dir)
        if path.exists():
            dataset = load_dataset_from_directory(path)
        else:
            dataset = generate_synthetic_dataset(zone_count=args.zones, days=args.days)
    else:
        dataset = generate_synthetic_dataset(zone_count=args.zones, days=args.days)
    print(f"  {len(dataset.zones)} zones, {len(dataset.times)} time steps, {len(dataset.stations)} stations")

    # Split: train on all but last withhold_hours
    withhold = min(args.withhold, len(dataset.demand) // 4)
    train_demand = dataset.demand[:-withhold]
    test_demand = dataset.demand[-withhold:]

    # ── Build governance graph (for ST-GNN family) ────────────────────
    governed = build_governance_layer(dataset)
    graph = governed.graph

    # ── TABLE 1: Prediction Model Comparison ───────────────────────────
    print("\n=== TABLE 1: Prediction Model Comparison ===")
    table1: list[dict] = []

    # 1. Historical Average
    print("  Historical Average...")
    t0 = time.time()
    ha = HistoricalAverage()
    ha.fit(dataset)
    ha_pred = ha.predict(withhold)
    ha_metrics = regression_metrics(test_demand, ha_pred.demand_hat)
    ha_metrics["Model"] = "Historical Average"
    ha_metrics["Time_s"] = round(time.time() - t0, 1)
    table1.append(ha_metrics)
    print(f"    MAE={ha_metrics['MAE']}, Time={ha_metrics['Time_s']}s")

    # 2. WMA-24h
    print("  WMA-24h...")
    t0 = time.time()
    wma = WMAForecaster(window=24)
    wma.fit(dataset)
    wma_pred = wma.predict(withhold)
    wma_metrics = regression_metrics(test_demand, wma_pred.demand_hat)
    wma_metrics["Model"] = "WMA-24h"
    wma_metrics["Time_s"] = round(time.time() - t0, 1)
    table1.append(wma_metrics)
    print(f"    MAE={wma_metrics['MAE']}, Time={wma_metrics['Time_s']}s")

    # 3. Standalone ST-GNN
    print("  ST-GNN (standalone)...")
    t0 = time.time()
    sgnn = StandaloneSTGNN(ForecastConfig(horizon=args.horizon))
    sgnn.fit(dataset, graph)
    sgnn_pred = sgnn.predict(withhold)
    sgnn_metrics = regression_metrics(test_demand, sgnn_pred.demand_hat)
    sgnn_metrics["Model"] = "ST-GNN"
    sgnn_metrics["Time_s"] = round(time.time() - t0, 1)
    table1.append(sgnn_metrics)
    print(f"    MAE={sgnn_metrics['MAE']}, Time={sgnn_metrics['Time_s']}s")

    # 4. XGBoost
    if not args.skip_heavy:
        print("  XGBoost...")
        t0 = time.time()
        xgb = XGBoostForecaster(lookback=168)
        xgb.fit(dataset)
        xgb_pred = xgb.predict(withhold)
        xgb_metrics = regression_metrics(test_demand, xgb_pred.demand_hat)
        xgb_metrics["Model"] = "XGBoost"
        xgb_metrics["Time_s"] = round(time.time() - t0, 1)
        table1.append(xgb_metrics)
        print(f"    MAE={xgb_metrics['MAE']}, Time={xgb_metrics['Time_s']}s")
    else:
        table1.append({"Model": "XGBoost", "MAE": "—", "RMSE": "—", "MAPE": "—", "R2": "—", "Peak-MAE": "—", "Time_s": "—"})

    # 5. GRU
    if not args.skip_heavy:
        print("  GRU...")
        t0 = time.time()
        gru = GRUForecaster(lookback=168, hidden_dim=32, epochs=30)
        gru.fit(dataset)
        gru_pred = gru.predict(withhold)
        gru_metrics = regression_metrics(test_demand, gru_pred.demand_hat)
        gru_metrics["Model"] = "GRU"
        gru_metrics["Time_s"] = round(time.time() - t0, 1)
        table1.append(gru_metrics)
        print(f"    MAE={gru_metrics['MAE']}, Time={gru_metrics['Time_s']}s")
    else:
        table1.append({"Model": "GRU", "MAE": "—", "RMSE": "—", "MAPE": "—", "R2": "—", "Peak-MAE": "—", "Time_s": "—"})

    # 6. ST-GNN+WMA (main model) — full pipeline forecast
    print("  ST-GNN+WMA (main model)...")
    t0 = time.time()
    forecaster = STGATBiGRUForecaster(ForecastConfig(horizon=args.horizon))
    forecaster.fit(dataset, graph)
    fwma_forecast = forecaster.predict(withhold)
    fwma_metrics = regression_metrics(test_demand, fwma_forecast.demand_hat)
    fwma_metrics["Model"] = "ST-GNN+WMA"
    fwma_metrics["Time_s"] = round(time.time() - t0, 1)
    table1.append(fwma_metrics)
    print(f"    MAE={fwma_metrics['MAE']}, Time={fwma_metrics['Time_s']}s")

    # Write Table 1
    t1_path = out / "prediction_comparison.csv"
    _write_table(t1_path, table1, ["Model", "MAE", "RMSE", "MAPE", "R2", "Peak-MAE", "Time_s"])
    print(f"\n  → {t1_path}")

    # ── TABLE 2a: Prediction Ablation (graph types) ────────────────────
    print("\n=== TABLE 2a: Graph Ablation ===")
    table2a: list[dict] = []

    # No-graph: use identity matrix
    n = len(dataset.zones)
    identity_graph = [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]
    for i in range(n):
        identity_graph[i] = [v / sum(identity_graph[i]) for v in identity_graph[i]]

    sgnn_no_graph = StandaloneSTGNN(ForecastConfig(horizon=args.horizon))
    sgnn_no_graph.fit(dataset, identity_graph)
    pred_no_graph = sgnn_no_graph.predict(withhold)
    m_no_graph = regression_metrics(test_demand, pred_no_graph.demand_hat)
    m_no_graph["Graph"] = "No Graph (Identity)"
    table2a.append(m_no_graph)
    print(f"  No Graph: MAE={m_no_graph['MAE']}")

    # Distance-only: adjacency = 0, distance decay = 1
    dist_only = [[0.0 for _ in range(n)] for _ in range(n)]
    if dataset.distance_km:
        for i in range(n):
            for j in range(n):
                d = dataset.distance_km[i][j] if i != j else 0.0
                dist_only[i][j] = math.exp(-d / 5.0) if d > 0 else 0.0
        for i in range(n):
            s = sum(dist_only[i])
            if s > 0:
                dist_only[i] = [v / s for v in dist_only[i]]

    sgnn_dist = StandaloneSTGNN(ForecastConfig(horizon=args.horizon))
    sgnn_dist.fit(dataset, dist_only)
    pred_dist = sgnn_dist.predict(withhold)
    m_dist = regression_metrics(test_demand, pred_dist.demand_hat)
    m_dist["Graph"] = "Distance Only"
    table2a.append(m_dist)
    print(f"  Distance Only: MAE={m_dist['MAE']}")

    # Multi-view (full graph)
    m_full = dict(sgnn_metrics)
    m_full["Graph"] = "Multi-View (Full)"
    table2a.append(m_full)
    print(f"  Multi-View: MAE={m_full['MAE']}")

    t2a_path = out / "prediction_ablation.csv"
    _write_table(t2a_path, table2a, ["Graph", "MAE", "RMSE", "MAPE", "R2", "Peak-MAE"])
    print(f"\n  → {t2a_path}")

    # ── TABLE 2b: Prediction → Siting impact ──────────────────────────
    print("\n=== TABLE 2b: Prediction → Siting Impact ===")
    table2b: list[dict] = []

    # Generate candidates and run WMA+TOPSIS with each prediction input
    forecast_config_full = ForecastConfig(horizon=args.horizon)
    forecaster_full = STGATBiGRUForecaster(forecast_config_full)
    forecaster_full.fit(dataset, graph)
    forecast_full = forecaster_full.predict(args.horizon)
    zone_total_full = forecast_full.zone_total

    # Use full ST-GNN+WMA forecast for candidates
    candidate_cfg = CandidateConfig()
    candidates = generate_candidate_sites(
        dataset, zone_total_full, governed.demand_gap, candidate_cfg, seed=42,
    )
    print(f"  Generated {len(candidates)} candidate sites")

    demand_sources = {
        "Historical Avg": ha.predict(args.horizon).zone_total if ha._table else zone_total_full,
        "WMA-24h": wma.predict(args.horizon).zone_total,
        "ST-GNN": sgnn.predict(args.horizon).zone_total,
        "ST-GNN+WMA": zone_total_full,
    }
    if not args.skip_heavy:
        demand_sources["XGBoost"] = xgb.predict(args.horizon).zone_total if xgb._has_xgboost else zone_total_full
        demand_sources["GRU"] = gru.predict(args.horizon).zone_total if gru._params else zone_total_full

    wma_cfg = WMAConfig()
    for label, zt in demand_sources.items():
        optimizer = WMAOptimizer(dataset, candidates, zt, wma_cfg, candidate_cfg)
        pareto = optimizer.optimize()
        ranked = topsis_rank(pareto)
        if ranked:
            best = ranked[0].plan
            table2b.append({
                "Demand Source": label,
                "Coverage": round(best.demand_coverage, 4),
                "Cost_M": round(best.total_cost / 1_000_000, 2),
                "Avg_Dist_km": round(best.average_service_distance_km, 4),
                "Sites": len(best.selected_site_ids),
                "TOPSIS": ranked[0].topsis_score,
            })
            print(f"  {label}: coverage={best.demand_coverage:.2%}, cost={best.total_cost/1e6:.1f}M, TOPSIS={ranked[0].topsis_score}")

    t2b_path = out / "prediction_to_siting.csv"
    _write_table(t2b_path, table2b, ["Demand Source", "Coverage", "Cost_M", "Avg_Dist_km", "Sites", "TOPSIS"])
    print(f"\n  → {t2b_path}")

    # ── TABLE 3: Siting Algorithm Comparison ───────────────────────────
    print("\n=== TABLE 3: Siting Algorithm Comparison ===")
    siting_results = run_siting_comparison(
        candidates, dataset.zones, zone_total_full,
        max_sites=12, budget=wma_cfg.budget, radius_km=wma_cfg.coverage_radius_km,
    )

    # Get WMA-TOPSIS result for comparison
    optimizer = WMAOptimizer(dataset, candidates, zone_total_full, wma_cfg, candidate_cfg)
    pareto = optimizer.optimize()
    wma_ranked = topsis_rank(pareto)

    table3 = build_siting_comparison_table(wma_ranked, siting_results)
    t3_path = out / "siting_comparison.csv"
    _write_table(t3_path, table3, ["method", "coverage", "total_cost_m", "avg_dist_km", "grid_violation_kw"])
    print(f"\n  → {t3_path}")

    # ── Summary ─────────────────────────────────────────────────────────
    print(f"\n=== Done ===")
    print(f"Outputs written to {out}/")
    for f in sorted(out.glob("*.csv")):
        print(f"  {f.name}")


def _write_table(path: Path, rows: list[dict], fieldnames: list[str]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    main()
