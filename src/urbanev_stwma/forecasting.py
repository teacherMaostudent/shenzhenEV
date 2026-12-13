from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Dict, List

from .config import ForecastConfig
from .data import UrbanEVDataset


@dataclass
class ForecastResult:
    horizon: int
    demand_hat: List[List[float]]
    zone_total: List[float]
    metrics: Dict[str, float]


class STGATBiGRUForecaster:
    """ST-GAT-BiGRU compatible forecaster.

    This standard-library implementation mirrors the data flow of an ST-GNN:
    temporal periodic embedding -> graph attention style aggregation -> recurrent
    trend update -> prediction head. It is intentionally lightweight so the whole
    siting pipeline runs without PyTorch.
    """

    def __init__(self, config: ForecastConfig | None = None):
        self.config = config or ForecastConfig()
        self.history: List[List[float]] = []
        self.graph: List[List[float]] = []
        self.last_time = None

    def fit(self, dataset: UrbanEVDataset, graph: List[List[float]]) -> "STGATBiGRUForecaster":
        self.history = dataset.demand[-self.config.history_window :]
        self.graph = graph
        self.last_time = dataset.times[-1] if dataset.times else None
        return self

    def predict(self, horizon: int | None = None) -> ForecastResult:
        if not self.history:
            raise ValueError("Forecaster must be fitted before predict().")
        horizon = horizon or self.config.horizon
        zone_count = len(self.history[0])
        predictions: List[List[float]] = []
        rolling = [row[:] for row in self.history]

        for step in range(horizon):
            seasonal = self._seasonal_profile(rolling, step, zone_count)
            spatial = self._spatial_attention(seasonal)
            trend = self._trend(rolling, zone_count)
            pred = []
            for i in range(zone_count):
                value = (
                    (1 - self.config.spatial_alpha - self.config.trend_alpha) * seasonal[i]
                    + self.config.spatial_alpha * spatial[i]
                    + self.config.trend_alpha * trend[i]
                )
                pred.append(round(max(0.0, value), 4))
            predictions.append(pred)
            rolling.append(pred)
            if len(rolling) > self.config.history_window:
                rolling.pop(0)

        zone_total = [0.0 for _ in range(zone_count)]
        for row in predictions:
            for i, value in enumerate(row):
                zone_total[i] += value
        return ForecastResult(horizon=horizon, demand_hat=predictions, zone_total=zone_total, metrics={})

    def backtest(self, dataset: UrbanEVDataset, graph: List[List[float]], horizon: int = 24) -> Dict[str, float]:
        if len(dataset.demand) <= horizon + 24:
            return {}
        train = UrbanEVDataset(
            times=dataset.times[:-horizon],
            zones=dataset.zones,
            demand=dataset.demand[:-horizon],
            stations=dataset.stations,
            constraints=dataset.constraints,
            adjacency=dataset.adjacency,
            distance_km=dataset.distance_km,
        )
        self.fit(train, graph)
        pred = self.predict(horizon).demand_hat
        actual = dataset.demand[-horizon:]
        return regression_metrics(actual, pred)

    # 原型季节基线用当前值、日周期、周周期的固定配比；正式 PyTorch 图-GRU 不使用这里的规则。
    def _seasonal_profile(self, history: List[List[float]], step: int, zone_count: int) -> List[float]:
        by_day = 24
        by_week = 168
        result = []
        for i in range(zone_count):
            recent = history[-1][i]
            daily = history[-by_day + (step % by_day)][i] if len(history) >= by_day else recent
            weekly = history[-by_week + (step % by_week)][i] if len(history) >= by_week else daily
            result.append(0.25 * recent + 0.45 * daily + 0.30 * weekly)
        return result

    def _spatial_attention(self, values: List[float]) -> List[float]:
        if not self.graph:
            return values[:]
        output = []
        for weights in self.graph:
            output.append(sum(weight * value for weight, value in zip(weights, values)))
        return output

    # 原型趋势回看至多 24 小时；外推倍率为下方 0.5，混入预测的比例由 ForecastConfig.trend_alpha 控制。
    def _trend(self, history: List[List[float]], zone_count: int) -> List[float]:
        window = min(24, len(history) // 2)
        if window <= 1:
            return history[-1][:]
        trend = []
        prev = history[-2 * window : -window]
        recent = history[-window:]
        for i in range(zone_count):
            prev_avg = sum(row[i] for row in prev) / len(prev)
            recent_avg = sum(row[i] for row in recent) / len(recent)
            trend.append(max(0.0, recent_avg + (recent_avg - prev_avg) * 0.5))
        return trend


def regression_metrics(actual: List[List[float]], pred: List[List[float]]) -> Dict[str, float]:
    errors = []
    squared = []
    ape = []
    actual_flat = []
    pred_flat = []
    for row_a, row_p in zip(actual, pred):
        for a, p in zip(row_a, row_p):
            errors.append(abs(a - p))
            squared.append((a - p) ** 2)
            if abs(a) > 1e-9:
                ape.append(abs(a - p) / abs(a))
            actual_flat.append(a)
            pred_flat.append(p)
    mae = sum(errors) / len(errors)
    rmse = (sum(squared) / len(squared)) ** 0.5
    mape = sum(ape) / len(ape) if ape else 0.0
    mean_actual = sum(actual_flat) / len(actual_flat)
    ss_tot = sum((a - mean_actual) ** 2 for a in actual_flat)
    ss_res = sum((a - p) ** 2 for a, p in zip(actual_flat, pred_flat))
    r2 = 1 - ss_res / ss_tot if ss_tot else 0.0
    peak_threshold = sorted(actual_flat)[int(len(actual_flat) * 0.85)]
    peak_errors = [abs(a - p) for a, p in zip(actual_flat, pred_flat) if a >= peak_threshold]
    peak_mae = sum(peak_errors) / len(peak_errors) if peak_errors else mae
    return {
        "MAE": round(mae, 4),
        "RMSE": round(rmse, 4),
        "MAPE": round(mape, 4),
        "R2": round(r2, 4),
        "Peak-MAE": round(peak_mae, 4),
    }
