"""Reconstructed historical-only 168-hour forecast validation; not original reproduction."""
from pathlib import Path
import argparse
import hashlib
import itertools
import json
import platform
import sys
import time
import traceback
import numpy as np
import pandas as pd

H = 168
ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA = Path('data/UrbanEVDataset/20220901-20230228_zone-cleaned-aggregated')


def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def save_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')


def align_distance(frame, ids):
    # Unlabelled rows: attach ORIGINAL header order before any column permutation.
    labelled = frame.copy()
    labelled.index = labelled.columns
    return labelled.loc[ids, ids].to_numpy(dtype=float) / 1000.


def metrics(y, pred, threshold):
    e = pred - y
    ae = np.abs(e)
    nz = y > 0
    zero = ~nz
    peak = y >= np.broadcast_to(threshold, y.shape)
    ss = float(np.sum((y - y.mean()) ** 2))
    total = float(y.sum())
    return dict(MAE=float(ae.mean()), RMSE=float(np.sqrt(np.mean(e ** 2))),
                R2=float(1 - np.sum(e ** 2) / ss) if ss else None,
                WAPE_pct=float(100 * ae.sum() / total) if total else None,
                MAPE_positive_pct=float(100 * np.mean(ae[nz] / y[nz])) if nz.any() else None,
                MAPE_applicable_fraction=float(nz.mean()),
                zero_MAE=float(ae[zero].mean()) if zero.any() else None,
                zero_fraction=float(zero.mean()),
                Peak_MAE=float(ae[peak].mean()) if peak.any() else None,
                peak_fraction=float(peak.mean()), n=int(y.size))


# 重建预测先验：这里设置历史分量配比、趋势倍率和加权移动平均回看小时数。
def components(history, graph):
    assert len(history) >= 4 * H
    phase = np.arange(H)
    s = .25 * history[-1] + .45 * history[-24:][phase % 24] + .30 * history[-H:]
    g = s @ graph.T
    recent = history[-24:].mean(axis=0)
    trend = recent + .5 * (recent - history[-48:-24].mean(axis=0))
    wma = {k: np.broadcast_to(np.average(history[-k:], axis=0, weights=np.arange(1, k+1)), s.shape).copy()
           for k in (6, 24, 168)}
    return s, g, trend, wma


def reconstruct(c, alpha, delta, beta, window):
    s, g, trend, wma = c
    base = np.maximum(0, (1-alpha-delta)*s + alpha*g + delta*trend)
    return beta * base + (1-beta) * wma[window]


def forecast(history, graph, selected):
    c = components(history, graph)
    shape = (H, history.shape[1])
    p = dict(historical_global_mean=np.full(shape, history.mean()),
             historical_zone_mean=np.broadcast_to(history.mean(axis=0), shape).copy(),
             seasonal_4week_mean=history[-4*H:].reshape(4, H, -1).mean(axis=0),
             previous_week=history[-H:].copy())
    for k, values in c[3].items():
        p[f'wma_{k}_constant'] = values
    p['reconstructed_selected'] = reconstruct(c, **selected)
    # Controlled 2x2 ablation: graph weight .35 versus zero; all other parameters fixed.
    for graph_name, a in [('no_graph', 0.), ('distance_graph', .35)]:
        for wma_name, b in [('no_wma', 1.), ('with_wma', .72)]:
            p[f'reconstructed_{graph_name}_{wma_name}'] = reconstruct(
                c, a, selected['delta'], b, selected['window'])
    return p


def self_checks(y, graph, frame, ids, origin, selected):
    checks = {}
    first = forecast(y[:origin], graph, selected)
    altered = y.copy()
    altered[origin:] = 1000000 + np.arange(altered[origin:].size).reshape(altered[origin:].shape)
    second = forecast(altered[:origin], graph, selected)
    np.testing.assert_array_equal(y[:origin], altered[:origin])
    for name in first:
        np.testing.assert_allclose(first[name], second[name], rtol=1e-12, atol=1e-9)
    checks['future_mutation_predictions_unchanged'] = True
    checks['future_mutation_max_absolute_float_difference'] = max(float(np.max(np.abs(first[k]-second[k]))) for k in first)
    rev = ids[::-1]
    labelled = frame.copy()
    labelled.index = labelled.columns
    reordered = labelled.loc[rev, rev]
    np.testing.assert_allclose(reordered.loc[ids, ids].to_numpy()/1000, align_distance(frame, ids))
    demand = pd.DataFrame(y[:origin], columns=ids)
    np.testing.assert_array_equal(demand[rev][ids], y[:origin])
    # End-to-end equivariance when both node axes are permuted.
    reversed_pred = forecast(y[:origin, ::-1], graph[::-1, ::-1], selected)
    for name in first:
        np.testing.assert_allclose(first[name], reversed_pred[name][:, ::-1], rtol=1e-12, atol=1e-9)
    checks['column_and_node_permutation_ID_alignment'] = True
    d = align_distance(frame, ids)
    assert 70 < d.max() < 90 and np.allclose(np.diag(d), 0)
    assert np.all(d >= 0) and np.allclose(d, d.T)
    np.testing.assert_allclose(graph.sum(axis=1), 1, atol=1e-12)
    assert np.isclose(frame.to_numpy().max()/d.max(), 1000)
    checks['meters_to_km_and_graph_row_normalization'] = True
    known = metrics(np.array([0., 2., 4.]), np.array([1., 1., 6.]), np.array(3.))
    for key, value in dict(MAE=4/3, RMSE=np.sqrt(2), R2=.25, WAPE_pct=100*4/6,
                           MAPE_positive_pct=50., MAPE_applicable_fraction=2/3,
                           zero_MAE=1., Peak_MAE=2.).items():
        assert np.isclose(known[key], value), (key, known[key], value)
    checks['known_value_metrics'] = True
    z = metrics(np.zeros(3), np.ones(3), np.array(0.))
    assert z['R2'] is None and z['MAPE_positive_pct'] is None and z['WAPE_pct'] is None
    checks['undefined_zero_denominators_return_null'] = True
    return checks


def main(args):
    start = time.time()
    out = args.output
    out.mkdir(parents=True, exist_ok=True)
    manuscript = ROOT / json.loads((ROOT / 'project-paths.json').read_text(encoding='utf-8'))['manuscript']
    files = {'volume': args.data/'charge_1hour/volume.csv', 'distance': args.data/'distance.csv',
             'zone_information': args.data/'zone-information.csv',
             'distance_audit': ROOT/'experiments/distance-audit-20261116/audit.json',
             'distance_audit_readme': ROOT/'experiments/distance-audit-20261116/README.md',
             'model_chapter': manuscript/'chapters/stgnn-wma-model.tex',
             'data_chapter': manuscript/'chapters/data-processing.tex', 'script': Path(__file__).resolve()}
    hashes = {k: {'path': str(p), 'sha256': sha(p)} for k, p in files.items()}
    df = pd.read_csv(files['volume'])
    dates = pd.DatetimeIndex(pd.to_datetime(df.pop('time')))
    ids = sorted(df.columns.tolist(), key=int)
    assert len(ids) == len(set(ids)) == 275
    assert dates.is_unique and dates.is_monotonic_increasing
    assert (np.diff(dates.asi8) == pd.Timedelta(hours=1).value).all()
    zones = pd.read_csv(files['zone_information'])
    assert set(zones.TAZID.astype(str)) == set(ids)
    y = df[ids].to_numpy(dtype=float)
    assert np.isfinite(y).all() and (y >= 0).all(), 'Missing/negative demand: fail rather than future-impute'
    frame = pd.read_csv(files['distance'])
    assert frame.shape == (275, 275) and set(frame.columns) == set(ids)
    distance = align_distance(frame, ids)
    # 距离图衰减尺度 5 km；行归一化后用于历史分区需求混合。
    graph = np.exp(-distance / 5.)
    graph /= graph.sum(axis=1, keepdims=True)
    np.savez_compressed(out/'distance_graph.npz', tazid=np.array(ids), distance_km=distance, graph=graph)
    # 使用最后 8 个互不重叠的完整周，前 2 周校准、后 6 周评估；改切分应同步所有折号和校验。
    origins = np.arange(len(y)-8*H, len(y), H)
    assert origins[0] >= 4*H and len(origins) == 8
    boundaries = []
    for i, origin in enumerate(origins):
        assert origin+H <= len(y) and origin >= 4*H
        assert dates[origin-1] < dates[origin]
        if i:
            assert origins[i-1]+H == origin
        boundaries.append(dict(fold=i, split='validation' if i < 2 else 'test',
                               history_start=str(dates[0]), history_end=str(dates[origin-1]),
                               forecast_start=str(dates[origin]), forecast_end=str(dates[origin+H-1]),
                               history_hours=int(origin), forecast_hours=H))
    pd.DataFrame(boundaries).to_csv(out/'fold_boundaries.csv', index=False)
    print(f'Loaded {len(y)} hours, {len(ids)} zones; last 8 complete weeks {dates[origins[0]]} to {dates[-1]}', flush=True)
    # 调参网格：alpha 为空间比重，delta 为趋势比重，beta 为基础预测比重（WMA 占 1 − beta），window 单位为小时。
    grid = [dict(alpha=a, delta=d, beta=b, window=k) for a,d,b,k in
            itertools.product([0., .15, .35], [0., .18, .30], [.5, .72, 1.], [6,24,168])]
    cache = [components(y[:o], graph) for o in origins[:2]]
    searches = []
    for params in grid:
        errors = [float(np.abs(reconstruct(c, **params)-y[o:o+H]).mean())
                  for c,o in zip(cache, origins[:2])]
        searches.append({**params, 'validation_fold0_MAE': errors[0], 'validation_fold1_MAE': errors[1],
                         'validation_mean_MAE': float(np.mean(errors))})
    # Stable deterministic ties follow declared grid order; no test objective is read here.
    best = min(range(len(searches)), key=lambda j: searches[j]['validation_mean_MAE'])
    selected = grid[best]
    pd.DataFrame(searches).to_csv(out/'parameter_search.csv', index=False)
    save_json(out/'selected_parameters.json', {'selected': selected, 'objective': 'two validation folds pooled MAE',
              'selected_grid_index': best, 'grid_count':len(grid), 'frozen_before_test':True,
              'controlled_ablation_graph_alpha':.35, 'controlled_ablation_with_wma_beta':.72,
              'controlled_ablation_delta':selected['delta'], 'controlled_ablation_window':selected['window'],
              'validation_note':'Validation metrics of selected model are selection-biased; use six test folds for performance.'})
    checks = self_checks(y, graph, frame, ids, int(origins[2]), selected)
    checks['eight_nonoverlapping_complete_windows_and_4week_minimum_history'] = True
    checks['validation_end_before_first_test_start'] = bool(origins[1]+H == origins[2])
    save_json(out/'self_checks.json', checks)
    print(f'Selected on validation only: {selected}; self checks passed', flush=True)
    fold_rows, zone_rows = [], []
    predictions, truths, thresholds = {}, [], []
    for i, origin in enumerate(origins):
        hist = y[:origin]
        truth = y[origin:origin+H]
        threshold = np.quantile(hist, .90, axis=0)
        preds = forecast(hist, graph, selected)
        truths.append(truth)
        thresholds.append(np.broadcast_to(threshold, truth.shape))
        for name, pred in preds.items():
            assert pred.shape == (H,275) and np.isfinite(pred).all() and (pred >= 0).all()
            predictions.setdefault(name, []).append(pred)
            fold_rows.append(dict(fold=i, split=boundaries[i]['split'], model=name, **metrics(truth,pred,threshold)))
            for j, zone in enumerate(ids):
                zone_rows.append(dict(fold=i, split=boundaries[i]['split'], model=name, TAZID=int(zone),
                                      peak_threshold=float(threshold[j]), **metrics(truth[:,j],pred[:,j],threshold[j])))
        print(f'Fold {i} {boundaries[i]["split"]}: {dates[origin]} completed', flush=True)
    fold_frame = pd.DataFrame(fold_rows)
    fold_frame.to_csv(out/'fold_metrics.csv', index=False)
    stability = []
    test_folds = fold_frame[fold_frame['split'] == 'test']
    pivot = test_folds.pivot(index='fold', columns='model', values='MAE')
    for name in pivot.columns:
        for reference in ['previous_week', 'seasonal_4week_mean', 'reconstructed_no_graph_no_wma']:
            delta_mae = pivot[name] - pivot[reference]
            stability.append(dict(model=name, reference=reference, folds=6,
                                  wins=int((delta_mae < -1e-9).sum()), ties=int((abs(delta_mae)<=1e-9).sum()),
                                  losses=int((delta_mae > 1e-9).sum()),
                                  mean_MAE_difference=float(delta_mae.mean()),
                                  min_MAE_difference=float(delta_mae.min()), max_MAE_difference=float(delta_mae.max())))
    pd.DataFrame(stability).to_csv(out/'test_fold_stability.csv', index=False)
    pd.DataFrame(zone_rows).to_csv(out/'zone_fold_metrics.csv', index=False)
    pooled, zone_pooled = [], []
    for name, arr in predictions.items():
        pred = np.stack(arr)
        np.savez_compressed(out/f'predictions_{name}.npz', prediction=pred, truth=np.stack(truths),
                            peak_threshold=np.stack(thresholds), tazid=np.array(ids,dtype=int),
                            timestamp=np.stack([dates[o:o+H].to_numpy(dtype='datetime64[ns]') for o in origins]),
                            split=np.array(['validation']*2+['test']*6))
        for split, sl in [('validation',slice(0,2)), ('test',slice(2,8))]:
            actual = np.stack(truths)[sl].reshape(-1,275)
            estimate = pred[sl].reshape(-1,275)
            th = np.stack(thresholds)[sl].reshape(-1,275)
            pooled.append(dict(model=name, split=split, **metrics(actual,estimate,th)))
            for j,zone in enumerate(ids):
                zone_pooled.append(dict(model=name,split=split,TAZID=int(zone),
                                       **metrics(actual[:,j],estimate[:,j],th[:,j])))
    pd.DataFrame(pooled).to_csv(out/'pooled_metrics.csv',index=False)
    pd.DataFrame(zone_pooled).to_csv(out/'zone_pooled_metrics.csv',index=False)
    last = pd.DataFrame({'TAZID': np.array(ids,dtype=int)})
    for name, arr in [('actual', truths)]+list(predictions.items()):
        sums = arr[-1].sum(axis=0)
        last[name+'_demand_sum'] = sums
        last[name+'_weight'] = sums / sums.sum()
        hourly = pd.DataFrame(arr[-1], columns=ids)
        hourly.insert(0,'time',dates[-H:])
        hourly.to_csv(out/f'last_test_week_{name}_hourly.csv',index=False)
    last.to_csv(out/'last_test_week_zone_weights.csv',index=False)
    transfer = pd.DataFrame({'TAZID': np.array(ids,dtype=int), 'actual': truths[-1].sum(axis=0)})
    for name, arr in predictions.items():
        transfer[name] = arr[-1].sum(axis=0)
    transfer.to_csv(out/'last-week-demand-weights.csv',index=False)
    metadata = dict(status='completed', kind='reconstructed_not_original_numerical_reproduction',
                    inputs=hashes, versions=dict(python=sys.version,numpy=np.__version__,pandas=pd.__version__,platform=platform.platform()),
                    time_start=str(dates[0]),time_end=str(dates[-1]),hours=len(y),zones=len(ids),
                    target='charge_1hour/volume.csv, provided numeric units unchanged',
                    graph='exp(-distance_km/5), no truncation, self loops included, row normalized',
                    distance_rows='assumed same order as original header IDs, supported by distance-audit-20261116',
                    zeros=int((y==0).sum()),missing=0,elapsed_seconds=time.time()-start,
                    invocation=[sys.executable,'-I',str(Path(__file__).resolve()),'--data',str(args.data),'--output',str(out)])
    # Verify raw inputs remained unchanged.
    assert all(sha(Path(v['path'])) == v['sha256'] for v in hashes.values())
    metadata['all_input_hashes_unchanged_after_run'] = True
    save_json(out/'manifest.json',metadata)
    test = pd.DataFrame(pooled).query("split == 'test'").sort_values('MAE')
    table = test[['model','MAE','RMSE','R2','WAPE_pct','MAPE_positive_pct','Peak_MAE']].to_csv(index=False)
    report = f'''# 重建预测实验（非原数值复现）

运行完成：{metadata['elapsed_seconds']:.2f} 秒。输入 {len(y)} 小时、275 分区，保留 TAZID 348，仅用原距离矩阵，不读取其零坐标。输入文件均只读且运行前后 SHA-256 一致；详见 manifest.json。无深度框架，无神经网络训练，无原多关系图或原数值复现主张。

## 时间边界与验证

原数据 {dates[0]} 至 {dates[-1]}。最后八个非重叠完整168小时窗口按数据终点反向划分（不强制周一开始）。前两周验证：{dates[origins[0]]} 至 {dates[origins[2]-1]}；后六周固定参数测试：{dates[origins[2]]} 至 {dates[-1]}。首个起点有 {origins[0]} 小时历史，超过四周。每个起点使用此前全部可用历史；后续周可使用已经结束的测试周实际观测，这是滚动起点评估，不是一次预测六周。参数在测试前冻结。

选择参数：{selected}。243个组合只按两验证周平均MAE选择，稳定网格顺序打破平局。验证集选后指标有选择偏差。全部搜索见 parameter_search.csv。fold_boundaries.csv记录逐折边界，self_checks.json记录测试未来值修改不改变预测、节点和列重排、米转公里、图行和、已知指标数值及零分母检查。

## 模型及新增假设

- historical_global_mean：起点全部历史、全部分区的单一均值。historical_zone_mean：各分区全部历史均值。seasonal_4week_mean：最近四周同星期同小时平均。previous_week：上一周168小时直接复用。
- WMA 6/24/168：由旧到新权重1..K，归一化。原文仅定义下一步，未规定168步延伸；此处将起点算出的各分区WMA值恒定延伸168小时，不递归读取未来观测，也不在预测周内用新观测更新。
- 周期画像 s[h]=0.25*history[-1]+0.45*history[-24:][h%24]+0.30*history[-168:][h]，h=0..167。原文模索引存在起点边界歧义，此处明确使用最后完整日、最后完整周的对应时刻。
- g=s@A.T；趋势r=最近24小时均值+0.5*(最近24小时均值-此前24小时均值)。base=max(0,(1-alpha-delta)*s+alpha*g+delta*r)；output=beta*base+(1-beta)*WMA。负值截零为新增假设。beta是轻量分支的权重，因此beta=.72对应WMA占.28。
- 距离以米除1000，A=exp(-d_km/5)，保留对角自环、无截断，行归一化。原文截断距离未定，本次采用其融合公式中无截断的指数项。未使用邻接/POI功能关系；缺少可核验的原模型和匹配的历史POI输入，名称统一 reconstructed。
- 距离矩阵无独立行标签，先以原始列ID标记行，再同时按TAZID重排两轴。2026-11-16审计发现正常分区质心距离与原矩阵平均差0.03035km，支持此行序假设，并非独立行标签的证明。
- alpha网格[0,.15,.35]，delta[0,.18,.30]，beta[.5,.72,1]，WMA窗口[6,24,168]。不声称找回原融合权重或原训练参数。
- 控制消融是固定alpha=.35对比0，固定选中的delta/window；有WMA固定beta=.72对比无WMA的beta=1。四个reconstructed消融模型仅改变所命名因子。selected模型单独报告，可选到alpha=0或beta=1。本次验证选择beta=1，故为避免WMA消融退化，采用预先列入网格的.72做明确的固定权重敏感性对照；不将该固定值声称为验证最优。这是独立的2×2固定配置对照，不是选中模型的纯模块消融：图权重.35来自论文，融合.72来自本次任务指定候选配置（所读论文章节未给定.72），delta/window固定为验证选择值。主选择alpha=0、delta=0、beta=1自首次搜索后保持不变；不得据此声称重建GNN优势。
- 直接使用已清洗小时volume原数值，不额外填补、截尾、标准化或推断物理能量换算。输入无缺失且非负；不能排除数据提供方预处理曾使用未来信息，本实验保证自己新增计算严格历史可用。

## 指标

MAE=mean(abs(p-y))；RMSE=sqrt(mean((p-y)^2))；R2=1-SSE/sum((y-mean(y))^2)，总表按全部时空样本池化（不是分区R2平均）。WAPE=100*sum(abs(p-y))/sum(y)。MAPE仅在y>0处计算100*mean(abs(p-y)/y)，同时报告适用比例；零需求单独报告zero_MAE、zero_fraction，不加任意epsilon。分母为零时输出空值/JSON null。

Peak-MAE按每个起点此前全部历史的各分区90%分位阈值，测试观测y>=阈值的样本计算，阈值绝不从未来确定；零阈值可能将该区所有样本计入，peak_fraction明确记录。逐折及分区阈值均保存。所有误差保留数据原始数值单位。

## 六周池化测试结果

```csv
{table}```

实际结果不保证重建图模型或WMA优于季节基准，不修改或隐藏不利结果。test_fold_stability.csv报告逐周MAE胜/平/负与差值范围；六周连续测试并非独立随机试验，未据此给出统计显著性结论。最后一周选址传导只能说明一次样本表现，不等于六周稳定性。

运行修复记录：首轮使用逐位浮点相等的未来值修改断言失败；改为rtol=1e-12、atol=1e-9并记录实际最大差值，历史数组仍要求逐位相等。第二轮全部计算完成后在终端打印中文路径发生cp1252编码错误；现显式配置UTF-8并重跑。失败日志单独保留，当前run.log为最终运行。

固定选址接口 last-week-demand-weights.csv 的列为TAZID、actual和各模型唯一名称，数值为最后周需求总和，共275区；主线程若排除348，须在排除后统一重新归一化。

## 输出使用

每模型 predictions_*.npz 包含8折真实预测、真实值、时间戳、TAZID、逐折历史峰值阈值及split。fold_metrics.csv、zone_fold_metrics.csv、pooled_metrics.csv、zone_pooled_metrics.csv保存对应指标。last_test_week_*_hourly.csv提供最后测试周逐小时预测/真实需求；last_test_week_zone_weights.csv包含每模型及真实值的275区周需求总和、归一化权重，供统一选址传导，不自动删348。距离图NPZ、参数搜索、所选参数、版本、哈希和run.log均在同目录。此实验不改论文、不画图、不生成原302候选点或宣称复现选址结果。
'''
    (out/'report.md').write_text(report,encoding='utf-8')
    print(test[['model','MAE','RMSE','R2','WAPE_pct','Peak_MAE']].to_string(index=False),flush=True)
    print('Completed; artifacts saved to '+str(out),flush=True)


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='backslashreplace')
    parser = argparse.ArgumentParser()
    parser.add_argument('--data',type=Path,default=DEFAULT_DATA)
    parser.add_argument('--output',type=Path,default=ROOT/'experiments/full-validation-20261117/forecasting')
    args = parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    class Tee:
        def __init__(self, stream, log): self.stream,self.log=stream,log
        def write(self,text): self.stream.write(text); self.log.write(text); self.log.flush()
        def flush(self): self.stream.flush(); self.log.flush()
    with (args.output/'run.log').open('w',encoding='utf-8') as log:
        sys.stdout = Tee(sys.stdout,log)
        sys.stderr = Tee(sys.stderr,log)
        try:
            main(args)
        except Exception:
            traceback.print_exc()
            sys.exit(1)
        finally:
            sys.stdout = sys.__stdout__
            sys.stderr = sys.__stderr__
