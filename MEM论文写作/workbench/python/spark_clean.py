"""Scan UrbanEV demand data for missing/anomalous cells and repair them with Spark SQL.

Rules follow the thesis (chapters/data-processing.tex):
  * short gaps: mean of the two neighbours;
  * otherwise: median of the same zone at the same hour and weekday/weekend type;
  * robust MAD z-score above the threshold: clip to the zone's low/high quantiles.

The input directory is never modified. Cleaned files are written to a new
directory together with a machine-readable report and a cell-level change log.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import shutil
import sys
from pathlib import Path

FILES = ('charge_1hour/volume.csv', 'adj.csv', 'distance.csv')
AUX = ('zone-information.csv', 'station_information.csv')
ZONE = '20220901-20230228_zone-cleaned-aggregated'


def resolve_source(root: Path) -> Path:
    if all((root / name).is_file() for name in FILES):
        return root
    candidate = root / ZONE
    return candidate if (candidate / FILES[0]).is_file() else root


def sha256(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def read_csv(path: Path) -> tuple[list[str], list[list[str]]]:
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.reader(stream, strict=True)
        header = next(reader)
        rows = [row for row in reader if row]
    return header, rows


def is_blank(value: str) -> bool:
    return not value.strip() or value.strip().lower() in {'nan', 'na', 'null', 'none'}


def number(value: str) -> float | None:
    text = value.strip()
    if not text:
        return None
    try:
        result = float(text)
    except ValueError:
        return None
    return result if math.isfinite(result) else None


def outlier_scan(rows: list[list[str]], zones: list[str], z_threshold: float) -> dict:
    """Robust MAD z-score scan, mirroring the Spark cleaning rule (per zone)."""
    values: dict[str, list[float]] = {zone: [] for zone in zones}
    for row in rows:
        if len(row) != len(zones) + 1:
            continue
        for index, zone in enumerate(zones):
            parsed = number(row[1 + index])
            if parsed is not None and parsed >= 0:
                values[zone].append(parsed)
    total = 0
    flagged: dict[str, int] = {}
    for zone, series in values.items():
        if len(series) < 10:
            continue
        ordered = sorted(series)
        median = ordered[len(ordered) // 2] if len(ordered) % 2 else (ordered[len(ordered) // 2 - 1] + ordered[len(ordered) // 2]) / 2
        deviations = sorted(abs(value - median) for value in series)
        mad = deviations[len(deviations) // 2] if len(deviations) % 2 else (deviations[len(deviations) // 2 - 1] + deviations[len(deviations) // 2]) / 2
        if mad <= 1e-9:
            continue
        hits = sum(1 for value in series if abs(value - median) / (1.4826 * mad) > z_threshold)
        if hits:
            flagged[zone] = hits
            total += hits
    top = sorted(flagged.items(), key=lambda item: item[1], reverse=True)[:20]
    return {'outliers': total, 'zones': len(flagged), 'top_zones': [{'zone': zone, 'count': count} for zone, count in top]}


def scan(root: Path, z_threshold: float = 3.5) -> dict:
    """Read-only anomaly scan; runs without Spark."""
    source = resolve_source(root)
    report = {
        'action': 'scan',
        'source': str(source.resolve()),
        'files': [],
        'errors': [],
        'warnings': [],
    }
    for name in FILES:
        path = source / name
        item = {'path': name, 'exists': path.is_file(), 'rows': 0, 'columns': 0,
                'missing': 0, 'invalid': 0, 'negative': 0}
        report['files'].append(item)
        if not path.is_file():
            report['errors'].append(f'{name}：文件不存在')
            continue
        try:
            header, rows = read_csv(path)
            values = header[1:] if name == FILES[0] else header
            item['columns'] = len(values)
            item['rows'] = len(rows)
            if name == FILES[0] and (not header or header[0] != 'time'):
                report['errors'].append(f'{name}：第一列应为 time')
            if item['columns'] != len(set(values)):
                report['errors'].append(f'{name}：分区列重复')
            previous = None
            gaps = 0
            for row in rows:
                if len(row) != len(header):
                    item['invalid'] += 1
                    continue
                if name == FILES[0]:
                    try:
                        from datetime import datetime, timedelta
                        stamp = datetime.fromisoformat(row[0])
                        if previous is not None and stamp - previous != timedelta(hours=1):
                            gaps += 1
                        previous = stamp
                    except ValueError:
                        item['invalid'] += 1
                for raw in row[1:] if name == FILES[0] else row:
                    if is_blank(raw):
                        item['missing'] += 1
                        continue
                    parsed = number(raw)
                    if parsed is None:
                        item['invalid'] += 1
                    elif parsed < 0:
                        item['negative'] += 1
                        item['invalid'] += 1
            if name == FILES[0]:
                item['time_gaps'] = gaps
                if gaps:
                    report['warnings'].append(f'{name}：{gaps} 个时间间隔不是 1 小时')
                outliers = outlier_scan(rows, values, z_threshold)
                item['outliers'] = outliers['outliers']
                report['outliers'] = outliers
                if outliers['outliers']:
                    report['warnings'].append(
                        f'{name}：{outliers["outliers"]} 个观测的稳健 z 分数超过 {z_threshold}'
                        f'（涉及 {outliers["zones"]} 个分区）')
            if name != FILES[0] and item['rows'] != item['columns']:
                report['errors'].append(f'{name}：矩阵不是方阵')
            if item['missing'] or item['invalid']:
                report['errors'].append(
                    f'{name}：缺失 {item["missing"]} 项，异常 {item["invalid"]} 项'
                    + (f'（其中负数 {item["negative"]} 项）' if item['negative'] else ''))
        except (OSError, UnicodeError, csv.Error, StopIteration):
            report['errors'].append(f'{name}：文件不可读或 CSV 格式不正确')
    for name in AUX:
        report['files'].append({'path': name, 'exists': (source / name).is_file(), 'optional': True})
    report['clean_required'] = any(item.get('missing') or item.get('invalid') for item in report['files']) \
        or bool(report.get('outliers', {}).get('outliers'))
    report['summary'] = {
        'rows': next((item['rows'] for item in report['files'] if item['path'] == FILES[0]), 0),
        'zones': next((item['columns'] for item in report['files'] if item['path'] == FILES[0]), 0),
        'missing': sum(item.get('missing', 0) for item in report['files']),
        'invalid': sum(item.get('invalid', 0) for item in report['files']),
        'outliers': report.get('outliers', {}).get('outliers', 0),
    }
    return report


def format_number(value: float) -> str:
    text = repr(float(value))
    return text[:-2] if text.endswith('.0') else text


def spark_session():
    from pyspark.sql import SparkSession

    # Spark workers are separate processes; make them reuse this interpreter.
    os.environ['PYSPARK_PYTHON'] = sys.executable
    os.environ['PYSPARK_DRIVER_PYTHON'] = sys.executable
    spark = (SparkSession.builder.appName('urban-ev-cleaning').master('local[*]')
             .config('spark.ui.enabled', 'false')
             .config('spark.sql.session.timeZone', 'Asia/Shanghai')
             .config('spark.sql.shuffle.partitions', '8')
             .config('spark.pyspark.python', sys.executable)
             .config('spark.pyspark.driver.python', sys.executable)
             .getOrCreate())
    spark.sparkContext.setLogLevel('ERROR')
    return spark


def clean(root: Path, out: Path, z_threshold: float, lower: float, upper: float) -> dict:
    from pyspark.sql import functions as F
    from pyspark.sql.window import Window

    if not 0 < lower < upper < 1:
        raise SystemExit('分位参数须满足 0 < 下分位 < 上分位 < 1')
    if z_threshold <= 0:
        raise SystemExit('异常阈值须大于 0')
    source = resolve_source(root).resolve()
    if not (source / FILES[0]).is_file():
        raise SystemExit('缺少 charge_1hour/volume.csv，无法清洗')
    before = scan(root, z_threshold)

    out.mkdir(parents=True, exist_ok=True)
    header, rows = read_csv(source / FILES[0])
    if not header or header[0] != 'time':
        raise SystemExit('volume.csv 第一列应为 time')
    zones = header[1:]
    for zone in zones:
        if not zone.strip():
            raise SystemExit('volume.csv 存在空分区列名')
    if len(set(zones)) != len(zones):
        raise SystemExit('volume.csv 分区列重复')

    spark = spark_session()
    work = out.resolve()
    try:
        # Spark reads the CSV itself (all-null detection off so blanks stay visible),
        # then a single long-format table is built with pure SQL.
        raw = (spark.read.option('header', 'true').option('inferSchema', 'false')
               .option('encoding', 'UTF-8')
               .option('nullValue', '__urban_ev_absent__')
               .csv(str(source / FILES[0])))
        columns = {name.strip().strip('﻿'): name for name in raw.columns}
        time_column = columns.get('time')
        if time_column is None:
            raise SystemExit('volume.csv 第一列应为 time')
        stack = ', '.join(f"'{name.strip().replace(chr(39), chr(39) * 2)}', `{name}`"
                          for name in raw.columns if name != time_column)
        long = raw.selectExpr(f'`{time_column}` as time', f'stack({len(zones)}, {stack}) as (zone, raw)')
        long = (long.withColumn('ts', F.to_timestamp('time'))
                .withColumn('parsed', F.expr('try_cast(raw as double)'))
                .withColumn('raw_ok', (F.trim('raw') != '') & F.col('parsed').isNotNull()
                            & (F.col('parsed') >= 0) & ~F.isnan('parsed'))
                .withColumn('value', F.when(F.col('raw_ok'), F.col('parsed'))))

        zone_order = Window.partitionBy('zone').orderBy('ts')
        long = (long.withColumn('prev', F.lag('value').over(zone_order))
                .withColumn('next', F.lead('value').over(zone_order))
                .withColumn('hour_type', F.concat_ws('-', F.hour('ts'),
                            F.when(F.dayofweek('ts').isin(1, 7), 1).otherwise(0))))
        same_hour = Window.partitionBy('zone', 'hour_type')
        long = (long.withColumn('hour_median', F.percentile_approx('value', 0.5, 10000).over(same_hour))
                .withColumn('zone_median', F.percentile_approx('value', 0.5, 10000).over(Window.partitionBy('zone')))
                .withColumn('filled', F.coalesce(
                    F.col('value'),
                    F.when(F.col('prev').isNotNull() & F.col('next').isNotNull(),
                           (F.col('prev') + F.col('next')) / 2),
                    F.col('hour_median'), F.col('zone_median'), F.lit(0.0))))

        filled = long.select('time', 'zone', 'raw', 'parsed', 'raw_ok', 'value', 'filled')
        zones_window = Window.partitionBy('zone')
        stats = (filled
                 .withColumn('median', F.percentile_approx('filled', 0.5, 10000).over(zones_window))
                 .withColumn('mad', F.percentile_approx(F.abs(F.col('filled') - F.col('median')), 0.5, 10000)
                             .over(zones_window))
                 .withColumn('low', F.percentile_approx('filled', lower, 10000).over(zones_window))
                 .withColumn('high', F.percentile_approx('filled', upper, 10000).over(zones_window)))
        stats = stats.withColumn('robust_z', F.when(
            F.col('mad') > 1e-9,
            F.abs(F.col('filled') - F.col('median')) / (F.lit(1.4826) * F.col('mad'))))
        stats = stats.withColumn('final', F.when(
            F.col('robust_z') > z_threshold,
            F.least(F.greatest(F.col('filled'), F.col('low')), F.col('high'))
        ).otherwise(F.col('filled')))
        stats = stats.withColumn(
            'reason',
            F.when(F.col('value').isNull() & F.col('filled').isNotNull(), F.lit('MISSING'))
            .when(F.col('value').isNotNull() & (F.abs(F.col('final') - F.col('value')) > 1e-9), F.lit('OUTLIER')))
        stats.cache()

        counts = stats.agg(
            F.sum(F.when(F.col('reason') == 'MISSING', 1).otherwise(0)).alias('missing_filled'),
            F.sum(F.when(F.col('reason') == 'OUTLIER', 1).otherwise(0)).alias('outliers_clipped'),
            F.sum(F.when(F.col('robust_z') > z_threshold, 1).otherwise(0)).alias('outliers_flagged'),
            F.sum(F.when(~F.col('raw_ok') & (F.trim('raw') != '') & F.col('parsed').isNotNull(), 1)
                  .otherwise(0)).alias('negative_inputs'),
            F.sum(F.when(~F.col('raw_ok') & (F.trim('raw') != '') & F.col('parsed').isNull(), 1)
                  .otherwise(0)).alias('unparsable_inputs'),
            F.count('*').alias('cells'),
            F.countDistinct('zone').alias('zones'),
        ).collect()[0].asDict()

        per_zone = (stats.filter(F.col('reason').isNotNull())
                    .groupBy('zone').agg(F.count('*').alias('changed'))
                    .orderBy(F.desc('changed')).limit(20).collect())
        top_zones = [{'zone': record['zone'], 'changed': record['changed']} for record in per_zone]

        # Apply only the changed cells to the original text, so untouched values
        # keep their exact byte representation.
        index = {row[0]: row for row in rows}
        changes: list[tuple[str, str, str, str, str]] = []
        for record in stats.filter(F.col('reason').isNotNull()).select('time', 'zone', 'raw', 'final', 'reason') \
                .toLocalIterator():
            row_map = index.get(record['time'])
            if row_map is None:
                continue
            column = 1 + zones.index(record['zone'])
            current = row_map[column]
            updated = format_number(record['final'])
            if current != updated:
                changes.append((record['time'], record['zone'], current, updated, record['reason']))
                row_map[column] = updated

        volume = out / FILES[0]
        volume.parent.mkdir(parents=True, exist_ok=True)
        with volume.open('w', encoding='utf-8', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(header)
            writer.writerows(rows)
        for name in FILES[1:] + AUX:
            origin = source / name
            if origin.is_file():
                (out / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(origin, out / name)
        with (out / 'cleaning-changes.csv').open('w', encoding='utf-8', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(['time', 'zone', 'before', 'after', 'reason'])
            writer.writerows(changes)

        report = {
            'action': 'clean',
            'source': str(source.resolve()),
            'output': str(out.resolve()),
            'engine': 'Spark SQL',
            'rules': {
                'short_gap': '相邻两个观测的均值',
                'long_gap': '同一分区、同一小时类型的历史中位数',
                'fallback': '同一分区中位数，最后退化为 0',
                'outlier': f'稳健 z 分数（1.4826 x MAD）超过 {z_threshold} 时截尾',
                'clip': f'截尾至分区 P{lower * 100:g}–P{upper * 100:g} 分位',
            },
            'parameters': {'z_threshold': z_threshold, 'lower_quantile': lower, 'upper_quantile': upper},
            'before': before['summary'],
            'repair': {
                'cells': counts['cells'],
                'missing_filled': int(counts['missing_filled'] or 0),
                'outliers_flagged': int(counts['outliers_flagged'] or 0),
                'outliers_clipped': int(counts['outliers_clipped'] or 0),
                'unparsable_inputs': int(counts['unparsable_inputs'] or 0),
                'negative_inputs': int(counts['negative_inputs'] or 0),
                'changed_cells': len(changes),
                'changed_zones': len({change[1] for change in changes}),
                'top_zones': top_zones,
            },
            'outputs': [FILES[0], FILES[1], FILES[2]] +
                       [name for name in AUX if (out / name).is_file()] +
                       ['cleaning-changes.csv'],
            'errors': [],
        }
        if report['repair']['unparsable_inputs']:
            report['errors'].append(f"有 {report['repair']['unparsable_inputs']} 个单元格无法解析为数值，已按缺失处理")
        if report['repair']['negative_inputs']:
            report['errors'].append(f"有 {report['repair']['negative_inputs']} 个负数观测，已按缺失处理")
        for name in FILES:
            path = out / name
            report.setdefault('files', []).append(
                {'path': name, 'sha256': sha256(path), 'bytes': path.stat().st_size})
        (out / 'cleaning-report.json').write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        stats.unpersist()
        return report
    finally:
        spark.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('scan', 'clean'))
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--out', type=Path, help='扫描报告目录；清洗时必填')
    parser.add_argument('--z-threshold', type=float, default=3.5)
    parser.add_argument('--lower-quantile', type=float, default=0.01)
    parser.add_argument('--upper-quantile', type=float, default=0.99)
    args = parser.parse_args()
    if args.action == 'scan':
        result = scan(args.root, args.z_threshold)
        if args.out:
            args.out.mkdir(parents=True, exist_ok=True)
            (args.out / 'scan-report.json').write_text(
                json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    else:
        if args.out is None:
            parser.error('clean 需要 --out')
        result = clean(args.root, args.out, args.z_threshold, args.lower_quantile, args.upper_quantile)
    print(json.dumps(result.get('summary') or result.get('repair'), ensure_ascii=False))
    if result.get('errors') and args.action == 'scan' and not result.get('clean_required'):
        sys.exit(1)


if __name__ == '__main__':
    main()
