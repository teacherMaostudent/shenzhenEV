from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional

from .amap_poi import build_poi_index, collect_candidate_pois, write_poi_features_csv
from .candidates import generate_candidate_sites
from .config import AmapPOIConfig, CandidateConfig, EvaluationConfig, ForecastConfig, WMAConfig
from .data import UrbanEVDataset, generate_synthetic_dataset, load_dataset_from_directory
from .evaluation import ahp_weights, topsis_rank
from .forecasting import STGATBiGRUForecaster
from .governance import build_governance_layer
from .optimizer import WMAOptimizer
from .reporting import write_outputs


@dataclass(frozen=True)
class PipelineConfig:
    data_dir: Optional[str] = None
    output_dir: str = "outputs"
    zones: int = 275
    days: int = 60
    station_count: int = 1682
    random_seed: int = 42
    forecast: ForecastConfig = ForecastConfig()
    candidate: CandidateConfig = CandidateConfig()
    wma: WMAConfig = WMAConfig()
    evaluation: EvaluationConfig = EvaluationConfig()
    amap_poi: AmapPOIConfig = AmapPOIConfig()


def run_pipeline(config: PipelineConfig) -> Dict[str, object]:
    dataset = _load_or_generate(config)
    governed = build_governance_layer(dataset)
    forecaster = STGATBiGRUForecaster(config.forecast)
    metrics = forecaster.backtest(dataset, governed.graph, horizon=min(24, config.forecast.horizon))
    forecaster.fit(dataset, governed.graph)
    forecast = forecaster.predict(config.forecast.horizon)
    forecast.metrics.update(metrics)

    candidates = generate_candidate_sites(
        dataset,
        forecast.zone_total,
        governed.demand_gap,
        config.candidate,
        seed=config.random_seed,
    )

    # ── Amap POI collection (optional) ──────────────────────────────────
    poi_features = None
    if config.amap_poi.enabled:
        poi_features = collect_candidate_pois(
            candidates,
            radii=list(config.amap_poi.radii),
            api_key=config.amap_poi.api_key,
            cache_dir=config.amap_poi.cache_dir,
            delay_seconds=config.amap_poi.delay_seconds,
        )
        poi_csv = Path(config.output_dir) / "intermediate" / "09a_amap_poi_features.csv"
        write_poi_features_csv(poi_features, poi_csv)

    optimizer = WMAOptimizer(dataset, candidates, forecast.zone_total, config.wma, config.candidate)
    pareto = optimizer.optimize()

    # ── TOPSIS with optional POI enhancement ───────────────────────────
    poi_index = None
    if poi_features:
        poi_index = build_poi_index(poi_features, radius=config.amap_poi.radii[0])
    ranked = topsis_rank(
        pareto,
        ahp_weights(config.evaluation, poi_enabled=bool(poi_index)),
        poi_index=poi_index,
    )
    files = write_outputs(
        config.output_dir,
        dataset,
        candidates,
        ranked,
        forecast.metrics,
        forecast.zone_total,
        governance=governed,
        forecast_demand_hat=forecast.demand_hat,
        pareto_plans=pareto,
        wma_iteration_history=optimizer.iteration_history,
        poi_features=poi_features,
    )
    return {
        "dataset": dataset,
        "governance": governed,
        "forecast": forecast,
        "candidates": candidates,
        "pareto": pareto,
        "ranked": ranked,
        "files": files,
    }


def _load_or_generate(config: PipelineConfig) -> UrbanEVDataset:
    if config.data_dir:
        path = Path(config.data_dir)
        if path.exists():
            return load_dataset_from_directory(path)
    return generate_synthetic_dataset(
        zone_count=config.zones,
        days=config.days,
        station_count=config.station_count,
        seed=config.random_seed,
    )
