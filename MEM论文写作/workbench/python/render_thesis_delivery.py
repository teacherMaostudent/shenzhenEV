"""Render a selected thesis item from a verified acceptance archive."""
import csv
from datetime import datetime, timedelta
import hashlib
import io
import json
import math
from pathlib import Path
import shutil
from statistics import mean, stdev
import sys
from zipfile import ZIP_DEFLATED, ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from render_thesis import FLOAT, LABEL, MANUSCRIPT, module, run, write
from thesis_impact import build_impact


def forecast(tex, evidence, label):
    rows = evidence.csv('phase_fusion_hourly.csv')
    times = [datetime.fromisoformat(row['time']) for row in rows]
    if len(times) != 168 or any(b - a != timedelta(hours=1) for a, b in zip(times, times[1:])):
        raise ValueError('预测产物须包含连续 168 小时')
    values = [math.fsum(float(value) for key, value in row.items() if key != 'time') for row in rows]
    if not all(math.isfinite(value) and value >= 0 for value in values):
        raise ValueError('预测产物含无效电量')
    dates = ','.join(f'{date.month}月{date.day}日' for date in times[::24])
    options = (r'xmin=0,xmax=167,enlarge y limits=0.12, xlabel={预测日期}, ylabel={每小时预测电量（千 kWh）},'
               r'xtick={0,24,48,72,96,120,144},xticklabels={' + dates + '}, xticklabel style={font=\\small},')
    curve = tex.plot_axis(options, [tex.coordinates('seriesblue,line width=1.3pt',
                                                    [(i, f'{value / 1000:.5f}') for i, value in enumerate(values)])])
    return tex.figure('forecast', label, '全市 168 小时预测需求', curve, evidence.used,
                      '曲线汇总冻结产物各交通分区的预测电量。')[1]


def recommended(tex, evidence, label):
    rows = evidence.csv('phase_fusion/recommended_sites.csv')
    categories = {'existing_station_expansion': '既有站扩建类', 'parking_or_commercial': '停车或商业类'}
    phases = {1: '一期', 2: '二期', 3: '三期'}
    entries = [f'C{int(row["site_id"]):03d} & {int(row["tazid"])} & {int(row["chargers"])} & '
               f'{categories[row["source"]]} & {phases[int(row["phase"])]}' for row in rows]
    if not entries:
        raise ValueError('冻结产物缺少推荐站点')
    return tex.table('sites', label, '推荐站点及充电桩配置', 'rrrll', '点位 & 交通分区 & 桩数 & 类型 & 批次',
                     entries, evidence.used, '点位和批次来自本次已验收的选址结果。')[1]


def spatial(tex, evidence, label):
    radius = float(json.loads(evidence.read('config.json'))['primary_radius_km'])
    if not math.isfinite(radius) or radius <= 0:
        raise ValueError('覆盖半径无效')
    rows = [row for row in evidence.csv('metrics.csv')
            if row['split'] == 'test' and math.isclose(float(row['radius_km']), radius)]
    entries = []
    for method, title in [('TOPSIS_custom', 'TOPSIS 单点评分'), ('Greedy', '贪心最大覆盖'), ('NSGA-II', 'NSGA-II')]:
        group = [row for row in rows if row['method'] == method]
        if not group:
            raise ValueError(f'缺少独立测试指标：{method}')
        cells = [f'{title}（{len(group)} 个种子）' if len(group) > 1 else title]
        for key, scale, digits in [('coverage_rate', 100, 2), ('global_weighted_distance_km', 1, 3),
                                   ('covered_weighted_distance_km', 1, 3)]:
            numbers = [float(row[key]) * scale for row in group if row[key] and math.isfinite(float(row[key]))]
            value = f'{mean(numbers):.{digits}f}' if numbers else '—'
            if len(numbers) > 1:
                value += rf' $\pm$ {stdev(numbers):.{digits}f}'
            cells.append(value)
        entries.append(' & '.join(cells))
    return tex.table('spatial', label, '独立测试期空间基准对照', 'lrrr',
                     r'方法 & 覆盖率（\%） & 全域距离（km） & 已覆盖距离（km）', entries, evidence.used,
                     f'覆盖半径 {radius:g} km。多种子指标为均值与样本标准差。')[1]


ITEMS = {
    'fig:urbanev-forecast-cycle': ('publish', 'figures/fig-urbanev-11-forecast-cycle.tex', forecast),
    'tab:recommended-sites': ('siting', 'chapters/location-optimization.tex', recommended),
    'tab:siting-comparison': ('spatial', 'chapters/urbanev-stwma-system.tex', spatial),
}


class FrozenEvidence:
    def __init__(self, archive, acceptance):
        self.archive = archive
        self.expected = acceptance['sha256']
        self.used = {}

    def read(self, relative):
        key = f'artifacts/{relative}'
        data = self.archive.read(key)
        actual = hashlib.sha256(data).hexdigest()
        if self.expected.get(key) != actual:
            raise ValueError(f'冻结产物指纹不匹配：{key}')
        self.used[key] = actual
        return data

    def csv(self, relative):
        return list(csv.DictReader(io.StringIO(self.read(relative).decode('utf-8-sig'))))


def main(archive_path, directory):
    parameters = json.loads((directory / 'parameters.json').read_text(encoding='utf-8'))
    label = parameters['label']
    kind, manuscript, renderer = ITEMS[label]
    tex = module('render-thesis-figures.py')
    with archive_path.open('rb') as source:
        digest = hashlib.sha256()
        for block in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(block)
        if digest.hexdigest() != parameters['archiveSha256']:
            raise ValueError('冻结 ZIP 指纹不匹配')
        source.seek(0)
        with ZipFile(source) as archive:
            acceptance = json.loads(archive.read('acceptance.json'))
            if (acceptance['runId'], acceptance['kind']) != (parameters['sourceRun'], kind):
                raise ValueError('冻结归档与所选运行或图表不匹配')
            evidence = FrozenEvidence(archive, acceptance)
            fragment = renderer(tex, evidence, label)
    baseline = (MANUSCRIPT / manuscript).read_bytes()
    impact = build_impact(MANUSCRIPT, manuscript, label, baseline, fragment, FLOAT, LABEL)
    scratch = directory / 'render-build'
    scratch.mkdir()
    output = directory / 'artifacts'
    write(scratch / 'item.tex', fragment)
    write(scratch / 'preview.tex', r'''\documentclass[UTF8,a4paper]{ctexart}
\usepackage[margin=25mm]{geometry}
\usepackage{booktabs,pgfplots}
\pgfplotsset{compat=1.18}
\newcommand{\njufigfont}{\small}
\begin{document}
\section*{论文图表交付预览}
\input{item}
\clearpage
\end{document}
''')
    run('xelatex', '-no-shell-escape', '-interaction=nonstopmode', '-halt-on-error', 'preview.tex', cwd=scratch)
    shutil.copyfile(scratch / 'preview.pdf', output / 'thesis-delivery-preview.pdf')
    source_manifest = {
        'label': label, 'status': 'preview', 'sourceRun': acceptance['runId'], 'kind': kind,
        'archiveSha256': parameters['archiveSha256'], 'acceptedAt': acceptance['frozenAt'],
        'dataVersion': acceptance['parameters'].get('dataVersion'), 'sourceFiles': evidence.used,
        'manuscript': manuscript, 'manuscriptSha256': impact['baseline']['sha256'],
        'fragment': 'item.tex',
        'impactChecklist': 'thesis-impact.json',
        'review': '核对正文引用、数值、图表说明及实验口径后，再决定是否纳入正式主稿。',
    }
    write(output / 'thesis-delivery-source.json', json.dumps(source_manifest, ensure_ascii=False, indent=2) + '\n')
    write(output / 'thesis-impact.json', json.dumps(impact, ensure_ascii=False, indent=2) + chr(10))
    with ZipFile(output / 'thesis-delivery.zip', 'w', compression=ZIP_DEFLATED) as package:
        for file, name in [(scratch / 'item.tex', 'item.tex'), (scratch / 'preview.tex', 'preview.tex'),
                           (output / 'thesis-delivery-preview.pdf', 'thesis-delivery-preview.pdf'),
                           (output / 'thesis-delivery-source.json', 'thesis-delivery-source.json'),
                           (output / 'thesis-impact.json', 'thesis-impact.json')]:
            package.write(file, name)
    print(f'Generated delivery preview for {label} from {acceptance["runId"]}')


if __name__ == '__main__':
    main(Path(sys.argv[1]), Path(sys.argv[2]))
