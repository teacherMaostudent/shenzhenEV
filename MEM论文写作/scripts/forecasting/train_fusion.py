"""Trainable fusion experiment: prove an optimization trend for WMA fusion training
with a as-complete-as-possible baseline set. Design:
 - reads the same verified inputs as scripts/forecasting/validate_forecasting.py (inputs unchanged);
 - 2 validation folds for fitting fusion parameters (coordinate descent on pooled MAE);
 - 6 test folds with frozen parameters, per-fold stability reported;
 - baselines: global/zone mean, seasonal 4-week, previous week, WMA 6/24/168,
   ridge regression, random forest, gradient boosting (HistGradientBoosting),
   plus the 2x2 {graph on/off} x {WMA on/off} ablation of the trainable fusion.
No leakage: every model only sees hours < origin at fit time.
Training curves (per-iteration validation MAE) are saved to prove the optimization
trend of the fusion training itself.
"""
from pathlib import Path
import json, sys, time, platform, warnings
import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.ensemble import RandomForestRegressor, HistGradientBoostingRegressor

warnings.filterwarnings('ignore')
H = 168
ROOT = Path(__file__).resolve().parents[2] / "tmp"
DATA = Path('data/UrbanEVDataset/20220901-20230228_zone-cleaned-aggregated')
OUT = ROOT / 'experiments/fusion-training-20261202'
sys.stdout.reconfigure(encoding='utf-8', errors='backslashreplace')


def metrics(y, p, thr):
    e = p - y
    ae = np.abs(e)
    ss = float(np.sum((y - y.mean()) ** 2))
    nz = y > 0
    peak = y >= np.broadcast_to(thr, y.shape)
    total = float(y.sum())
    return dict(MAE=float(ae.mean()), RMSE=float(np.sqrt(np.mean(e ** 2))),
                R2=float(1 - np.sum(e ** 2) / ss) if ss else None,
                WAPE_pct=float(100 * ae.sum() / total) if total else None,
                Peak_MAE=float(ae[peak].mean()) if peak.any() else None,
                peak_fraction=float(peak.mean()), n=int(y.size))


def load():
    df = pd.read_csv(DATA / 'charge_1hour/volume.csv')
    dates = pd.DatetimeIndex(pd.to_datetime(df.pop('time')))
    ids = sorted(df.columns.tolist(), key=int)
    y = df[ids].to_numpy(dtype=float)
    assert y.shape == (4344, 275) and np.isfinite(y).all() and (y >= 0).all()
    d = pd.read_csv(DATA / 'distance.csv')
    d.index = d.columns
    dist = d.loc[ids, ids].to_numpy(dtype=float) / 1000.
    # 距离图核的衰减尺度（km）；改动后重新回测受影响的对照。
    graph = np.exp(-dist / 5.)
    graph /= graph.sum(axis=1, keepdims=True)
    return dates, np.array(ids, dtype=int), y, graph


# 设定季节权重、趋势倍率及候选窗口；fuse() 的 beta 代表基础预测占比。
def components(history, graph):
    phase = np.arange(H)
    s = .25 * history[-1] + .45 * history[-24:][phase % 24] + .30 * history[-H:]
    g = s @ graph.T
    r24 = history[-24:].mean(axis=0)
    trend = r24 + .5 * (r24 - history[-48:-24].mean(axis=0))
    wma = {k: np.average(history[-k:], axis=0, weights=np.arange(1, k + 1)) for k in (6, 24, 168)}
    return s, g, trend, wma


def fuse(c, alpha, delta, beta, window):
    s, g, trend, wma = c
    base = np.maximum(0, (1 - alpha - delta) * s + alpha * g + delta * trend)
    return beta * base + (1 - beta) * np.broadcast_to(wma[window], base.shape)


LAGS = (1, 2, 3, 24, 48, 168, 336)


# 回归特征包含固定滞后和周期编码，改动后需要重训回归对照。
def ar_features(history):
    """Zone-wise autoregressive design matrix. Row t (absolute hour index i) holds
    y[i-lag] for each lag; rows are the hours where every lag is inside history."""
    n = len(history)
    cols = [history[n - lag - (n - LAGS[-1]):n - lag] for lag in LAGS]
    return np.concatenate(cols, axis=1)          # (n - max_lag, 275*len(LAGS))


def ar_targets(history):
    return history[LAGS[-1]:]                    # aligned targets


# 表格预测基线的超参数在这里设置，涉及 Ridge、随机森林和梯度提升。
def fit_tabular(history, kind, seed):
    """Direct multi-horizon tabular model: one regressor per zone is too heavy, so we
    fit a single global model on flattened (hour, zone) samples with lag features."""
    X = ar_features(history)                     # (T, 275*L)
    Y = ar_targets(history)                      # (T, 275)
    T, Z = Y.shape
    # Flatten to samples: feature = per-zone lag values only (keeps model compact).
    L = len(LAGS)
    Xz = X.reshape(T, Z, L).transpose(1, 0, 2).reshape(Z * T, L)   # per-zone lags
    Yz = Y.T.reshape(Z * T)
    zone_id = np.repeat(np.arange(Z), T)
    hour_id = np.tile(np.arange(T), Z)
    cyc = np.stack([np.sin(2 * np.pi * hour_id / 24), np.cos(2 * np.pi * hour_id / 24),
                    np.sin(2 * np.pi * hour_id / 168), np.cos(2 * np.pi * hour_id / 168)], axis=1)
    Xall = np.concatenate([Xz, cyc, np.zeros((Z * T, 1))], axis=1)
    Xall[:, -1] = zone_id / Z
    if kind == 'ridge':
        model = Ridge(alpha=1.0)
    elif kind == 'rf':
        model = RandomForestRegressor(n_estimators=60, max_depth=12, min_samples_leaf=20,
                                      n_jobs=-1, random_state=seed, max_samples=200_000)
    else:  # 'gb'
        model = HistGradientBoostingRegressor(max_iter=150, learning_rate=.08, max_leaf_nodes=31,
                                              min_samples_leaf=100, l2_regularization=.5,
                                              random_state=seed)
    model.fit(Xall, Yz)
    return model


def predict_tabular(model, history):
    """Predict the next H hours using only information available before origin."""
    last = history[-LAGS[-1]:]                   # the last max_lag hours
    n = len(history)
    out = np.empty((H, history.shape[1]))
    L = len(LAGS)
    for h in range(H):
        # absolute future hour index n+h; lag feature = y[n+h-lag] (may itself be a
        # earlier prediction when n+h-lag >= n -> recursive use of own predictions)
        vals = np.empty((history.shape[1], L))
        for li, lag in enumerate(LAGS):
            idx = n + h - lag
            vals[:, li] = history[idx] if idx < n else out[idx - n]
        hour = (n + h) % 24
        week = (n + h) % 168
        cycf = np.array([np.sin(2 * np.pi * hour / 24), np.cos(2 * np.pi * hour / 24),
                         np.sin(2 * np.pi * week / 168), np.cos(2 * np.pi * week / 168)])
        X = np.concatenate([vals, np.tile(cycf, (vals.shape[0], 1)),
                            (np.arange(vals.shape[0]) / vals.shape[0])[:, None]], axis=1)
        out[h] = model.predict(X)
    return np.maximum(0, out)


# 调整融合搜索时修改这里的候选参数和最大扫描轮数，目标是验证期 MAE。
def coordinate_descent(y, graph, origins_val, seed=42, max_sweeps=12):
    """Fit fusion parameters (alpha, delta, beta, window) by coordinate descent on the
    pooled validation MAE over the two validation folds. Returns fitted params and the
    per-sweep training curve (pooled validation MAE after each parameter update)."""
    caches = [components(y[:o], graph) for o in origins_val]
    truths = [y[o:o + H] for o in origins_val]

    def pooled(params):
        errs = [np.abs(fuse(c, **params) - t).mean() for c, t in zip(caches, truths)]
        return float(np.mean(errs))

    params = dict(alpha=0.0, delta=0.0, beta=0.5, window=24)   # neutral start
    grid_alpha = [0., .05, .10, .15, .20, .30, .35]
    grid_delta = [0., .05, .10, .18, .25, .30]
    grid_beta = [0., .2, .4, .5, .6, .72, .85, 1.]
    grid_window = [6, 24, 168]
    curve = [dict(sweep=0, updated='init', **params, val_MAE=pooled(params))]
    current = curve[0]['val_MAE']
    for sweep in range(1, max_sweeps + 1):
        improved = False
        for name, grid in [('alpha', grid_alpha), ('delta', grid_delta),
                           ('beta', grid_beta), ('window', grid_window)]:
            best_val, best_v = current, params[name]   # keeping the current value is allowed
            for v in grid:
                if v == params[name]:
                    continue
                trial = dict(params)
                if name == 'delta' and v + trial['alpha'] > 1:
                    continue
                trial[name] = v
                m = pooled(trial)
                if m < best_val - 1e-12:
                    best_val, best_v = m, v
            if best_v != params[name]:
                params[name] = best_v
                current = best_val
                improved = True
            curve.append(dict(sweep=sweep, updated=name, **params, val_MAE=current))
        if not improved:
            break
    params['_final_val_MAE'] = current
    return {k: v for k, v in params.items() if not k.startswith('_')}, curve


def main():
    t0 = time.time()
    OUT.mkdir(parents=True, exist_ok=True)
    dates, ids, y, graph = load()
    n = len(y)
    # 取最后 8 个完整周，前 2 周调参，锁参后用后 6 周评估。
    origins = np.arange(n - 8 * H, n, H)          # last 8 complete weeks
    assert origins[0] >= 4 * H
    val_origins, test_origins = origins[:2], origins[2:]
    boundaries = [dict(fold=i, split='validation' if i < 2 else 'test',
                       history_end=str(dates[o - 1]), forecast_start=str(dates[o]),
                       forecast_end=str(dates[o + H - 1])) for i, o in enumerate(origins)]
    pd.DataFrame(boundaries).to_csv(OUT / 'fold_boundaries.csv', index=False)
    print(f'{n} hours x {len(ids)} zones; val folds {dates[val_origins[0]]}.., '
          f'test folds {dates[test_origins[0]]}..', flush=True)

    # ---- 1. trainable fusion: coordinate descent on validation folds ----
    params, curve = coordinate_descent(y, graph, val_origins)
    pd.DataFrame(curve).to_csv(OUT / 'fusion_training_curve.csv', index=False)
    print('fitted fusion params:', params, flush=True)

    # ---- 2. tabular baselines fitted per fold (only on past data) ----
    tabular = {}
    for kind in ('ridge', 'rf', 'gb'):
        tabular[kind] = fit_tabular(y[:test_origins[0]], kind, seed=42)
        print(f'{kind} fitted', flush=True)

    # ---- 3. evaluate everything on every fold ----
    rows, zone_rows = [], []
    preds_store = {}
    for i, o in enumerate(origins):
        hist, truth = y[:o], y[o:o + H]
        thr = np.quantile(hist, .90, axis=0)
        thr_b = np.broadcast_to(thr, truth.shape)
        shape = (H, len(ids))
        preds = {
            'historical_global_mean': np.full(shape, hist.mean()),
            'historical_zone_mean': np.broadcast_to(hist.mean(axis=0), shape).copy(),
            'seasonal_4week_mean': hist[-4 * H:].reshape(4, H, -1).mean(axis=0),
            'previous_week': hist[-H:].copy(),
        }
        for k in (6, 24, 168):
            w = np.average(hist[-k:], axis=0, weights=np.arange(1, k + 1))
            preds[f'wma_{k}_constant'] = np.broadcast_to(w, shape).copy()
        preds['fusion_trained'] = fuse(components(hist, graph), **params)
        # 2x2 ablation at the trained operating point: graph information on/off
        # (distance-decay graph vs uniform weights) x WMA branch on/off (beta=1).
        a0, d0, b0, w0 = params['alpha'], params['delta'], params['beta'], params['window']
        uniform = np.full_like(graph, 1 / len(ids))
        ablation = {
            'fusion_graph_wma':      fuse(components(hist, graph),   alpha=a0, delta=d0, beta=b0, window=w0),
            'fusion_graph_no_wma':   fuse(components(hist, graph),   alpha=a0, delta=d0, beta=1.0, window=w0),
            'fusion_no_graph_wma':   fuse(components(hist, uniform), alpha=a0, delta=d0, beta=b0, window=w0),
            'fusion_no_graph_no_wma':fuse(components(hist, uniform), alpha=a0, delta=d0, beta=1.0, window=w0),
        }
        preds.update(ablation)
        for kind, model in tabular.items():
            # fitted once on pre-test data; rolling lag features afterwards
            preds[f'tabular_{kind}'] = predict_tabular(model, hist)
        for name, p in preds.items():
            assert p.shape == shape and np.isfinite(p).all() and (p >= 0).all()
            m = metrics(truth, p, thr_b)
            rows.append(dict(fold=i, split=boundaries[i]['split'], model=name, **m))
            for j, zone in enumerate(ids):
                zone_rows.append(dict(fold=i, split=boundaries[i]['split'], model=name,
                                      TAZID=int(zone), **metrics(truth[:, j], p[:, j], thr[j])))
            preds_store.setdefault(name, []).append(p.copy())
        print(f'fold {i} ({boundaries[i]["split"]}) done', flush=True)

    fold = pd.DataFrame(rows)
    fold.to_csv(OUT / 'fold_metrics.csv', index=False)
    pd.DataFrame(zone_rows).to_csv(OUT / 'zone_fold_metrics.csv', index=False)

    pooled = []
    for name, arr in preds_store.items():
        np.savez_compressed(OUT / f'predictions_{name}.npz', prediction=np.stack(arr),
                            truth=np.stack([y[o:o + H] for o in origins]),
                            tazid=ids, fold=np.arange(len(origins)))
        for split, sl in [('validation', slice(0, 2)), ('test', slice(2, 8))]:
            actual = np.stack([y[o:o + H] for o in origins])[sl].reshape(-1, len(ids))
            est = np.stack(arr)[sl].reshape(-1, len(ids))
            thr = np.stack([np.broadcast_to(np.quantile(y[:o], .90, axis=0), (H, len(ids)))
                            for o in origins])[sl].reshape(-1, len(ids))
            pooled.append(dict(model=name, split=split, **metrics(actual, est, thr)))
    pooled_df = pd.DataFrame(pooled)
    pooled_df.to_csv(OUT / 'pooled_metrics.csv', index=False)

    # per-fold win/loss vs each reference for the trained fusion
    stability = []
    test = fold[fold.split == 'test'].pivot(index='fold', columns='model', values='MAE')
    for ref in test.columns:
        if ref == 'fusion_trained':
            continue
        d = test['fusion_trained'] - test[ref]
        stability.append(dict(reference=ref, folds=len(d), wins=int((d < -1e-9).sum()),
                              ties=int((d.abs() <= 1e-9).sum()), losses=int((d > 1e-9).sum()),
                              mean_MAE_difference=float(d.mean()), min=float(d.min()), max=float(d.max())))
    pd.DataFrame(stability).to_csv(OUT / 'test_fold_stability.csv', index=False)

    meta = dict(status='completed', elapsed_seconds=time.time() - t0,
                versions=dict(python=sys.version, numpy=np.__version__, pandas=pd.__version__,
                              platform=platform.platform()),
                fusion_params=params, val_folds=2, test_folds=6,
                training_curve_points=len(curve),
                note='Trainable fusion fitted by coordinate descent on 2 validation folds; '
                     '6 test folds with frozen parameters. Tabular baselines fitted once on '
                     'pre-test data, rolling lag features afterwards. No future information used.')
    (OUT / 'manifest.json').write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding='utf-8')
    print(pooled_df[pooled_df.split == 'test'].sort_values('MAE')[
        ['model', 'MAE', 'RMSE', 'R2', 'WAPE_pct', 'Peak_MAE']].to_string(index=False), flush=True)
    print('curve tail:', curve[-6:], flush=True)
    print('done in %.1fs' % (time.time() - t0), flush=True)


if __name__ == '__main__':
    main()
