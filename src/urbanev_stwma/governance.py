from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List

from .data import Station, UrbanEVDataset, Zone


@dataclass
class GovernanceOutput:
    zone_features: List[Dict[str, float]]
    graph: List[List[float]]
    demand_gap: List[float]
    supply_capacity: List[float]


def build_governance_layer(dataset: UrbanEVDataset) -> GovernanceOutput:
    supply_capacity = compute_zone_supply_capacity(dataset.zones, dataset.stations)
    demand_gap = compute_demand_gap(dataset.demand, supply_capacity)
    graph = build_multi_view_graph(dataset)
    zone_features = build_zone_features(dataset, supply_capacity, demand_gap)
    return GovernanceOutput(zone_features, graph, demand_gap, supply_capacity)


def compute_zone_supply_capacity(zones: List[Zone], stations: List[Station]) -> List[float]:
    capacity = [0.0 for _ in zones]
    for station in stations:
        if 0 <= station.zone_id < len(capacity):
            capacity[station.zone_id] += station.chargers * max(0.25, station.utilization)
    return capacity


def compute_demand_gap(demand: List[List[float]], supply_capacity: List[float]) -> List[float]:
    if not demand:
        return [0.0 for _ in supply_capacity]
    zone_count = len(supply_capacity)
    avg_demand = [0.0 for _ in range(zone_count)]
    for row in demand:
        for i, value in enumerate(row):
            avg_demand[i] += value
    avg_demand = [value / len(demand) for value in avg_demand]
    return [max(0.0, avg_demand[i] - supply_capacity[i] * 0.16) for i in range(zone_count)]


def build_zone_features(
    dataset: UrbanEVDataset,
    supply_capacity: List[float],
    demand_gap: List[float],
) -> List[Dict[str, float]]:
    features: List[Dict[str, float]] = []
    zone_count = len(dataset.zones)
    avg = [0.0 for _ in range(zone_count)]
    peak = [0.0 for _ in range(zone_count)]
    for row in dataset.demand:
        for i, value in enumerate(row):
            avg[i] += value
            peak[i] = max(peak[i], value)
    if dataset.demand:
        avg = [value / len(dataset.demand) for value in avg]

    for zone in dataset.zones:
        constraint = dataset.constraints[zone.zone_id]
        poi_total = sum(zone.poi.values()) or 1.0
        features.append(
            {
                "zone_id": float(zone.zone_id),
                "avg_demand": avg[zone.zone_id],
                "peak_demand": peak[zone.zone_id],
                "supply_capacity": supply_capacity[zone.zone_id],
                "demand_gap": demand_gap[zone.zone_id],
                "grid_capacity_kw": constraint.grid_capacity_kw,
                "land_price": constraint.land_price,
                "poi_total": poi_total,
                "poi_commercial_share": zone.poi.get("commercial", 0.0) / poi_total,
                "poi_transit_share": zone.poi.get("transit", 0.0) / poi_total,
                "land_available": 1.0 if constraint.land_available else 0.0,
                "planning_allowed": 1.0 if constraint.planning_allowed else 0.0,
            }
        )
    return features


def build_multi_view_graph(dataset: UrbanEVDataset) -> List[List[float]]:
    n = len(dataset.zones)
    graph = [[0.0 for _ in range(n)] for _ in range(n)]
    for i in range(n):
        row_sum = 0.0
        for j in range(n):
            adjacency = dataset.adjacency[i][j] if dataset.adjacency else (1.0 if i == j else 0.0)
            distance = dataset.distance_km[i][j] if dataset.distance_km else 0.0
            # 原型多视图图的距离尺度与三视图融合比例；改权重需保留可比的归一化与验证口径。
            distance_weight = math.exp(-distance / 5.0) if i != j else 1.0
            poi_weight = poi_similarity(dataset.zones[i], dataset.zones[j])
            value = 0.45 * adjacency + 0.35 * distance_weight + 0.20 * poi_weight
            graph[i][j] = value
            row_sum += value
        if row_sum > 0:
            graph[i] = [value / row_sum for value in graph[i]]
    return graph


def poi_similarity(left: Zone, right: Zone) -> float:
    keys = set(left.poi) | set(right.poi)
    dot = sum(left.poi.get(k, 0.0) * right.poi.get(k, 0.0) for k in keys)
    left_norm = math.sqrt(sum(left.poi.get(k, 0.0) ** 2 for k in keys))
    right_norm = math.sqrt(sum(right.poi.get(k, 0.0) ** 2 for k in keys))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)


def make_time_features(hour: int, weekday: int) -> Dict[str, float]:
    return {
        "hour_sin": math.sin(2 * math.pi * hour / 24),
        "hour_cos": math.cos(2 * math.pi * hour / 24),
        "week_sin": math.sin(2 * math.pi * weekday / 7),
        "week_cos": math.cos(2 * math.pi * weekday / 7),
        "is_weekend": 1.0 if weekday >= 5 else 0.0,
    }
