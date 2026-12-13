from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List

from .config import EvaluationConfig
from .optimizer import Plan


@dataclass
class RankedPlan:
    rank: int
    plan: Plan
    topsis_score: float
    label: str


def ahp_weights(
    config: EvaluationConfig | None = None,
    poi_enabled: bool = False,
) -> Dict[str, float]:
    """Compute normalised AHP weights.

    When *poi_enabled* is True, the four POI-based criteria are included
    alongside the three base criteria (cost, coverage, distance).
    """
    config = config or EvaluationConfig()
    weights = {
        "cost": config.cost_weight,
        "coverage": config.coverage_weight,
        "distance": config.distance_weight,
    }
    if poi_enabled:
        weights["poi_business"] = config.poi_business_weight
        weights["poi_transport"] = config.poi_transport_weight
        weights["poi_saturation"] = config.poi_saturation_weight
        weights["poi_mix"] = config.poi_mix_weight
    total = sum(weights.values()) or 1.0
    return {k: v / total for k, v in weights.items()}


def topsis_rank(
    plans: List[Plan],
    weights: Dict[str, float] | None = None,
    poi_index: Dict[int, object] | None = None,
) -> List[RankedPlan]:
    """Rank Pareto plans with TOPSIS, optionally enhanced by Amap POI indicators.

    Args:
        plans: Pareto-optimal plans from WMA optimisation.
        weights: Pre-computed AHP weights (auto-generated if None).
        poi_index: Optional ``{candidate_id: POIFeatures}`` mapping. When
            provided, four POI-based criteria are added to the decision matrix:
            **poi_business** (max), **poi_transport** (max),
            **poi_saturation** (min), **poi_mix** (max).
    """
    if not plans:
        return []

    has_poi = bool(poi_index)
    weights = weights or ahp_weights(poi_enabled=has_poi)

    # ── Base decision matrix columns ──
    columns: Dict[str, List[float]] = {
        "cost": [plan.total_cost for plan in plans],
        "coverage": [plan.demand_coverage for plan in plans],
        "distance": [plan.average_service_distance_km for plan in plans],
    }

    # ── POI-enhanced columns ──
    if has_poi:
        from .amap_poi import aggregate_poi_for_plan

        poi_business: List[float] = []
        poi_transport: List[float] = []
        poi_saturation: List[float] = []
        poi_mix: List[float] = []
        for plan in plans:
            agg = aggregate_poi_for_plan(plan.selected_site_ids, poi_index)
            poi_business.append(agg["poi_business"])
            poi_transport.append(agg["poi_transport"])
            poi_saturation.append(agg["poi_saturation"])
            poi_mix.append(agg["poi_mix"])
        columns["poi_business"] = poi_business
        columns["poi_transport"] = poi_transport
        columns["poi_saturation"] = poi_saturation
        columns["poi_mix"] = poi_mix

    # ── Direction of each criterion ──
    # True = maximise (higher is better), False = minimise (lower is better)
    directions: Dict[str, bool] = {
        "cost": False,
        "coverage": True,
        "distance": False,
        "poi_business": True,
        "poi_transport": True,
        "poi_saturation": False,  # less existing supply → more need
        "poi_mix": True,
    }

    # ── Vector normalisation ──
    normalized: Dict[str, List[float]] = {}
    for key, values in columns.items():
        denom = sum(v * v for v in values) ** 0.5 or 1.0
        normalized[key] = [v / denom for v in values]

    # ── Weighted normalisation ──
    weighted: Dict[str, List[float]] = {}
    for key in columns:
        w = weights.get(key, 0.0)
        weighted[key] = [v * w for v in normalized[key]]

    # ── Ideal best / worst per criterion ──
    ideal_best: Dict[str, float] = {}
    ideal_worst: Dict[str, float] = {}
    for key in columns:
        values = weighted[key]
        if directions.get(key, True):
            ideal_best[key] = max(values)
            ideal_worst[key] = min(values)
        else:
            ideal_best[key] = min(values)
            ideal_worst[key] = max(values)

    # ── Score each plan ──
    scored: List[tuple] = []
    for idx, plan in enumerate(plans):
        d_best = sum(
            (weighted[key][idx] - ideal_best[key]) ** 2 for key in columns
        ) ** 0.5
        d_worst = sum(
            (weighted[key][idx] - ideal_worst[key]) ** 2 for key in columns
        ) ** 0.5
        score = d_worst / (d_best + d_worst) if d_best + d_worst else 0.0
        scored.append((score, plan))

    scored.sort(key=lambda item: item[0], reverse=True)
    ranked = []
    for rank, (score, plan) in enumerate(scored, start=1):
        ranked.append(
            RankedPlan(
                rank=rank,
                plan=plan,
                topsis_score=round(score, 5),
                label=_label_plan(plan, rank),
            )
        )
    return ranked


def _label_plan(plan: Plan, rank: int) -> str:
    if rank == 1:
        return "平衡推荐方案"
    if plan.total_cost <= 0:
        return "备选方案"
    if plan.demand_coverage > 0.72:
        return "覆盖优先方案"
    if plan.total_cost < 45_000_000:
        return "成本优先方案"
    return "备选方案"
