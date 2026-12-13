"""Replay fixed graph-GRU and WMA settings on observed UrbanEV weeks."""
import argparse
from dataclasses import replace
import hashlib
import itertools
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

# Support both isolated file execution and package imports from the project root.
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.siting.planning_core import allocate
from scripts.siting.rerun_phase_wma_siting import read


def select_on_validation(saved, seeds, order):
    """Minimize weekly zone MAE subject to no validation peak MAE increase."""
    base = np.stack([saved[f'val__graph_gru__{seed}'][..., order] for seed in seeds]).mean(axis=0)
    truth = saved['val_truth'][..., order]
    peak = saved['val_peak'][..., order]
    baseline_peak = np.abs((base - truth)[peak]).mean()
    rows = []
    # 候选历史分支和 0.01 步长的权重网格；以周总需求 MAE 最低为目标，峰值 MAE 不得超过基础模型。
    for branch in ('day14_wma', 'week4_wma', 'level24_wma'):
        auxiliary = saved[f'val__{branch}__-1'][..., order]
        for weight in np.arange(101) / 100:
            error = (1 - weight) * base + weight * auxiliary - truth
            peak_mae = np.abs(error[peak]).mean()
            rows.append(dict(branch=branch, weight=weight, peak_mae=peak_mae,
                             eligible=peak_mae <= baseline_peak,
                             weekly_zone_mae=np.abs(error.sum(axis=1)).mean()))
    chosen = min((row for row in rows if row['eligible']),
                 key=lambda row: (row['weekly_zone_mae'], row['weight']))
    return chosen, rows


def direct_weekly_ridge(y, validation, test):
    """Train on rolling seven-day targets and freeze before backtesting."""
    horizon = 168
    cutoff = validation[0]
    scale = np.maximum(horizon * y[:cutoff].mean(axis=0), 1.)
    assert validation[-1] + horizon <= test[0]
    train = np.arange(4 * horizon, cutoff - horizon + 1, 24)
    assert len(train) and train[-1] + horizon <= cutoff

    def features(origins):
        weeks = np.stack([y[o-4*horizon:o].reshape(4, horizon, -1).sum(axis=1) for o in origins])
        lags = weeks.transpose(0, 2, 1) / scale[None, :, None]
        return np.concatenate([np.ones(lags.shape[:2] + (1,)), lags], axis=2)

    def totals(origins):
        return np.stack([y[o:o+horizon].sum(axis=0) for o in origins])

    x = features(train).reshape(-1, 5)
    target = (totals(train) / scale).ravel()
    val_features = features(validation)
    val_truth = totals(validation)
    penalty = np.diag([0., 1., 1., 1., 1.])
    gram = x.T @ x / len(x)
    rhs = x.T @ target / len(x)
    trials = []
    # Ridge 调参：候选 L2 惩罚强度；只按验证期表现选取。上面的 4 周滞后和 24 小时间隔定义训练特征。
    for alpha in (0.001, 0.01, 0.1, 1.):
        coefficients = np.linalg.solve(gram + alpha * penalty, rhs)
        predicted = np.maximum((val_features @ coefficients) * scale, 0.)
        trials.append((float(np.abs(predicted - val_truth).mean()), alpha, coefficients))
    loss, alpha, coefficients = min(trials, key=lambda row: row[0])
    prediction = np.maximum((features(test) @ coefficients) * scale, 0.)
    report = dict(training_origins=len(train), validation_MAE=loss, alpha=alpha,
                  coefficients=coefficients.tolist(), grid=[dict(MAE=mae, alpha=a) for mae, a, _ in trials])
    return prediction, report


def calibrate_weekly_wma(y, validation, test, val_base, test_base):
    """Select a weekly-total blend using validation MAE alone."""
    horizon = 168
    assert validation[-1] + horizon <= test[0]
    truth = np.stack([y[o:o+horizon].sum(axis=0) for o in validation])
    historical = y[:validation[0]].mean(axis=0)
    # 周总量 WMA：比较全局权重与按历史需求划分的 3 组权重；回看候选在下方 weeks 循环。
    groups = np.array_split(np.argsort(historical, kind='stable'), 3)
    grid = np.linspace(0, 1, 101)

    def weekly_lags(origins, weeks):
        return np.stack([np.average(y[o-weeks*horizon:o].reshape(weeks, horizon, -1).sum(axis=1),
                                    axis=0, weights=np.arange(1, weeks+1)) for o in origins])

    trials = []
    for weeks in (2, 4, 6):
        val_aux = weekly_lags(validation, weeks)
        for grouping in ([np.arange(y.shape[1])], groups):
            weights = np.zeros(y.shape[1])
            for indices in grouping:
                delta = val_aux[:, indices] - val_base[:, indices]
                error = val_base[:, indices] - truth[:, indices]
                loss = np.abs(error[None] + grid[:, None, None] * delta[None]).mean(axis=(1, 2))
                weights[indices] = grid[loss.argmin()]
            mae = float(np.abs(val_base + weights * (val_aux - val_base) - truth).mean())
            report = dict(weeks=weeks, validation_mae=mae,
                          zone_counts=[len(i) for i in grouping], weights=[float(weights[i[0]]) for i in grouping])
            trials.append((mae, weights, report))
    _, weights, choice = min(trials, key=lambda row: row[0])
    test_aux = weekly_lags(test, choice['weeks'])
    return test_base + weights * (test_aux - test_base), dict(selected=choice, grid=[r for _, _, r in trials],
                                                               graph_gru_validation_mae=float(np.abs(val_base-truth).mean()))


def residual_wma(validation, val_truth, test, test_truth, val_peak, require_peak_guard):
    base = np.concatenate((validation, test))
    truth = np.concatenate((val_truth, test_truth))
    residuals = (truth - base).sum(axis=1)
    n_val = len(validation)
    trials = []
    # 残差候选：回看 1/2/3 个已完成周，搜索修正比例 0–1、步长 0.05。
    for weeks in (1, 2, 3):
        corrections = np.zeros_like(residuals)
        for i in range(1, len(base)):
            history = residuals[max(0, i - weeks):i]
            corrections[i] = np.average(history, axis=0, weights=np.arange(1, len(history) + 1))
        totals = base.sum(axis=1)
        for weight in np.linspace(0, 1, 21):
            adjusted = np.maximum(totals[:n_val] + weight * corrections[:n_val], 0.)
            ratio = np.divide(adjusted, totals[:n_val], out=np.ones_like(adjusted), where=totals[:n_val] > 0)
            hourly = np.where(totals[:n_val, None] > 0, validation * ratio[:, None], adjusted[:, None] / 168)
            error = hourly - val_truth
            trials.append((float(np.abs(error.sum(axis=1)).mean()), weight, weeks,
                           float(np.abs(error[val_peak]).mean()), corrections))
    baseline_peak = float(np.abs((validation - val_truth)[val_peak]).mean())
    eligible = [row for row in trials if row[3] <= baseline_peak + 1e-10] if require_peak_guard else trials
    mae, weight, weeks, peak, corrections = min(eligible, key=lambda row: (row[0], row[1], row[2]))
    adjusted = np.maximum(test.sum(axis=1) + weight * corrections[n_val:], 0.)
    totals = test.sum(axis=1)
    ratio = np.divide(adjusted, totals, out=np.ones_like(adjusted), where=totals > 0)
    hourly = np.where(totals[:, None] > 0, test * ratio[:, None], adjusted[:, None] / 168)
    report = dict(weeks=weeks, weight=weight, require_peak_guard=require_peak_guard,
                  validation_weekly_MAE=mae, validation_peak_MAE=peak,
                  baseline_validation_weekly_MAE=float(np.abs((validation-val_truth).sum(axis=1)).mean()),
                  baseline_validation_peak_MAE=baseline_peak,
                  grid=[dict(weeks=w, weight=a, weekly_MAE=m, peak_MAE=p) for m, a, w, p, _ in trials])
    return hourly, report


def fit_grouped_residual_wma(base, truth, validation_count, historical_mean):
    """Fit grouped residual blends to weekly MAE on completed validation weeks."""
    weekly = base.sum(axis=1)
    actual = truth.sum(axis=1)
    residuals = actual - weekly
    groups = np.array_split(np.argsort(historical_mean, kind='stable'), 3)
    grid = np.linspace(0, 1, 101)
    trials = []
    # 分组残差调参：回看周数、按周衰减系数和 0.01 间隔的修正强度网格。
    for window in (1, 2, 3, 4, 5):
        for decay in (0.5, 0.75, 0.90, 0.95):
            correction = np.zeros_like(residuals)
            for i in range(1, len(base)):
                history = residuals[max(0, i - window):i]
                correction[i] = np.average(history, axis=0, weights=decay ** np.arange(len(history) - 1, -1, -1))
            for grouping in ([np.arange(weekly.shape[1])], groups):
                weights = np.zeros(weekly.shape[1])
                for indices in grouping:
                    predicted = np.maximum(weekly[None, :validation_count, indices]
                                           + grid[:, None, None] * correction[None, :validation_count, indices], 0.)
                    loss = np.abs(predicted - actual[None, :validation_count, indices]).mean(axis=(1, 2))
                    weights[indices] = grid[loss.argmin()]
                totals = np.maximum(weekly + weights * correction, 0.)
                error = float(np.abs(totals[:validation_count] - actual[:validation_count]).mean())
                trials.append((error, totals, dict(window=window, decay=decay, validation_weekly_MAE=error,
                                                   weights=[float(weights[i[0]]) for i in grouping])))
    _, totals, choice = min(trials, key=lambda row: row[0])
    ratio = np.divide(totals, weekly, out=np.ones_like(totals), where=weekly > 0)
    hourly = np.where(weekly[:, None] > 0, base * ratio[:, None], totals[:, None] / 168)
    return hourly[validation_count:], dict(selected=choice, grid=[row[2] for row in trials],
                                          baseline_validation_weekly_MAE=float(np.abs(residuals[:validation_count]).mean()))


def tune_layout_weight(base, truth, starts, n_val, make_search, feasible, rank, simulate, out):
    """Calibrate on observed validation service within shared, exact-price pools."""
    # 布局校准：0–0.30 的候选修正权重，保留 3 个同实际成本档；距离最多比基线增加 0.02 km，验证后锁权。
    grid = np.arange(7) / 20
    totals = base.sum(axis=1)
    observed = truth.sum(axis=1)
    residuals = observed - totals
    distance_limit_km = .02
    rows, calibration = [], []
    locked = None
    for i, start in enumerate(starts):
        if i == n_val:
            val = pd.DataFrame(rows)
            mean = val.groupby('weight', as_index=False)[['coverage', 'distance_km']].mean()
            limit = mean.loc[mean.weight.eq(0), 'distance_km'].item() + distance_limit_km
            mean['eligible'] = mean.distance_km <= limit + 1e-10
            eligible = mean.loc[mean.eligible].copy()
            eligible['coverage_tiebreak'] = eligible.coverage.round(10)
            locked = float(eligible.sort_values(['coverage_tiebreak', 'weight'], ascending=[False, True]).iloc[0].weight)
            mean.to_csv(out / 'validation_weights.csv', index=False)
            calibration = dict(selected_weight=locked, distance_limit_increment_km=distance_limit_km,
                               windows=3, tiers=3, validation_weeks=n_val,
                               prospective_pool_proposal_weights=[0., .30])
        history = residuals[max(0, i - 3):i]
        correction = (np.average(history, axis=0, weights=np.arange(1, len(history)+1))
                      if len(history) else np.zeros_like(totals[i]))
        demands = {float(w): np.maximum(totals[i] + w * correction, 0.) for w in grid}
        searches = {w: make_search(demand) for w, demand in demands.items()}
        baseline = [p for p in searches[0.].optimize() if feasible(p)]
        alternate = [p for p in searches[.30].optimize() if feasible(p)] if np.any(correction) else baseline
        costs = list(dict.fromkeys(round(p.total_cost, 2) for p in rank(baseline)))[:3]
        active = list(demands) if locked is None else sorted({0., locked})
        for cost in costs:
            pool = {}
            templates = {tuple(sorted(p.selected_site_ids)) for p in baseline + alternate if round(p.total_cost, 2) == cost}
            candidate_count = len(searches[0.].candidates)
            for template in sorted(templates):
                selected = set(template)
                bits = [int(j in selected) for j in range(candidate_count)]
                for search in searches.values():
                    p = search.evaluate(bits)
                    if feasible(p) and round(p.total_cost, 2) == cost:
                        pool[tuple(sorted(p.chargers.items()))] = p
            if not pool:
                raise RuntimeError(f'No feasible layout at {cost} on {start}')
            for w in active:
                scored = [(simulate(plan, demands[w]), key) for key, plan in pool.items()]
                _, key = min(scored, key=lambda r: (-round(r[0]['served_kwh'], 6),
                                                    r[0]['served_mean_distance_km'] or 0., r[1]))
                result = simulate(pool[key], observed[i])
                rows.append(dict(split='validation' if locked is None else 'test', start=str(start.date()),
                                 weight=w, cost=cost, pool_size=len(pool),
                                 layout=';'.join(f'{site}:{piles}' for site, piles in key),
                                 coverage=result['served_fraction'], distance_km=result['served_mean_distance_km']))
        pd.DataFrame(rows).to_csv(out / 'exact_cost_layouts.csv', index=False)
        print(start.date(), 'tiers', len(costs), 'locked', locked, flush=True)
    (out / 'model.json').write_text(json.dumps(calibration, indent=2), encoding='utf8')


def fit_lead_bands(saved, order, val_base, bare):
    """Select one WMA profile and three lead weights on validation only."""
    # 时段校准：以第 1–24、25–72、73–168 小时为三段，权重网格步长 0.1。改分段时同步试验循环与报告。
    bands = (slice(0, 24), slice(24, 72), slice(72, 168))
    grid = np.linspace(0, 1, 11)
    truth = saved['val_truth'][..., order]
    peak = saved['val_peak'][..., order]
    error = val_base - truth
    limit = float(np.abs(error[peak]).mean())
    trials = []
    for branch in ('day14_wma', 'week4_wma'):
        delta = saved[f'val__{branch}__-1'][..., order] - val_base
        weekly_delta = [delta[:, band].sum(axis=1) for band in bands]
        peak_sums = [np.array([np.abs((error[:, band] + w * delta[:, band])[peak[:, band]]).sum()
                               for w in grid]) for band in bands]
        weekly_error = error.sum(axis=1)
        for indices in itertools.product(range(len(grid)), repeat=3):
            peak_mae = float(sum(values[j] for values, j in zip(peak_sums, indices)) / peak.sum())
            weights = [float(grid[j]) for j in indices]
            residual = weekly_error + sum(w * d for w, d in zip(weights, weekly_delta))
            trials.append(dict(branch=branch, weights=weights, peak_MAE=peak_mae,
                               weekly_MAE=float(np.abs(residual).mean()), eligible=peak_mae <= limit + 1e-10))
    best = min((r for r in trials if r['eligible']), key=lambda r: (r['weekly_MAE'], sum(r['weights'])))
    lead_weights = np.zeros(168)
    for band, weight in zip(bands, best['weights']):
        lead_weights[band] = weight
    corrected = bare + lead_weights[None, :, None] * (saved[f"test__{best['branch']}__-1"][..., order] - bare)
    report = dict(selected=best, bands_hours=[[1, 24], [25, 72], [73, 168]], baseline_peak_MAE=limit,
                  baseline_weekly_MAE=float(np.abs(error.sum(axis=1)).mean()), trials=len(trials))
    return corrected, report, trials


def replay_robust_scenarios(base, auxiliary, truth, starts, make_search, feasible, rank, simulate, out):
    """Compare single-scenario and worst-scenario selection on shared price tiers."""
    rows = []
    for j, start in enumerate(starts):
        # 稳健选址：比较单一基础预测与基础/WMA 双情景；在相同价格档先最大化最坏情景覆盖。
        scenarios = (base[j], auxiliary[j])
        searches = [make_search(demand) for demand in scenarios]
        fronts = [[p for p in search.optimize() if feasible(p)] for search in searches]
        costs = list(dict.fromkeys(round(p.total_cost, 2) for p in rank(fronts[0])))[:3]
        for tier, cost in enumerate(costs, 1):
            templates = {tuple(sorted(p.selected_site_ids)) for front in fronts for p in front
                         if round(p.total_cost, 2) == cost}
            pool = {}
            for template in sorted(templates):
                selected = set(template)
                bits = [int(i in selected) for i in range(len(searches[0].candidates))]
                for search in searches:
                    p = search.evaluate(bits)
                    if feasible(p) and round(p.total_cost, 2) == cost:
                        pool[tuple(sorted(p.chargers.items()))] = p
            scored = {key: [simulate(plan, demand) for demand in scenarios] for key, plan in pool.items()}
            for label, count in [('graph_gru', 1), ('graph_gru_and_wma', 2)]:
                def preference(key):
                    results = scored[key][:count]
                    coverage = [r['served_fraction'] for r in results]
                    distance = [r['served_mean_distance_km'] or 0. for r in results]
                    return (-round(min(coverage), 10), -round(float(np.mean(coverage)), 10), max(distance), key)

                key = min(pool, key=preference)
                actual = simulate(pool[key], truth[j])
                rows.append(dict(start=str(start.date()), tier=tier, cost=cost, policy=label, pool_size=len(pool),
                                 layout=';'.join(f'{site}:{piles}' for site, piles in key),
                                 graph_scenario_coverage=scored[key][0]['served_fraction'],
                                 wma_scenario_coverage=scored[key][1]['served_fraction'],
                                 observed_coverage=actual['served_fraction'],
                                 unserved_kwh=float(actual['unserved_kwh'].sum()),
                                 served_distance_km=actual['served_mean_distance_km']))
        pd.DataFrame(rows).to_csv(out / 'scenario_layouts.csv', index=False)
        print(start.date(), 'matched price tiers', len(costs), flush=True)
    pd.DataFrame(rows).groupby('policy')[['observed_coverage', 'unserved_kwh', 'served_distance_km']].mean().to_csv(
        out / 'mean_metrics.csv')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('data', 'source', 'candidates', 'out'):
        parser.add_argument('--' + key, type=Path, required=True)
    # 各主模式互斥。残差细分参数只在 --residual-wma 模式使用，同时设置时 grouped 优先。
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--validation-calibrated', action='store_true')
    modes.add_argument('--direct-weekly', action='store_true')
    modes.add_argument('--weekly-total-wma', action='store_true')
    modes.add_argument('--residual-wma', action='store_true')
    modes.add_argument('--layout-calibrated', action='store_true')
    modes.add_argument('--lead-bands', action='store_true')
    modes.add_argument('--wma-scenarios', action='store_true')
    parser.add_argument('--residual-weekly-only', action='store_true')
    parser.add_argument('--residual-grouped', action='store_true')
    args = parser.parse_args()
    if (args.residual_weekly_only or args.residual_grouped) and not args.residual_wma:
        parser.error('Residual calibration options require --residual-wma')
    sys.path.insert(0, str(args.source.resolve()))
    from urbanev_stwma.candidates import CandidateSite
    from urbanev_stwma.config import CandidateConfig, EvaluationConfig, WMAConfig
    from urbanev_stwma.data import haversine_km, load_official_urbanev_dataset
    from urbanev_stwma.evaluation import ahp_weights, topsis_rank
    from urbanev_stwma.optimizer import WMAOptimizer

    root = Path(__file__).resolve().parents[2] / 'experiments'
    manifest = json.loads((root / 'direct-fusion-20261202/manifest.json').read_text(encoding='utf8'))
    main_run = json.loads((root / 'main-case-phase-wma-20261202/planning/summary.json').read_text(encoding='utf8'))
    volume = args.data / 'charge_1hour/volume.csv'
    assert hashlib.sha256(volume.read_bytes()).hexdigest() == manifest['data_hashes']['volume']
    assert hashlib.sha256(args.candidates.read_bytes()).hexdigest() == main_run['candidate_hash']
    data = load_official_urbanev_dataset(args.data)
    ids = [int(zone.district.removeprefix('TAZ-')) for zone in data.zones]
    sites = []
    for row in read(args.candidates):
        assert ids[int(row['zone_id'])] == int(row.pop('taz_id'))
        sites.append(CandidateSite(**{key: int(value) if key in ('site_id', 'zone_id', 'max_chargers')
                                     else value == 'True' if key in ('land_available', 'planning_allowed')
                                     else value if key == 'source' else float(value)
                                     for key, value in row.items()}))
    assert [s.site_id for s in sites] == list(range(302))
    observations = pd.read_csv(volume, index_col='time', parse_dates=True)
    y = observations[[str(i) for i in ids]].to_numpy()
    with np.load(root / 'phase-wma-20261202/predictions.npz', allow_pickle=False) as saved:
        order = pd.Index(saved['tazid']).get_indexer(ids)
        assert (order >= 0).all()
        starts = pd.DatetimeIndex(saved['test_timestamps'][:, 0])
        origins = observations.index.get_indexer(starts)
        truth = np.stack([y[o:o + 168] for o in origins])
        np.testing.assert_array_equal(truth, saved['test_truth'][..., order])
        peak = saved['test_peak'][..., order]
        bare = np.stack([saved[f'test__graph_gru__{seed}'][..., order] for seed in manifest['seeds']]).mean(axis=0)
        fusion = np.stack([saved[f'test__day14_wma_global__{seed}'][..., order] for seed in manifest['seeds']]).mean(axis=0)
        if args.wma_scenarios:
            scenario = saved['test__week4_wma__-1'][..., order].sum(axis=1)
            expected = np.stack([np.average(y[o-672:o].reshape(4, 168, -1).sum(axis=1),
                                            axis=0, weights=np.arange(1, 5)) for o in origins])
            np.testing.assert_allclose(scenario, expected, rtol=1e-6)
        if args.direct_weekly or args.weekly_total_wma:
            validation = observations.index.get_indexer(pd.DatetimeIndex(saved['val_timestamps'][:, 0]))
            assert (validation >= 0).all() and (origins >= 0).all()
        if args.direct_weekly:
            direct, direct_fit = direct_weekly_ridge(y, validation, origins)
        if args.weekly_total_wma:
            val_base = np.stack([saved[f'val__graph_gru__{s}'][..., order] for s in manifest['seeds']]).mean(axis=0)
            direct, direct_fit = calibrate_weekly_wma(y, validation, origins, val_base.sum(axis=1), bare.sum(axis=1))
        if args.residual_wma or args.layout_calibrated or args.lead_bands:
            val_dates = pd.DatetimeIndex(saved['val_timestamps'][:, 0])
            assert np.all(np.diff(val_dates.append(starts)) == pd.Timedelta(days=7))
            val_base = np.stack([saved[f'val__graph_gru__{s}'][..., order] for s in manifest['seeds']]).mean(axis=0)
            val_truth = saved['val_truth'][..., order]
            val_origins = observations.index.get_indexer(val_dates)
            assert (val_origins >= 0).all()
            np.testing.assert_array_equal(val_truth, np.stack([y[o:o+168] for o in val_origins]))
            if args.lead_bands:
                corrected, residual_fit, lead_trials = fit_lead_bands(saved, order, val_base, bare)
            elif args.residual_grouped:
                corrected, residual_fit = fit_grouped_residual_wma(np.concatenate((val_base, bare)),
                    np.concatenate((val_truth, truth)), len(val_base), y[:val_origins[0]].mean(axis=0))
            elif args.residual_wma:
                corrected, residual_fit = residual_wma(val_base, val_truth, bare, truth, saved['val_peak'][..., order],
                                                        require_peak_guard=not args.residual_weekly_only)
        if args.validation_calibrated:
            chosen, grid = select_on_validation(saved, manifest['seeds'], order)
            auxiliary = saved[f"test__{chosen['branch']}__-1"][..., order]
    wma = np.stack([np.average(y[o-336:o].reshape(14, 24, -1), axis=0, weights=np.arange(1, 15)) for o in origins])
    np.testing.assert_allclose(fusion, 0.4 * bare + 0.6 * wma[:, np.arange(168) % 24])
    # 种群、预算、服务半径和随机种子由原型 WMAConfig 控制；单桩容量按一周换算，TOPSIS 偏好见 EvaluationConfig。
    config = WMAConfig()
    candidate = CandidateConfig()
    weekly = replace(candidate, charger_daily_capacity_kwh=7 * candidate.charger_daily_capacity_kwh)
    radius = config.coverage_radius_km
    weights = ahp_weights(EvaluationConfig())
    distances = np.array([[haversine_km(z.lat, z.lon, s.lat, s.lon) for s in sites] for z in data.zones])
    args.out.mkdir(parents=True, exist_ok=False)
    forecasts, layouts = [], []
    models = [('graph_gru', bare), ('phase_wma', fusion)]
    if args.validation_calibrated:
        pd.DataFrame(grid).to_csv(args.out / 'validation_grid.csv', index=False)
        pd.DataFrame([chosen]).to_csv(args.out / 'selected.csv', index=False)
        weight = chosen['weight']
        print('Validation selection:', chosen, flush=True)
        models = [('validation_wma', (1 - weight) * bare + weight * auxiliary)]
    if args.direct_weekly or args.weekly_total_wma:
        name = 'weekly_total_wma' if args.weekly_total_wma else 'direct_weekly_ridge'
        models = [(name, direct)]
        (args.out / 'model.json').write_text(json.dumps(direct_fit, indent=2), encoding='utf8')
        pd.DataFrame([dict(start=str(start.date()), tazid=zone, predicted_kwh=direct[j, i],
                           observed_kwh=truth[j, :, i].sum())
                      for j, start in enumerate(starts) for i, zone in enumerate(ids)]).to_csv(
                          args.out / 'weekly_zone_predictions.csv', index=False)
    exact_cost = args.residual_wma or args.lead_bands
    if exact_cost:
        name = 'lead_band_wma' if args.lead_bands else 'residual_wma'
        models = [('graph_gru', bare), (name, corrected)]
        (args.out / 'model.json').write_text(json.dumps(residual_fit, indent=2), encoding='utf8')
    if args.lead_bands:
        pd.DataFrame(lead_trials).to_csv(args.out / 'validation_grid.csv', index=False)
    fronts, selected_costs = {}, {}

    def simulate(plan, demand):
        selected = list(plan.selected_site_ids)
        capacity = np.array([plan.chargers[i] for i in selected]) * weekly.charger_daily_capacity_kwh
        return allocate(demand, distances[:, selected], capacity, radius)

    def make_search(predicted):
        candidates = [replace(s, nearby_demand=round(predicted[s.zone_id], 3)) for s in sites]
        return WMAOptimizer(data, candidates, predicted.tolist(), config, weekly)

    def feasible(plan):
        return (plan.grid_violation_kw == plan.budget_violation == 0 and plan.total_cost <= config.budget
                and all(sites[i].land_available and sites[i].planning_allowed
                        and 4 <= plan.chargers[i] <= sites[i].max_chargers for i in plan.selected_site_ids)
                and all(haversine_km(sites[i].lat, sites[i].lon, sites[k].lat, sites[k].lon) >= config.min_site_distance_km
                        for i, k in itertools.combinations(plan.selected_site_ids, 2)))

    def rank(plans):
        return [row.plan for row in topsis_rank(plans, weights, poi_index=None)]

    if args.wma_scenarios:
        replay_robust_scenarios(bare.sum(axis=1), scenario, truth.sum(axis=1), starts,
                                make_search, feasible, rank, simulate, args.out)
        return
    if args.layout_calibrated:
        tune_layout_weight(np.concatenate((val_base, bare)), np.concatenate((val_truth, truth)),
                           val_dates.append(starts), len(val_dates), make_search, feasible, rank, simulate, args.out)
        return

    for name, model in models:
        if model.ndim == 3:
            error = model - truth
            hourly = dict(MAE=np.abs(error).mean(), RMSE=np.sqrt(np.square(error).mean()),
                          Peak_MAE=np.abs(error[peak]).mean())
            weekly_prediction = model.sum(axis=1)
        else:
            hourly = dict(MAE=None, RMSE=None, Peak_MAE=None)
            weekly_prediction = model
        forecasts.append(dict(model=name, **hourly,
                              weekly_zone_MAE=np.abs(weekly_prediction - truth.sum(axis=1)).mean()))
        for j, start in enumerate(starts):
            predicted = weekly_prediction[j]
            observed = truth[j].sum(axis=0)
            front = make_search(predicted).optimize()
            valid = [p for p in front if feasible(p)]
            plan = rank(valid)[0]
            if exact_cost:
                fronts[j, name] = valid
                if name == 'graph_gru':
                    selected_costs[j] = round(plan.total_cost, 2)
            selected = list(plan.selected_site_ids)
            distance = distances[:, selected]
            capacity = np.array([plan.chargers[i] for i in selected]) * weekly.charger_daily_capacity_kwh
            result = allocate(observed, distance, capacity, radius)
            rows = dict(start=str(start.date()), model=name, cost=plan.total_cost, chargers=sum(plan.chargers.values()),
                        site_ids=';'.join(map(str, selected)), piles_by_site=';'.join(str(plan.chargers[i]) for i in selected),
                        observed_kwh=observed.sum(), served_kwh=result['served_kwh'], coverage=result['served_fraction'],
                        served_distance_km=result['served_mean_distance_km'],
                        proxy_coverage=np.minimum(observed, np.maximum(0, 1-distance/radius) @ capacity).sum()/observed.sum(),
                        proxy_distance_km=np.average(np.min(np.where(distance <= radius, distance, 2*radius), axis=1), weights=observed))
            layouts.append(rows)
            pd.DataFrame(layouts).to_csv(args.out / 'weekly_layouts.csv', index=False)
            print(name, start.date(), rows['coverage'], rows['cost'], flush=True)
    pd.DataFrame(forecasts).to_csv(args.out / 'forecast_metrics.csv', index=False)
    if exact_cost:
        matched = []
        for j, start in enumerate(starts):
            cost = selected_costs[j]
            pool = {}
            for name, _ in models:
                for plan in fronts[j, name]:
                    if round(plan.total_cost, 2) == cost:
                        key = tuple(sorted(plan.chargers.items()))
                        pool[key] = plan
            observed = truth[j].sum(axis=0)
            for name, model in models:
                predicted = model[j].sum(axis=0)
                scores = [(simulate(plan, predicted), key) for key, plan in pool.items()]
                _, key = min(scores, key=lambda row: (-row[0]['served_kwh'],
                                                       row[0]['served_mean_distance_km'] or 0., row[1]))
                result = simulate(pool[key], observed)
                matched.append(dict(start=str(start.date()), model=name, cost=cost, pool_size=len(pool),
                                    layout=';'.join(f'{site}:{piles}' for site, piles in key),
                                    coverage=result['served_fraction'],
                                    served_distance_km=result['served_mean_distance_km']))
        pd.DataFrame(matched).to_csv(args.out / 'exact_cost_layouts.csv', index=False)


if __name__ == '__main__':
    main()
