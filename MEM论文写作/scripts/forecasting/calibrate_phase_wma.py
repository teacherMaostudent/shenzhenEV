"""Exploratory direct convex fusion using historical same-phase moving averages."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

# 同小时 WMA 调参入口。BANDS 划分预测步段，GRID 是 WMA 份额候选值。
# BRANCHES 的三项依次为周期小时数、历史周期数、是否按时间递增加权。
BANDS = {'global': ((0,168),), 'three_band': ((0,24),(24,72),(72,168))}
# 网格的取值代表 WMA 占比，图-GRU 占 1 − weight；只用验证期选权重。
GRID = np.linspace(0,1,21)
BRANCHES = {'level24_wma': (1,24,True), 'day14_wma': (24,14,True),
            'day14_sma': (24,14,False), 'week4_wma': (168,4,True), 'week4_sma': (168,4,False)}


def sha(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def branch(history, mode, branches=None, power=1.0):
    period, length, weighted = (BRANCHES if branches is None else branches)[mode]
    assert len(history)>=period*length
    blocks=history[-period*length:].reshape(length,period,-1)
    profile=np.average(blocks,axis=0,weights=np.arange(1,length+1, dtype=float) ** power if weighted else None)
    return profile[np.arange(168)%period]


def choose(base, aux, truth, scheme, grid=None):
    grid = GRID if grid is None else grid
    weights=np.zeros(168)
    trace=[]
    for lo,hi in BANDS[scheme]:
        b=base[:,:,lo:hi]; d=aux[None,:,lo:hi]-b; y=truth[None,:,lo:hi]
        loss=[np.abs(b+w*d-y).mean() for w in grid]
        selected=int(np.argmin(loss))
        weights[lo:hi]=grid[selected]
        trace.extend(dict(first_lead=lo+1,last_lead=hi,wma_share=w,val_MAE=float(m),selected=i==selected)
                     for i,(w,m) in enumerate(zip(grid,loss,strict=True)))
    return weights,trace


def metrics(t,p,peak):
    e=p-t
    return dict(MAE=float(np.abs(e).mean()),RMSE=float(np.sqrt((e**2).mean())),
                Peak_MAE=float(np.abs(e[peak]).mean()),WAPE_pct=float(100*np.abs(e).sum()/t.sum()))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--volume',type=Path,required=True)
    p.add_argument('--neural-run',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--day-window', type=int, default=14, choices=range(1,61))
    p.add_argument('--week-window', type=int, default=4, choices=range(1,13))
    p.add_argument('--level-window', type=int, default=24, choices=range(1,169))
    p.add_argument('--power-tenths', type=int, default=10, choices=range(41))
    a=p.parse_args()
    windows = {1: a.level_window, 24: a.day_window, 168: a.week_window}
    branches = {name: (period, windows[period], weighted) for name, (period, _, weighted) in BRANCHES.items()}
    power = a.power_tenths / 10
    manifest=json.loads((a.neural_run/'manifest.json').read_text(encoding='utf8'))
    hash_in=sha(a.volume)
    assert not manifest['smoke'] and hash_in==manifest['data_hashes']['volume']
    seeds=manifest['seeds']
    df=pd.read_csv(a.volume)
    dates=pd.Index(pd.to_datetime(df.pop('time')))
    ids=sorted(df.columns,key=int)
    y=df[ids].to_numpy()
    vals={}; auxs={}; outdata={}
    with np.load(a.neural_run/'predictions.npz') as src:
        np.testing.assert_array_equal(src['tazid'],np.array(ids,dtype=int))
        outdata['tazid']=src['tazid']
        for split in ('val','test'):
            ts=src[split+'_timestamps']; origins=dates.get_indexer(ts[:,0])
            assert (origins>=168*4).all() and (np.diff(origins)==168).all()
            truth,peak=src[split+'_truth'],src[split+'_peak']
            np.testing.assert_array_equal(truth,np.stack([y[o:o+168] for o in origins]))
            np.testing.assert_array_equal(peak,truth>=np.stack([np.quantile(y[:o],manifest.get('peak_quantile', .90),axis=0) for o in origins])[:,None,:])
            bare=np.stack([src[f'graph_gru_{s}_{split}'] for s in seeds])
            old=np.stack([src[f'graph_gru_wma_{s}_{split}'] for s in seeds])
            unchanged={k:src[f'{k}_-1_{split}'] for k in ('seasonal_profile','previous_week','same_hour_4week_mean')}
            vals[split]=(ts,truth,peak,bare,old,unchanged)
            outdata.update({split+'_truth':truth,split+'_peak':peak,split+'_timestamps':ts})
            auxs[split]={k:np.stack([branch(y[:o],k,branches,power) for o in origins]) for k in branches}
    assert vals['val'][0][-1,-1]<vals['test'][0][0,0]

    pooled=[]; weekly=[]; weights_rows=[]; search_rows=[]
    def write_metrics(split,name,seed,pred):
        ts,t,peak,*_=vals[split]
        assert pred.shape==t.shape and np.isfinite(pred).all() and (pred>=0).all()
        outdata[f'{split}__{name}__{seed}']=pred
        pooled.append(dict(split=split,model=name,seed=seed,**metrics(t,pred,peak)))
        for i,start in enumerate(ts[:,0]):
            weekly.append(dict(split=split,model=name,seed=seed,start=str(start),**metrics(t[i],pred[i],peak[i])))

    configs={}
    for key in BRANCHES:
        for scheme in BANDS:
            name=f'{key}_{scheme}'
            weight,trace=choose(vals['val'][3],auxs['val'][key],vals['val'][1],scheme)
            configs[name]=(key,weight)
            search_rows.extend(dict(model=name,**r) for r in trace)
            weights_rows.extend(dict(model=name,lead=h+1,wma_share=w) for h,w in enumerate(weight))
    for scheme in BANDS:
        name=f'day14_sma_same_weights_{scheme}'
        configs[name]=('day14_sma',configs[f'day14_wma_{scheme}'][1])
    for split,(_,t,_,bare,old,unchanged) in vals.items():
        for k,pp in (unchanged | auxs[split]).items():
            write_metrics(split,k,-1,pp)
        for i,seed in enumerate(seeds):
            write_metrics(split,'graph_gru',seed,bare[i]); write_metrics(split,'prior_joint_level24',seed,old[i])
            for name,(key,weight) in configs.items():
                w=weight[None,:,None]; aux=auxs[split][key]
                write_metrics(split,name,seed,(1-w)*bare[i]+w*aux)
    week=pd.DataFrame(weekly); frame=pd.DataFrame(pooled)
    pairs=[]
    test=week.query("split == 'test' and seed >= 0").pivot(index=['seed','start'],columns='model',values='MAE')
    for model in configs:
        for ref in ('graph_gru','prior_joint_level24'):
            d=test[model]-test[ref]
            a_byweek=d.groupby('start').mean()
            pairs.append(dict(model=model,reference=ref,mae_reduction_pct=100*(-d.mean())/test[ref].mean(),
                              wins_week=int((a_byweek< -1e-9).sum()),ties_week=int((abs(a_byweek)<=1e-9).sum()),
                              losses_week=int((a_byweek>1e-9).sum())))
    assert sha(a.volume)==hash_in
    a.out.mkdir(parents=True,exist_ok=False)
    for k,r in [('pooled_metrics',frame),('weekly_metrics',week),('paired_contrasts',pd.DataFrame(pairs)),
                ('validation_grid',pd.DataFrame(search_rows)),('fusion_weights',pd.DataFrame(weights_rows))]:
        r.to_csv(a.out/f'{k}.csv',index=False)
    np.savez_compressed(a.out/'predictions.npz',**outdata)
    (a.out/'manifest.json').write_text(json.dumps(dict(status='exploratory existing test weeks, not a fresh holdout',
        primary='day14_wma_global compared with graph_gru; all other specs are sensitivity/baselines',
        volume_sha256=hash_in,neural_predictions_sha256=sha(a.neural_run/'predictions.npz'),script_sha256=sha(Path(__file__)),
        branches=branches,wma_power=power,weight_bands=BANDS,weight_grid=GRID.tolist(),seeds=seeds,
        peak_quantile=manifest.get('peak_quantile', .90),
        validation_only='one common weight or three weights fit on validation predictions pooled across all seeds; neural weights unchanged',
        test_start=manifest['test_start'],test_end=manifest['test_end']),indent=2),encoding='utf8')
    print(frame.query("split == 'test'").groupby('model')[['MAE','RMSE','Peak_MAE']].mean().sort_values('MAE').to_string())
    print(pd.DataFrame(pairs).query("reference == 'graph_gru'").to_string(index=False))
    print(pd.DataFrame(weights_rows).groupby('model').wma_share.unique().to_string())


if __name__=='__main__':
    main()
