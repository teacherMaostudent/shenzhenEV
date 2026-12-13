"""Read-only manuscript impact checklist for a verified delivery preview."""
import hashlib
import re
from decimal import Decimal


# Evidence dependencies without a direct \ref to the delivered figure/table.
INDIRECT = {
    'fig:urbanev-forecast-cycle': (
        ('main.tex', '三月首周', '摘要：预测周、实测边界和选址输入'),
    ),
    'tab:recommended-sites': (
        ('main.tex', '平衡方案推荐', '摘要：推荐站数、桩数和方案取舍'),
        ('chapters/conclusion.tex', '平衡方案推荐', '结论：推荐方案及管理建议'),
        ('chapters/location-optimization.tex', '各期 4 站', '分阶段建设：分批数量及核查顺序'),
    ),
    'tab:siting-comparison': (
        ('chapters/urbanev-stwma-system.tex', '主覆盖半径为', '方法：测试周、半径、点位数和种子'),
        ('chapters/urbanev-stwma-system.tex', '依据导出的站点编号', '结果：空间指标复核及解释'),
    ),
}


def table_rows(text):
    body = re.search(r'\\midrule\s*(.*?)\\bottomrule', text, re.S)
    if not body:
        raise ValueError('无法定位表格数据行')
    lines = (line.strip() for line in body[1].splitlines())
    return [tuple(cell.strip() for cell in line[:-2].split('&'))
            for line in lines if line.endswith(chr(92) * 2)]


def site_rows(text):
    rows = table_rows(text)
    if not rows or any(len(r) != 5 or not re.fullmatch(r'C\d+', r[0]) for r in rows):
        raise ValueError('站点表结构不匹配')
    sites = {site: (int(zone), int(piles), source, phase) for site, zone, piles, source, phase in rows}
    if len(sites) != len(rows):
        raise ValueError('站点编号重复')
    return sites


def curve(text):
    ticks = re.search(r'xticklabels\s*=\s*\{([^{}]+)\}', text)
    points = re.findall(r'\(\s*(\d+)\s*,\s*(\d+(?:\.\d+)?)\s*\)', text)
    if not ticks or [int(i) for i, _ in points] != list(range(168)):
        raise ValueError('缺少完整的 168 个图上坐标或预测日期')
    return re.sub(r'\s+', '', ticks[1]), [Decimal(v) for _, v in points]


def spatial_rows(text):
    radius = re.search(r'(?:覆盖半径\s*)?(\d+(?:\.\d+)?)\s*km(?:\s*半径|[。])', text)
    rows = table_rows(text)
    if not radius or len(rows) != 3 or any(len(r) != 4 for r in rows):
        raise ValueError('缺少可核对的覆盖半径或方法行')
    methods = {re.sub(r'（.*?）$', '', row[0]): row for row in rows}
    if len(methods) != len(rows):
        raise ValueError('方法重复')
    return Decimal(radius[1]), methods


def compare(label, current, proposed):
    rows = []

    def row(name, before, after):
        rows.append({'name': name, 'before': str(before), 'after': str(after), 'changed': before != after})

    if label == 'tab:recommended-sites':
        old, new = map(site_rows, (current, proposed))
        row('推荐站点数（站）', len(old), len(new))
        row('推荐充电桩数（桩）', sum(r[1] for r in old.values()), sum(r[1] for r in new.values()))
        for site in sorted(old.keys() | new.keys()):
            if old.get(site) != new.get(site):
                def describe(values):
                    return '未入选' if values is None else f'分区 {values[0]} · {values[1]} 桩 · {values[2]} · {values[3]}'
                row(site, describe(old.get(site)), describe(new.get(site)))
        if old.keys() == new.keys() and list(old) != list(new):
            row('站点表顺序', ' → '.join(old), ' → '.join(new))
        return '表内站数、桩数、站点配置和顺序可核对；候选集、预算、模型口径与方案排名需另行核对。', rows, True
    if label == 'fig:urbanev-forecast-cycle':
        (old_days, old), (new_days, new) = map(curve, (current, proposed))
        row('图示预测日期（月/日）', old_days, new_days)
        if old_days != new_days:
            return '预测日期不同，不逐小时比较，也不据此判断预测改善。请复核预测周和下游选址输入。', rows, False
        row('图上预测合计（千 kWh，按图示精度）', sum(old), sum(new))
        row('图上预测峰值（千 kWh）', max(old), max(new))
        changed_hours = sum(a != b for a, b in zip(old, new))
        if changed_hours:
            row('逐小时曲线（发生变化的小时数）', '0', str(changed_hours))
        return '按图上月/日和数值比较，不代表预测准确性。年份、数据版本、MAE 和峰值 MAE 需独立核对。', rows, True
    (old_radius, old), (new_radius, new) = map(spatial_rows, (current, proposed))
    row('覆盖半径（km）', old_radius, new_radius)
    if old_radius != new_radius or old.keys() != new.keys():
        return '覆盖半径或方法不同，不并排比较指标。请先核对实验设置。', rows, False
    for method in old:
        row(f'{method} · 表中方法说明', old[method][0], new[method][0])
        for i, title in enumerate(('需求覆盖率（%）', '全域距离（km）', '已覆盖距离（km）'), 1):
            row(f'{method} · {title}', old[method][i], new[method][i])
    return '以下为表中显示值，不自动判定方法优劣；测试周、点位数和随机种子需另行核对。', rows, True


def locations(root, label, rows, comparable):
    changed = any(row['changed'] for row in rows)
    changed_counts = {row['name']: row['before'] for row in rows if row['changed']}
    candidates = {
        'main.tex',
        *(file.relative_to(root).as_posix() for file in (root / 'chapters').glob('*.tex')),
    }
    results = {}
    for relative in sorted(candidates):
        path = root / relative
        if not path.is_file():
            continue
        for line_no, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
            if line.lstrip().startswith('%'):
                continue
            direct = re.search(r'\\(?:ref|autoref|cref|Cref)\{' + re.escape(label) + r'\}', line)
            hints = [hint for file, needle, hint in INDIRECT[label] if file == relative and needle in line]
            if direct or hints:
                key = (relative, line_no)
                action = '需复核'
                if comparable and changed and label == 'tab:recommended-sites' and '平衡方案推荐' in line:
                    action = '优先核对'
                    count_checks = (('推荐站点数（站）', r'(?:个\s*站点|站)'),
                                    ('推荐充电桩数（桩）', r'(?:个\s*)?桩'))
                    for name, unit in count_checks:
                        if name in changed_counts and re.search(r'(?<!\d)' + re.escape(changed_counts[name]) + r'\s*' + unit, line):
                            action = '纳入时须更新旧数值'
                            break
                results[key] = {'path': relative, 'line': line_no, 'action': action,
                                'reason': '；'.join(hints) if hints else '正文直接引用本图表',
                                'excerpt': line.strip()[:230]}
    return list(results.values())


def build_impact(root, manuscript, label, baseline_bytes, proposed, float_re, label_re):
    matches = [m[0] for m in float_re.finditer(baseline_bytes.decode('utf-8')) if label in label_re.findall(m[0])]
    try:
        if len(matches) != 1:
            raise ValueError('无法定位现稿的唯一图表标签')
        note, rows, comparable = compare(label, matches[0], proposed)
    except (ValueError, ArithmeticError) as error:
        note, rows, comparable = f'无法提取可比较的现稿数值：{error}。请人工复核。', [], False
    changed = any(row['changed'] for row in rows)
    status = ('不可直接比较' if not comparable else '发现图表证据变化' if changed else '所检查的图表数值未变')
    return {
        'label': label, 'status': status, 'note': note, 'rows': rows,
        'baseline': {'path': manuscript, 'sha256': hashlib.sha256(baseline_bytes).hexdigest()},
        'locations': locations(root, label, rows, comparable),
        'scope': '清单以生成预览时的正式主稿为基线，候选值来自已验收归档生成的图表。未列出的段落不代表不受影响；本次纳入只替换图表，不修改正文。',
    }
