"""Train a graph-GRU and its direct WMA blend on chronological UrbanEV splits."""
import argparse
import copy
import hashlib
import json
import math
import platform
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from torch import nn
from torch.nn import functional as F

# 训练调参入口。BATCH、HIDDEN、EPOCHS 控制批量大小、GRU 隐层宽度和训练轮数。
# 当前模型固定用 24 小时历史一次预测 168 小时，窗口与特征构造和发布阶段对应。
H = 168
LOOKBACK = 24
STRIDE = 12                 # 相邻训练样本的预测起点间隔，单位为小时
VAL_WEEKS = TEST_WEEKS = 6  # 验证集用于选模型，测试集用于最终评估
SEEDS = (42, 43, 44)
MODES = ('graph_gru', 'graph_gru_wma', 'gru_no_graph')
BATCH = 8
HIDDEN = 16
EPOCHS = 16
LAYERS = 1
DROPOUT = 0.0
DISTANCE_SCALE = 5.0
OPTIMIZER = 'Adam'
LEARNING_RATE = .003
FUSION_LEARNING_RATE = .025
WEIGHT_DECAY = 0.0
CLIP_NORM = 5.0
PEAK_WEIGHT = .15
DAY_INIT = .30
WEEK_INIT = .70
FUSION_INIT = .80
SELF_EDGE = 1.0
NEIGHBOR_EDGE = 1.0
PEAK_QUANTILE = .90
SPATIAL_SMOOTH = 0.0


def adjacency_channels(adjacency, self_edge, neighbor_edge):
    weights = adjacency * neighbor_edge
    np.fill_diagonal(weights, self_edge)
    return normalized(weights)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def matrix(path, ids):
    a = pd.read_csv(path)
    assert set(a.columns) == set(ids) and a.shape == (len(ids), len(ids))
    a.index = a.columns  # matrix row order is the original header order
    m = a.loc[ids, ids].to_numpy(dtype='float64')
    assert np.isfinite(m).all() and (m >= 0).all()
    return m


def normalized(m):
    return (m / m.sum(axis=1, keepdims=True)).astype(np.float32)


def build(y, origins, scale, adj, dist, lookback=None):
    lookback = LOOKBACK if lookback is None else lookback
    z = np.ascontiguousarray(y / scale, dtype=np.float32)
    # Graph acts only on the lookback portion; the two lag profiles are already observed.
    graph_a, graph_d = z @ adj.T, z @ dist.T
    items = [[], [], [], [], []]
    for o in origins:
        sl = slice(o-lookback,o)
        raw, ga, gd = z[sl], graph_a[sl], graph_d[sl]
        x = np.stack((raw,ga,gd,z[o-lookback-H:o-H]),axis=-1).transpose(1,0,2)
        day = z[o-24:o][np.arange(H)%24].T
        week = z[o-H:o].T
        wma = np.average(z[o-24:o], axis=0, weights=np.arange(1,25)).astype(np.float32)[:,None]
        target = z[o:o+H].T
        for l,a in zip(items,(x,day,week,wma,target),strict=True):
            l.append(a)
    return tuple(torch.from_numpy(np.stack(l)) for l in items)


class GraphGRU(nn.Module):
    def __init__(self, graph, fuse, *, hidden=None, layers=None):
        super().__init__()
        self.graph, self.fuse = graph, fuse
        hidden = HIDDEN if hidden is None else hidden
        layers = LAYERS if layers is None else layers
        self.encoder = nn.GRU(input_size=4, hidden_size=hidden, num_layers=layers,
                              dropout=DROPOUT, batch_first=True)
        self.readout = nn.Linear(hidden,H)
        self.day_weight = nn.Parameter(torch.full((H,), DAY_INIT))
        self.week_weight = nn.Parameter(torch.full((H,), WEEK_INIT))
        if fuse:
            self.beta_logits = nn.Parameter(torch.full((H,), math.log(FUSION_INIT / (1 - FUSION_INIT))))

    def forward(self,x,day,week,wma):
        b,n,t,k = x.shape
        if not self.graph:
            x = x.clone()
            x[:,:,:,1:3] = 0
        _, state = self.encoder(x.reshape(b*n,t,k))
        logits = self.readout(state[0]).reshape(b,n,H) + self.day_weight*day + self.week_weight*week - .5
        st = F.softplus(logits)
        if not self.fuse:
            return st
        beta = self.beta_logits.sigmoid()
        return beta*st+(1-beta)*wma


def forecast(model,data,scale,batch=None):
    batch = BATCH if batch is None else batch
    model.eval()
    with torch.no_grad():
        p = torch.cat([model(*[x[i:i+batch] for x in data[:-1]]) for i in range(0,len(data[0]),batch)])
    return p.numpy().transpose(0,2,1)*scale


def metrics(y,p,peak):
    e=p-y
    a=np.abs(e)
    return dict(MAE=float(a.mean()),RMSE=float(np.sqrt(np.mean(e**2))),
                WAPE_pct=float(100*a.sum()/y.sum()),Peak_MAE=float(a[peak].mean()))


def train(mode,seed,train_data,val_data,scale,peak_train,valid_truth,valid_peak,epochs,adjacency=None):
    torch.manual_seed(seed)
    model=GraphGRU(mode!='gru_no_graph',mode=='graph_gru_wma')
    initial_state=copy.deepcopy(model.state_dict())
    groups=[dict(params=[p for n,p in model.named_parameters() if n!='beta_logits'])]
    if model.fuse:
        groups.append(dict(params=[model.beta_logits], lr=FUSION_LEARNING_RATE))
    optimizer_type = {'Adam': torch.optim.Adam, 'AdamW': torch.optim.AdamW, 'RMSprop': torch.optim.RMSprop}[OPTIMIZER]
    optimizer = optimizer_type(groups, lr=LEARNING_RATE, weight_decay=WEIGHT_DECAY)
    gen=torch.Generator().manual_seed(seed)
    scale_t=torch.from_numpy(scale.astype(np.float32))[None,:,None]
    peak_t=torch.from_numpy(peak_train.astype(np.float32))[None,:,None]
    laplacian = None
    if model.graph and SPATIAL_SMOOTH and adjacency is not None:
        weights = (adjacency + adjacency.T) / 2
        np.fill_diagonal(weights, 0)
        if weights.sum() > 0:
            laplacian = torch.tensor((np.diag(weights.sum(axis=1)) - weights) / (weights.sum() / 2), dtype=torch.float32)
    rows=[]
    best_mae=np.inf
    best_state=None
    for epoch in range(epochs+1):
        model.train()
        seen=loss_sum=mae_sum=0
        if epoch:
            permutation=torch.randperm(len(train_data[0]),generator=gen)
            for i in range(0,len(permutation),BATCH):
                x,day,week,wma,y=(t[permutation[i:i+BATCH]] for t in train_data)
                p=model(x,day,week,wma)
                absolute=(p-y).abs()*scale_t
                is_peak=(y*scale_t>=peak_t)
                peak_loss=(absolute*is_peak).sum()/is_peak.sum().clamp(min=1)
                loss=(absolute.mean()+PEAK_WEIGHT*peak_loss)/100
                if laplacian is not None:
                    loss = loss + SPATIAL_SMOOTH * (p * (laplacian @ p)).sum(dim=1).mean()
                optimizer.zero_grad(set_to_none=True)
                loss.backward()
                if CLIP_NORM:
                    nn.utils.clip_grad_norm_(model.parameters(), CLIP_NORM)
                optimizer.step()
                loss_sum+=float(loss.detach())*len(y)
                mae_sum+=float(absolute.mean().detach())*len(y)
                seen+=len(y)
        v=metrics(valid_truth,forecast(model,val_data,scale),valid_peak)
        beta=model.beta_logits.detach().sigmoid().numpy() if model.fuse else np.ones(H)
        row=dict(model=mode,seed=seed,epoch=epoch,batch_train_loss=loss_sum/seen if seen else None,
                 batch_train_MAE=mae_sum/seen if seen else None,mean_WMA_weight=float(np.mean(1-beta)),**v)
        rows.append(row)
        if epoch>0 and v['MAE']<best_mae:
            best_mae=v['MAE']
            best_state=dict(epoch=epoch,state=copy.deepcopy(model.state_dict()))
        if epoch in (0,1,4,8,12,epochs):
            print(f'{mode} seed={seed} epoch={epoch:02d} val MAE={v["MAE"]:.3f} train loss={row["batch_train_loss"]} WMA={row["mean_WMA_weight"]:.3f}',flush=True)
    model.load_state_dict(best_state['state'])
    return model,best_state,initial_state,rows


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--data',type=Path,required=True)
    ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--threads',type=int,default=4)
    ap.add_argument('--smoke',action='store_true')
    ap.add_argument('--validation-only', action='store_true')
    args=ap.parse_args()
    torch.set_num_threads(args.threads)
    torch.set_num_interop_threads(1)
    torch.use_deterministic_algorithms(True)
    paths={k:args.data/v for k,v in [('volume','charge_1hour/volume.csv'),('adj','adj.csv'),('distance','distance.csv')]}
    hashes={k:sha(v) for k,v in paths.items()}
    df=pd.read_csv(paths['volume'])
    dates=pd.DatetimeIndex(pd.to_datetime(df.pop('time')))
    assert (dates[1:]-dates[:-1]==pd.Timedelta(hours=1)).all()
    ids=sorted(df.columns,key=int)
    y=df[ids].to_numpy(dtype='float64')
    assert y.shape==(4344,275) and np.isfinite(y).all() and (y>=0).all()
    a=matrix(paths['adj'],ids)
    assert set(np.unique(a)).issubset({0,1})
    d=matrix(paths['distance'],ids)/1000
    assert (np.diag(d)==0).all() and 70<d.max()<90 and np.allclose(d,d.T,atol=1e-9)
    adj,dist=adjacency_channels(a, SELF_EDGE, NEIGHBOR_EDGE),normalized(np.exp(-d/DISTANCE_SCALE))
    val_start=len(y)-(VAL_WEEKS+TEST_WEEKS)*H
    test_start=len(y)-TEST_WEEKS*H
    oo=np.arange(H+LOOKBACK,val_start-H+1,STRIDE)
    val_o=np.arange(val_start,test_start,H)
    test_o=np.arange(test_start,len(y),H)
    assert max(oo)+H<=min(val_o) and max(val_o)+H<=min(test_o)
    scale=np.maximum(y[:val_start].mean(axis=0),1.)
    # 高需求默认按分区历史 P90 划分；换阈值需同步训练、验证和测试口径。
    train_peak=np.quantile(y[:val_start],PEAK_QUANTILE,axis=0)
    tr=build(y,oo if not args.smoke else oo[:8],scale,adj,dist)
    va=build(y,val_o,scale,adj,dist)
    vt=np.stack([y[o:o+H] for o in val_o])
    vp=vt>=np.stack([np.quantile(y[:o],PEAK_QUANTILE,axis=0) for o in val_o])[:,None,:]
    seeds=SEEDS if not args.smoke else SEEDS[:1]
    epochs=EPOCHS if not args.smoke else 1
    if args.validation_only:
        args.out.mkdir(parents=True, exist_ok=False)
        best_rows = []
        for seed in seeds:
            _, checkpoint, _, history = train('graph_gru', seed, tr, va, scale, train_peak, vt, vp, epochs, adj)
            best_rows.append(history[checkpoint['epoch']])
        (args.out/'validation.json').write_text(json.dumps(best_rows, indent=2, allow_nan=False), encoding='utf8')
        return
    te=build(y,test_o,scale,adj,dist)
    tt=np.stack([y[o:o+H] for o in test_o])
    tp=tt>=np.stack([np.quantile(y[:o],PEAK_QUANTILE,axis=0) for o in test_o])[:,None,:]
    # Validation and test inputs remain unchanged after mutation starting at each origin.
    for o in np.r_[val_o,test_o]:
        altered=y.copy(); altered[o:]+=1e6
        for before,after in zip(build(y,[o],scale,adj,dist)[:-1],build(altered,[o],scale,adj,dist)[:-1],strict=True):
            assert torch.equal(before,after)
    args.out.mkdir(parents=True,exist_ok=False)
    y_eval={'val':vt,'test':tt}; peak_eval={'val':vp,'test':tp}; dates_eval={'val':val_o,'test':test_o}
    rows,records,checkpoints,weights,curves=[],[],[],[],[]
    dumps=dict(val_truth=vt,test_truth=tt,val_peak=vp,test_peak=tp,tazid=np.array(ids,dtype=int),
               val_timestamps=dates.to_numpy()[val_o[:,None]+np.arange(H)],test_timestamps=dates.to_numpy()[test_o[:,None]+np.arange(H)])

    def summarize(name,seed,pred,split):
        target,peak=y_eval[split],peak_eval[split]
        assert pred.shape==target.shape and np.isfinite(pred).all() and (pred>=0).all()
        dumps[f'{name}_{seed}_{split}']=pred
        rows.append(dict(model=name,seed=seed,split=split,**metrics(target,pred,peak)))
        for j,o in enumerate(dates_eval[split]):
            records.append(dict(model=name,seed=seed,split=split,week=j,start=str(dates[o]),**metrics(target[j],pred[j],peak[j])))

    for split,os,val in [('val',val_o,va),('test',test_o,te)]:
        wma=val[-2].numpy().transpose(0,2,1)*scale
        summarize('wma24_level',-1,np.broadcast_to(wma,y_eval[split].shape).copy(),split)
        summarize('previous_week',-1,np.stack([y[o-H:o] for o in os]),split)
        summarize('seasonal_profile',-1,np.stack([.25*y[o-1]+.45*y[o-24:o][np.arange(H)%24]+.30*y[o-H:o] for o in os]),split)
        summarize('same_hour_4week_mean',-1,np.stack([y[o-4*H:o].reshape(4,H,-1).mean(axis=0) for o in os]),split)

    for seed in seeds:
        for mode in MODES:
            model,best,init,history=train(mode,seed,tr,va,scale,train_peak,vt,vp,epochs,adj)
            curves.extend(history)
            torch.save(best,args.out/f'{mode}-{seed}.pt')
            checkpoints.append(dict(model=mode,seed=seed,best_epoch=best['epoch']))
            vv=forecast(model,va,scale); test=forecast(model,te,scale)
            summarize(mode,seed,vv,'val'); summarize(mode,seed,test,'test')
            if mode=='graph_gru_wma':
                model.load_state_dict(init)
                summarize('graph_gru_wma_untrained',seed,forecast(model,va,scale),'val')
                summarize('graph_gru_wma_untrained',seed,forecast(model,te,scale),'test')
                model.load_state_dict(best['state'])
            if mode=='graph_gru':
                # Fixed inverse validation-MAE weighting as described in thesis §4.6.
                w_val=dumps['wma24_level_-1_val']; w_test=dumps['wma24_level_-1_test']
                e_st=np.abs(vv-vt).mean(); e_w=np.abs(w_val-vt).mean()
                beta=float(e_w/(e_w+e_st))
                summarize('inverse_error_wma',seed,beta*vv+(1-beta)*w_val,'val')
                summarize('inverse_error_wma',seed,beta*test+(1-beta)*w_test,'test')
                weights.extend(dict(model='inverse_error_wma',seed=seed,lead=j+1,beta=beta) for j in range(H))
            if mode=='graph_gru_wma':
                weights.extend(dict(model=mode,seed=seed,lead=j+1,beta=float(b))
                               for j,b in enumerate(model.beta_logits.detach().sigmoid().numpy()))
            pd.DataFrame(curves).to_csv(args.out/'learning_curves.csv',index=False)
    np.savez_compressed(args.out/'predictions.npz',**dumps)
    for name,r in [('pooled_metrics',rows),('weekly_metrics',records),('best_epochs',checkpoints),('fusion_weights',weights)]:
        pd.DataFrame(r).to_csv(args.out/f'{name}.csv',index=False)
    assert all(sha(paths[k])==v for k,v in hashes.items())
    manifest=dict(smoke=args.smoke,status='completed',kind='new trainable implementation; exploratory on previously used test weeks',
        script_sha256=sha(Path(__file__)),data_hashes=hashes,torch=torch.__version__,python=platform.python_version(),
        validation_start=str(dates[val_start]),test_start=str(dates[test_start]),test_end=str(dates[-1]),
        train_target_design=f'recent {LOOKBACK} hours, stride {STRIDE}, train targets stay before validation',train_origins=len(tr[0]),
        val_weeks=VAL_WEEKS,test_weeks=TEST_WEEKS,seeds=list(seeds),epochs=epochs,batch=BATCH,hidden_size=HIDDEN,threads=args.threads,
        lookback=LOOKBACK, distance_scale_km=DISTANCE_SCALE, gru_layers=LAYERS, gru_dropout=DROPOUT,
        optimizer=OPTIMIZER, learning_rate=LEARNING_RATE, fusion_learning_rate=FUSION_LEARNING_RATE,
        weight_decay=WEIGHT_DECAY, clip_norm=CLIP_NORM, peak_weight=PEAK_WEIGHT,
        day_init=DAY_INIT, week_init=WEEK_INIT, fusion_init=FUSION_INIT,
        self_edge=SELF_EDGE, neighbor_edge=NEIGHBOR_EDGE, peak_quantile=PEAK_QUANTILE, spatial_smooth=SPATIAL_SMOOTH,
        graph=f'row-normalized adjacency (self={SELF_EDGE:g}, adjacent={NEIGHBOR_EDGE:g}) and exp(-distance_km/{DISTANCE_SCALE:g}); no POI',
        decoder='learned GRU state to 168 outputs with trainable day-lag and week-lag features, softplus',
        optimization=f'{OPTIMIZER} and MAE + {PEAK_WEIGHT:g}×historical peak MAE; choose checkpoint by validation MAE',
        wma='24 historical hours with linear 1..24 weights, persistence to 168h from issue time',
        weight_parameterization='per-lead sigmoid starting at .80; separate inverse-validation-error result uses the same bare graph checkpoint',
        future_input_mutation_checks='passed for all validation and test origins')
    (args.out/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf8')
    print(pd.DataFrame(rows).query("split == 'test'").groupby('model')[["MAE","RMSE","Peak_MAE"]].agg(['mean','std']).to_string())


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf8')
    main()
