"""Verify saved neural forecasts, compute paired summaries, and render learning curves."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager
import numpy as np
import pandas as pd


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run',type=Path)
    a=p.parse_args().run
    manifest=json.loads((a/'manifest.json').read_text(encoding='utf8'))
    assert not manifest['smoke']
    frame=pd.read_csv(a/'pooled_metrics.csv')
    curves=pd.read_csv(a/'learning_curves.csv')
    weekly=pd.read_csv(a/'weekly_metrics.csv')
    best=pd.read_csv(a/'best_epochs.csv')
    notes=[]
    with np.load(a/'predictions.npz') as z:
        for r in frame.itertuples():
            key=f'{r.model}_{r.seed}_{r.split}'
            truth=z[f'{r.split}_truth']; peak=z[f'{r.split}_peak']
            error=z[key]-truth
            vals=[np.abs(error).mean(),np.sqrt(np.mean(error**2)),100*np.abs(error).sum()/truth.sum(),np.abs(error[peak]).mean()]
            np.testing.assert_allclose(vals,[r.MAE,r.RMSE,r.WAPE_pct,r.Peak_MAE],rtol=0,atol=1e-9)
        for r in best.itertuples():
            sub=curves.query('model == @r.model and seed == @r.seed and epoch > 0')
            selected=sub.loc[sub.MAE.idxmin()]
            assert r.best_epoch==selected.epoch
            matched=frame.query("model == @r.model and seed == @r.seed and split == 'val'")
            np.testing.assert_allclose(selected.MAE,matched.MAE.iloc[0],rtol=0,atol=1e-9)
        notes.append(f'Independently recomputed all {len(frame)} split/model/seed metric rows from predictions.npz.')
        notes.append(f'Verified {len(best)} checkpoints against the minimum validation MAE among trained epochs.')
    neural=frame.query("split == 'test' and seed >= 0")
    contrasts=[]
    for seed in manifest['seeds']:
        week=weekly.query("split == 'test' and seed == @seed").pivot(index='week',columns='model',values='MAE')
        m=neural.query('seed == @seed').set_index('model')
        f=m.loc['graph_gru_wma']; bare=m.loc['graph_gru']; init=m.loc['graph_gru_wma_untrained']
        delta=week['graph_gru_wma']-week['graph_gru']
        contrasts.append(dict(seed=seed,mae_pct_vs_untrained=100*(init.MAE-f.MAE)/init.MAE,
             mae_pct_vs_no_wma=100*(bare.MAE-f.MAE)/bare.MAE,
             rmse_pct_vs_no_wma=100*(bare.RMSE-f.RMSE)/bare.RMSE,
             peak_mae_pct_vs_no_wma=100*(bare.Peak_MAE-f.Peak_MAE)/bare.Peak_MAE,
             wins=int((delta < -1e-9).sum()),ties=int((abs(delta)<=1e-9).sum()),losses=int((delta>1e-9).sum())))
    c=pd.DataFrame(contrasts)
    c.to_csv(a/'paired_seed_contrasts.csv',index=False)
    (a/'verification.txt').write_text('\n'.join(notes)+'\n',encoding='utf8')
    print('\n'.join(notes)); print(c.to_string(index=False))

    font_path=Path('C:/Windows/Fonts/msyh.ttc')
    if font_path.exists():
        font_manager.fontManager.addfont(font_path)
        plt.rcParams['font.family']=font_manager.FontProperties(fname=font_path).get_name()
    plt.rcParams.update({'font.size':11,'text.color':'#0b0b0b','axes.labelcolor':'#0b0b0b','axes.unicode_minus':False})
    fig,axes=plt.subplots(1,2,figsize=(11,5),facecolor='#fcfcfb')
    marks=[('graph_gru','#2a78d6','o','--','图-GRU（无 WMA）'),
           ('graph_gru_wma','#eb6834','s','-','图-GRU + 直接 WMA')]
    for ax,(field,title) in zip(axes,[('batch_train_MAE','训练 MAE（批内均值）'),('MAE','验证期 MAE')],strict=True):
        ax.set_facecolor('#fcfcfb')
        for mode,col,m,ls,label in marks:
            grp=curves.loc[curves.model==mode].dropna(subset=[field]).groupby('epoch')[field]
            r=grp.agg(['mean','min','max'])
            ax.fill_between(r.index,r['min'],r['max'],color=col,alpha=.12,linewidth=0)
            ax.plot(r.index,r['mean'],color=col,label=label,lw=2,ls=ls,marker=m,ms=5,markevery=4)
        ax.set_title(title,loc='left',pad=13,fontweight='bold')
        ax.set_xlabel('训练轮次')
        ax.set_ylabel('平均绝对误差（原数据单位）')
        ax.set_xticks([0,4,8,12,16] if field=='MAE' else [1,4,8,12,16])
        ax.grid(axis='y',color='#e5e5e2',linewidth=.7); ax.set_axisbelow(True)
        for k in ('top','right'): ax.spines[k].set_visible(False)
        for k in ('bottom','left'): ax.spines[k].set_color('#c6c6c1')
    handles,labels=axes[0].get_legend_handles_labels()
    fig.legend(handles,labels,loc='upper left',bbox_to_anchor=(.085,.878),ncol=2,frameon=False)
    fig.text(.085,.93,'直接 WMA 融合：训练与验证误差',fontsize=21,fontweight='bold')
    fig.text(.085,.035,'线为 3 个相同随机种子的均值；浅色范围为各轮种子最小值到最大值，不是置信区间。',fontsize=9,color='#52514e')
    fig.subplots_adjust(left=.09,right=.96,top=.75,bottom=.19,wspace=.38)
    fig.savefig(a/'learning_curves.png',dpi=165,facecolor=fig.get_facecolor())
    plt.close(fig)


if __name__=='__main__':
    main()
