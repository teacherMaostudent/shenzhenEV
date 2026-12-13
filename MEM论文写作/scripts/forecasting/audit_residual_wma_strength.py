"""Evaluate every existing strength-grid value with window and damping frozen."""
import argparse
import hashlib
import json
import runpy
import sys
from pathlib import Path

import numpy as np
import pandas as pd


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--volume', type=Path, required=True)
    ap.add_argument('--original-run', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    args = ap.parse_args()
    manifest = json.loads((args.original_run/'manifest.json').read_text(encoding='utf8'))
    live = Path(__file__).with_name('evaluate_residual_wma.py')
    snapshot = live.parents[2] / 'archive/reproducibility/evaluate_residual_wma-20261202.py'
    # 归档复核必须执行与 manifest 逐字节匹配的源码；工作版注释不会放宽哈希校验。
    source = next((path for path in (live, snapshot) if path.is_file()
                   and hashlib.sha256(path.read_bytes()).hexdigest() == manifest['script_sha256']), None)
    if source is None:
        raise ValueError('No evaluator source matches the original run script_sha256')
    f = runpy.run_path(str(source))
    assert f['sha'](args.volume) == manifest['inputs_sha256']
    # 本脚本只复核归档强度网格；窗口和衰减固定为该次实验的验证期最优值。
    cfg = manifest['configs']['daily']['wma']
    window, tau = cfg['window'], cfg['tau_h']
    h, n = manifest['forecast_hours'], manifest['tuning_weeks']
    df = pd.read_csv(args.volume)
    date = pd.to_datetime(df.pop('time'))
    ids = sorted(df.columns, key=int)
    y = df[ids].to_numpy()
    with np.load(args.original_run/'forecasts.npz') as z:
        starts, truth = z['starts'], z['truth']
        origins = pd.Index(date).get_indexer(starts)
        assert (origins >= (window+7)*24).all()
        np.testing.assert_array_equal(truth, np.stack([y[o:o+h] for o in origins]))
        np.testing.assert_array_equal(z['tazid'], np.array(ids,dtype=int))
        peak = np.greater_equal(truth, z['peak_threshold'][:, None, :])
        parts = [f['payload'](y[:o],24,(window,)) for o in origins]
        grid = pd.read_csv(args.original_run/'tuning_grid.csv')
        pooled, weekly = [], []
        for kind in ('wma','sma'):
            for alpha in f['STRENGTHS']:
                pred = np.stack([f['forecast'](p,kind,window,alpha,tau) for p in parts])
                if alpha == 0:
                    np.testing.assert_array_equal(pred,z['seasonal_no_correction'])
                if alpha == cfg['strength'] and kind == 'wma':
                    np.testing.assert_array_equal(pred,z['daily_wma_tuned'])
                if alpha == cfg['strength'] and kind == 'sma':
                    np.testing.assert_array_equal(pred,z['daily_sma_at_wma_config'])
                for label, s in [('tune',slice(None,n)),('test',slice(n,None))]:
                    m = f['metrics'](truth[s],pred[s],peak[s])
                    if label == 'tune':
                        r=grid[(grid.family=='daily') & (grid.kind==kind) & (grid.strength==alpha)]
                        if alpha:
                            r=r[(r.window==window) & (r.tau_h==str(tau))]
                        assert len(r)==1
                        np.testing.assert_allclose(m['MAE'],r.tune_MAE.iloc[0],atol=1e-9,rtol=0)
                    pooled.append(dict(kernel=kind,strength=alpha,split=label,**m))
                for i,start in enumerate(starts):
                    weekly.append(dict(kernel=kind,strength=alpha,split='tune' if i<n else 'test',
                                       start=str(start),**f['metrics'](truth[i],pred[i],peak[i])))
        args.out.mkdir(parents=True,exist_ok=False)
        p=pd.DataFrame(pooled)
        p.to_csv(args.out/'strength_pooled.csv',index=False,encoding='utf-8-sig')
        pd.DataFrame(weekly).to_csv(args.out/'strength_by_week.csv',index=False,encoding='utf-8-sig')
        (args.out/'config.json').write_text(json.dumps(dict(window_days=window,tau_h=tau,
            strengths=list(f['STRENGTHS']),volume_sha256=manifest['inputs_sha256'],
            main_manifest_sha256=f['sha'](args.original_run/'manifest.json'),
            main_forecasts_sha256=f['sha'](args.original_run/'forecasts.npz'),
            audit_script_sha256=f['sha'](Path(__file__)), status='exploratory sensitivity audit of existing run'),indent=2),encoding='utf8')
        print(p.to_string(index=False))


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf8')
    main()
