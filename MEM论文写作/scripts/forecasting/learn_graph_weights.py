"""Make the multi-view graph weights learnable, then evaluate on the held-out set.

The shipped graph uses FIXED weights (0.45 adjacency + 0.35 distance + 0.20 POI,
row-normalised) in governance.build_multi_view_graph. Here we treat each view as a
base matrix and learn the combination weights (non-negative, sum to 1) by grid
search minimising validation MAE on an internal train split. Then evaluate once on
the final 24h held-out set, compared against:
  - shipped fixed weights (0.45/0.35/0.20)
  - identity (no graph)
  - each single view alone

Original source not modified.
"""
from __future__ import annotations
import itertools
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))

from urbanev_stwma.config import ForecastConfig  # noqa: E402
from urbanev_stwma.data import UrbanEVDataset, load_dataset_from_directory  # noqa: E402
from urbanev_stwma.forecasting import STGATBiGRUForecaster, regression_metrics  # noqa: E402
from urbanev_stwma.governance import poi_similarity  # noqa: E402
from urbanev_stwma.baselines import HistoricalAverage  # noqa: E402

DATA = r"data/UrbanEVDataset"
# 这里配置原型历史窗口、两段留出小时数，以及预测中的空间/趋势混合比例。
HIST = 168
TEST_H = 24
VAL_H = 24
SPATIAL_ALPHA = 0.35
TREND_ALPHA = 0.18


def row_normalize(M):
    out = []
    for row in M:
        s = sum(row)
        out.append([v / s if s > 0 else 0.0 for v in row])
    return out


def build_base_graphs(ds):
    n = len(ds.zones)
    adj, dist, poi = [[0.0] * n for _ in range(n)], [[0.0] * n for _ in range(n)], [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            adj[i][j] = ds.adjacency[i][j] if ds.adjacency else (1.0 if i == j else 0.0)
            d = ds.distance_km[i][j] if ds.distance_km else 0.0
            # 距离相似度衰减尺度为 5 km；对角线固定为 1。
            dist[i][j] = math.exp(-d / 5.0) if i != j else 1.0
            poi[i][j] = poi_similarity(ds.zones[i], ds.zones[j])
    return row_normalize(adj), row_normalize(dist), row_normalize(poi)


def combine(bases, weights):
    n = len(bases[0])
    G = [[0.0] * n for _ in range(n)]
    for w, B in zip(weights, bases):
        for i in range(n):
            for j in range(n):
                G[i][j] += w * B[i][j]
    return row_normalize(G)


def slice_ds(ds, end):
    return UrbanEVDataset(ds.times[:end], ds.zones, ds.demand[:end],
                          ds.stations, ds.constraints, ds.adjacency, ds.distance_km)


def eval_graph(G, train_ds, test_demand, horizon):
    cfg = ForecastConfig(history_window=HIST, horizon=horizon,
                         spatial_alpha=SPATIAL_ALPHA, trend_alpha=TREND_ALPHA)
    fc = STGATBiGRUForecaster(cfg)
    fc.fit(train_ds, G)
    pred = fc.predict(horizon).demand_hat
    return regression_metrics(test_demand, pred)


def main():
    ds = load_dataset_from_directory(DATA)
    n = len(ds.demand)
    # final held-out test = last TEST_H hours
    train_full = slice_ds(ds, n - TEST_H)
    test_demand = ds.demand[-TEST_H:]
    # internal validation = last VAL_H of train_full
    train_minus_val = slice_ds(train_full, len(train_full.demand) - VAL_H)
    val_demand = train_full.demand[-VAL_H:]

    bases = build_base_graphs(train_full)   # shapes identical regardless of slice

    # grid search combination weights on validation (recursive 24h)
    # 调参：邻接、距离、POI 权重和固定为 1。修改搜索步长时，也要同步 round 的取整精度。
    grid = [round(i * 0.1, 1) for i in range(11)]
    best = None
    for wa, wd in itertools.product(grid, grid):
        wp = round(1.0 - wa - wd, 1)
        if wp < -1e-9:
            continue
        wp = max(0.0, wp)
        G = combine(bases, (wa, wd, wp))
        m = eval_graph(G, train_minus_val, val_demand, VAL_H)
        if best is None or m["MAE"] < best[0]:
            best = (m["MAE"], (wa, wd, wp), m)
    best_mae, (wa, wd, wp), best_val = best
    print(f"learned weights (val MAE {best_mae:.3f}): adj={wa} dist={wd} poi={wp}")

    # evaluate final test under several graphs
    identity = [[1.0 if i == j else 0.0 for j in range(len(ds.zones))] for i in range(len(ds.zones))]
    shipped = combine(bases, (0.45, 0.35, 0.20))
    learned = combine(bases, (wa, wd, wp))
    only_adj = combine(bases, (1.0, 0.0, 0.0))
    only_dist = combine(bases, (0.0, 1.0, 0.0))
    only_poi = combine(bases, (0.0, 0.0, 1.0))

    rows = []
    for name, G in [("shipped fixed (0.45/0.35/0.20)", shipped),
                    (f"learned ({wa}/{wd}/{wp})", learned),
                    ("identity (no graph)", identity),
                    ("only adjacency", only_adj),
                    ("only distance", only_dist),
                    ("only POI", only_poi)]:
        m = eval_graph(G, train_full, test_demand, TEST_H)
        rows.append((name, m))

    ha = HistoricalAverage(); ha.fit(train_full)
    ha_pred = ha.predict(TEST_H, start_time=ds.times[-TEST_H]).demand_hat
    rows.append(("Historical Average", regression_metrics(test_demand, ha_pred)))

    print(f"\n{'graph':36s} {'MAE':>9s} {'RMSE':>9s} {'R2':>8s} {'PeakMAE':>9s}  (final 24h held-out)")
    for name, m in rows:
        print(f"{name:36s} {m['MAE']:9.3f} {m['RMSE']:9.3f} {m['R2']:8.4f} {m['Peak-MAE']:9.3f}")


if __name__ == "__main__":
    main()
