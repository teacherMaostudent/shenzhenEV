"""Reproducible spatial comparison; run from repository with Python -I.

This is a new k=12 reconfiguration benchmark, not the original thesis model.
No external code or distance.csv is loaded. All objectives use Haversine km.
"""
from __future__ import annotations
import argparse
import hashlib
import importlib.metadata
import json
import platform
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from pymoo.algorithms.moo.nsga2 import NSGA2
from pymoo.core.problem import Problem
from pymoo.core.sampling import Sampling
from pymoo.core.crossover import Crossover
from pymoo.core.mutation import Mutation
from pymoo.optimize import minimize

EARTH_KM = 6371.0088
# 每个布局固定选 12 个位置；共享重建流程也使用这个实验口径。
K = 12


def clean_spatial_inputs(zones, sites, volume):
    """Validate IDs, exclude invalid coordinates, then align by explicit IDs.

    Return copies only: source CSVs are never rewritten, nor are missing centroids
    replaced with station locations. Valid stations in an excluded zone remain
    spatial candidates when their own coordinates are valid.
    """
    zones, sites, volume = zones.copy(), sites.copy(), volume.copy()
    for frame, columns in [(zones, ['TAZID']), (sites, ['station_id', 'TAZID'])]:
        for column in columns:
            if frame[column].isna().any():
                raise ValueError(f'Missing {column}')
            frame[column] = frame[column].astype(str).str.strip()
            if frame[column].eq('').any():
                raise ValueError(f'Empty {column}')
    volume.columns = volume.columns.astype(str).str.strip()
    if not zones.TAZID.is_unique or not sites.station_id.is_unique or not volume.columns.is_unique:
        raise ValueError('Duplicate zone, station or demand-column IDs')
    if set(volume.columns) != set(zones.TAZID):
        raise ValueError('Demand columns and zone IDs do not match')
    if not set(sites.TAZID).issubset(set(zones.TAZID)):
        raise ValueError('Station references unknown zone ID')

    def clean(frame, identifier):
        coords = frame[['longitude', 'latitude']].apply(pd.to_numeric, errors='coerce').to_numpy(float)
        finite = np.isfinite(coords).all(axis=1)
        zero = (coords == 0).any(axis=1)
        # 坐标清洗的研究边界（经纬度，端点不含）；改动时同步下方 audit 报告中的边界。
        local = ((coords[:, 0] > 113) & (coords[:, 0] < 115.5)
                 & (coords[:, 1] > 22) & (coords[:, 1] < 23.5))
        valid = finite & ~zero & local
        excluded = []
        for i in np.flatnonzero(~valid):
            excluded.append({identifier: str(frame.iloc[i][identifier]),
                             'longitude': float(coords[i, 0]) if np.isfinite(coords[i, 0]) else None,
                             'latitude': float(coords[i, 1]) if np.isfinite(coords[i, 1]) else None,
                             'reason': 'nonfinite_or_nonnumeric' if not finite[i] else 'zero_coordinate' if zero[i] else 'outside_study_bounds'})
        retained = frame.loc[valid].copy()
        retained[['longitude', 'latitude']] = coords[valid]
        return retained, excluded

    zones, invalid_zones = clean(zones, 'TAZID')
    sites, invalid_sites = clean(sites, 'station_id')
    if zones.empty or len(sites) < K:
        raise ValueError('Insufficient valid spatial records')
    keep_ids = sorted(zones.TAZID, key=int)
    zones = zones.set_index('TAZID').loc[keep_ids].reset_index()
    sites = sites.sort_values('station_id', key=lambda x: x.astype(int)).reset_index(drop=True)
    coincident = sites.loc[sites.duplicated(['longitude', 'latitude']), 'station_id'].tolist()
    sites = sites.drop_duplicates(['longitude', 'latitude']).reset_index(drop=True)
    if len(sites) < K:
        raise ValueError('Insufficient distinct candidate locations')
    volume = volume.loc[:, sorted(volume.columns, key=int)]
    audit = dict(bounds=dict(longitude=[113, 115.5], latitude=[22, 23.5], endpoints='exclusive'),
                 excluded_zones=invalid_zones, excluded_stations=invalid_sites,
                 coincident_station_ids_removed=coincident,
                 included_zone_ids=keep_ids, candidate_station_ids=sites.station_id.tolist(),
                 alignment='Explicit normalized TAZID/station_id; demand column order is never a positional join')
    return zones, sites, volume, audit


def haversine(a, b):
    a, b = np.asarray(a, float), np.asarray(b, float)
    for x in (a, b):
        assert np.isfinite(x).all() and (np.abs(x[:, 0]) <= 180).all() and (np.abs(x[:, 1]) <= 90).all()
    ar, br = np.radians(a), np.radians(b)
    dl = ar[:, None, 0] - br[None, :, 0]
    dp = ar[:, None, 1] - br[None, :, 1]
    h = np.sin(dp / 2)**2 + np.cos(ar[:, None, 1])*np.cos(br[None, :, 1])*np.sin(dl / 2)**2
    return 2 * EARTH_KM * np.arcsin(np.sqrt(np.clip(h, 0, 1)))


def metrics(nearest, weights, radius):
    nearest, weights = np.asarray(nearest), np.asarray(weights)
    assert np.isfinite(nearest).all() and np.isfinite(weights).all() and (weights >= 0).all() and weights.sum() > 0
    covered = nearest <= radius
    mass = weights[covered].sum()
    assert 0 <= mass / weights.sum() <= 1 + 1e-12
    assert np.dot(nearest, weights) / weights.sum() <= nearest.max() + 1e-10
    if mass > 0:
        assert np.dot(nearest[covered], weights[covered]) / mass <= radius + 1e-10
    return dict(coverage_rate=float(mass / weights.sum()),
                global_weighted_distance_km=float(np.dot(nearest, weights) / weights.sum()),
                covered_weighted_distance_km=float(np.dot(nearest[covered], weights[covered]) / mass) if mass > 0 else None,
                max_distance_km=float(nearest.max()))


# 空间对照用历史 4 个完整周构造规划权重；保持评估周数据不参与训练。
def forecast(frame, history_weeks=4):
    """Final 168 hours held out; four preceding complete 168-hour blocks.

    Weeks align to the held-out week's start hour, not ISO calendar weeks.
    Each future hour averages only its four historical same-hour-of-week values.
    """
    assert len(frame) >= (history_weeks + 1) * 168 and frame.index.is_unique and frame.index.is_monotonic_increasing
    assert (np.diff(frame.index.asi8) == pd.Timedelta(hours=1).value).all()
    history = frame.iloc[-(history_weeks + 1) * 168:-168]
    prediction = history.to_numpy().reshape(history_weeks, 168, frame.shape[1]).mean(axis=0)
    return prediction.sum(axis=0), frame.iloc[-168:].sum(axis=0).to_numpy(), history


def validate_sets(x, n):
    x = np.atleast_2d(x)
    assert x.shape[1] == K and np.issubdtype(x.dtype, np.integer)
    assert (x >= 0).all() and (x < n).all()
    assert all(len(np.unique(row)) == K for row in x)


class SetSampling(Sampling):
    def __init__(self, rng):
        super().__init__()
        self.rng = rng

    def _do(self, problem, n_samples, random_state=None, **kwargs):
        rng = self.rng
        return np.array([np.sort(rng.choice(problem.n_candidates, K, replace=False)) for _ in range(n_samples)])


# NSGA-II 集合交叉：这里设置交叉概率，改变时仍需保证子代含 K 个不同位置。
class SetCrossover(Crossover):
    def __init__(self, rng):
        super().__init__(2, 2, prob=0.9)
        self.rng = rng

    def _do(self, problem, X, random_state=None, **kwargs):
        rng = self.rng
        children = np.empty_like(X)
        for j in range(X.shape[1]):
            common = np.intersect1d(X[0, j], X[1, j])
            remainder = np.setdiff1d(np.union1d(X[0, j], X[1, j]), common)
            for c in range(2):
                children[c, j] = np.sort(np.concatenate([common, rng.choice(remainder, K-len(common), replace=False)]))
        return children


# NSGA-II 集合变异：这里控制交换概率及交换数，保持站点数量不变。
class SetMutation(Mutation):
    def __init__(self, rng):
        super().__init__(prob=1.0)
        self.rng = rng

    def _do(self, problem, X, random_state=None, **kwargs):
        rng = self.rng
        out = X.copy()
        for row in out:
            # One replacement per child; every intermediate/final set has exactly k sites.
            available = np.setdiff1d(np.arange(problem.n_candidates), row)
            if len(available):
                row[rng.integers(K)] = rng.choice(available)
            row.sort()
        validate_sets(out, problem.n_candidates)
        return out


class SpatialProblem(Problem):
    def __init__(self, distances, weights, radius):
        self.distances, self.weights, self.radius = distances, weights / weights.sum(), radius
        self.n_candidates = distances.shape[1]
        super().__init__(n_var=K, n_obj=2, xl=0, xu=self.n_candidates-1, vtype=int)

    def _evaluate(self, X, out, *args, **kwargs):
        validate_sets(X, self.n_candidates)
        near = self.distances[:, X].min(axis=2).T
        out['F'] = np.column_stack([-((near <= self.radius) @ self.weights), near @ self.weights])


# TOPSIS 对照使用等权覆盖和距离；若改权重应与归档基准分开评价。
def topsis(distances, weights, radius, coverage_share=.5):
    w = weights / weights.sum()
    criteria = np.column_stack([(distances <= radius).T @ w, distances.T @ w])
    norm = np.linalg.norm(criteria, axis=0)
    scaled = criteria / np.where(norm > 0, norm, 1) * np.array([coverage_share, 1 - coverage_share])
    ideal = np.array([scaled[:, 0].max(), scaled[:, 1].min()])
    anti = np.array([scaled[:, 0].min(), scaled[:, 1].max()])
    good, bad = np.linalg.norm(scaled-ideal, axis=1), np.linalg.norm(scaled-anti, axis=1)
    scores = np.divide(bad, good+bad, out=np.zeros_like(bad), where=good+bad > 0)
    return np.sort(np.lexsort((np.arange(len(scores)), -scores))[:K]), len(scores)


def greedy(distances, weights, radius):
    selected, nearest, evaluations = [], np.full(distances.shape[0], np.inf), 0
    w = weights / weights.sum()
    for _ in range(K):
        candidates = np.setdiff1d(np.arange(distances.shape[1]), selected)
        trial = np.minimum(nearest[:, None], distances[:, candidates])
        coverage, mean = (trial <= radius).T @ w, trial.T @ w
        best = candidates[np.lexsort((candidates, mean, -coverage))[0]]
        selected.append(int(best))
        nearest = np.minimum(nearest, distances[:, best])
        evaluations += len(candidates)
    return np.sort(selected), evaluations


def self_test():
    synthetic_zones = pd.DataFrame({'TAZID': ['4', '2', '1', '3'],
                                   'longitude': [0, 114.02, 114.01, np.nan],
                                   'latitude': [0, 22.52, 22.51, 22.5]})
    synthetic_sites = pd.DataFrame({'station_id': [str(i) for i in range(16)],
                                   'TAZID': ['1'] * 16,
                                   'longitude': [114+i*.001 for i in range(14)] + [0, 22.5],
                                   'latitude': [22.5] * 14 + [0, 114]})
    synthetic_volume = pd.DataFrame([[4., 3., 2., 1.]], columns=['4', '3', '2', '1'])
    z, s, v, audit = clean_spatial_inputs(synthetic_zones, synthetic_sites, synthetic_volume)
    assert z.TAZID.tolist() == ['1', '2'] and s.station_id.tolist() == [str(i) for i in range(14)]
    assert {r['reason'] for r in audit['excluded_zones']} == {'zero_coordinate', 'nonfinite_or_nonnumeric'}
    assert len(audit['excluded_stations']) == 2
    shuffled = clean_spatial_inputs(synthetic_zones.iloc[::-1], synthetic_sites.iloc[::-1], synthetic_volume.iloc[:, ::-1])
    assert z.equals(shuffled[0]) and s.equals(shuffled[1]) and v.equals(shuffled[2])
    try:
        clean_spatial_inputs(synthetic_zones, synthetic_sites, synthetic_volume.rename(columns={'1': '999'}))
    except ValueError:
        pass
    else:
        raise AssertionError('ID mismatch was not rejected')
    d = haversine([[0, 0], [114, 22.5]], [[0, 0], [1, 0], [114, 22.5]])
    assert d[0, 0] == 0 and d[1, 2] == 0 and abs(d[0, 1]-111.19508) < 0.001
    assert 100 < d[0, 1] < 112
    local = haversine([[114, 22.5]], [[114.01, 22.5]])[0, 0]
    assert 1 < local < 1.1
    a = np.array([[1., 5., 3.], [4., 2., 6.]])
    assert np.array_equal(a[:, [0, 1]].min(axis=1), a[:, [1, 0]].min(axis=1))
    ids, perm = np.array(['a', 'b', 'c']), np.array([2, 0, 1])
    mapped = [int(np.flatnonzero(ids[perm] == site)[0]) for site in ['a', 'b']]
    assert np.array_equal(a[:, [0, 1]].min(axis=1), a[:, perm][:, mapped].min(axis=1))
    assert metrics([10, 20], [1, 2], 1)['covered_weighted_distance_km'] is None
    f = pd.DataFrame(np.arange(1008*2).reshape(1008, 2), index=pd.date_range('2023-01-01', periods=1008, freq='h'))
    before = forecast(f)[0]
    f.iloc[-168:] = 999999
    assert np.array_equal(before, forecast(f)[0])
    assert np.array_equal(before, f.iloc[-840:-168].sum().to_numpy()/4)
    rng = np.random.default_rng(123)
    p = SpatialProblem(rng.random((5, 20)), np.ones(5), 0.5)
    x = SetSampling(rng)._do(p, 64)
    children = SetCrossover(rng)._do(p, x.reshape(2, 32, K)).reshape(64, K)
    validate_sets(SetMutation(rng)._do(p, children), 20)
    results = []
    for _ in range(2):
        controlled = np.random.default_rng(42)
        algorithm = NSGA2(pop_size=16, sampling=SetSampling(controlled), crossover=SetCrossover(controlled), mutation=SetMutation(controlled), eliminate_duplicates=True)
        result = minimize(p, algorithm, ('n_gen', 5), seed=42)
        results.append((result.X, result.F))
    assert np.array_equal(results[0][0], results[1][0]) and np.array_equal(results[0][1], results[1][1]), 'Seed repeatability failed'
    print('Self-tests passed (including repeated seeded NSGA-II)', flush=True)


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')


def main():
    global K
    # Windows redirected consoles may default to cp1252 despite Chinese paths.
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path)
    parser.add_argument('--output', type=Path, default=Path('experiments/spatial-validation-20261116'))
    parser.add_argument('--self-test-only', action='store_true')
    parser.add_argument('--sites', type=int, default=12)
    parser.add_argument('--radius-m', type=int, default=3000)
    parser.add_argument('--history-weeks', type=int, default=4)
    parser.add_argument('--coverage-percent', type=int, default=50)
    parser.add_argument('--population', type=int, default=64)
    parser.add_argument('--generations', type=int, default=100)
    parser.add_argument('--seed', type=int, default=42)
    parser.add_argument('--seed-count', type=int, default=5)
    args = parser.parse_args()
    bounds = dict(sites=(1,60), radius_m=(100,20000), history_weeks=(1,20), coverage_percent=(0,100),
                  population=(8,128), generations=(5,200), seed=(0,2147483640), seed_count=(1,10))
    for key, (lo, hi) in bounds.items():
        if not lo <= getattr(args, key) <= hi:
            parser.error(f'{key} must be between {lo} and {hi}')
    assert sys.flags.isolated, 'Invoke Python with -I'
    repo = Path(__file__).resolve().parents[2]
    assert Path.cwd().resolve() == repo, 'Run from repository root'
    self_test()
    if args.self_test_only:
        return
    if args.data_dir is None:
        parser.error('--data-dir is required unless running self-tests only')
    K = args.sites
    primary = args.radius_m / 1000
    evaluation_radii = sorted({1, 3, 5, args.radius_m // 1000 if args.radius_m % 1000 == 0 else primary})
    root = args.data_dir.resolve()
    files = {name: root / name for name in ['zone-information.csv', 'station_information.csv', 'charge_1hour/volume.csv']}
    zones = pd.read_csv(files['zone-information.csv'], dtype={'TAZID': str})
    sites = pd.read_csv(files['station_information.csv'], dtype={'station_id': str, 'TAZID': str})
    volume = pd.read_csv(files['charge_1hour/volume.csv'], index_col='time', parse_dates=['time'])
    assert np.isfinite(volume.to_numpy()).all() and (volume.to_numpy() >= 0).all()
    original_sites = len(sites)
    zones, sites, volume, coordinate_audit = clean_spatial_inputs(zones, sites, volume)
    keep_ids = zones.TAZID.tolist()
    excluded_ids = [row['TAZID'] for row in coordinate_audit['excluded_zones']]
    distances = haversine(zones[['longitude', 'latitude']], sites[['longitude', 'latitude']])
    assert np.isfinite(distances).all() and distances.min() >= 0 and 1 < distances.max() < 300
    all_plan, all_test, history = forecast(volume, args.history_weeks)
    lookup = {z: i for i, z in enumerate(volume.columns)}
    planning, testing = [v[[lookup[z] for z in keep_ids]] for v in [all_plan, all_test]]
    assert planning.sum() > 0 and testing.sum() > 0
    output = args.output.resolve()
    assert output != root and root not in output.parents
    output.mkdir(parents=True, exist_ok=False)
    # 1/3/5 km 与主半径均评价同一布局，不重新优化。
    config = dict(k=K, primary_radius_km=primary, evaluation_radii_km=evaluation_radii,
                  seeds=list(range(args.seed, args.seed + args.seed_count)), population=args.population, generations=args.generations,
                  history_weeks=args.history_weeks, topsis_coverage_percent=args.coverage_percent,
                  distance='WGS84 longitude/latitude spherical Haversine; mean Earth radius 6371.0088 km',
                  sensitivity='Fixed 1/3/5 km and the primary radius evaluate the same layouts; no separate optimization',
                  metrics_definition='Coverage is demand fraction at nearest distance <= radius; global mean weights all included demand; covered mean conditions on covered demand (null if none); max is farthest included zone irrespective of demand',
                  random_control='Explicit per-run seeded numpy Generator shared by set operators; pymoo minimize seed controls algorithm-level randomness; repeated-seed self-test',
                  scope=f'Spatial reconfiguration: choose {K} existing locations, NOT additions to the existing network or the original 302-candidate reproduction',
                  observations_start=str(volume.index.min()), observations_end=str(volume.index.max()),
                  candidate_cleanup='Unique station IDs required; coincident coordinates collapsed to smallest numeric station ID',
                  topsis=f'Single-site TOPSIS: vector normalization, coverage share {args.coverage_percent}%; maximize covered demand, minimize global weighted distance; select top {K}',
                  greedy='Maximum incremental demand coverage; ties minimize global weighted nearest distance, then station ID',
                  pareto_selection='Planning coverage descending, planning global weighted nearest distance ascending, lexicographic sorted candidate indices; never use test',
                  forecast=f'{args.history_weeks} complete 168-hour blocks preceding holdout; same-hour-of-week arithmetic mean, sum 168 forecast hours',
                  history_start=str(history.index.min()), history_end=str(history.index.max()), test_start=str(volume.index[-168]), test_end=str(volume.index[-1]),
                  excluded_zone_ids=excluded_ids, exclusion_reason='Nonfinite, zero or outside-study-bounds coordinates; no imputation',
                  candidate_count=len(sites), raw_candidate_count=original_sites, included_zone_count=len(zones),
                  data_directory=str(root))
    write_json(output/'config.json', config)
    write_json(output/'coordinate-cleaning.json', coordinate_audit)
    write_json(output/'input_hashes.json', {name: {'sha256': digest(path), 'bytes': path.stat().st_size} for name, path in files.items()})
    write_json(output/'versions.json', dict(python=sys.version, platform=platform.platform(), packages={p: importlib.metadata.version(p) for p in ['numpy', 'pandas', 'scipy', 'pymoo']}, script_sha256=digest(Path(__file__))))
    pd.DataFrame({'TAZID': keep_ids, 'planning_demand': planning, 'test_demand': testing}).to_csv(output/'zone_weights.csv', index=False)
    metric_rows, site_rows, assignment_rows, front_rows, runtimes = [], [], [], [], []

    def record(method, seed, selected, seconds, evaluations):
        validate_sets(np.asarray(selected), len(sites))
        selected = np.sort(selected)
        matrix = distances[:, selected]
        nearest = matrix.min(axis=1)
        assigned = selected[matrix.argmin(axis=1)]
        key = dict(method=method, seed=seed)
        runtimes.append(dict(**key, elapsed_seconds=seconds, objective_evaluations=evaluations))
        for split, weights in [('planning', planning), ('test', testing)]:
            for radius in evaluation_radii:
                metric_rows.append(dict(**key, split=split, radius_km=radius, **metrics(nearest, weights, radius)))
            for i, zone in enumerate(keep_ids):
                assignment_rows.append(dict(**key, split=split, TAZID=zone, demand=float(weights[i]), assigned_station_id=sites.iloc[assigned[i]].station_id, distance_km=float(nearest[i]), covered_1km=bool(nearest[i] <= 1), covered_3km=bool(nearest[i] <= 3), covered_5km=bool(nearest[i] <= 5)))
        for idx in selected:
            site_rows.append(dict(**key, candidate_index=int(idx), **sites.iloc[idx].to_dict()))
        print(f'{method} seed={seed} seconds={seconds:.2f} evaluations={evaluations} test@{primary:g}km={metrics(nearest, testing, primary)}', flush=True)

    for method, routine in [('TOPSIS_custom', topsis), ('Greedy', greedy)]:
        started = time.perf_counter()
        extra = {'coverage_share': args.coverage_percent / 100} if routine is topsis else {}
        chosen, evaluations = routine(distances, planning, primary, **extra)
        record(method, None, chosen, time.perf_counter()-started, evaluations)
    for seed in config['seeds']:
        started = time.perf_counter()
        rng = np.random.default_rng(seed)
        result = minimize(SpatialProblem(distances, planning, primary), NSGA2(pop_size=args.population, sampling=SetSampling(rng), crossover=SetCrossover(rng), mutation=SetMutation(rng), eliminate_duplicates=True), ('n_gen', args.generations), seed=seed, verbose=False)
        elapsed = time.perf_counter()-started
        xs, fs = np.atleast_2d(result.X), np.atleast_2d(result.F)
        validate_sets(xs, len(sites))
        # Verify final reported front is nondominated.
        for i in range(len(fs)):
            assert not np.any(np.all(fs <= fs[i], axis=1) & np.any(fs < fs[i], axis=1))
        order = sorted(range(len(fs)), key=lambda i: (fs[i, 0], fs[i, 1], tuple(xs[i])))
        for rank, i in enumerate(order):
            front_rows.append(dict(seed=seed, front_index=rank, selected_for_evaluation=rank == 0, planning_coverage_rate=float(-fs[i, 0]), planning_global_weighted_distance_km=float(fs[i, 1]), candidate_indices=json.dumps(xs[i].tolist()), station_ids=json.dumps(sites.iloc[xs[i]].station_id.tolist())))
        record('NSGA-II', seed, xs[order[0]], elapsed, int(result.algorithm.evaluator.n_eval))
    pd.DataFrame(metric_rows).to_csv(output/'metrics.csv', index=False)
    pd.DataFrame(site_rows).to_csv(output/'selected_sites.csv', index=False)
    pd.DataFrame(front_rows).to_csv(output/'pareto_fronts.csv', index=False)
    pd.DataFrame(assignment_rows).to_csv(output/'per_zone_assignments.csv', index=False)
    excluded_indices = [lookup[zone] for zone in excluded_ids]
    summary = dict(status='complete', self_tests='passed', candidate_count=len(sites), included_zone_count=len(zones), max_zone_candidate_distance_km=float(distances.max()),
                   excluded_demand={split: dict(demand=float(v[excluded_indices].sum()), total_before_exclusion=float(v.sum()), fraction=float(v[excluded_indices].sum()/v.sum())) for split, v in [('planning', all_plan), ('test', all_test)]},
                   runtimes=runtimes, metrics=metric_rows,
                   limitations=['Spherical straight-line centroid distances, not road distances', 'Explicitly excluded invalid coordinates; metrics condition on remaining demand', 'No budgets, costs, capacities or original candidate/model replication', 'NSGA-II finite search; no claim of global optimality', 'No attribution of historical code root cause'])
    write_json(output/'summary.json', summary)
    print(f'Completed: {output}', flush=True)


if __name__ == '__main__':
    main()
