from __future__ import annotations

import random
from dataclasses import dataclass
from typing import List

from .config import CandidateConfig
from .data import UrbanEVDataset, haversine_km


@dataclass(frozen=True)
class CandidateSite:
    site_id: int
    zone_id: int
    lat: float
    lon: float
    build_cost: float
    operation_cost: float
    grid_capacity_kw: float
    land_price: float
    max_chargers: int
    land_available: bool
    planning_allowed: bool
    nearby_demand: float
    distance_to_existing_km: float
    source: str


def generate_candidate_sites(
    dataset: UrbanEVDataset,
    forecast_zone_total: List[float],
    demand_gap: List[float],
    config: CandidateConfig | None = None,
    seed: int = 42,
) -> List[CandidateSite]:
    config = config or CandidateConfig()
    rng = random.Random(seed)
    candidates: List[CandidateSite] = []
    # 候选生成先按周需求与缺口组合排序，选前 55%（至少取前 8 个可用分区）；本设置不影响使用固定候选表的回放。
    hot_zones = sorted(range(len(dataset.zones)), key=lambda i: forecast_zone_total[i] + demand_gap[i] * 24, reverse=True)
    selected_zones = hot_zones[: max(8, int(len(hot_zones) * 0.55))]

    site_id = 0
    for zone_id in selected_zones:
        zone = dataset.zones[zone_id]
        constraint = dataset.constraints[zone_id]
        existing = [s for s in dataset.stations if s.zone_id == zone_id]
        sources = ["demand_gap_center", "parking_or_commercial"]
        if existing:
            sources[0] = "existing_station_expansion"
        for local_index in range(config.candidates_per_zone):
            # 候选坐标随机扰动幅度（经纬度）；seed 控制可复现性。
            lat = zone.lat + rng.uniform(-0.008, 0.008)
            lon = zone.lon + rng.uniform(-0.008, 0.008)
            nearest = min(
                (
                    haversine_km(lat, lon, station.lat, station.lon)
                    for station in dataset.stations
                ),
                default=9.9,
            )
            poi_factor = 1 + zone.poi.get("commercial", 0) * 0.006 + zone.poi.get("transit", 0) * 0.005
            # 合成候选的桩数限制和成本假设：4–80 桩、按区电网/单桩 kW 估计，随后计算建设和运维成本。
            max_chargers = max(4, min(80, int(constraint.grid_capacity_kw / config.charger_power_kw)))
            build_cost = 520_000 + max_chargers * 58_000 + constraint.land_price * 180 * poi_factor
            operation_cost = 130_000 + max_chargers * 9_500
            candidates.append(
                CandidateSite(
                    site_id=site_id,
                    zone_id=zone_id,
                    lat=round(lat, 6),
                    lon=round(lon, 6),
                    build_cost=round(build_cost, 2),
                    operation_cost=round(operation_cost, 2),
                    grid_capacity_kw=constraint.grid_capacity_kw,
                    land_price=constraint.land_price,
                    max_chargers=max_chargers,
                    land_available=constraint.land_available,
                    planning_allowed=constraint.planning_allowed,
                    nearby_demand=round(forecast_zone_total[zone_id], 3),
                    distance_to_existing_km=round(nearest, 3),
                    source=sources[local_index % len(sources)],
                )
            )
            site_id += 1
    return candidates
