from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Dict, List, Sequence, Tuple

from .candidates import CandidateSite
from .config import CandidateConfig, WMAConfig
from .data import UrbanEVDataset, haversine_km


@dataclass
class Plan:
    selected_site_ids: List[int]
    chargers: Dict[int, int]
    total_cost: float
    demand_coverage: float
    average_service_distance_km: float
    grid_violation_kw: float = 0.0
    budget_violation: float = 0.0
    score: float = 0.0
    metadata: Dict[str, float] = field(default_factory=dict)

    @property
    def objectives(self) -> Tuple[float, float, float]:
        return (self.total_cost, 1.0 - self.demand_coverage, self.average_service_distance_km)


class WMAOptimizer:
    def __init__(
        self,
        dataset: UrbanEVDataset,
        candidates: List[CandidateSite],
        forecast_zone_total: List[float],
        config: WMAConfig | None = None,
        candidate_config: CandidateConfig | None = None,
    ):
        self.dataset = dataset
        self.candidates = candidates
        self.forecast_zone_total = forecast_zone_total
        self.config = config or WMAConfig()
        self.candidate_config = candidate_config or CandidateConfig()
        self.rng = random.Random(self.config.random_seed)
        self.archive: List[Plan] = []
        self.iteration_history: List[Dict[str, float]] = []

    def optimize(self) -> List[Plan]:
        if not self.candidates:
            return []
        population = [self._random_solution() for _ in range(self.config.population_size)]
        population = [self._repair(bits) for bits in population]

        for iteration in range(self.config.iterations):
            plans = [self.evaluate(bits) for bits in population]
            self._update_archive(plans)
            leader_plan = min(plans, key=lambda plan: scalar_fitness(plan, self.config))
            self.iteration_history.append(
                {
                    "iteration": float(iteration + 1),
                    "best_fitness": round(scalar_fitness(leader_plan), 8),
                    "best_cost": leader_plan.total_cost,
                    "best_coverage": leader_plan.demand_coverage,
                    "best_average_service_distance_km": leader_plan.average_service_distance_km,
                    "archive_size": float(len(self.archive)),
                    "population_size": float(len(population)),
                }
            )
            leader_bits = self._bits_from_plan(leader_plan)
            progress = iteration / max(1, self.config.iterations - 1)
            new_population = []
            for bits in population:
                migrated = self._migrate(bits, leader_bits, progress)
                new_population.append(self._repair(migrated))
            population = new_population

        self._update_archive([self.evaluate(bits) for bits in population])
        return sorted(self.archive, key=lambda plan: scalar_fitness(plan, self.config))[:30]

    def evaluate(self, bits: Sequence[int]) -> Plan:
        selected = [site for site, bit in zip(self.candidates, bits) if bit]
        chargers = {site.site_id: self._charger_count(site) for site in selected}
        total_cost = sum(site.build_cost + site.operation_cost for site in selected)
        zone_capacity = [0.0 for _ in self.dataset.zones]
        for site in selected:
            zone_capacity[site.zone_id] += chargers[site.site_id] * self.candidate_config.charger_daily_capacity_kwh

        total_demand = sum(self.forecast_zone_total) or 1.0
        covered = 0.0
        weighted_distance = 0.0
        for zone in self.dataset.zones:
            demand = self.forecast_zone_total[zone.zone_id]
            nearby_capacity = 0.0
            nearest_distance = 99.0
            for site in selected:
                dist = haversine_km(zone.lat, zone.lon, site.lat, site.lon)
                if dist <= self.config.coverage_radius_km:
                    decay = self.config.capacity_decay(dist)
                    nearby_capacity += chargers[site.site_id] * self.candidate_config.charger_daily_capacity_kwh * decay
                    nearest_distance = min(nearest_distance, dist)
            zone_covered = min(demand, nearby_capacity)
            covered += zone_covered
            weighted_distance += demand * (nearest_distance if nearest_distance < 99 else self.config.coverage_radius_km * self.config.uncovered_multiplier)

        grid_violation = self._grid_violation(selected, chargers)
        budget_violation = max(0.0, total_cost - self.config.budget)
        coverage = covered / total_demand
        avg_distance = weighted_distance / total_demand
        penalty = self.config.penalty_budget_weight * budget_violation / max(1.0, self.config.budget) + grid_violation / self.config.penalty_grid_scale
        return Plan(
            selected_site_ids=[site.site_id for site in selected],
            chargers=chargers,
            total_cost=round(total_cost, 2),
            demand_coverage=round(max(0.0, min(1.0, coverage - penalty * self.config.penalty_coverage_weight)), 5),
            average_service_distance_km=round(avg_distance + penalty * self.config.penalty_distance_weight, 5),
            grid_violation_kw=round(grid_violation, 3),
            budget_violation=round(budget_violation, 2),
            metadata={"selected_count": float(len(selected))},
        )

    # 这里设置随机初始选中概率的上下曲线；不改变坐标、桩数或预算输入。
    def _random_solution(self) -> List[int]:
        bits = []
        for site in self.candidates:
            desirability = min(self.config.init_cap, self.config.init_base +
                               site.nearby_demand / (max(self.forecast_zone_total) + 1) * self.config.init_demand)
            bits.append(1 if self.rng.random() < desirability else 0)
        return bits

    def _repair(self, bits: List[int]) -> List[int]:
        fixed = bits[:]
        for i, site in enumerate(self.candidates):
            if fixed[i] and (not site.land_available or not site.planning_allowed):
                fixed[i] = 0

        while True:
            selected = [site for site, bit in zip(self.candidates, fixed) if bit]
            total_cost = sum(site.build_cost + site.operation_cost for site in selected)
            if total_cost <= self.config.budget:
                break
            worst = max(selected, key=lambda s: (s.build_cost + s.operation_cost) / max(1.0, s.nearby_demand))
            fixed[worst.site_id] = 0

        selected_ids = [i for i, bit in enumerate(fixed) if bit]
        for a_pos, a_id in enumerate(selected_ids):
            if not fixed[a_id]:
                continue
            a = self.candidates[a_id]
            for b_id in selected_ids[a_pos + 1 :]:
                if not fixed[b_id]:
                    continue
                b = self.candidates[b_id]
                if haversine_km(a.lat, a.lon, b.lat, b.lon) < self.config.min_site_distance_km:
                    loser = a if a.nearby_demand < b.nearby_demand else b
                    fixed[loser.site_id] = 0

        self._ensure_hot_zone_coverage(fixed)
        return fixed

    def _ensure_hot_zone_coverage(self, bits: List[int]) -> None:
        # 修复策略尝试保留需求最高的 10 个分区；通过预算后才补点。
        hot_zones = sorted(range(len(self.forecast_zone_total)), key=lambda i: self.forecast_zone_total[i], reverse=True)[:10]
        selected_zones = {site.zone_id for site, bit in zip(self.candidates, bits) if bit}
        for zone_id in hot_zones:
            if zone_id in selected_zones:
                continue
            zone_candidates = [site for site in self.candidates if site.zone_id == zone_id and site.land_available and site.planning_allowed]
            if not zone_candidates:
                continue
            best = min(zone_candidates, key=lambda s: s.build_cost + s.operation_cost)
            trial = bits[:]
            trial[best.site_id] = 1
            if sum((s.build_cost + s.operation_cost) for s, bit in zip(self.candidates, trial) if bit) <= self.config.budget:
                bits[best.site_id] = 1

    def _migrate(self, bits: List[int], leader_bits: List[int], progress: float) -> List[int]:
        # 迁移调参：探索概率从 0.47 逐步降到 0.05，下面 0.55 控制走向领袖分支的机会。
        exploration = (self.config.explore_start - self.config.explore_end) * (1 - progress) + self.config.explore_end
        new_bits = bits[:]
        for i, bit in enumerate(bits):
            if self.rng.random() < self.config.leader_probability:
                new_bits[i] = leader_bits[i] if self.rng.random() > exploration else 1 - bit
            elif self.rng.random() < exploration:
                new_bits[i] = 1 - bit
        return new_bits

    def _charger_count(self, site: CandidateSite) -> int:
        # 容量上下限：需求除以相同时间口径的单桩容量，按整数取值，最少 4 桩，并受候选站最大桩数约束。
        demand_based = max(4, int(site.nearby_demand / max(1, self.candidate_config.charger_daily_capacity_kwh)))
        return max(4, min(site.max_chargers, demand_based))

    def _grid_violation(self, selected: List[CandidateSite], chargers: Dict[int, int]) -> float:
        by_zone: Dict[int, float] = {}
        for site in selected:
            by_zone[site.zone_id] = by_zone.get(site.zone_id, 0.0) + chargers[site.site_id] * self.candidate_config.charger_power_kw
        violation = 0.0
        for zone_id, load in by_zone.items():
            capacity = self.dataset.constraints[zone_id].grid_capacity_kw
            violation += max(0.0, load - capacity)
        return violation

    def _bits_from_plan(self, plan: Plan) -> List[int]:
        selected = set(plan.selected_site_ids)
        return [1 if site.site_id in selected else 0 for site in self.candidates]

    def _update_archive(self, plans: List[Plan]) -> None:
        combined = self.archive + plans
        nondominated: List[Plan] = []
        for plan in combined:
            if not any(dominates(other, plan) for other in combined if other is not plan):
                key = tuple(plan.selected_site_ids)
                if not any(tuple(existing.selected_site_ids) == key for existing in nondominated):
                    nondominated.append(plan)
        # 保留不超过 80 个非支配布局；调整档案上限会改变后续可比较的布局池。
        self.archive = sorted(nondominated, key=lambda plan: scalar_fitness(plan, self.config))[:80]


def dominates(left: Plan, right: Plan) -> bool:
    lobj = left.objectives
    robj = right.objectives
    return all(l <= r for l, r in zip(lobj, robj)) and any(l < r for l, r in zip(lobj, robj))


def scalar_fitness(plan: Plan, config: WMAConfig | None = None) -> float:
    config = config or WMAConfig()
    return (
        plan.total_cost / config.fitness_cost_scale
        + (1 - plan.demand_coverage) * config.fitness_uncovered_weight
        + plan.average_service_distance_km / config.fitness_distance_scale
        + plan.grid_violation_kw / config.fitness_grid_scale
        + plan.budget_violation / config.fitness_budget_scale
    )
