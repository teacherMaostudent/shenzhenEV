"""Siting (location optimisation) baselines for comparison with WMA+TOPSIS.

Implements three baseline siting algorithms:
    - GreedyMaxCoverage: iteratively picks the site with best coverage/cost ratio
    - TOPISSDirectRank: ranks candidates directly, picks top-N (no combinatorial search)
    - NSGAII: NSGA-II multi-objective genetic algorithm

Each baseline accepts the same inputs as WMAOptimizer and returns ranked plans.
"""

from __future__ import annotations

import copy
import math
import random
from dataclasses import dataclass
from typing import Dict, List, Tuple

from .candidates import CandidateSite
from .data import UrbanEVDataset
from .evaluation import RankedPlan, topsis_rank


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
    metadata: Dict[str, float] = None

    def __post_init__(self):
        if self.metadata is None:
            self.metadata = {}


# ── Shared helpers ────────────────────────────────────────────────────────


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2 +
         math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2)
    return r * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _build_coverage_matrix(
    candidates: List[CandidateSite],
    zones: list,
    radius_km: float,
) -> List[List[int]]:
    """Return coverage[site_idx][zone_idx] = 1 if site covers zone."""
    cov = []
    for c in candidates:
        row = []
        for z in zones:
            d = _haversine_km(c.lat, c.lon, z.lat, z.lon)
            row.append(1 if d <= radius_km else 0)
        cov.append(row)
    return cov


def _make_plan(
    selected: List[int],
    candidates: List[CandidateSite],
    zone_demand: List[float],
    cov: List[List[int]],
    budget: float,
    zones: list,
    grid_limit_kw: float = 99999,
) -> Plan:
    total_cost = 0.0
    chargers_map: Dict[int, int] = {}
    covered_demand = 0.0
    total_weighted_dist = 0.0
    total_covered_weight = 0.0
    grid_viol = 0.0
    n_zones = len(zone_demand)

    for sid in selected:
        c = candidates[sid]
        max_ch = min(c.max_chargers, max(4, int(zone_demand[c.zone_id] / 720 + 1)))
        chargers_map[sid] = max_ch
        total_cost += c.build_cost + c.operation_cost

    for zi in range(n_zones):
        best_sid = None
        best_dist = float("inf")
        for sid in selected:
            if cov[sid][zi]:
                c = candidates[sid]
                d = _haversine_km(c.lat, c.lon, zones[zi].lat, zones[zi].lon)
                if d < best_dist:
                    best_dist = d
                    best_sid = sid
        if best_sid is not None:
            covered_demand += zone_demand[zi]
            c = candidates[best_sid]
            d = _haversine_km(c.lat, c.lon, zones[zi].lat, zones[zi].lon)
            total_weighted_dist += zone_demand[zi] * d
            total_covered_weight += zone_demand[zi]

    avg_dist = total_weighted_dist / total_covered_weight if total_covered_weight > 0 else 999.0
    coverage = covered_demand / sum(zone_demand) if sum(zone_demand) > 0 else 0.0
    budget_viol = max(0.0, total_cost - budget)

    for sid in selected:
        c = candidates[sid]
        ch = chargers_map.get(sid, 0)
        if ch * 60 > c.grid_capacity_kw:
            grid_viol += ch * 60 - c.grid_capacity_kw

    return Plan(
        selected_site_ids=sorted(selected),
        chargers=chargers_map,
        total_cost=round(total_cost, 2),
        demand_coverage=round(coverage, 5),
        average_service_distance_km=round(avg_dist, 4),
        grid_violation_kw=round(grid_viol, 2),
        budget_violation=round(budget_viol, 2),
    )


# ── 1. Greedy Max Coverage ────────────────────────────────────────────────


def greedy_max_coverage(
    candidates: List[CandidateSite],
    zones: list,
    zone_demand: List[float],
    max_sites: int = 12,
    budget: float = 85_000_000.0,
    radius_km: float = 3.0,
) -> List[Plan]:
    """Iteratively select sites that maximise incremental coverage per cost."""
    cov = _build_coverage_matrix(candidates, zones, radius_km)
    n = len(candidates)
    selected: List[int] = []
    covered_zones: set = set()
    total_cost = 0.0

    for _ in range(max_sites):
        best_score = -1.0
        best_idx = -1
        for sid in range(n):
            if sid in selected:
                continue
            c = candidates[sid]
            cost = c.build_cost + c.operation_cost
            if total_cost + cost > budget:
                continue
            new_zones = sum(
                1 for zi in range(len(zones))
                if cov[sid][zi] and zi not in covered_zones
            )
            score = new_zones / max(cost / 1_000_000, 1.0)
            if score > best_score:
                best_score = score
                best_idx = sid
        if best_idx < 0:
            break
        selected.append(best_idx)
        total_cost += candidates[best_idx].build_cost + candidates[best_idx].operation_cost
        for zi in range(len(zones)):
            if cov[best_idx][zi]:
                covered_zones.add(zi)

    plan = _make_plan(selected, candidates, zone_demand, cov, budget, zones)
    return [plan]


# ── 2. TOPSIS Direct Ranking ──────────────────────────────────────────────


def topsis_direct_ranking(
    candidates: List[CandidateSite],
    zones: list,
    zone_demand: List[float],
    top_n: int = 12,
    budget: float = 85_000_000.0,
    radius_km: float = 3.0,
) -> List[Plan]:
    """Rank candidates directly (no combinatorial search) and select top-N.

    Criteria: demand coverage potential, cost (negative), grid capacity.
    """
    cov = _build_coverage_matrix(candidates, zones, radius_km)
    # Simplified: score each candidate by rough coverage potential
    n = len(candidates)
    scores: List[Tuple[float, int]] = []
    max_cost = max((c.build_cost + c.operation_cost) for c in candidates) or 1.0

    for sid in range(n):
        c = candidates[sid]
        potential = sum(zone_demand[zi] for zi in range(min(len(zone_demand), len(cov[sid]))) if cov[sid][zi])
        cost_norm = (c.build_cost + c.operation_cost) / max_cost
        grid_ok = 1.0 if c.grid_capacity_kw >= c.max_chargers * 60 else 0.5
        score = potential * 0.55 - cost_norm * 0.25 + grid_ok * 0.20
        scores.append((score, sid))

    scores.sort(reverse=True)
    selected = [sid for _, sid in scores[:top_n]]
    plan = _make_plan(selected, candidates, zone_demand, cov, budget, zones)
    return [plan]


# ── 3. NSGA-II ────────────────────────────────────────────────────────────


def nsga2_siting(
    candidates: List[CandidateSite],
    zone_demand: List[float],
    zones: list,
    pop_size: int = 50,
    generations: int = 40,
    max_sites: int = 12,
    budget: float = 85_000_000.0,
    radius_km: float = 3.0,
    seed: int = 42,
) -> List[Plan]:
    """NSGA-II multi-objective site selection.

    Objectives: (1) coverage ↑, (2) cost ↓, (3) avg-service-distance ↓, (4) grid-violation ↓.
    """
    rng = random.Random(seed)
    cov = _build_coverage_matrix(candidates, zones, radius_km)
    n = len(candidates)

    # Init population
    pop: List[List[int]] = []
    for _ in range(pop_size):
        k = rng.randint(max(4, max_sites // 2), max_sites)
        ind = sorted(rng.sample(range(n), min(k, n)))
        pop.append(ind)

    def _objectives(ind: List[int]) -> Tuple[float, float, float, float]:
        plan = _make_plan(ind, candidates, zone_demand, cov, budget, zones)
        cost_millions = plan.total_cost / 1_000_000
        return (
            -plan.demand_coverage,  # negate for minimisation
            cost_millions,
            plan.average_service_distance_km,
            plan.grid_violation_kw / 1000.0,
        )

    def _dominates(a: Tuple, b: Tuple) -> bool:
        """True if a dominates b (a is better in at least one and not worse in any)."""
        better = False
        for va, vb in zip(a, b):
            if va > vb:
                return False
            if va < vb:
                better = True
        return better

    for gen in range(generations):
        # Evaluate
        obj_values = [_objectives(ind) for ind in pop]

        # Non-dominated sorting (simplified: rank by dominance count)
        dom_counts = [0] * pop_size
        dom_sets = [[] for _ in range(pop_size)]
        for i in range(pop_size):
            for j in range(pop_size):
                if i == j:
                    continue
                if _dominates(obj_values[i], obj_values[j]):
                    dom_sets[i].append(j)
                elif _dominates(obj_values[j], obj_values[i]):
                    dom_counts[i] += 1

        # Sort by domination rank then by crowding (obj distance)
        fronts: List[List[int]] = [[] for _ in range(pop_size + 1)]
        for i, d in enumerate(dom_counts):
            fronts[d].append(i)

        new_pop: List[List[int]] = []
        for front in fronts:
            if not front:
                continue
            space = pop_size - len(new_pop)
            if space <= 0:
                break
            if len(front) <= space:
                new_pop.extend([pop[i] for i in front])
            else:
                # Crowding distance sorting for the last partial front
                front_scores = []
                for idx in front:
                    dist = sum(
                        abs(obj_values[idx][o] - obj_values[j][o])
                        for j in front if j != idx
                        for o in range(4)
                    )
                    front_scores.append((dist, idx))
                front_scores.sort(reverse=True)
                new_pop.extend([pop[idx] for _, idx in front_scores[:space]])
                break

        # Crossover + Mutation
        pop = new_pop
        while len(pop) < pop_size:
            p1 = rng.choice(pop)
            p2 = rng.choice(pop)
            # Uniform crossover
            child = sorted(set(p1) | set(p2))
            if len(child) > max_sites:
                child = sorted(rng.sample(child, max_sites))
            # Mutation
            if rng.random() < 0.2 and len(child) < max_sites:
                pool = [i for i in range(n) if i not in child]
                if pool:
                    child = sorted(child + [rng.choice(pool)])
            if rng.random() < 0.15 and len(child) > 4:
                child = sorted(rng.sample(child, len(child) - 1))
            if child and len(child) >= 2:
                pop.append(child)

    # Evaluate final population and return Pareto set
    final_obj = [_objectives(ind) for ind in pop]
    pareto: List[Plan] = []
    seen = set()
    for i, ind in enumerate(pop):
        dominated = any(
            _dominates(final_obj[j], final_obj[i]) for j in range(len(pop)) if i != j
        )
        if not dominated:
            key = tuple(sorted(ind))
            if key not in seen:
                seen.add(key)
                plan = _make_plan(ind, candidates, zone_demand, cov, budget, zones)
                pareto.append(plan)

    return pareto[:30]  # cap at 30


# ── 4. Run all siting baselines and compare ───────────────────────────────


def run_siting_comparison(
    candidates: List[CandidateSite],
    zones: list,
    zone_demand: List[float],
    max_sites: int = 12,
    budget: float = 85_000_000.0,
    radius_km: float = 3.0,
    seed: int = 42,
) -> Dict[str, List[Plan]]:
    """Run all siting baselines and return their results."""
    results: Dict[str, List[Plan]] = {}

    # Greedy
    results["Greedy"] = greedy_max_coverage(
        candidates, zones, zone_demand, max_sites, budget, radius_km,
    )

    # TOPSIS direct
    results["TOPSIS-Direct"] = topsis_direct_ranking(
        candidates, zones, zone_demand, top_n=max_sites, budget=budget, radius_km=radius_km,
    )

    # NSGA-II
    results["NSGA-II"] = nsga2_siting(
        candidates, zone_demand, zones,
        pop_size=50, generations=40, max_sites=max_sites,
        budget=budget, radius_km=radius_km, seed=seed,
    )

    return results


def build_siting_comparison_table(
    wma_ranked: List[RankedPlan],
    baseline_results: Dict[str, List[Plan]],
) -> List[Dict[str, object]]:
    """Produce the siting algorithm comparison table rows."""
    rows: List[Dict[str, object]] = []

    for method, plans in baseline_results.items():
        if not plans:
            continue
        best = plans[0]
        rows.append({
            "method": method,
            "coverage": round(best.demand_coverage, 4),
            "total_cost_m": round(best.total_cost / 1_000_000, 2),
            "avg_dist_km": round(best.average_service_distance_km, 4),
            "grid_violation_kw": round(best.grid_violation_kw, 2),
        })

    # Add WMA+TOPSIS (existing method)
    if wma_ranked:
        best = wma_ranked[0].plan
        rows.append({
            "method": "WMA-MO+TOPSIS",
            "coverage": round(best.demand_coverage, 4),
            "total_cost_m": round(best.total_cost / 1_000_000, 2),
            "avg_dist_km": round(best.average_service_distance_km, 4),
            "grid_violation_kw": round(best.grid_violation_kw, 2),
        })

    return rows
