"""Render and package the figures and tables referenced by the active thesis."""
import argparse
import csv
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from statistics import mean
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


PROJECT = Path(__file__).resolve().parents[2]
PATHS = json.loads((PROJECT / 'project-paths.json').read_text(encoding='utf-8-sig'))


def project_path(key):
    return (PROJECT / PATHS[key]).resolve()


MANUSCRIPT = project_path('manuscript')
RENDERERS = project_path('figureScripts')
ARCHIVE = project_path('fullSystemArchive')
CASE = project_path('mainCase')
INCLUDE = re.compile(r'\\(?:input|include)\{((?:chapters|figures)/[^}]+)\}')
FLOAT = re.compile(r'\\begin\{(figure|table)\*?\}(?:.|\n)*?\\end\{\1\*?\}')
LABEL = re.compile(r'\\label\{([^}]+)\}')
GRAPHIC = re.compile(r'\\includegraphics(?:\[[^\]]*\])?\{(figures/[^}]+)\}')


def module(file):
    spec = importlib.util.spec_from_file_location(Path(file).stem, RENDERERS / file)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def run(*args, cwd=PROJECT, timeout=180):
    print('Running', Path(args[0]).name, *args[1:], flush=True)
    command = [str(arg) for arg in args]
    completed = subprocess.run(command, cwd=cwd, timeout=timeout, stdin=subprocess.DEVNULL)
    completed.check_returncode()


def read(path):
    return path.read_text(encoding='utf-8-sig')


def write(path, text):
    path.write_text(text, encoding='utf-8', newline='\n')


def csv_rows(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def sources(root, relative=Path('main.tex')):
    yield relative
    for match in INCLUDE.finditer(read(root / relative)):
        yield from sources(root, Path(match[1]).with_suffix('.tex'))


def regenerate(stage, scratch):
    figures = stage / 'figures'
    phase = scratch / 'phase'
    phase.mkdir()
    run(sys.executable, '-I', RENDERERS / 'render_phase_wma_case.py',
        '--run', CASE, '--archive', ARCHIVE, '--output', phase)
    phase_names = ('05-wma-convergence', '06-pareto-front', '11-forecast-cycle',
                   '15-wma-tradeoff', '18-recommendation-map')
    origins = {}
    for name in phase_names:
        target = figures / f'fig-urbanev-{name}.tex'
        # Keep the current captions, notes and surrounding layout.
        original = read(target)
        generated = read(phase / target.name)
        axis = re.compile(r'\\begin\{axis\}[\s\S]*?\\end\{axis\}')
        replacement = axis.search(generated)
        updated, count = axis.subn(lambda _: replacement[0], original)
        if count != 1:
            raise ValueError(f'Expected one plot in {target.name}')
        write(target, updated)
        origins[target.relative_to(stage)] = '主案例归档'

    pdf_output = scratch / 'graphics'
    pdf_output.mkdir()
    run(sys.executable, '-I', RENDERERS / 'render_full_main_case_figures.py',
        '--run', CASE, '--archive', ARCHIVE, '--output', pdf_output)
    for pdf in pdf_output.rglob('*.pdf'):
        relative = pdf.relative_to(pdf_output)
        shutil.copyfile(pdf, figures / relative)
        origins[Path('figures') / relative] = '主案例归档与 POI 归档'

    legacy = module('render-thesis-figures.py')
    legacy.FIGURES = figures
    gap, content = legacy.supply_demand(ARCHIVE / 'intermediate')
    write(gap, content)
    origins[gap.relative_to(stage)] = '完整系统归档'

    poi = module('render-thesis-poi.py')
    _, features, _ = poi.load_archive(ARCHIVE)
    chapter_files = {'category_distribution': 'data-processing', 'mix_distribution': 'urbanev-stwma-system'}
    for name, block in [('category_distribution', poi.category_data(features)),
                        ('mix_distribution', poi.histogram_data(features))]:
        filename = f'fig_poi_{name}'
        template = read(project_path('legacyFigures') / f'poi/{filename}.tex')
        start = template.index(r'\definecolor')
        end = template.index(r'\end{tikzpicture}') + len(r'\end{tikzpicture}')
        before, data = template[start:end].split(poi.BEGIN)
        _, after = data.split(poi.END)
        relative = Path(f'figures/poi/{filename}.tex')
        write(stage / relative, before + poi.BEGIN + '\n'.join(block) + '\n' + poi.END + after + '\n')
        chapter = stage / f'chapters/{chapter_files[name]}.tex'
        content, count = GRAPHIC.subn(lambda match: rf'\input{{{relative.with_suffix("").as_posix()}}}'
                                      if match[1] == f'figures/poi/{filename}.pdf' else match[0], read(chapter))
        if count < 1 or relative.with_suffix('').as_posix() not in content:
            raise ValueError(f'Expected an included POI graphic for {filename}')
        write(chapter, content)
        origins[relative] = '完整系统 POI 归档'
    scale_path = ARCHIVE / 'visual_analysis/source_data/fig08_dataset_scale_data.csv'
    scale = {row['group']: row for row in csv_rows(scale_path)}
    scale_order = ('station_raw_charge_5min', 'zone_aggregated_charge_5min', 'zone_aggregated_charge_1hour',
                   'spatial_and_supply_tables', 'other_csv')
    path = figures / 'fig-urbanev-08-dataset-scale.tex'
    text = read(path)
    for index, group in enumerate(scale_order):
        row = scale[group]
        y = f'{3.95 - .65 * index:.2f}'
        length = float(row['bytes_ratio_for_bar']) * 7
        text, bars = re.subn(rf'(?m)(\\fill\[green!45!black\] \(0,{float(y) - .15:.2f}\) rectangle \()[\d.]+',
                             lambda match: f'{match[1]}{length:.2f}', text)
        text, labels = re.subn(rf'(?m)\\node\[right\] at \([\d.]+,{y}\) \{{[^}}]+\}};',
                               lambda _: rf'\node[right] at ({length + .10:.2f},{y}) {{{int(row["files"])} 个文件，{float(row["gigabytes"]):.2f} GiB}};', text)
        if (bars, labels) != (1, 1):
            raise ValueError(f'Invalid dataset-scale layout for {group}')
    write(path, text)
    origins[path.relative_to(stage)] = '完整系统归档 fig08_dataset_scale_data.csv'

    path = figures / 'fig-urbanev-12-candidate-source-cost.tex'
    candidates = csv_rows(ARCHIVE / 'intermediate/08_candidate_sites_and_constraints.csv')
    sources = {'existing_station_expansion': '既有站扩建类', 'parking_or_commercial': '停车或商业类'}
    text = read(path)
    for key, label in sources.items():
        group = [float(row['build_cost']) for row in candidates if row['source'] == key]
        # The figure is a table in the current manuscript: refresh the two
        # numeric cells of the matching row instead of bar geometry.
        pattern = rf'(?m)^({label} & )[\d.]+( & )[\d.]+( \\\\)'
        text, count = re.subn(pattern,
                               lambda match: f'{match[1]}{len(group)}{match[2]}'
                                             f'{mean(group) / 1e6:.2f}{match[3]}', text)
        if count != 1:
            raise ValueError(f'Invalid candidate-source layout for {label}')
    write(path, text)
    origins[path.relative_to(stage)] = '完整系统归档 08_candidate_sites_and_constraints.csv'

    path = figures / 'fig-urbanev-16-dynamic-error.tex'
    metrics = {row['metric']: float(row['value']) for row in csv_rows(ARCHIVE / 'intermediate/05_stgnn_backtest_metrics.csv')}
    text, count = re.subn(r'MAE [\d.]+\\\\RMSE [\d.]+\\\\Peak-MAE [\d.]+',
                          lambda _: rf'MAE {metrics["MAE"]:.2f}\\RMSE {metrics["RMSE"]:.2f}\\Peak-MAE {metrics["Peak-MAE"]:.2f}', read(path))
    if count != 1:
        raise ValueError('Missing baseline metrics in monitoring diagram')
    write(path, text)
    origins[path.relative_to(stage)] = '监控示意模板与完整系统归档 05_stgnn_backtest_metrics.csv'
    return origins


def no_graph_wma_metrics(direct_run, phase_run):
    import numpy as np

    seeds = json.loads(read(direct_run / 'manifest.json'))['seeds']
    weight, = (float(row['wma_share']) for row in csv_rows(phase_run / 'validation_grid.csv')
               if row['model'] == 'day14_wma_global' and row['selected'] == 'True')
    with np.load(direct_run / 'predictions.npz') as direct, np.load(phase_run / 'predictions.npz') as phase:
        for key in ('tazid', 'test_timestamps', 'test_truth', 'test_peak'):
            np.testing.assert_array_equal(direct[key], phase[key], err_msg=f'Unmatched forecast archive: {key}')
        no_graph = np.stack([direct[f'gru_no_graph_{seed}_test'] for seed in seeds])
        wma = phase['test__day14_wma__-1']
        error = (1 - weight) * no_graph + weight * wma - phase['test_truth']
        return (np.abs(error).mean(), np.sqrt(np.mean(error ** 2, axis=(1, 2, 3))).mean(),
                np.abs(error[:, phase['test_peak']]).mean())


def rebuild_tables(stage, origins):
    summaries = json.loads(read(CASE / 'planning/summary.json'))['results']
    scenarios = [('原轻量预测（统一容量）', 'archived_corrected'),
                 ('图-GRU（无 WMA）', 'graph_gru'), ('图-GRU + 同小时 WMA', 'phase_fusion')]
    native, common = [], []
    for caption, key in scenarios:
        row = summaries[key]
        shared = row['on_phase_fusion_demand']
        native.append([caption, row['sites'], row['chargers'], f"{row['cost'] / 10000:.0f}",
                       f"{100 * row['coverage']:.3f}", f"{row['distance_km']:.5f}"])
        common.append([caption, row['chargers'], f"{100 * shared['coverage']:.3f}", f"{shared['distance_km']:.5f}"])

    selected = csv_rows(CASE / 'planning/phase_fusion/recommended_sites.csv')
    categories = {'existing_station_expansion': '既有站扩建类', 'parking_or_commercial': '停车或商业类'}
    phases = {'1': '第一批', '2': '第二批', '3': '第三批'}
    sites = [[int(row['candidate'][1:]), int(row['tazid']), int(row['chargers']),
              categories[row['source']], phases[row['phase']]] for row in selected]
    recommendations = [[f'C{site:03d}', taz, chargers, source, phase] for site, taz, chargers, source, phase in sites]
    spatial_path = project_path('spatialBenchmark') / 'comparison-summary.json'
    spatial = {row['method']: row for row in json.loads(read(spatial_path))}
    spatial_rows = []
    for title, key in [('TOPSIS 单点评分', 'TOPSIS_custom'), ('贪心最大覆盖', 'Greedy'), ('NSGA-II（5 个种子）', 'NSGA-II')]:
        row = spatial[key]
        values = [title]
        for metric, scale, digits in [('coverage_rate', 100, 2), ('global_weighted_distance_km', 1, 3),
                                       ('covered_weighted_distance_km', 1, 3)]:
            value = f"{row[metric]['mean'] * scale:.{digits}f}"
            if row['runs'] > 1:
                value += f" $\\pm$ {row[metric]['sample_sd'] * scale:.{digits}f}"
            values.append(value)
        spatial_rows.append(values)

    batches = []
    for title, note in [('第一批', '先核查高需求区'), ('第二批', '核查供给衔接'),
                        ('第三批', '复核拟配规模')]:
        group = [row for row in recommendations if row[-1] == title]
        batches.append([title, len(group), '、'.join(row[0] for row in group), sum(row[2] for row in group), note])

    policy_file = ARCHIVE / 'planning_enhancement/policy_scenario_analysis.csv'
    policy_notes = {'基准需求': '历史轻量预测与原容量口径下的归档方案', '预算减少20%': '预算缩减系数情景',
                    '预算增加20%': '预算增加系数情景', '需求增长30%': '需求增长系数情景',
                    '节假日峰值': '节假日系数情景', '电网容量收紧': '接入收紧系数情景'}
    policy = [[row['scenario'].replace('%', r'\%'), f"{float(row['budget_factor']):.2f}",
               int(row['recommended_site_count']), f"{100 * float(row['estimated_coverage']):.2f}\\%",
               f"{float(row['estimated_average_service_distance_km']):.2f}", policy_notes[row['scenario']]]
              for row in csv_rows(policy_file)]

    phase_run = project_path('phaseWma')
    direct_run = project_path('directFusion')
    pooled = csv_rows(phase_run / 'pooled_metrics.csv')
    direct = csv_rows(direct_run / 'pooled_metrics.csv')
    configurations = [('上周同期值复用', 'previous_week'), ('周期画像', 'seasonal_profile'),
                      ('14 天同小时 WMA（单独预测）', 'day14_wma'),
                      ('无图 GRU（无 WMA）', 'gru_no_graph'), ('图-GRU（无 WMA）', 'graph_gru'),
                      ('无图 GRU + 14 天同小时 WMA', 'gru_no_graph_day14_wma'),
                      ('图-GRU + 14 天同小时 WMA（主方案）', 'day14_wma_global'),
                      ('联合训练的 WMA-24h 融合', 'prior_joint_level24'),
                      ('WMA-24h 融合（验证校准）', 'level24_wma_global'),
                      ('14 天同小时 SMA 融合（单独校准）', 'day14_sma_global'),
                      ('14 天同小时 SMA 融合（相同融合系数）', 'day14_sma_same_weights_global'),
                      ('14 天同小时 WMA 融合（三段权重）', 'day14_wma_three_band'),
                      ('四周同周相位 WMA 融合', 'week4_wma_global')]
    phase_rows = []
    for title, key in configurations:
        if key == 'gru_no_graph_day14_wma':
            metrics = no_graph_wma_metrics(direct_run, phase_run)
        else:
            samples = [row for row in (direct if key == 'gru_no_graph' else pooled)
                       if row['model'] == key and row['split'] == 'test']
            metrics = [mean(float(row[metric]) for row in samples) for metric in ('MAE', 'RMSE', 'Peak_MAE')]
        values = [title, *(f'{metric:.3f}' for metric in metrics)]
        phase_rows.append([rf'\textbf{{{value}}}' for value in values] if key == 'day14_wma_global' else values)

    poi_file = ARCHIVE / 'intermediate/08b_amap_poi_features.csv'
    observations = csv_rows(poi_file)
    poi_keys = ('poi_commercial', 'poi_industry', 'poi_residential', 'poi_public', 'poi_charging', 'poi_transport')
    poi_names = ('商业服务（餐饮、购物、生活、住宿）', '产业办公（公司、写字楼、产业园）', '居住生活（住宅小区）',
                 '公共服务（医疗、教育、政府）', '充电供给代理（汽车服务）', '交通代理（村级地名）')
    poi_counts = [sum(int(row[key]) for row in observations) for key in poi_keys]
    total = sum(int(row['poi_total']) for row in observations)
    unclassified = total - sum(poi_counts)

    def display_small(value):
        return '$<$0.1' if 0 < value < .05 else f'{value:.1f}'

    poi_rows = [[title, f'{count:,}', display_small(count / len(observations)),
                 display_small(100 * count / total) + r'\%']
                for title, count in zip(poi_names, poi_counts, strict=True)]
    poi_rows.extend([[r'\midrule'], ['未归类', f'{unclassified:,}', f'{unclassified / len(observations):.2f}',
                                     f'{100 * unclassified / total:.2f}\\%'],
                     ['POI 总计', f'{total:,}', f'{total / len(observations):.1f}', r'100.0\%'],
                     ['功能混合指数（均值）', '—', f"{mean(float(row['poi_mix_index']) for row in observations):.3f}", '—']])

    intermediate = ARCHIVE / 'intermediate'
    scale_rows = [
        ['交通分区', f"{len(csv_rows(intermediate / '01_zone_base_and_governance_features.csv'))} 个",
         '定义 ST-GNN 图节点和 WMA 服务需求单元'],
        ['既有公共充电站', f"{len(csv_rows(intermediate / '02_existing_stations.csv'))} 个", '描述样本中的既有供给网络'],
        ['模型生成候选点', f"{len(csv_rows(intermediate / '08_candidate_sites_and_constraints.csv'))} 个", '构成站点组合搜索空间'],
        ['帕累托方案', f"{summaries['phase_fusion']['front']} 组", '方案排名表的导出上限'],
        ['推荐站点', f'{len(selected)} 个', '构成最终平衡推荐方案'],
    ]

    for chapter, name, rows, source in (
        ('urbanev-stwma-system', 'main-case-native', native, '主案例 planning/summary.json'),
        ('urbanev-stwma-system', 'main-case-common', common, '主案例 planning/summary.json'),
        ('location-optimization', 'recommended-sites', recommendations, '主案例 phase_fusion/recommended_sites.csv'),
        ('urbanev-stwma-system', 'siting-comparison', spatial_rows, '空间对照 comparison-summary.json'),
        ('urbanev-stwma-system', 'policy-scenarios', policy, '完整系统归档 policy_scenario_analysis.csv'),
        ('urbanev-stwma-system', 'phased-construction', batches, '主案例 phase_fusion/recommended_sites.csv'),
        ('phase-wma', 'phase-wma', phase_rows, '同小时 WMA 与直接融合实验 pooled_metrics.csv；无图融合由 predictions.npz 和 validation_grid.csv 复算'),
        ('urbanev-stwma-system', 'poi-collection-summary', poi_rows, '完整系统归档 08b_amap_poi_features.csv'),
        ('urbanev-stwma-system', 'urbanev-key-scale', scale_rows, '完整系统 intermediate CSV 与新版主案例 planning/summary.json'),
    ):
        path = stage / f'chapters/{chapter}.tex'
        found = False

        def replace(match):
            nonlocal found
            table = match[0]
            if rf'\label{{tab:{name}}}' not in table:
                return table
            before, data = table.split('\\midrule\n', 1)
            _, after = data.split('\\bottomrule', 1)
            found = True
            body = ''.join('\\midrule\n' if row == [r'\midrule'] else ' & '.join(map(str, row)) + ' \\\\\n'
                           for row in rows)
            return before + '\\midrule\n' + body + '\\bottomrule' + after

        write(path, FLOAT.sub(replace, read(path)))
        if not found:
            raise ValueError(f'Missing table: {name}')
        origins[f'tab:{name}'] = source


def inventory(stage, output, origins):
    entries = []
    labels = set()
    for relative in dict.fromkeys(sources(stage)):
        text = read(stage / relative)
        for match in FLOAT.finditer(text):
            kind, body = match[1], match[0]
            label = LABEL.search(body)
            key = label[1] if label else f'{relative.stem}-{kind}-{len(entries) + 1}'
            if key in labels:
                raise ValueError(f'Duplicate figure or table label: {key}')
            labels.add(key)
            assets = {Path(item) for item in GRAPHIC.findall(body)}
            for item in INCLUDE.findall(body):
                for dependency in sources(stage, Path(item).with_suffix('.tex')):
                    assets.add(dependency)
                    assets.update(Path(graphic) for graphic in GRAPHIC.findall(read(stage / dependency)))
            evidence = {origins[item] for item in [key, relative, *assets] if item in origins}
            filename = re.sub(r'[^a-zA-Z0-9_-]', '_', key) + '.tex'
            artifact = Path('items') / filename
            write(output / artifact, body + '\n')
            entries.append({'label': key, 'kind': kind, 'manuscript': relative.as_posix(),
                            'source': sorted(evidence) or ['正式主稿'],
                            'file': artifact.as_posix(), 'assets': sorted(p.as_posix() for p in assets)})
    return entries


def main(output, *, rebuild_from_archives=False):
    output.mkdir(parents=True, exist_ok=True)
    scratch = output.parent / 'render-build'
    scratch.mkdir()
    stage = scratch / 'thesis'
    shutil.copytree(MANUSCRIPT, stage, ignore=shutil.ignore_patterns('.build'))
    adopted = {}
    for relative in dict.fromkeys(sources(stage)):
        for match in FLOAT.finditer(read(stage / relative)):
            marker = re.search(r'^% Workbench adoption: ([0-9a-f-]{36}); source run: ([0-9a-f-]{36}); preview: ([0-9a-f-]{36})$', match[0], re.M)
            label = LABEL.search(match[0])
            if marker and label:
                adopted.setdefault(relative, {})[label[1]] = (match[0], marker[1], marker[2])
    origins = {}
    if rebuild_from_archives:
        origins = regenerate(stage, scratch)
        rebuild_tables(stage, origins)

    for relative, items in adopted.items():
        for label, (_, adoption, evidence) in items.items():
            origin = f'主稿纳入任务 {adoption}，已验收实验 {evidence}'
            origins[label] = origin
            if relative in origins:
                origins[relative] = origin
        if rebuild_from_archives:
            def preserve(match):
                label = LABEL.search(match[0])
                return items[label[1]][0] if label and label[1] in items else match[0]
            write(stage / relative, FLOAT.sub(preserve, read(stage / relative)))

    run('powershell.exe', '-NoProfile', '-NonInteractive', '-File',
        PROJECT / 'scripts/thesis/build-thesis.ps1',
        '-ManuscriptDirectory', stage, '-OutputPdf', output / 'thesis.pdf', timeout=600)
    (output / 'items').mkdir()
    entries = inventory(stage, output, origins)
    write(output / 'thesis-chart-catalog.json', json.dumps(entries, ensure_ascii=False, indent=2) + '\n')
    with ZipFile(output / 'thesis-figures-and-tables.zip', 'w', compression=ZIP_DEFLATED) as pack:
        for path in sorted(output.rglob('*.tex')):
            pack.write(path, path.relative_to(output).as_posix())
        for relative in sorted({item for entry in entries for item in entry['assets']}):
            pack.write(stage / relative, relative)
        pack.write(output / 'thesis-chart-catalog.json', 'thesis-chart-catalog.json')
    for kind in ('figure', 'table'):
        print(kind, sum(entry['kind'] == kind for entry in entries))


def compile_thesis(stage, *, strict=False):
    args = ['xelatex', '-no-shell-escape', '-interaction=nonstopmode', '-halt-on-error', '-jobname=thesis', 'main.tex']
    run(*args, cwd=stage)
    for _ in range(2):
        bbl = stage / 'thesis.bbl'
        previous = bbl.read_bytes() if bbl.exists() else None
        run('biber', 'thesis', cwd=stage)
        # BibLaTeX 3.19 uses the .bbl checksum to tell if Biber reran.
        # A successful, byte-identical rerun needs a non-rendered marker.
        if previous == bbl.read_bytes():
            with bbl.open('ab') as stream:
                stream.write(b'\n% Biber rerun completed.\n')
        run(*args, cwd=stage)
        run(*args, cwd=stage)
        log = read(stage / 'thesis.log')
        if 'Please (re)run Biber' not in log:
            break
    if ('Please (re)run Biber' in log or 'There were undefined references' in log
            or re.search(r'(?:Citation|Reference) .* undefined', log)):
        if strict:
            raise ValueError('论文编译仍存在未解析的引用，请检查编译日志')
        print('LaTeX reported unresolved references. See render-build/thesis/thesis.log.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--rebuild-from-archives', action='store_true',
                        help='Regenerate experimental figures and tables in an isolated draft.')
    args = parser.parse_args()
    main(args.output.resolve(), rebuild_from_archives=args.rebuild_from_archives)
