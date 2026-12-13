"""Adaptive-capacity fusion training: give the trainable fusion every legitimate
chance to show superiority over fixed baselines.

Two capacity upgrades over the global fixed-weight fusion, both fitted ONLY on the
two validation folds and evaluated frozen on the six test folds:

 1. fusion_hseg   - horizon-segmented blend weights: one (beta, window) per horizon
                    segment {0-24, 24-72, 72-168}, fitted on pooled validation MAE.
                    Rationale: WMA tracks recent level shifts in the first hours;
                    the seasonal profile dominates at longer horizons.
 2. fusion_zone   - per-zone (alpha, beta, window), 3 x 9 x 3 = 81 combos per zone,
                    fitted per zone on its own validation hours.
                    Rationale: zones differ in periodicity; a single global weight
                    suppresses WMA where periodicity is weak.

All variants share the identical fold split, metrics, and baselines of the previous
run; every result is reported, no selection after the fact.
"""
from pathlib import Path
import json, sys, time, platform, warnings
import numpy as np
import pandas as pd

warnings.filterwarnings('ignore')
H = 168
ROOT = Path(__file__).resolve().parents[2] / "tmp"
DATA = Path('data/UrbanEVDataset/20220901-20230228_zone-cleaned-aggregated')
OUT = ROOT / 'experiments' / 'fusion-adaptive-20261202'
sys.stdout.reconfigure(encoding='utf-8', errors='backslashreplace')

# 自适应融合对照的调参入口。依次设置基础预测份额、空间权重、WMA 窗口和预测步分段。
BETAS = np.round(np.arange(0, 1.0001, 0.125), 3)
ALPHAS = (0., .15, .35)
WINDOWS = (6, 24, 168)
SEGMENTS = ((0, 24), (24, 72), (72, 168))


def metrics(y, p, thr):
    e = p - y
    ae = np.abs(e)
    ss = float(np.sum((y - y.mean()) ** 2))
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
    # 距离图核衰减尺度（km）；构图后仅在验证期选择融合系数。
    graph = np.exp(-dist / 5.)
    graph /= graph.sum(axis=1, keepdims=True)
    return dates, np.array(ids, dtype=int), y, graph


# 设定季节/趋势先验；改窗口候选时同步顶部 WINDOWS 和这里的特征。
def components(history, graph):
    phase = np.arange(H)
    s = .25 * history[-1] + .45 * history[-24:][phase % 24] + .30 * history[-H:]
    g = s @ graph.T
    r24 = history[-24:].mean(axis=0)
    trend = r24 + .5 * (r24 - history[-48:-24].mean(axis=0))
    wma = {k: np.broadcast_to(np.average(history[-k:], axis=0, weights=np.arange(1, k + 1)),
                              s.shape).copy() for k in WINDOWS}
    return s, g, trend, wma


def base_of(c, alpha):
    s, g, trend, _ = c
    return np.maximum(0, (1 - alpha) * s + alpha * g)      # delta fixed at 0 (global fit chose 0)


# 循环按三个 alpha 和三个窗口枚举；改候选数量须同步循环和索引映射。
def fit_zone_fusion(caches, truths):
    """Per-zone (alpha, beta, window) minimizing that zone's pooled validation MAE.
    Returns params (Z,3 ints/floats) and a greedy training curve over zone batches."""
    Z = caches[0][0].shape[1]
    bases = [[base_of(c, a) for a in ALPHAS] for c in caches]      # per fold x alpha
    wmas = [c[3] for c in caches]
    best = {k: np.full(Z, np.inf) for k in ('mae',)}
    choice = np.zeros((Z, 3))                                      # alpha_idx, beta, window_idx
    curve = []
    combos = [(ia, ib, iw) for ia in range(3) for iw in range(3) for ib in range(len(BETAS))]
    order = np.array_split(np.arange(len(combos)), 8)              # report 8 curve points
    for batch_no, idx in enumerate(order, 1):
        for j in idx:
            ia, ib, iw = combos[j]
            err = np.zeros(Z)
            for cf in range(len(caches)):
                A = bases[cf][ia] - truths[cf]                     # (H, Z)
                B = wmas[cf][WINDOWS[iw]] - truths[cf]
                b = BETAS[ib]
                err += np.abs(b * A + (1 - b) * B).mean(axis=0)
            err /= len(caches)
            m = err < best['mae']
            best['mae'][m] = err[m]
            choice[m, 0] = ia
            choice[m, 1] = BETAS[ib]
            choice[m, 2] = iw
        curve.append(dict(step=batch_no, zones_fitted=int(idx[-1]) + 1,
                          mean_zone_val_MAE=float(best['mae'].mean())))
    return choice, best['mae'], curve


def zone_fusion_predict(c, choice):
    s, g, trend, wma = c
    out = np.empty_like(s)
    for ia in range(3):
        for iw in range(3):
            sel = (choice[:, 0] == ia) & (choice[:, 2] == iw)
            if not sel.any():
                continue
            b = choice[sel, 1][None, :]
            base = base_of(c, ALPHAS[ia])[:, sel]
            out[:, sel] = b * base + (1 - b) * wma[WINDOWS[iw]][:, sel]
    return out


# 按预测步分段校准，改 SEGMENTS 时须覆盖完整的 H 小时并同步输出。
def fit_hseg_fusion(caches, truths):
    """Per-segment (beta, window) minimizing pooled validation MAE in that segment."""
    params, curve = [], []
    for lo, hi in SEGMENTS:
        best = (np.inf, None, None)
        for iw in range(3):
            for ib, b in enumerate(BETAS):
                err = 0.
                for cf in range(len(caches)):
                    base = base_of(caches[cf], 0.)
                    pred = b * base + (1 - b) * caches[cf][3][WINDOWS[iw]]
                    err += np.abs(pred[lo:hi] - truths[cf][lo:hi]).mean()
                err /= len(caches)
                if err < best[0]:
                    best = (err, float(b), WINDOWS[iw])
        params.append(dict(segment=f'{lo}-{hi}', beta=best[1], window=best[2], val_MAE=best[0]))
        curve.append(dict(step=len(curve) + 1, segment=f'{lo}-{hi}', val_MAE=best[0]))
    return params, curve


def hseg_predict(c, params):
    base = base_of(c, 0.)
    out = np.empty_like(base)
    for (lo, hi), p in zip(SEGMENTS, params):
        b = p['beta']
        out[lo:hi] = b * base[lo:hi] + (1 - b) * c[3][p['window']][lo:hi]
    return out


def main():
    t0 = time.time()
    OUT.mkdir(parents=True, exist_ok=True)
    dates, ids, y, graph = load()
    # 验证和测试使用最后 8 个完整周，前 2 周校准、后 6 周测试。
    origins = np.arange(len(y) - 8 * H, len(y), H)
    val_o, test_o = origins[:2], origins[2:]
    bounds = [dict(fold=i, split='validation' if i < 2 else 'test',
                   forecast_start=str(dates[o])) for i, o in enumerate(origins)]
    pd.DataFrame(bounds).to_csv(OUT / 'fold_boundaries.csv', index=False)

    caches = [components(y[:o], graph) for o in origins]
    truths = [y[o:o + H] for o in origins]

    # ---- fit adaptive fusions on validation folds only ----
    zone_choice, zone_val_mae, zone_curve = fit_zone_fusion([caches[i] for i in range(2)],
                                                            [truths[i] for i in range(2)])
    hseg_params, hseg_curve = fit_hseg_fusion([caches[i] for i in range(2)],
                                              [truths[i] for i in range(2)])
    pd.DataFrame(zone_curve).to_csv(OUT / 'zone_fusion_training_curve.csv', index=False)
    pd.DataFrame(hseg_curve).to_csv(OUT / 'hseg_fusion_training_curve.csv', index=False)
    pd.DataFrame(hseg_params).to_csv(OUT / 'hseg_params.csv', index=False)
    zone_df = pd.DataFrame(dict(TAZID=ids, alpha=[ALPHAS[int(i)] for i in zone_choice[:, 0]],
                                beta=zone_choice[:, 1], window=[WINDOWS[int(i)] for i in zone_choice[:, 2]],
                                zone_val_MAE=zone_val_mae))
    zone_df.to_csv(OUT / 'zone_fusion_params.csv', index=False)
    print('hseg params:', hseg_params, flush=True)
    print('zone fusion: share beta<1 = %.1f%%, share alpha>0 = %.1f%%, share window!=24 = %.1f%%' % (
        100 * (zone_df.beta < 1).mean(), 100 * (zone_df.alpha > 0).mean(), 100 * (zone_df.window != 24).mean()), flush=True)

    # ---- evaluate on all folds ----
    rows = []
    store = {}
    for i, o in enumerate(origins):
        hist, truth = y[:o], y[o:o + H]
        thr = np.broadcast_to(np.quantile(hist, .90, axis=0), truth.shape)
        shape = truth.shape
        preds = {
            'historical_zone_mean': np.broadcast_to(hist.mean(axis=0), shape).copy(),
            'seasonal_4week_mean': hist[-4 * H:].reshape(4, H, -1).mean(axis=0),
            'previous_week': hist[-H:].copy(),
        }
        for k in WINDOWS:
            preds[f'wma_{k}_constant'] = np.broadcast_to(
                np.average(hist[-k:], axis=0, weights=np.arange(1, k + 1)), shape).copy()
        c = caches[i]
        preds['fusion_fixed_global'] = 1.0 * base_of(c, 0.)                    # global fit result: beta=1
        preds['fusion_hseg'] = hseg_predict(c, hseg_params)
        preds['fusion_zone'] = zone_fusion_predict(c, zone_choice)
        for name, p in preds.items():
            rows.append(dict(fold=i, split=bounds[i]['split'], model=name,
                             **metrics(truth, p, thr)))
            store.setdefault(name, []).append(p.copy())
        print(f'fold {i} done', flush=True)

    fold = pd.DataFrame(rows)
    fold.to_csv(OUT / 'fold_metrics.csv', index=False)
    pooled = []
    truth_all = np.stack(truths)
    thr_all = np.stack([np.broadcast_to(np.quantile(y[:o], .90, axis=0), (H, len(ids))) for o in origins])
    for name, arr in store.items():
        np.savez_compressed(OUT / f'predictions_{name}.npz', prediction=np.stack(arr),
                            truth=truth_all, tazid=ids)
        for split, sl in [('validation', slice(0, 2)), ('test', slice(2, 8))]:
            a = truth_all[sl].reshape(-1, len(ids))
            e = np.stack(arr)[sl].reshape(-1, len(ids))
            pooled.append(dict(model=name, split=split,
                               **metrics(a, e, thr_all[sl].reshape(-1, len(ids)))))
    pooled_df = pd.DataFrame(pooled)
    pooled_df.to_csv(OUT / 'pooled_metrics.csv', index=False)

    test = fold[fold.split == 'test'].pivot(index='fold', columns='model', values='MAE')
    stab = []
    for ref in test.columns:
        d = test['fusion_zone'] - test[ref]
        stab.append(dict(model='fusion_zone', reference=ref, wins=int((d < -1e-9).sum()),
                         ties=int((d.abs() <= 1e-9).sum()), losses=int((d > 1e-9).sum()),
                         mean_MAE_difference=float(d.mean())))
    for ref in test.columns:
        d = test['fusion_hseg'] - test[ref]
        stab.append(dict(model='fusion_hseg', reference=ref, wins=int((d < -1e-9).sum()),
                         ties=int((d.abs() <= 1e-9).sum()), losses=int((d > 1e-9).sum()),
                         mean_MAE_difference=float(d.mean())))
    pd.DataFrame(stab).to_csv(OUT / 'test_fold_stability.csv', index=False)

    (OUT / 'manifest.json').write_text(json.dumps(dict(
        status='completed', elapsed_seconds=time.time() - t0,
        design='horizon-segmented and per-zone adaptive fusion, fitted on 2 validation folds, frozen for 6 test folds',
        grid=dict(betas=list(BETAS), alphas=list(ALPHAS), windows=list(WINDOWS)),
        zone_share_beta_lt_1=float((zone_df.beta < 1).mean()),
        zone_share_alpha_gt_0=float((zone_df.alpha > 0).mean()),
        hseg_params=hseg_params), ensure_ascii=False, indent=2), encoding='utf-8')
    print(pooled_df[pooled_df.split == 'test'].sort_values('MAE')[
        ['model', 'MAE', 'RMSE', 'R2', 'WAPE_pct', 'Peak_MAE']].to_string(index=False), flush=True)
    print('done in %.1fs' % (time.time() - t0), flush=True)


if __name__ == '__main__':
    main()
