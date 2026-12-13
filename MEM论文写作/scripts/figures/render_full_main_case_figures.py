"""Refresh the seven restored figures of the full-length Shenzhen thesis edition."""
import argparse
import csv
from pathlib import Path

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
import numpy as np


BLUE = '#22689C'
ORANGE = '#A65117'
GRAY = '#525F6A'
PALETTE = LinearSegmentedColormap.from_list('demand_blue', ['#EFF5FA', '#174378'])


def read(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def save(fig, target):
    fig.savefig(target, format='pdf', bbox_inches='tight', pad_inches=0.07)
    plt.close(fig)


def figure(out, file, label, caption, fig, width=0.95):
    pdf = f'{file}.pdf'
    save(fig, out / pdf)
    source = rf'''\begin{{figure}}[htbp]
\centering
\includegraphics[width={width}\textwidth]{{figures/{pdf}}}
\caption{{{caption}}}
\label{{{label}}}
\end{{figure}}
'''
    (out / f'{file}.tex').write_text(source, encoding='utf-8')


def demand_figures(run, out):
    weekly = {r['tazid']: float(r['phase_fusion']) for r in read(run / 'forecast/weekly_totals.csv')}
    leaders = sorted(weekly, key=weekly.__getitem__, reverse=True)[:8]
    daily = read(run / 'forecast/phase_fusion_hourly.csv')[:24]
    assert len(weekly) == 275 and len(daily) == 24
    assert all(r['time'].startswith('2023-03-01') for r in daily)
    total = np.array([weekly[taz] / 10000 for taz in leaders])
    labels = [f'TAZ {taz}' for taz in leaders]
    y = np.arange(len(labels))
    fig, ax = plt.subplots(figsize=(7.0, 3.75), layout='constrained')
    ax.barh(y, total, height=.58, color=BLUE)
    ax.set_yticks(y, labels)
    ax.invert_yaxis()
    ax.set(xlim=(0, max(total) * 1.18), xlabel='168 小时预测充电量（万 kWh）')
    ax.bar_label(ax.containers[0], fmt='%.2f', padding=5)
    ax.set_axisbelow(True)
    ax.grid(axis='x')
    figure(out, 'fig-urbanev-04-top-demand-zones', 'fig:urbanev-top-demand-zones',
           '2023 年 3 月 1--7 日预测充电量最高的八个交通分区', fig)

    first_day = np.array([[float(r[taz]) for r in daily] for taz in leaders])
    fig, ax = plt.subplots(figsize=(7.5, 3.2), layout='constrained')
    image = ax.imshow(first_day, aspect='auto', cmap=PALETTE, vmin=0, vmax=12000)
    assert first_day.max() < 12000
    ax.set_yticks(y, labels)
    ax.set_xticks(range(0, 24, 3))
    ax.set_xlabel('3 月 1 日小时（时）')
    fig.colorbar(image, ax=ax, label='小时预测充电量（kWh）', pad=.023)
    figure(out, 'fig-urbanev-10-forecast-heatmap', 'fig:urbanev-forecast-heatmap',
           '周预测电量最高的八个交通分区的首日逐小时需求（2023 年 3 月 1 日）', fig)
    return weekly


def ranking_figure(run, out):
    ranked = sorted(read(run / 'planning/phase_fusion/plan_ranking.csv'), key=lambda r: int(r['rank']))
    assert len(ranked) == 30 and [int(r['rank']) for r in ranked] == list(range(1, 31))
    keys = ('cost', 'coverage', 'distance_km', 'topsis')
    values = np.array([[float(r[k]) for k in keys] for r in ranked[:7]])
    low = values.min(axis=0)
    extent = values.max(axis=0) - low
    scaled = np.divide(values - low, extent, out=np.full_like(values, .5), where=extent > 0)
    scaled[:, [0, 2]] = 1 - scaled[:, [0, 2]]
    fig, ax = plt.subplots(figsize=(7.0, 3.7), layout='constrained')
    x = np.arange(len(keys))
    for index, row in enumerate(scaled[1:]):
        ax.plot(x, row, color=BLUE, alpha=.68, lw=1.2, marker='o', ms=4,
                markerfacecolor='white', label='第 2–7 名' if index == 0 else None)
    ax.plot(x, scaled[0], color=ORANGE, lw=1.75, marker='D', ms=5, label='排名第一')
    ax.set_xticks(x, ['成本', '模型覆盖率', '模型距离', 'TOPSIS 得分'])
    ax.set(ylim=(-.07, 1.1), xlim=(-.1, 3.1), ylabel='相对表现（越高越优）')
    ax.grid(axis='both')
    ax.legend(loc='upper center', bbox_to_anchor=(.5, 1.17), frameon=False, ncol=2)
    figure(out, 'fig-urbanev-14-topsis-parallel', 'fig:urbanev-topsis-parallel',
           '新版 TOPSIS 前七名方案的平行坐标（逐指标按前七名范围缩放）', fig, .92)


def cost_demand(candidates, weekly, selected, out):
    values = {}
    for site in candidates:
        taz = site['taz_id'].removeprefix('TAZ-')
        pair = (float(site['build_cost']) / 1e6, weekly[taz] / 1e4)
        values[pair] = values.get(pair, False) or int(site['site_id']) in selected
    assert len(values) == 151 and sum(values.values()) == 11
    fig, ax = plt.subplots(figsize=(7.0, 3.8), layout='constrained')
    for chosen, style, label in (
        (False, dict(s=23, facecolors='none', edgecolors=BLUE, marker='o'), '均未入选'),
        (True, dict(s=49, color=ORANGE, marker='^'), '含推荐点'),
    ):
        x, y = zip(*(pair for pair, flag in values.items() if flag == chosen), strict=True)
        ax.scatter(x, y, label=label, **style)
    ax.set(xlabel='候选点估算建设成本（百万元）', ylabel='所属分区周预测充电量（万 kWh）')
    ax.set_axisbelow(True)
    ax.grid()
    ax.legend(frameon=False)
    figure(out, 'fig-urbanev-13-candidate-cost-demand', 'fig:urbanev-candidate-cost-demand',
           '候选点建设成本、所属分区预测充电量与入选情况（151 组不同坐标）', fig)


def poi_figures(candidates, measured, selected, out):
    by_id = {int(r['site_id']): r for r in candidates}
    observed = {int(r['candidate_id']): r for r in measured}
    assert len(by_id) == 302 and len(observed) == 283 and len(selected) == 12
    assert set(selected) <= by_id.keys() and observed.keys() <= by_id.keys()
    for site, r in observed.items():
        assert all(abs(float(r[k]) - float(by_id[site][k])) < 1e-5 for k in ('lon', 'lat'))
    measured_rec = [observed[site] for site in selected if site in observed]
    measured_other = [r for site, r in observed.items() if site not in selected]
    assert len(measured_rec) == 9 and len(measured_other) == 274
    metrics = {
        'poi_commercial': '商业服务', 'poi_residential': '居住生活', 'poi_transport': '交通设施',
        'poi_public': '公共服务', 'poi_industry': '产业办公', 'poi_charging': '充电供给',
        'poi_mix_index': '功能混合度',
    }
    top = {k: max(1 if k != 'poi_mix_index' else 0., max(float(r[k]) for r in measured)) for k in metrics}
    assert all(v > 0 for v in top.values())
    comparison = [k for k in metrics if k != 'poi_charging']
    y = np.arange(len(comparison))
    fig, ax = plt.subplots(figsize=(7.1, 4.25), layout='constrained')
    for group, offset, color, label in (
        (measured_rec, -.17, ORANGE, '推荐点（9 处）'),
        (measured_other, .17, BLUE, '其他候选点（274 处）'),
    ):
        means = [np.mean([float(r[k]) for r in group]) / top[k] for k in comparison]
        bars = ax.barh(y + offset, means, height=.30, color=color, label=label)
        ax.bar_label(bars, fmt='%.3f', padding=4, fontsize=8.5)
    ax.set_yticks(y, [metrics[k] for k in comparison])
    ax.invert_yaxis()
    ax.set(xlabel='组均值 ÷ 有效候选点的该项最大值', xlim=(0, .71))
    ax.set_axisbelow(True)
    ax.grid(axis='x')
    ax.legend(frameon=False, ncol=2, loc='upper center', bbox_to_anchor=(.5, 1.15))
    save(fig, out / 'fig_poi_recommended_vs_others.pdf')

    fig, ax = plt.subplots(figsize=(7.5, 4.8), layout='constrained')
    missing = [s for s in by_id if s not in observed]
    ax.scatter([float(by_id[s]['lon']) for s in missing], [float(by_id[s]['lat']) for s in missing],
               c=GRAY, s=16, marker='x', label='POI 缺测')
    dots = ax.scatter([float(r['lon']) for r in measured], [float(r['lat']) for r in measured],
                      c=[float(r['poi_commercial']) for r in measured], cmap=PALETTE,
                      vmin=0, vmax=top['poi_commercial'], edgecolor='#53758E', lw=.2, s=17)
    rec = [by_id[s] for s in selected]
    ax.scatter([float(r['lon']) for r in rec], [float(r['lat']) for r in rec], marker='^',
               s=68, facecolors='none', edgecolors=ORANGE, lw=1.3, label='推荐点（12 处）', zorder=4)
    offsets = {0: (-17, 3), 2: (15, -7), 5: (17, 3), 6: (18, -7), 8: (12, 7),
               10: (18, 8), 11: (-18, -9), 13: (15, 9), 14: (16, 6), 17: (-17, -6),
               21: (16, -2), 33: (-12, 8)}
    for s, r in zip(selected, rec, strict=True):
        ax.annotate(f'C{s:03d}', (float(r['lon']), float(r['lat'])), xytext=offsets[s],
                    textcoords='offset points', ha='center', color='#29303A', fontsize=8.5,
                    bbox={'facecolor': 'white', 'alpha': .88, 'pad': .7, 'edgecolor': 'none'},
                    zorder=5)
    ax.set(xlabel='经度（°E）', ylabel='纬度（°N）', xlim=(113.74, 114.45), ylim=(22.43, 22.83),
           aspect=1 / np.cos(np.deg2rad(22.63)))
    ax.grid()
    ax.set_axisbelow(True)
    ax.legend(loc='upper center', bbox_to_anchor=(.5, 1.14), frameon=False, ncol=2)
    fig.colorbar(dots, ax=ax, label='商业 POI 计数（个）', pad=.018, shrink=.86)
    save(fig, out / 'fig_poi_spatial_distribution.pdf')

    raw = np.array([[float(observed[s][k]) if s in observed else np.nan for k in metrics]
                    for s in selected])
    scaled = raw / list(top.values())
    cmap = PALETTE.copy()
    cmap.set_bad('#DDE1E5')
    fig, ax = plt.subplots(figsize=(7.7, 5.15), layout='constrained')
    image = ax.imshow(scaled, aspect='auto', cmap=cmap, vmin=0, vmax=1)
    ax.set_xticks(range(len(metrics)), list(metrics.values()))
    ax.set_yticks(range(len(selected)), [f'C{s:03d}' for s in selected])
    for i, s in enumerate(selected):
        if s not in observed:
            ax.text(3, i, '缺测', va='center', ha='center')
            continue
        for j, k in enumerate(metrics):
            item = f'{raw[i, j]:.3f}' if k == 'poi_mix_index' else f'{raw[i, j]:.0f}'
            ax.text(j, i, item, ha='center', va='center', fontsize=9,
                    color='white' if scaled[i, j] > .60 else '#19232D')
    ax.set_yticks(np.arange(-.5, len(selected), 1), minor=True)
    ax.grid(which='minor', axis='y', color='white', linewidth=.7)
    ax.tick_params(which='minor', left=False, bottom=False)
    fig.colorbar(image, ax=ax, label='按列归一化（0–1）', pad=.02)
    save(fig, out / 'fig_poi_site_profile_heatmap.pdf')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ('run', 'archive', 'output'):
        parser.add_argument(f'--{flag}', type=Path, required=True)
    args = parser.parse_args()
    plt.rcParams.update({'font.family': ['Microsoft YaHei', 'DejaVu Sans'], 'font.size': 10,
                         'axes.spines.top': False, 'axes.spines.right': False,
                         'axes.grid': False, 'axes.unicode_minus': False, 'grid.color': '#E0E6EB',
                         'pdf.fonttype': 42})
    output = args.output
    poi = output / 'poi'
    poi.mkdir(exist_ok=True)
    candidates = read(args.archive / 'intermediate/08_candidate_sites_and_constraints.csv')
    measured = read(args.archive / 'intermediate/08b_amap_poi_features.csv')
    sites = read(args.run / 'planning/phase_fusion/recommended_sites.csv')
    selected = tuple(int(r['site_id']) for r in sites)
    weekly = demand_figures(args.run, output)
    ranking_figure(args.run, output)
    cost_demand(candidates, weekly, set(selected), output)
    poi_figures(candidates, measured, selected, poi)
    print('Rendered seven original figures with verified main-case data.')


if __name__ == '__main__':
    main()
