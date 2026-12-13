"""Import historical hourly volume or experiment manifests into the workbench DB."""
import argparse
import csv
from datetime import datetime
from decimal import Decimal
import getpass
import hashlib
import json
import os
from pathlib import Path

import pymysql


def digest(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def import_volume(cur, path):
    sha = digest(path)
    if cur.execute('SELECT id FROM wb_dataset WHERE sha256=%s', (sha,)):
        print('Dataset already imported')
        return
    cur.execute('INSERT INTO wb_dataset(label,sha256) VALUES(%s,%s)', (path.parent.parent.name, sha))
    dataset = cur.lastrowid
    with path.open(encoding='utf-8-sig', newline='') as source:
        entries = csv.reader(source)
        header = next(entries)
        if header[0] != 'time' or len(header) < 2:
            raise ValueError('Expected UrbanEV wide-format volume.csv with a time column')
        zones = [int(value) for value in header[1:]]
        if len(set(zones)) != len(zones) or min(zones) < 0:
            raise ValueError('Invalid zone identifiers')
        batch = []
        count = 0
        for row in entries:
            if len(row) != len(header):
                raise ValueError(f'Column count at CSV line {entries.line_num}')
            observed = datetime.fromisoformat(row[0])
            if observed.tzinfo is not None:
                raise ValueError('Expected local timestamps without an offset')
            for zone, value in zip(zones, row[1:]):
                kwh = None if value.strip().lower() in ('', 'nan', 'na') else Decimal(value)
                if kwh is not None and (not kwh.is_finite() or kwh < 0):
                    raise ValueError(f'Invalid energy at CSV line {entries.line_num}')
                batch.append((dataset, observed, zone, kwh))
            if len(batch) >= 3000:
                cur.executemany('INSERT INTO wb_zone_charge_hour VALUES(%s,%s,%s,%s)', batch)
                count += len(batch)
                batch.clear()
        if batch:
            cur.executemany('INSERT INTO wb_zone_charge_hour VALUES(%s,%s,%s,%s)', batch)
            count += len(batch)
        if count == 0 or digest(path) != sha:
            raise ValueError('Empty or changed CSV; rolling back')
        print(f'Prepared {count} hourly observations')


def import_manifests(cur, root):
    count = 0
    for path in sorted(root.rglob('manifest.json')):
        relative = path.relative_to(root)
        if relative.parts[0] == 'workbench' or path.is_symlink() or not path.resolve().is_relative_to(root):
            continue
        raw = path.read_bytes()
        doc = json.loads(raw.decode('utf-8-sig'))
        sha = hashlib.sha256(raw).hexdigest()
        key, body = relative.as_posix(), json.dumps(doc, ensure_ascii=False, allow_nan=False)
        cur.execute('INSERT INTO wb_archive_run(relative_path,sha256,manifest) VALUES(%s,%s,%s) '
                    'ON DUPLICATE KEY UPDATE sha256=%s,manifest=%s', (key, sha, body, sha, body))
        count += 1
    print(f'Prepared {count} archived experiment manifests')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--volume', type=Path)
    parser.add_argument('--experiments', type=Path)
    args = parser.parse_args()
    if args.volume is None and args.experiments is None:
        parser.error('Specify --volume or --experiments')
    connection = pymysql.connect(host='127.0.0.1', port=int(os.getenv('WORKBENCH_DB_PORT', '3306')),
        user=os.getenv('WORKBENCH_DB_USER', 'root'), password=os.getenv('WORKBENCH_DB_PASSWORD') or getpass.getpass('Local MySQL password: '),
        database=os.getenv('WORKBENCH_DB_NAME', 'mem_workbench'), charset='utf8mb4', autocommit=False)
    with connection:
        with connection.cursor() as cur:
            if args.volume is not None:
                import_volume(cur, args.volume)
            if args.experiments is not None:
                root = args.experiments.resolve(strict=True)
                if not root.is_dir():
                    raise ValueError('Expected an experiments directory')
                import_manifests(cur, root)
        connection.commit()
    print('History import committed')


if __name__ == '__main__':
    main()
