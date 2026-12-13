"""Diagnose why ST-GNN+WMA (MAE 194.7) loses to Historical Average (80.7).

Decompose the forecaster into components on a single 24h held-out set
(no leakage):
  - seasonal only        (spatial_alpha=0, trend_alpha=0)
  - seasonal + spatial   (trend_alpha=0)
  - seasonal + trend     (spatial_alpha=0)
  - full model           (recursive multi-step, as shipped)
  - full model NON-recursive (feed true history instead of own predictions,
                              isolates error accumulation from recursion)
  - Historical Average baseline
  - weekly-mean baseline (mean by (zone, hour, weekday) over full train)

Each prints MAE/RMSE/R2/Peak-MAE on the same 24h test slice.
Original source not modified.
"""
from __future__ import annotations
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))

from urbanev_stwma.config import ForecastConfig  # noqa: E402
from urbanev_stwma.data import UrbanEVDataset, load_dataset_from_directory  # noqa: E402
from urbanev_stwma.forecasting import STGATBiGRUForecaster, regression_metrics  # noqa: E402
from urbanev_stwma.governance import build_governance_layer  # noqa: E402
from urbanev_stwma.baselines import HistoricalAverage  # noqa: E402

DATA = r"data/UrbanEVDataset"
# 诊断留出末尾 24 小时；并非论文正式的 168 小时预测。
WITHHOLD = 24


def slice_ds(ds, end):
    return UrbanEVDataset(ds.times[:end], ds.zones, ds.demand[:end],
                          ds.stations, ds.constraints, ds.adjacency, ds.distance_km)


def run_variant(name, spatial_alpha, trend_alpha, train, graph, test_demand, recursive=True):
    # 原型输入历史长度 168 小时；可与 WITHHOLD 分开调整。
    cfg = ForecastConfig(history_window=168, horizon=WITHHOLD,
                         spatial_alpha=spatial_alpha, trend_alpha=trend_alpha)
    fc = STGATBiGRUForecaster(cfg)
    fc.fit(train, graph)
    if recursive:
        pred = fc.predict(WITHHOLD).demand_hat
    else:
        # non-recursive: at each step, use TRUE recent history (oracle rolling)
        history = [row[:] for row in train.demand[-cfg.history_window:]]
        full = [row[:] for row in train.demand]
        pred = []
        for step in range(WITHHOLD):
            rolling = full[-cfg.history_window:]
            seasonal = fc._seasonal_profile(rolling, step, len(train.zones))
            spatial = fc._spatial_attention(seasonal)
            trend = fc._trend(rolling, len(train.zones))
            row = []
            for i in range(len(train.zones)):
                v = ((1 - cfg.spatial_alpha - cfg.trend_alpha) * seasonal[i]
                     + cfg.spatial_alpha * spatial[i]
                     + cfg.trend_alpha * trend[i])
                row.append(round(max(0.0, v), 4))
            pred.append(row)
            full.append(test_demand[step])   # feed truth, not prediction
    return regression_metrics(test_demand, pred)


def weekly_mean_predict(train, test_start, zones, horizon):
    from collections import defaultdict
    accum = defaultdict(list)
    for t_idx, t in enumerate(train.times):
        key = (t.hour, 1 if t.weekday() >= 5 else 0)
        for z in range(zones):
            accum[(z,) + key].append(train.demand[t_idx][z])
    table = {k: sum(v) / len(v) for k, v in accum.items()}
    fallback = [sum(train.demand[t][z] for t in range(len(train.demand))) / len(train.demand)
                for z in range(zones)]
    out = []
    for h in range(horizon):
        t = test_start + __import__("datetime").timedelta(hours=h)
        key = (t.hour, 1 if t.weekday() >= 5 else 0)
        out.append([table.get((z,) + key, fallback[z]) for z in range(zones)])
    return out


def main():
    ds = load_dataset_from_directory(DATA)
    n = len(ds.demand)
    train = slice_ds(ds, n - WITHHOLD)
    test_demand = ds.demand[-WITHHOLD:]
    test_start = ds.times[-WITHHOLD]
    gov = build_governance_layer(train)
    graph = gov.graph

    # 消融权重分别是空间和趋势占比。非递归版本使用逐步已观测真值，仅作为事后诊断对照。
    rows = []
    rows.append(("full(recursive)", run_variant("full", 0.35, 0.18, train, graph, test_demand, True)))
    rows.append(("full(non-recursive)", run_variant("full-nr", 0.35, 0.18, train, graph, test_demand, False)))
    rows.append(("seasonal only", run_variant("sea", 0.0, 0.0, train, graph, test_demand, True)))
    rows.append(("seasonal+spatial", run_variant("sea+sp", 0.35, 0.0, train, graph, test_demand, True)))
    rows.append(("seasonal+trend", run_variant("sea+tr", 0.0, 0.18, train, graph, test_demand, True)))

    ha = HistoricalAverage(); ha.fit(train)
    ha_pred = ha.predict(WITHHOLD, start_time=test_start).demand_hat
    rows.append(("Historical Average", regression_metrics(test_demand, ha_pred)))

    wm_pred = weekly_mean_predict(train, test_start, len(ds.zones), WITHHOLD)
    rows.append(("weekly-mean (full train)", regression_metrics(test_demand, wm_pred)))

    print(f"{'variant':28s} {'MAE':>10s} {'RMSE':>10s} {'R2':>8s} {'PeakMAE':>10s}")
    for name, m in rows:
        print(f"{name:28s} {m['MAE']:10.3f} {m['RMSE']:10.3f} {m['R2']:8.4f} {m['Peak-MAE']:10.3f}")


if __name__ == "__main__":
    main()
