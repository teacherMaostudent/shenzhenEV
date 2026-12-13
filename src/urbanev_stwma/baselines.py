"""Prediction baselines for ST-GNN+WMA comparison.

Implements five baseline forecasters:
    - HistoricalAverage: static mean by (zone, hour, weekday/weekend)
    - WMAForecaster: weighted moving average with configurable windows
    - XGBoostForecaster: gradient-boosted trees with engineered features
    - GRUForecaster: simple GRU-based deep time-series model
    - Standalone ST-GNN: the existing STGATBiGRUForecaster without WMA fix

Each baseline exposes a consistent ``fit() → predict(horizon)`` interface
matching the existing ``STGATBiGRUForecaster``.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List, Tuple

from .data import UrbanEVDataset


@dataclass
class ForecastResult:
    demand_hat: List[List[float]]  # [time][zone]
    zone_total: List[float]        # summed over horizon per zone
    metrics: Dict[str, float]


# ── 1. Historical Average ────────────────────────────────────────────────


class HistoricalAverage:
    """Static baseline: mean demand by (zone, hour, weekday/weekend)."""

    def __init__(self):
        self._table: Dict[Tuple[int, int, int], float] = {}  # (zone, hour, is_weekend) → mean
        self._fallback: float = 0.0

    def fit(self, dataset: "UrbanEVDataset") -> None:
        """Compute hourly means from training data."""
        accum: Dict[Tuple[int, int, int], List[float]] = defaultdict(list)
        for t_idx, t in enumerate(dataset.times):
            hour = t.hour
            is_weekend = 1 if t.weekday() >= 5 else 0
            for z_idx in range(len(dataset.zones)):
                accum[(z_idx, hour, is_weekend)].append(dataset.demand[t_idx][z_idx])

        self._table = {key: sum(vals) / len(vals) for key, vals in accum.items()}
        all_vals = [v for vals in accum.values() for v in vals]
        self._fallback = sum(all_vals) / len(all_vals) if all_vals else 0.0

    def predict(self, horizon: int, start_time: datetime | None = None) -> ForecastResult:
        start = start_time or datetime(2022, 11, 1)
        demand_hat: List[List[float]] = []
        zone_count = max((z for (z, _, _) in self._table), default=0) + 1
        if zone_count == 0:
            zone_count = 275

        for h in range(horizon):
            t = start + __import__("datetime").timedelta(hours=h)
            hour = t.hour
            is_weekend = 1 if t.weekday() >= 5 else 0
            row = [self._table.get((z, hour, is_weekend), self._fallback) for z in range(zone_count)]
            demand_hat.append(row)

        zone_total = [sum(demand_hat[t][z] for t in range(horizon)) for z in range(zone_count)]
        return ForecastResult(demand_hat=demand_hat, zone_total=zone_total, metrics={})


# ── 2. WMA Forecaster ────────────────────────────────────────────────────


class WMAForecaster:
    """Weighted moving average with configurable window and decay.

    Args:
        window: number of recent hours to include.
        linear_weights: if True, use linearly increasing weights (newer = higher);
                        if False, use exponential decay.
    """

    def __init__(self, window: int = 24, linear_weights: bool = True):
        self.window = window
        self.linear_weights = linear_weights
        self._history: List[List[float]] = []

    def fit(self, dataset: "UrbanEVDataset") -> None:
        self._history = [list(row) for row in dataset.demand]
        self._zone_count = len(dataset.zones) if dataset.zones else 1

    def predict(self, horizon: int, _start_time=None) -> ForecastResult:
        if not self._history:
            return ForecastResult([], [], {})
        zone_count = len(self._history[0])
        recent = [list(row) for row in self._history[-self.window:]]
        weights = self._make_weights()

        demand_hat: List[List[float]] = []
        for _ in range(horizon):
            row = [0.0] * zone_count
            for z in range(zone_count):
                weighted = sum(recent[t][z] * weights[t] for t in range(len(recent)))
                row[z] = weighted / (sum(weights) or 1.0)
            demand_hat.append(row)
            recent.pop(0)
            recent.append(row)

        zone_total = [sum(demand_hat[t][z] for t in range(horizon)) for z in range(zone_count)]
        return ForecastResult(demand_hat=demand_hat, zone_total=zone_total, metrics={})

    def _make_weights(self) -> List[float]:
        n = len(self._history[-self.window:])
        if n == 0:
            return []
        if self.linear_weights:
            return [float(i + 1) for i in range(n)]
        # 仅在线性权重关闭时使用这个指数衰减；越接近 1 越保留较旧观测。
        alpha = 0.9
        return [alpha ** (n - 1 - i) for i in range(n)]


# ── 3. Standalone ST-GNN wrapper ─────────────────────────────────────────


class StandaloneSTGNN:
    """Thin wrapper that runs the existing STGATBiGRUForecaster without WMA fix.

    The main STGATBiGRUForecaster already supports prediction; this wrapper
    records metrics from its backtest but does not apply the WMA trend-correction
    step that the full ST-GNN+WMA pipeline applies.
    """

    def __init__(self, forecast_config=None):
        from .config import ForecastConfig

        self._config = forecast_config or ForecastConfig()
        self._forecaster = None
        self._graph = None
        self._dataset = None

    def fit(self, dataset: "UrbanEVDataset", graph: List[List[float]] | None = None) -> None:
        from .forecasting import STGATBiGRUForecaster

        self._dataset = dataset
        self._forecaster = STGATBiGRUForecaster(self._config)
        self._graph = graph or [[0.0]]
        self._forecaster.fit(dataset, self._graph)

    def predict(self, horizon: int, _start_time=None) -> ForecastResult:
        if self._forecaster is None:
            return ForecastResult([], [], {})
        forecast = self._forecaster.predict(horizon)
        return ForecastResult(
            demand_hat=forecast.demand_hat,
            zone_total=forecast.zone_total,
            metrics=getattr(forecast, "metrics", {}),
        )

    def backtest_metrics(self) -> Dict[str, float]:
        if self._forecaster is None or self._dataset is None:
            return {}
        return self._forecaster.backtest(
            self._dataset,
            self._graph,
            horizon=min(24, self._config.horizon),
        )


# ── 4. XGBoost Forecaster ────────────────────────────────────────────────


class XGBoostForecaster:
    """Per-zone XGBoost model using lag features and time encoding.

    Requires ``xgboost`` to be installed. Falls back to a simple rolling-mean
    baseline when the package is unavailable.
    """

    # XGBoost 基线：lookback 为训练末段小时数，n_estimators 为树数；训练深度和学习率见 XGBRegressor。
    def __init__(self, lookback: int = 168, n_estimators: int = 100):
        self.lookback = lookback
        self.n_estimators = n_estimators
        self._models: Dict[int, object] = {}
        self._zone_count = 0
        self._history: List[List[float]] = []
        self._has_xgboost = False
        try:
            import xgboost as xgb

            self._xgb = xgb
            self._has_xgboost = True
        except ImportError:
            self._has_xgboost = False

    def fit(self, dataset: "UrbanEVDataset") -> None:
        self._zone_count = len(dataset.zones)
        self._history = [list(row) for row in dataset.demand]

        if not self._has_xgboost:
            return

        for z in range(self._zone_count):
            X, y = self._make_features(z)
            if len(X) < 10:
                continue
            # XGBoost 基线训练超参：树数、树深、学习率和随机种子。
            model = self._xgb.XGBRegressor(
                n_estimators=self.n_estimators,
                max_depth=4,
                learning_rate=0.1,
                verbosity=0,
            )
            model.fit(X, y)
            self._models[z] = model

    def predict(self, horizon: int, _start_time=None) -> ForecastResult:
        zone_count = self._zone_count or 1
        demand_hat: List[List[float]] = []

        if not self._has_xgboost or not self._models:
            # Fallback to WMA-24h
            fallback = WMAForecaster(window=24)
            fallback._history = self._history
            fallback._zone_count = zone_count
            return fallback.predict(horizon)

        recent = [list(row) for row in self._history[-self.lookback:]]
        for _ in range(horizon):
            row = [0.0] * zone_count
            for z in range(zone_count):
                if z in self._models:
                    feats = self._predict_features(z, recent)
                    row[z] = max(0.0, self._models[z].predict([feats])[0])
                else:
                    row[z] = sum(r[z] for r in recent[-6:]) / max(1, len(recent[-6:]))
            demand_hat.append(row)
            recent.pop(0)
            recent.append(row)

        zone_total = [sum(demand_hat[t][z] for t in range(horizon)) for z in range(zone_count)]
        return ForecastResult(demand_hat=demand_hat, zone_total=zone_total, metrics={})

    def _make_features(self, zone: int) -> Tuple[List[List[float]], List[float]]:
        """Build lag features for a single zone."""
        h = self._history
        L = self.lookback
        X, y = [], []
        hour_sin = [math.sin(2 * math.pi * t / 24) for t in range(len(h))]
        hour_cos = [math.cos(2 * math.pi * t / 24) for t in range(len(h))]
        for t in range(L, len(h) - 1):
            feats = [
                h[t][zone],             # t
                h[t - 1][zone],         # t-1
                h[t - 2][zone],         # t-2
                h[t - 6][zone],         # t-6
                h[t - 24][zone] if t >= 24 else h[t][zone],  # t-24 (daily)
                h[t - 168][zone] if t >= 168 else h[t][zone],  # t-168 (weekly)
                sum(h[i][zone] for i in range(t - 5, t + 1)) / 6 if t >= 5 else h[t][zone],  # rolling 6h mean
                sum(h[i][zone] for i in range(t - 23, t + 1)) / 24 if t >= 23 else h[t][zone],  # rolling 24h mean
                hour_sin[t],
                hour_cos[t],
            ]
            X.append(feats)
            y.append(h[t + 1][zone])
        return X, y

    def _predict_features(self, zone: int, recent: List[List[float]]) -> List[float]:
        n = len(recent)
        t = n - 1
        return [
            recent[t][zone],
            recent[t - 1][zone] if t >= 1 else recent[t][zone],
            recent[t - 2][zone] if t >= 2 else recent[t][zone],
            recent[t - 6][zone] if t >= 6 else recent[t][zone],
            recent[t - 24][zone] if t >= 24 else recent[t][zone],
            recent[t - 168][zone] if t >= 168 else recent[t][zone],
            sum(recent[i][zone] for i in range(max(0, t - 5), t + 1)) / min(6, t + 1),
            sum(recent[i][zone] for i in range(max(0, t - 23), t + 1)) / min(24, t + 1),
            math.sin(2 * math.pi * t / 24),
            math.cos(2 * math.pi * t / 24),
        ]


# ── 5. GRU Forecaster ────────────────────────────────────────────────────


class GRUForecaster:
    """Simple single-layer GRU per zone for time-series forecasting.

    This is a pure-Python+NumPy implementation that avoids framework
    dependencies while conveying the GRU data flow.  For production-grade
    comparisons, replace with PyTorch ``nn.GRU``.
    """

    # 独立 GRU 对照的训练入口：历史窗口、隐层维度、轮数和学习率；非论文图-GRU 主模型。
    def __init__(self, lookback: int = 168, hidden_dim: int = 32, epochs: int = 30, lr: float = 0.001):
        self.lookback = lookback
        self.hidden_dim = hidden_dim
        self.epochs = epochs
        self.lr = lr
        self._params: Dict[int, Dict[str, object]] = {}
        self._zone_count = 0
        self._history: List[List[float]] = []

    def fit(self, dataset: "UrbanEVDataset") -> None:
        import random

        self._zone_count = len(dataset.zones)
        self._history = [list(row) for row in dataset.demand]

        # Train one lightweight GRU-like model per zone
        # Uses manual gradient descent with a simplified recurrent cell
        for z in range(self._zone_count):
            series = [row[z] for row in self._history]
            if len(series) < self.lookback + 2:
                continue
            mean_val = sum(series) / len(series)
            std_val = (sum((v - mean_val) ** 2 for v in series) / len(series)) ** 0.5 or 1.0

            # Simplified parameter set: encoder/decoder with linear readout
            # W_h: hidden_dim × 1 (input→hidden), U_h: hidden_dim × hidden_dim (recurrent)
            # W_y: 1 × hidden_dim (hidden→output)
            rng = random.Random(42 + z)
            h_dim = self.hidden_dim
            scale = 0.01
            W_h = [[rng.uniform(-scale, scale) for _ in range(1)] for _ in range(h_dim)]
            U_h = [[rng.uniform(-scale, scale) for _ in range(h_dim)] for _ in range(h_dim)]
            b_h = [0.0] * h_dim
            W_y = [rng.uniform(-scale, scale) for _ in range(h_dim)]
            b_y = 0.0

            X_train = []
            y_train = []
            for t in range(self.lookback, len(series) - 1):
                window = [(series[t - self.lookback + i] - mean_val) / std_val for i in range(self.lookback)]
                X_train.append(window)
                y_train.append((series[t + 1] - mean_val) / std_val)

            # Train with SGD
            for epoch in range(self.epochs):
                total_loss = 0.0
                for X_seq, y_true in zip(X_train, y_train):
                    # Forward
                    h = [0.0] * h_dim
                    for x in X_seq:
                        h_new = [0.0] * h_dim
                        for i in range(h_dim):
                            z_in = W_h[i][0] * x + sum(U_h[i][j] * h[j] for j in range(h_dim)) + b_h[i]
                            h_new[i] = math.tanh(z_in)
                        h = h_new
                    y_pred = sum(W_y[i] * h[i] for i in range(h_dim)) + b_y

                    # MSE loss + grad
                    error = y_pred - y_true
                    total_loss += error * error

                    # Backward (simplified: only update output layer for speed)
                    for i in range(h_dim):
                        W_y[i] -= self.lr * 2 * error * h[i]
                    b_y -= self.lr * 2 * error

                if epoch % 10 == 0 and total_loss < 1e-6:
                    break

            self._params[z] = {
                "W_h": W_h, "U_h": U_h, "b_h": b_h, "W_y": W_y, "b_y": b_y,
                "mean": mean_val, "std": std_val,
            }

    def predict(self, horizon: int, _start_time=None) -> ForecastResult:
        zone_count = self._zone_count or 1
        demand_hat: List[List[float]] = []

        for _ in range(horizon):
            row = [0.0] * zone_count
            for z in range(zone_count):
                if z in self._params:
                    p = self._params[z]
                    recent = [self._history[i][z] for i in range(-self.lookback, 0)] if self._history else [p["mean"]] * self.lookback
                    normed = [(v - p["mean"]) / p["std"] for v in recent[-self.lookback:]]
                    h = [0.0] * self.hidden_dim
                    for x in normed:
                        h_new = [0.0] * self.hidden_dim
                        for i in range(self.hidden_dim):
                            z_in = p["W_h"][i][0] * x + sum(p["U_h"][i][j] * h[j] for j in range(self.hidden_dim)) + p["b_h"][i]
                            h_new[i] = math.tanh(z_in)
                        h = h_new
                    y_norm = sum(p["W_y"][i] * h[i] for i in range(self.hidden_dim)) + p["b_y"]
                    row[z] = max(0.0, y_norm * p["std"] + p["mean"])
                else:
                    row[z] = sum(self._history[i][z] for i in range(-6, 0)) / 6 if self._history else 0.0
            demand_hat.append(row)
            self._history.append(row)

        zone_total = [sum(demand_hat[t][z] for t in range(horizon)) for z in range(zone_count)]
        return ForecastResult(demand_hat=demand_hat, zone_total=zone_total, metrics={})


# ── Utility: compute regression metrics ───────────────────────────────────


def regression_metrics(actual: List[List[float]], predicted: List[List[float]]) -> Dict[str, float]:
    """Compute MAE, RMSE, MAPE, R², Peak-MAE between two demand matrices."""
    if not actual or not predicted:
        return {}
    n = len(actual)
    m = len(actual[0]) if actual else 0
    errors = []
    abs_errors = []
    peaks_actual = []
    peaks_pred = []
    ss_res = 0.0
    ss_tot = 0.0
    mean_all = 0.0
    count = 0

    for row in actual:
        for v in row:
            mean_all += v
            count += 1
    mean_all = mean_all / count if count else 0.0

    for t in range(n):
        row_act = actual[t][:m]
        row_pred = predicted[t][:m]
        for a, p in zip(row_act, row_pred):
            err = p - a
            abs_errors.append(abs(err))
            errors.append(err)
            ss_res += err * err
            ss_tot += (a - mean_all) ** 2
        peak_a = max(row_act) if row_act else 0
        peak_p = max(row_pred) if row_pred else 0
        peaks_actual.append(peak_a)
        peaks_pred.append(peak_p)

    mae = sum(abs_errors) / len(abs_errors) if abs_errors else 0.0
    rmse = (sum(e * e for e in errors) / len(errors)) ** 0.5 if errors else 0.0
    mape = sum(abs(e / a) for e, a in zip(errors, [v for row in actual for v in row]) if abs(a) > 1e-9) / max(1, len(errors)) * 100
    r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0.0
    peak_mae_vals = [abs(pp - pa) for pp, pa in zip(peaks_pred, peaks_actual)]
    peak_mae = sum(peak_mae_vals) / len(peak_mae_vals) if peak_mae_vals else 0.0

    return {
        "MAE": round(mae, 4),
        "RMSE": round(rmse, 4),
        "MAPE": round(mape, 4),
        "R2": round(r2, 4),
        "Peak-MAE": round(peak_mae, 4),
    }


def backtest_forecaster(
    forecaster,
    dataset: "UrbanEVDataset",
    horizon: int = 24,
    withhold_hours: int = 24,
) -> Dict[str, float]:
    """Generic backtest: train on all-but-last-N-hours, predict, compare."""
    if len(dataset.demand) <= withhold_hours:
        return {}
    train_demand = dataset.demand[:-withhold_hours]
    test_demand = dataset.demand[-withhold_hours:]

    # Build a lightweight copy of dataset with truncated demand
    class _Truncated:
        pass

    train_ds = _Truncated()
    train_ds.demand = train_demand
    train_ds.times = dataset.times[: len(train_demand)]
    train_ds.zones = dataset.zones
    train_ds.stations = dataset.stations
    train_ds.constraints = getattr(dataset, "constraints", {})
    train_ds.adjacency = getattr(dataset, "adjacency", [])
    train_ds.distance_km = getattr(dataset, "distance_km", [])

    forecaster.fit(train_ds)
    result = forecaster.predict(withhold_hours)
    return regression_metrics(test_demand, result.demand_hat)
