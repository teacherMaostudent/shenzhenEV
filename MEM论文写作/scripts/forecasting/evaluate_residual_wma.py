"""Exploratory matched WMA ablation; test dates have been seen in earlier studies."""
import argparse
import hashlib
import itertools
import json
import platform
import sys
from pathlib import Path

import numpy as np
import pandas as pd

# 调参：H 为预测小时数，TUNE_WEEKS 和 TEST_WEEKS 分别控制验证和测试周数。
H = 168
TEST_WEEKS = 6
TUNE_WEEKS = 6
# Fix experimental families before inspecting their results.
# 窗口单位分别为天和周；STRENGTHS 为修正比例，DAMPINGS 为衰减时间常数（小时，inf 不衰减）。
FAMILIES = {'daily': (3, 7, 14), 'weekly': (2, 3, 4)}
STRENGTHS = (0., .25, .5, .75, 1.)
DAMPINGS = (24., 72., 168., np.inf)
METRIC_NAMES = ('MAE', 'RMSE', 'WAPE_pct', 'Peak_MAE')


# 基线混合权重：最后一小时、昨日同小时、上周同小时分别为 0.25、0.45、0.30。
def seasonal(history):
    h = np.arange(H)
    return .25 * history[-1] + .45 * history[-24:][h % 24] + .30 * history[-H:]


def payload(history, period, windows):
    base = seasonal(history)
    n = len(history)
    # All residuals are from historical predictions and completed blocks, oldest first.
    past = np.stack([history[n-k*period:n-(k-1)*period] - seasonal(history[:n-k*period])[:period]
                     for k in range(max(windows), 0, -1)])
    phase = np.arange(H) % period
    return base, {(kind, k): np.average(past[-k:], axis=0, weights=w)[phase]
                  for k in windows for kind, w in [('sma', None), ('wma', np.arange(1, k+1))]}


def forecast(parts, kind, window, strength, tau):
    base, correction = parts
    return np.maximum(0, base + strength * np.exp(-np.arange(H)[:, None] / tau) * correction[kind, window])


def metrics(y, p, peak):
    e = p - y
    ae = np.abs(e)
    return dict(MAE=float(ae.mean()), RMSE=float(np.sqrt(np.mean(e**2))),
                WAPE_pct=float(100 * ae.sum() / y.sum()), Peak_MAE=float(ae[peak].mean()))


def fit(dev, ydev, family, kind):
    rows = []
    for strength, k, tau in itertools.product(STRENGTHS, FAMILIES[family], DAMPINGS):
        if strength == 0 and (k != FAMILIES[family][0] or tau != DAMPINGS[0]):
            continue
        error = float(np.mean([np.abs(forecast(p, kind, k, strength, tau) - y).mean()
                               for p, y in zip(dev, ydev, strict=True)]))
        rows.append(dict(family=family, kind=kind, window=k, strength=strength,
                         tau_h='none' if np.isinf(tau) else int(tau), tune_MAE=error))
    return min(rows, key=lambda r: r['tune_MAE']), rows


def with_config(parts, kind, cfg):
    return forecast(parts, kind, cfg['window'], cfg['strength'],
                    np.inf if cfg['tau_h'] == 'none' else cfg['tau_h'])


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--volume', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    args = ap.parse_args()
    input_hash = sha(args.volume)
    data = pd.read_csv(args.volume)
    dates = pd.to_datetime(data.pop('time'), format='%Y-%m-%d %H:%M:%S')
    assert (dates.diff().iloc[1:] == pd.Timedelta(hours=1)).all()
    ids = sorted(data.columns, key=int)
    y = data[ids].to_numpy(dtype=float)
    assert y.shape == (4344, 275) and np.isfinite(y).all() and (y >= 0).all()
    origins = np.arange(len(y) - (TUNE_WEEKS + TEST_WEEKS)*H, len(y), H)
    assert origins[0] >= max(max(FAMILIES['weekly'])*H, max(FAMILIES['daily'])*24) + H
    truth = np.stack([y[o:o+H] for o in origins])
    # 峰值评估用预测起点之前的分区历史 P90，不用未来样本选阈值。
    threshold = np.stack([np.quantile(y[:o], .90, axis=0) for o in origins])
    peak = truth >= threshold[:, None, :]
    predictions = {
        'seasonal_no_correction': np.stack([seasonal(y[:o]) for o in origins]),
        'previous_week': np.stack([y[o-H:o] for o in origins]),
        'same_hour_4week_mean': np.stack([y[o-4*H:o].reshape(4,H,-1).mean(axis=0) for o in origins]),
        'wma24_level_constant': np.stack([np.broadcast_to(np.average(y[o-24:o],axis=0,weights=np.arange(1,25)),
                                                        (H,len(ids))) for o in origins]),
    }
    configs = {}
    rows_search = []
    # The final six test outcomes are never passed to fit().
    for family, windows in FAMILIES.items():
        period = 24 if family == 'daily' else H
        parts = [payload(y[:o], period, windows) for o in origins]
        configs[family] = {}
        for kind in ('wma', 'sma'):
            cfg, search = fit(parts[:TUNE_WEEKS], truth[:TUNE_WEEKS], family, kind)
            configs[family][kind] = cfg
            rows_search.extend(search)
            predictions[f'{family}_{kind}_tuned'] = np.stack([with_config(p,kind,cfg) for p in parts])
        predictions[f'{family}_sma_at_wma_config'] = np.stack([
            with_config(p,'sma',configs[family]['wma']) for p in parts])
        changed = y.copy()
        changed[origins[TUNE_WEEKS]:] = 1e6
        pp = [payload(changed[:o],period,windows) for o in origins[:TUNE_WEEKS+1]]
        for kind in ('wma','sma'):
            cfg, _ = fit(pp[:TUNE_WEEKS], truth[:TUNE_WEEKS], family, kind)
            assert cfg == configs[family][kind]
            np.testing.assert_array_equal(with_config(pp[-1],kind,cfg),
                                          predictions[f'{family}_{kind}_tuned'][TUNE_WEEKS])
    byfold, pooled, contrasts = [], [], []
    for name, preds in predictions.items():
        assert preds.shape == truth.shape and np.isfinite(preds).all() and (preds >= 0).all()
        for i,(target, pred, mask) in enumerate(zip(truth,preds,peak,strict=True)):
            byfold.append(dict(model=name,fold=i,start=str(dates.iloc[origins[i]]),
                               end=str(dates.iloc[origins[i]+H-1]), split='tune' if i<TUNE_WEEKS else 'test',
                               **metrics(target,pred,mask)))
        for split, folds in [('tune',slice(None,TUNE_WEEKS)),('test',slice(TUNE_WEEKS,None))]:
            for a,b in [(1,168),(1,24),(25,72),(73,168)]:
                s=(folds,slice(a-1,b),slice(None))
                pooled.append(dict(model=name,split=split,lead=f'{a}–{b}',**metrics(truth[s],preds[s],peak[s])))
    for family in FAMILIES:
        name=f'{family}_wma_tuned'
        sl=slice(TUNE_WEEKS,None)
        for reference in ('seasonal_no_correction', f'{family}_sma_at_wma_config', f'{family}_sma_tuned'):
            m=metrics(truth[sl],predictions[name][sl],peak[sl]); r=metrics(truth[sl],predictions[reference][sl],peak[sl])
            d=np.abs(predictions[name][sl]-truth[sl]).mean(axis=(1,2))-np.abs(predictions[reference][sl]-truth[sl]).mean(axis=(1,2))
            contrasts.append(dict(model=name,reference=reference,wins=int((d < -1e-9).sum()),
                                  ties=int((abs(d)<=1e-9).sum()),losses=int((d>1e-9).sum()),
                                  **{f'{k}_reduction_pct':100*(r[k]-m[k])/r[k] for k in METRIC_NAMES}))
    assert sha(args.volume)==input_hash
    args.out.mkdir(parents=True,exist_ok=False)
    for fname,rows in [('fold_metrics',byfold),('pooled_metrics',pooled),('paired_contrasts',contrasts),('tuning_grid',rows_search)]:
        pd.DataFrame(rows).to_csv(args.out/f'{fname}.csv',index=False,encoding='utf-8-sig')
    np.savez_compressed(args.out/'forecasts.npz', truth=truth, peak_threshold=threshold, tazid=np.array(ids,dtype=int),
                        starts=dates.iloc[origins].to_numpy(), **predictions)
    manifest=dict(kind='exploratory reused test period, not fresh holdout', inputs_sha256=input_hash, script_sha256=sha(Path(__file__)),
                  python=platform.python_version(), numpy=np.__version__, pandas=pd.__version__, configs=configs,
                  tuning_start=str(dates.iloc[origins[0]]), test_start=str(dates.iloc[origins[TUNE_WEEKS]]),
                  test_end=str(dates.iloc[-1]), tuning_weeks=TUNE_WEEKS, testing_weeks=TEST_WEEKS,
                  forecast_hours=H, n_zones=len(ids), future_mutation_check=True,
                  primary_metric='pooled test MAE for leads 1-168',
                  secondary_peak='actual at least the zone’s historical 90th percentile at each origin')
    (args.out/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
    print(json.dumps(configs,indent=2))
    table=pd.DataFrame(pooled).query("split == 'test' and lead == '1–168'").sort_values('MAE')
    print(table.drop(columns=['split','lead']).to_string(index=False))
    print(pd.DataFrame(contrasts).to_string(index=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf8')
    main()
