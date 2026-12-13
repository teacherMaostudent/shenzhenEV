"""Re-evaluate Shenzhen's fixed 302 candidates under three demand forecasts."""
import argparse
import csv
import hashlib
import itertools
import json
import math
import sys
from dataclasses import asdict, replace
from pathlib import Path


def read(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def write(path, rows):
    with path.open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ('source', 'data', 'archive', 'forecast', 'out'):
        p.add_argument('--' + arg, type=Path, required=True)
    p.add_argument('--scenario-config', type=Path, help='Explore the new forecasts only; keep the frozen candidate inventory')
    args = p.parse_args()
    scenario = None if args.scenario_config is None else json.loads(args.scenario_config.read_text(encoding='utf8'))
    capacity_input = None
    if scenario is not None:
        if not isinstance(scenario, dict):
            p.error('Expected a scenario object')
        capacity_input = scenario.pop('capacityInput', None)
        if capacity_input is not None:
            if not isinstance(capacity_input, dict) or set(capacity_input) != {'runId', 'percentile', 'dailyKwh', 'reportSha256'}:
                p.error('Invalid capacity provenance')
            observed = capacity_input['dailyKwh']
            if type(observed) not in (float, int) or not math.isfinite(observed) or observed <= 0:
                p.error('Observed daily throughput must be positive')
        limits = dict(population=(8,128), iterations=(5,200), budget=(1000000,300000000), spacingM=(0,5000),
                      radiusM=(500,10000), seed=(0,2147483647), pileKw=(10,350), dailyKwh=(60,5000),
                      costWeight=(0,100), coverageWeight=(0,100), distanceWeight=(0,100), demand=(0,2))
        # Web integer units are converted here; legacy scenario files retain their defaults.
        extras = {
            'decayPower': ('decay_power', 10, 1, 50, .1),
            'uncoveredMultiplier': ('uncovered_multiplier', 20, 10, 100, .1),
            'fitnessCostScale': ('fitness_cost_scale', 10000, 1, 1000000, 10000),
            'fitnessUncoveredWeight': ('fitness_uncovered_weight', 22, 0, 100, .1),
            'fitnessDistanceScale': ('fitness_distance_scale', 80, 1, 1000, .1),
            'fitnessBudgetScale': ('fitness_budget_scale', 10000, 1, 1000000, 10000),
            'fitnessGridScale': ('fitness_grid_scale', 10000, 1, 1000000, 1),
            'penaltyBudgetWeight': ('penalty_budget_weight', 10, 0, 100, .1),
            'penaltyGridScale': ('penalty_grid_scale', 10000, 1, 1000000, 1),
            'penaltyCoverageWeight': ('penalty_coverage_weight', 10, 0, 100, .1),
            'penaltyDistanceWeight': ('penalty_distance_weight', 20, 0, 100, 1),
            'initBase': ('init_base', 8, 0, 100, .01),
            'initDemand': ('init_demand', 42, 0, 100, .01),
            'initCap': ('init_cap', 72, 1, 100, .01),
            'leaderProbability': ('leader_probability', 55, 0, 100, .01),
            'exploreStart': ('explore_start', 47, 0, 100, .01),
            'exploreEnd': ('explore_end', 5, 0, 100, .01),
        }
        for key, (_, default, low, high, _) in extras.items():
            limits[key] = (low, high)
            scenario.setdefault(key, default)
        limits['comparePreferences'] = (0, 1)
        scenario.setdefault('comparePreferences', 0)
        if (scenario.keys() != limits.keys()
                or any(type(scenario[k]) is not int or not lo <= scenario[k] <= hi for k, (lo, hi) in limits.items())
                or not sum(scenario[k] for k in ('costWeight', 'coverageWeight', 'distanceWeight'))
                or scenario['exploreStart'] < scenario['exploreEnd'] or scenario['initBase'] > scenario['initCap']):
            p.error('Invalid scenario values; weights must not all be zero')
    sys.path.insert(0, str(args.source.resolve()))
    from urbanev_stwma.candidates import CandidateSite
    from urbanev_stwma.config import CandidateConfig, EvaluationConfig, WMAConfig
    from urbanev_stwma.data import haversine_km, load_official_urbanev_dataset
    from urbanev_stwma.evaluation import ahp_weights, topsis_rank
    from urbanev_stwma.optimizer import WMAOptimizer

    inter = args.archive / 'intermediate'
    dset = load_official_urbanev_dataset(args.data)
    ids = [int(z.district.removeprefix('TAZ-')) for z in dset.zones]
    assert len(set(ids)) == 275 and len(dset.stations) == 1362
    archived_rows = read(inter / '07_stgnn_forecast_zone_total.csv')
    assert [int(r['taz_id']) for r in archived_rows] == ids
    old = [float(r['forecast_total']) for r in archived_rows]
    fpath = args.forecast / 'weekly_totals.csv'
    totals = {int(r['tazid']): r for r in read(fpath)}
    assert set(totals) == set(ids)
    forecasts = {'legacy': old, 'archived_corrected': old, **{
        name: [float(totals[i][name]) for i in ids] for name in ('graph_gru', 'phase_fusion')
    }}
    assert all(math.isfinite(v) and v >= 0 for arr in forecasts.values() for v in arr)
    assert digest(args.data / 'charge_1hour/volume.csv') == json.loads(
        (args.forecast / 'manifest.json').read_text(encoding='utf8'))['data_sha256']['volume']
    # 正式回放使用锁定的 302 个候选；用地、规划许可和单站桩数上限来自候选记录，不从脚本生成。
    site_path = inter / '08_candidate_sites_and_constraints.csv'
    archived_sites = []
    for row in read(site_path):
        assert ids[int(row['zone_id'])] == int(row.pop('taz_id'))
        assert row['land_available'] in ('True', 'False') and row['planning_allowed'] in ('True', 'False')
        archived_sites.append(CandidateSite(**{k: (
            int(v) if k in ('site_id', 'zone_id', 'max_chargers') else v == 'True'
            if k in ('land_available', 'planning_allowed') else v if k == 'source' else float(v)
        ) for k, v in row.items()}))
    assert [x.site_id for x in archived_sites] == list(range(302))
    # 选址调参入口。种群、迭代、预算和站距来自原型包的 WMAConfig。
    # CandidateConfig 定义单桩功率与服务能力，EvaluationConfig 定义 TOPSIS 偏好。
    config = WMAConfig()
    candidate_config = CandidateConfig()
    evaluation = EvaluationConfig()
    if scenario is not None:
        config = replace(config, population_size=scenario['population'], iterations=scenario['iterations'],
                         budget=scenario['budget'], min_site_distance_km=scenario['spacingM'] / 1000,
                         coverage_radius_km=scenario['radiusM'] / 1000, random_seed=scenario['seed'],
                         **{field: scenario[key] * scale for key, (field, _, _, _, scale) in extras.items()})
        candidate_config = replace(candidate_config, charger_power_kw=scenario['pileKw'],
                                   charger_daily_capacity_kwh=scenario['dailyKwh'] if capacity_input is None else capacity_input['dailyKwh'])
        evaluation = replace(evaluation, cost_weight=scenario['costWeight'], coverage_weight=scenario['coverageWeight'],
                             distance_weight=scenario['distanceWeight'])
    demand_modes = {0: ('graph_gru', 'phase_fusion'), 1: ('phase_fusion',), 2: ('graph_gru',)}
    run_names = tuple(forecasts) if scenario is None else demand_modes[scenario['demand']]
    # The legacy evaluator multiplies its capacity field by pile count and
    # compares against horizon totals; use seven days of capacity in that field.
    weekly = replace(candidate_config, charger_daily_capacity_kwh=7 * candidate_config.charger_daily_capacity_kwh)
    weights = ahp_weights(evaluation)

    # 可行性口径：预算、分区电网、站距及每站最少 4 桩；正式回放有归档断言，探索性改参请另设实验。
    def feasible(plan, sites):
        selected = [sites[i] for i in plan.selected_site_ids]
        return ((scenario is None or bool(selected))
                and plan.grid_violation_kw == plan.budget_violation == 0
                and plan.total_cost <= config.budget
                and all(s.land_available and s.planning_allowed and 4 <= plan.chargers[s.site_id] <= s.max_chargers for s in selected)
                and all(haversine_km(a.lat, a.lon, b.lat, b.lon) >= config.min_site_distance_km
                        for a, b in itertools.combinations(selected, 2)))

    def metrics(plan, arr, capacity):
        # Use fixed selected locations and piles, without re-sizing on the
        # common demand scenario. This independently checks solver metrics.
        selected = [archived_sites[i] for i in plan.selected_site_ids]
        csum, dsum = 0.0, 0.0
        for z, demand in zip(dset.zones, arr, strict=True):
            conn = [(haversine_km(z.lat, z.lon, s.lat, s.lon), plan.chargers[s.site_id]) for s in selected]
            conn = [(d, n) for d, n in conn if d <= config.coverage_radius_km]
            supplied = sum(n * capacity * config.capacity_decay(d) for d, n in conn)
            csum += min(demand, supplied)
            dsum += demand * min((d for d, _ in conn), default=config.uncovered_multiplier * config.coverage_radius_km)
        return {'coverage': round(csum / sum(arr), 5), 'distance_km': round(dsum / sum(arr), 5)}

    args.out.mkdir(parents=True, exist_ok=False)
    chosen, comparisons = {}, []
    for name in run_names:
        arr = forecasts[name]
        stations = archived_sites if name in ('legacy', 'archived_corrected') else [
            replace(s, nearby_demand=round(arr[s.zone_id], 3)) for s in archived_sites]
        capacity = candidate_config if name == 'legacy' else weekly
        search = WMAOptimizer(dset, stations, arr, config, capacity)
        front = search.optimize()
        valid = [q for q in front if feasible(q, stations)]
        if not valid:
            raise ValueError(f'{name}: no feasible plan among {len(front)} results; try a larger budget or search, or relax spacing')
        # Preserve original score normalization over all 13 legacy plans for the
        # archived reproduction. Final plans must pass independent constraints.
        ranking = topsis_rank(front if name == 'legacy' else valid, weights, poi_index=None)
        top = ranking[0]
        best = top.plan
        assert feasible(best, stations)
        if name == 'legacy':
            expected = json.loads((args.archive / 'summary.json').read_text(encoding='utf8'))
            r = expected['best_plan']
            assert (len(front), len(best.selected_site_ids), best.total_cost, best.demand_coverage,
                    best.average_service_distance_km, top.topsis_score) == (
                expected['pareto_plans'], r['selected_sites'], r['total_cost'], r['demand_coverage'],
                r['average_service_distance_km'], r['topsis_score']), (name, top, r)
            assert best.chargers == {int(x['site_id']): int(x['recommended_chargers'])
                                     for x in read(args.archive / 'recommended_sites.csv')}
        direct = metrics(best, arr, capacity.charger_daily_capacity_kwh)
        assert direct == {'coverage': best.demand_coverage, 'distance_km': best.average_service_distance_km}
        updated = metrics(best, forecasts['phase_fusion'], weekly.charger_daily_capacity_kwh)
        minimum_spacing = min(haversine_km(stations[i].lat, stations[i].lon, stations[j].lat, stations[j].lon)
                              for i, j in itertools.combinations(best.selected_site_ids, 2)) if len(best.selected_site_ids) > 1 else None
        selected = sorted((stations[i] for i in best.selected_site_ids), key=lambda s: (-s.nearby_demand, s.site_id))
        # Transparent suggested priority: sort by host-zone forecasts, then
        # split into three near-equal batches; no claims about actual approvals.
        site_rows = [dict(**asdict(s), candidate=f'C{s.site_id:03d}', tazid=ids[s.zone_id],
                          chargers=best.chargers[s.site_id], cost=s.build_cost+s.operation_cost,
                          phase=min(3, (k * 3) // len(selected) + 1)) for k, s in enumerate(selected)]
        dest = args.out / name
        dest.mkdir()
        write(dest / 'recommended_sites.csv', site_rows)
        write(dest / 'plan_ranking.csv', [dict(rank=r.rank, site_ids=';'.join(str(i) for i in r.plan.selected_site_ids),
                                               chargers=sum(r.plan.chargers.values()), cost=r.plan.total_cost,
                                               coverage=r.plan.demand_coverage, distance_km=r.plan.average_service_distance_km,
                                               grid_violation_kw=r.plan.grid_violation_kw,
                                               budget_violation=r.plan.budget_violation, topsis=r.topsis_score,
                                               feasible=feasible(r.plan, stations)) for r in ranking])
        if scenario is not None and scenario['comparePreferences']:
            profiles = {'balanced': (.34, .42, .24), 'coverage': (.25, .55, .20),
                        'distance': (.25, .30, .45), 'cost': (.55, .30, .15)}
            preference_rows = []
            for profile, (cost, coverage, distance) in profiles.items():
                configured = replace(evaluation, cost_weight=cost, coverage_weight=coverage, distance_weight=distance)
                for result in topsis_rank(valid, ahp_weights(configured), poi_index=None):
                    plan = result.plan
                    preference_rows.append(dict(profile=profile, rank=result.rank, site_ids=';'.join(map(str, plan.selected_site_ids)),
                        cost_weight=cost, coverage_weight=coverage, distance_weight=distance,
                        cost=plan.total_cost, coverage=plan.demand_coverage, distance_km=plan.average_service_distance_km, topsis=result.topsis_score))
            write(dest / 'topsis_preferences.csv', preference_rows)
        write(dest / 'search_history.csv', search.iteration_history)
        phases = [dict(phase=k, sites=[r['candidate'] for r in site_rows if r['phase'] == k],
                       chargers=sum(r['chargers'] for r in site_rows if r['phase'] == k)) for k in (1, 2, 3)]
        chosen[name] = dict(sites=len(selected), chargers=sum(best.chargers.values()), cost=best.total_cost,
                            coverage=best.demand_coverage, distance_km=best.average_service_distance_km,
                            grid_violation_kw=best.grid_violation_kw, budget_violation=best.budget_violation,
                            minimum_spacing_km=minimum_spacing, topsis=top.topsis_score, front=len(ranking),
                            infeasible_front_entries=len(front)-len(valid),
                            weekly_demand_kwh=sum(arr), site_ids=best.selected_site_ids, phases=phases,
                            on_phase_fusion_demand=updated)
        comparisons.append(dict(run=name, **{k: v for k, v in chosen[name].items() if isinstance(v, (int,float))},
                                common_coverage=updated['coverage'], common_distance_km=updated['distance_km']))
        print(name, json.dumps(chosen[name], ensure_ascii=False), flush=True)
    write(args.out / 'comparison.csv', comparisons)
    report = dict(archive='20260527T065239Z', archived_reproduced=True, candidate_hash=digest(site_path),
                  archive_weekly_totals_hash=digest(inter / '07_stgnn_forecast_zone_total.csv'), forecast_hash=digest(fpath),
                  solver_hashes={x: digest(args.source / 'urbanev_stwma' / x) for x in ('config.py','data.py','optimizer.py','evaluation.py')},
                  optimizer=asdict(config), capacity_daily_per_charger_kwh=720, capacity_weekly_per_charger_kwh=5040,
                  cost='fixed archived build + operation costs at the candidate level',
                  metric='decayed per-zone capacity proxy with six-km substitution for uncovered zones; no shared-capacity allocation or existing network deduction',
                  topsis_weights=weights, common_scenario='fixed chosen combinations and charger counts evaluated on shared phase-fusion forecast',
                  observed_future=False, forecast_horizon='2023-03-01 to 2023-03-07', results=chosen)
    if scenario is not None:
        report.update(archived_reproduced=False, scenario=True, capacity_daily_per_charger_kwh=candidate_config.charger_daily_capacity_kwh,
                      capacity_weekly_per_charger_kwh=weekly.charger_daily_capacity_kwh, charger_power_kw=candidate_config.charger_power_kw,
                      metric='distance-decayed per-zone capacity proxy; uncovered distance uses the configured radius multiplier; no shared-capacity allocation',
                      compare_preferences=bool(scenario['comparePreferences']))
        if capacity_input is not None:
            report['capacity_input'] = capacity_input
    (args.out / 'summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')


if __name__ == '__main__':
    main()
