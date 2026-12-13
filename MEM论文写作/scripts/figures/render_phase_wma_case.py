"""Generate the updated main-case thesis tables and figures from planning exports."""
import argparse
import csv
import importlib.util
import json
import math
from pathlib import Path


def read(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('run', 'archive', 'output'):
        parser.add_argument('--'+arg, type=Path, required=True)
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location('tex_figures', Path(__file__).with_name('render-thesis-figures.py'))
    tex = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tex)
    tex.FIGURES = args.output
    tex.COLORS = r'\definecolor{seriesblue}{HTML}{22689C}\definecolor{seriesorange}{HTML}{A65117}'
    run = args.run / 'planning'
    summary = json.loads((run / 'summary.json').read_text(encoding='utf-8'))
    case = summary['results']
    best = case['phase_fusion']
    artifacts = []
    src = ('planning/phase_fusion/plan_ranking.csv',)
    ranked = read(run / 'phase_fusion/plan_ranking.csv')
    assert len(ranked) == best['front']
    points = [(f'{float(r["cost"]) / 1e6:.5f}', f'{100 * float(r["coverage"]):.3f}') for r in ranked]
    options = '  xlabel={总成本（百万元）}, ylabel={模型覆盖率（\\%）}, enlarge x limits=0.10, enlarge y limits=0.12,'
    body = tex.plot_axis(options, [tex.coordinates(tex.BLUE_POINTS, points[1:], '其他方案'),
                                   tex.coordinates(tex.ORANGE_POINTS, points[:1], 'TOPSIS 排名第一')])
    artifacts.append(tex.figure('fig-urbanev-06-pareto-front', 'fig:urbanev-pareto-front',
                                '深圳案例非支配方案的成本与模型覆盖率', body, src,
                                f'共 {len(ranked)} 组方案。覆盖率为模型代理指标。'))

    # The trade-off figure reuses the Pareto scatter and only adds the budget cap.
    costs = [float(r['cost']) / 1e6 for r in ranked]
    covers = [100 * float(r['coverage']) for r in ranked]
    budget = summary['optimizer']['budget']
    budget_mn = budget / 1e6
    xmin = math.floor((min(costs) - 0.6) * 20 + 0.5) / 20
    xmax = budget_mn + 0.9
    ymin = math.floor((min(covers) - 0.3) * 10) / 10
    ymax = math.ceil((max(covers) + 0.05) * 10) / 10
    options = (f'  xlabel={{总成本（百万元）}}, ylabel={{模型覆盖率（\\%）}}, '
               f'xmin={xmin:g},xmax={xmax:g}, enlarge y limits=0.12,')
    budget_line = (rf'\draw[black!50,dashed] (axis cs:{budget_mn:g},{ymin:g})--(axis cs:{budget_mn:g},{ymax:g});' + '\n'
                   + rf'\node[font=\scriptsize,anchor=south east,fill=white,inner sep=1pt] at (axis cs:{budget_mn:g},{ymax:g}) {{预算上限}};')
    body = tex.plot_axis(options, [tex.coordinates(tex.BLUE_POINTS, points[1:], '其他方案'),
                                   tex.coordinates(tex.ORANGE_POINTS, points[:1], 'TOPSIS 排名第一'),
                                   budget_line])
    artifacts.append(tex.figure('fig-urbanev-15-wma-tradeoff', 'fig:urbanev-wma-tradeoff',
                                '候选方案的成本与模型覆盖率权衡关系', body, src,
                                f'虚线标出 {budget / 1e4:.0f} 万元预算上限。排名第一方案的成本为 {costs[0]:.2f} 百万元，'
                                f'模型覆盖率为 {covers[0]:.2f}\\%。'))
    rows = read(run / 'phase_fusion/recommended_sites.csv')
    selected = {r['site_id'] for r in rows}
    assert len(selected) == best['sites'] and sum(int(r['chargers']) for r in rows) == best['chargers']
    candidates = read(args.archive / 'intermediate/08_candidate_sites_and_constraints.csv')
    other = [(r['lon'], r['lat']) for r in candidates if r['site_id'] not in selected]
    marks = [(r['lon'],r['lat']) for r in rows]
    options = r'''  xlabel={经度（°E）}, ylabel={纬度（°N）}, width=0.83\textwidth, height=0.49\textwidth,
  xmin=113.74,xmax=114.45,ymin=22.43,ymax=22.83,
  scaled ticks=false, tick label style={/pgf/number format/fixed zerofill,/pgf/number format/precision=1},'''
    # Stagger labels for close pairs of sites to avoid colliding text.
    shift = {'C010': ('west', 3, 5), 'C011': ('east', -3, -3), 'C002': ('west', 3, -4),
             'C033': ('west', 3, 3), 'C008': ('west', 3, 4), 'C000': ('east', -3, 1)}
    annotations = []
    for r in rows:
        code = r['candidate']
        anchor, dx, dy = shift.get(code, ('west',3,0))
        annotations.append(rf'\node[anchor={anchor},xshift={dx}pt,yshift={dy}pt,font=\scriptsize,fill=white,inner sep=0.55pt] at (axis cs:{r["lon"]},{r["lat"]}) {{{code}}};')
    map_fig = tex.plot_axis(options, [tex.coordinates('only marks,mark=*,mark size=1pt,black!48', other, '未选候选点'),
                                     tex.coordinates(tex.ORANGE_POINTS, marks, '推荐站点'), *annotations])
    artifacts.append(tex.figure('fig-urbanev-18-recommendation-map', 'fig:urbanev-recommendation-map',
                                '新版主案例的候选点与推荐站点', map_fig,
                                ('08_candidate_sites_and_constraints.csv','recommended_sites.csv'),
                                '沿用原候选点坐标。经纬度按当地纬度近似等比例展示；模型点位需现场核查。'))
    hourly = read(args.run / 'forecast/phase_fusion_hourly.csv')
    zones = read(args.run / 'forecast/weekly_totals.csv')
    top = sorted(zones, key=lambda r: -float(r['phase_fusion']))[:8]
    sums = [math.fsum(float(v) for k, v in row.items() if k != 'time') for row in hourly]
    assert len(sums) == 168 and math.isclose(sum(sums),best['weekly_demand_kwh'])
    artifacts.append(tex.table('fig-urbanev-04-top-demand-zones','tab:main-forecast-zones',
                               '新版主案例预测电量最高的八个交通分区', 'rrrr',
                               r'交通分区 & 周预测电量（万 kWh） & 交通分区 & 周预测电量（万 kWh）',
                               [f'{a["tazid"]} & {float(a["phase_fusion"])/1e4:.2f} & {b["tazid"]} & {float(b["phase_fusion"])/1e4:.2f}' for a,b in zip(top[:4],top[4:],strict=True)],
                               ('forecast/weekly_totals.csv',), '左列为第 1--4 位，右列为第 5--8 位；预测期为 2023 年 3 月 1--7 日。'))
    options = r'''  xmin=0,xmax=167,enlarge y limits=0.12, xlabel={预测日期（2023 年）}, ylabel={每小时预测电量（千 kWh）},
  xtick={0,24,48,72,96,120,144},xticklabels={3月1日,3月2日,3月3日,3月4日,3月5日,3月6日,3月7日},
  xticklabel style={font=\small},'''
    curve = tex.plot_axis(options, [tex.coordinates('seriesblue,line width=1.3pt',[(i,f'{v/1000:.5f}') for i,v in enumerate(sums)])],
                          height='0.39')
    artifacts.append(tex.figure('fig-urbanev-11-forecast-cycle', 'fig:urbanev-forecast-cycle', '新版主案例 168 小时全市预测需求',
                                curve, ('forecast/phase_fusion_hourly.csv',), '每个时点汇总 275 个交通分区；本图是预测值。'))
    history = read(run/'phase_fusion/search_history.csv')
    conv = tex.plot_axis(r'  xmin=1,xmax=45, xlabel={迭代轮次}, ylabel={当轮最低适应度}, enlarge y limits=0.13,',
                        [tex.coordinates('seriesblue,line width=1.3pt',[(r['iteration'], r['best_fitness']) for r in history])])
    artifacts.append(tex.figure('fig-urbanev-05-wma-convergence','fig:urbanev-wma-convergence','新版主案例 45 轮种群搜索记录',conv,
                                ('planning/phase_fusion/search_history.csv',), '适应度越小越优；曲线记录当轮种群最低值，不是全局最优性证明。'))
    artifacts.append(tex.table('fig-urbanev-14-topsis-parallel','tab:main-topsis', '新版主案例 TOPSIS 前五名', 'rrrrr',
                               r'名次 & 成本（百万元） & 模型覆盖率（\%） & 模型距离（km） & 得分',
                               [f'{r["rank"]} & {float(r["cost"])/1e6:.3f} & {100*float(r["coverage"]):.3f} & {float(r["distance_km"]):.4f} & {float(r["topsis"]):.5f}' for r in ranked[:5]],
                               src, '得分为本次非支配方案集内的相对贴近度。'))
    for path, content in artifacts:
        path.write_text(content.replace('% Generated by scripts/figures/render-thesis-figures.py from archived', '% Generated by scripts/figures/render_phase_wma_case.py from'), encoding='utf-8', newline='\n')
    print('Generated', len(artifacts), 'thesis figure/table sources.')


if __name__ == '__main__':
    main()
