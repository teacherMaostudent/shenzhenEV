"""Copy and audit the three hourly scenario inputs; never edit the source."""
import csv
from datetime import datetime, timedelta
import hashlib
import json
import math
from pathlib import Path
import shutil
import sys


FILES = ('charge_1hour/volume.csv', 'adj.csv', 'distance.csv')


def audit(source, snapshot):
    errors = []
    files = {}
    zones = []
    graph_order = None
    for name in FILES:
        entry = {'path': name, 'rows': 0, 'columns': 0, 'missing': 0, 'invalid': 0}
        files[name] = entry
        target = snapshot / name
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / name, target)
            with target.open('rb') as stream:
                entry['sha256'] = hashlib.file_digest(stream, 'sha256').hexdigest()
            with target.open(encoding='utf-8-sig', newline='') as stream:
                reader = csv.reader(stream, strict=True)
                header = next(reader)
                cols = header[1:] if name == FILES[0] else header
                entry['columns'] = len(cols)
                if not cols or any(not key.strip() for key in cols) or len(set(cols)) != len(cols):
                    errors.append(f'{name}：分区列为空或重复')
                if name == FILES[0]:
                    zones = cols
                    if header[0] != 'time':
                        errors.append(f'{name}：第一列应为 time')
                else:
                    if set(cols) != set(zones):
                        errors.append(f'{name}：矩阵分区与需求列不一致')
                    if graph_order is None:
                        graph_order = cols
                    elif cols != graph_order:
                        errors.append(f'{name}：与邻接矩阵列顺序不一致')
                previous = None
                for row in reader:
                    entry['rows'] += 1
                    if len(row) != len(header):
                        entry['invalid'] += 1
                        continue
                    if name == FILES[0]:
                        try:
                            stamp = datetime.fromisoformat(row[0])
                            if stamp.tzinfo or stamp.minute or stamp.second or stamp.microsecond:
                                raise ValueError('Expected a local timestamp on the hour')
                            if previous is None:
                                entry['start'] = row[0]
                            elif stamp - previous != timedelta(hours=1):
                                entry['invalid'] += 1
                            previous = stamp
                            entry['end'] = row[0]
                        except ValueError:
                            entry['invalid'] += 1
                    values = row[1:] if name == FILES[0] else row
                    for value in values:
                        if not value.strip():
                            entry['missing'] += 1
                            continue
                        try:
                            number = float(value)
                            if not math.isfinite(number) or number < 0:
                                entry['invalid'] += 1
                        except ValueError:
                            entry['invalid'] += 1
                if not entry['rows'] or (name != FILES[0] and entry['rows'] != len(cols)):
                    errors.append(f'{name}：无数据或矩阵不是方阵')
                if entry['missing'] or entry['invalid']:
                    errors.append(f'{name}：缺失 {entry["missing"]} 项，异常 {entry["invalid"]} 项')
        except (OSError, UnicodeError, csv.Error, StopIteration):
            errors.append(f'{name}：文件不存在、不可读或 CSV 格式不正确')
    fingerprint = None
    if not errors:
        fingerprint = hashlib.sha256(''.join(files[name]['sha256'] for name in FILES).encode('ascii')).hexdigest()
    return {'profile': 'hourly', 'valid': not errors, 'fingerprint': fingerprint, 'files': list(files.values()), 'errors': errors}


def fingerprint(report):
    report['valid'] = not report['errors']
    payload = ''.join(f"{item['path']}:{item['sha256']}\n" for item in report['files']) if report['valid'] else ''
    report['fingerprint'] = hashlib.sha256(payload.encode('utf-8')).hexdigest() if payload else None


def audited_file(root, name, required, report, *, header_only=False):
    path = root / name
    item = {'path': name, 'rows': 0, 'columns': 0, 'missing': 0, 'invalid': 0}
    report['files'].append(item)
    try:
        with path.open('rb') as stream:
            item['sha256'] = hashlib.file_digest(stream, 'sha256').hexdigest()
        with path.open(encoding='utf-8-sig', newline='') as stream:
            reader = csv.DictReader(stream, strict=True)
            item['columns'] = len(reader.fieldnames or [])
            if not required.issubset(reader.fieldnames or []):
                raise ValueError('Missing columns')
            if header_only:
                item['rows'] = None
                if next(reader, None) is None:
                    raise ValueError('Empty')
                return item, []
            rows = list(reader)
        item['rows'] = len(rows)
        if not rows or any(None in row or any(row.get(k) in ('', None) for k in required) for row in rows):
            raise ValueError('Missing values')
        return item, rows
    except (ValueError, OSError, csv.Error):
        report['errors'].append(f'{name}：文件不可读、为空或必需字段缺失')
        return item, []


def planning(src, out):
    report = audit(src, out)
    report.update(profile='planning', warnings=[])
    zones = set()
    if report['valid']:
        with (out / FILES[0]).open(encoding='utf-8-sig', newline='') as stream:
            zones = set(next(csv.reader(stream))[1:])
    for name, key in [('zone-information.csv', 'TAZID'), ('station_information.csv', 'station_id')]:
        try:
            shutil.copyfile(src / name, out / name)
        except OSError:
            report['errors'].append(f'{name}：无法复制到快照')
            continue
        item, rows = audited_file(out, name, {key, 'TAZID', 'longitude', 'latitude', 'charge_count'}, report)
        ids = [row[key] for row in rows]
        if len(ids) != len(set(ids)) or (key == 'TAZID' and zones and set(ids) != zones):
            report['errors'].append(f'{name}：编号重复或分区与小时需求不匹配')
        excluded = 0
        for row in rows:
            try:
                lon, lat, count = (float(row[k]) for k in ('longitude','latitude','charge_count'))
                if not all(math.isfinite(v) for v in (lon, lat, count)) or count < 0:
                    raise ValueError('Invalid coordinate or capacity')
                if not (113 <= lon <= 115 and 22 <= lat <= 23):
                    excluded += 1
            except ValueError:
                item['invalid'] += 1
        if item['invalid'] or (rows and excluded == len(rows)):
            report['errors'].append(f'{name}：存在非数值字段或没有可用深圳坐标')
        if excluded and excluded < len(rows):
            report['warnings'].append(f'{name}：{excluded} 条坐标超出深圳检查范围（包括零坐标）；后续按各算法自身规则处理')
    fingerprint(report)
    return report


def capacity(src):
    report = {'profile': 'capacity', 'sourcePath': str(src.resolve()), 'files': [], 'errors': [],
              'warnings': ['站点时间序列仅检查文件名、表头和是否有记录；不逐行核验。原始文件不复制，执行前重新比对清单和指纹。']}
    audited_file(src, 'station_information.csv', {'station_id','TAZID','charge_count','slow_count','fast_count'}, report)
    audited_file(src, 'pile_rated_power.csv', {'pile_id','station_id','pileType','power'}, report)
    stations = sorted((src / 'charge_5min').glob('*.csv'))
    if not stations:
        report['errors'].append('charge_5min：没有站点 CSV')
    for path in stations:
        if not path.stem.isascii() or not path.stem.isdecimal():
            report['errors'].append(f'{path.name}：文件名必须是数字站点编号')
        audited_file(src, path.relative_to(src).as_posix(), {'time','volume'}, report, header_only=True)
    fingerprint(report)
    return report


if __name__ == '__main__':
    src, out = (Path(arg) for arg in sys.argv[1:3])
    profile = sys.argv[3] if len(sys.argv) > 3 else 'hourly'
    result = {'hourly': lambda: audit(src, out), 'planning': lambda: planning(src, out),
              'capacity': lambda: capacity(src)}[profile]()
    (out / 'quality.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
