"""Leak-free real-data baseline comparison.

Fixes two defects in run_baseline_comparison.py without touching original source:
  1. Data leakage: every fit() received the FULL dataset despite a train/test split.
     Here each model fits only the train slice, and the graph is built on train only.
  2. HistoricalAverage.predict used a fixed start (2022-11-01) instead of the test
     start; here start_time = first withheld timestamp.

Outputs under ../../runs/baseline-defects-20261123/realdata_noleak/.
Original source files are not modified.
"""
from __future__ import annotations
import csv
import sys
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))

from urbanev_stwma.baselines import (          # noqa: E402
    HistoricalAverage, StandaloneSTGNN, WMAForecaster, regression_metrics,
)
from urbanev_stwma.config import ForecastConfig  # noqa: E402
from urbanev_stwma.data import (UrbanEVDataset, load_dataset_from_directory)  # noqa: E402
from urbanev_stwma.forecasting import STGATBiGRUForecaster  # noqa: E402
from urbanev_stwma.governance import build_governance_layer  # noqa: E402

DATA = r"data/UrbanEVDataset"
OUT = ROOT / "runs" / "baseline-defects-20261123" / "realdata_noleak"
WITHHOLD = 24   # match archived baseline default scope (24h held-out)


def slice_dataset(ds, end_idx):
    return UrbanEVDataset(
        times=ds.times[:end_idx],
        zones=ds.zones,
        demand=ds.demand[:end_idx],
        stations=ds.stations,
        constraints=ds.constraints,
        adjacency=ds.adjacency,
        distance_km=ds.distance_km,
    )


def write(path, rows, fields):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader(); w.writerows(rows)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    ds = load_dataset_from_directory(DATA)
    n = len(ds.demand)
    # 测试长度取 WITHHOLD 和数据总长四分之一的较小者；训练、构图不得使用留出段。
    withhold = min(WITHHOLD, n // 4)
    train = slice_dataset(ds, n - withhold)
    test_demand = ds.demand[-withhold:]
    test_start = ds.times[-withhold]

    gov = build_governance_layer(train)        # graph on TRAIN only
    graph = gov.graph
    table1 = []

    # Historical Average — fit on train, predict from test_start
    ha = HistoricalAverage(); ha.fit(train)
    ha_pred = ha.predict(withhold, start_time=test_start).demand_hat
    m = regression_metrics(test_demand, ha_pred); m["Model"] = "Historical Average"
    table1.append(m)

    # WMA-24h — fit on train
    # WMA 基线窗口以小时计；改 window 后请同步表中的模型名称。
    wma = WMAForecaster(window=24); wma.fit(train)
    wma_pred = wma.predict(withhold).demand_hat
    m = regression_metrics(test_demand, wma_pred); m["Model"] = "WMA-24h"
    table1.append(m)

    # Standalone ST-GNN — fit on train, graph from train
    sgnn = StandaloneSTGNN(ForecastConfig(horizon=168)); sgnn.fit(train, graph)
    sgnn_pred = sgnn.predict(withhold).demand_hat
    m = regression_metrics(test_demand, sgnn_pred); m["Model"] = "ST-GNN"
    table1.append(m)

    # ST-GNN+WMA (main) — fit on train
    fc = STGATBiGRUForecaster(ForecastConfig(horizon=168)); fc.fit(train, graph)
    fwma_pred = fc.predict(withhold).demand_hat
    m = regression_metrics(test_demand, fwma_pred); m["Model"] = "ST-GNN+WMA"
    table1.append(m)

    write(OUT / "prediction_comparison.csv", table1,
          ["Model", "MAE", "RMSE", "MAPE", "R2", "Peak-MAE"])

    # Table 2a graph ablation — all on train graph variants, evaluated on test
    nz = len(ds.zones)
    identity = [[1.0 if i == j else 0.0 for j in range(nz)] for i in range(nz)]
    table2a = []
    for name, g in [("No Graph (Identity)", identity), ("Multi-View (Train)", graph)]:
        s = StandaloneSTGNN(ForecastConfig(horizon=168)); s.fit(train, g)
        pred = s.predict(withhold).demand_hat
        m = regression_metrics(test_demand, pred); m["Graph"] = name
        table2a.append(m)
    write(OUT / "prediction_ablation.csv", table2a,
          ["Graph", "MAE", "RMSE", "MAPE", "R2", "Peak-MAE"])

    # summary print to log
    for r in table1:
        print(r)
    print("test_start", test_start, "withhold", withhold)
    print("DONE")


if __name__ == "__main__":
    main()
