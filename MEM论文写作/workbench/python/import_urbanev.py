"""Import UrbanEV CSV records into MySQL and optionally train from the imported records."""
import argparse
import csv
import getpass
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import pymysql

FILES = '''CREATE TABLE IF NOT EXISTS wb_urbanev_file (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    relative_path VARCHAR(255) NOT NULL,
    sha256 CHAR(64) NOT NULL,
    header JSON NOT NULL,
    audit JSON,
    UNIQUE(relative_path, sha256)
) ENGINE=InnoDB'''
ROWS = '''CREATE TABLE IF NOT EXISTS wb_urbanev_record (
    file_id BIGINT NOT NULL,
    record_number INT NOT NULL,
    fields JSON NOT NULL,
    PRIMARY KEY(file_id, record_number),
    FOREIGN KEY(file_id) REFERENCES wb_urbanev_file(id)
) ENGINE=InnoDB'''
ZONE = '20220901-20230228_zone-cleaned-aggregated'
TRAINING = ('charge_1hour/volume.csv', 'adj.csv', 'distance.csv')


def source_hash(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def import_file(connection, path, relative):
    digest = source_hash(path)
    with path.open(encoding='utf-8-sig', newline='') as stream, connection.cursor() as cursor:
        reader = csv.reader(stream, strict=True)
        header = next(reader)
        cursor.execute('SELECT id,audit FROM wb_urbanev_file WHERE relative_path=%s AND sha256=%s', (relative, digest))
        existing = cursor.fetchone()
        if existing and existing[1] is not None:
            return existing[0], digest, json.loads(existing[1])
        if existing:
            file_id = existing[0]
            cursor.execute('DELETE FROM wb_urbanev_record WHERE file_id=%s', (file_id,))
        else:
            cursor.execute('INSERT INTO wb_urbanev_file(relative_path,sha256,header) VALUES(%s,%s,%s)',
                           (relative, digest, json.dumps(header, ensure_ascii=False)))
            file_id = cursor.lastrowid
        audit = dict(rows=0, empty_cells=0, trimmed_cells=0, duplicate_times=0, backwards_times=0, time_gaps=0)
        previous = None
        interval = timedelta(minutes=5 if '/charge_5min/' in relative else 60)
        batch = []
        for line, fields in enumerate(reader, 1):
            if len(fields) != len(header):
                raise ValueError(f'{relative}, record {line}: expected {len(header)} fields, got {len(fields)}')
            cleaned = [value.strip() for value in fields]
            audit['rows'] += 1
            audit['empty_cells'] += cleaned.count('')
            audit['trimmed_cells'] += sum(a != b for a, b in zip(fields, cleaned))
            if header[0] == 'time':
                current = datetime.fromisoformat(cleaned[0])
                if previous is not None:
                    delta = current - previous
                    audit['duplicate_times'] += delta == timedelta(0)
                    audit['backwards_times'] += delta < timedelta(0)
                    audit['time_gaps'] += delta > interval
                previous = current
            batch.append((file_id, line, json.dumps(cleaned, ensure_ascii=False, separators=(',', ':'))))
            if len(batch) == 500:
                cursor.executemany('INSERT INTO wb_urbanev_record VALUES(%s,%s,%s)', batch)
                batch.clear()
        if batch:
            cursor.executemany('INSERT INTO wb_urbanev_record VALUES(%s,%s,%s)', batch)
        if source_hash(path) != digest:
            raise ValueError(f'{relative} changed during import')
        cursor.execute('SELECT COUNT(*) FROM wb_urbanev_record WHERE file_id=%s', (file_id,))
        if cursor.fetchone()[0] != audit['rows']:
            raise ValueError(f'{relative}: row count mismatch')
        cursor.execute('UPDATE wb_urbanev_file SET audit=%s WHERE id=%s', (json.dumps(audit), file_id))
        connection.commit()
        return file_id, digest, audit


def export_training(connection, root, destination, imported):
    for name in TRAINING:
        relative = f'{ZONE}/{name}'
        path = destination / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with connection.cursor(pymysql.cursors.SSCursor) as cursor, path.open('w', encoding='utf-8', newline='') as stream:
            file_id = imported[relative]['id']
            cursor.execute('SELECT header FROM wb_urbanev_file WHERE id=%s AND audit IS NOT NULL', (file_id,))
            writer = csv.writer(stream)
            writer.writerow(json.loads(cursor.fetchone()[0]))
            cursor.fetchall()
            cursor.execute('SELECT fields FROM wb_urbanev_record WHERE file_id=%s ORDER BY record_number', (file_id,))
            writer.writerows(json.loads(row[0]) for row in cursor)
        with (root / relative).open(encoding='utf-8-sig', newline='') as source, path.open(encoding='utf-8', newline='') as exported:
            for number, (original, loaded) in enumerate(zip(csv.reader(source), csv.reader(exported), strict=True), 1):
                if original != loaded:
                    raise ValueError(f'{relative}, row {number}: training input differs from source')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--train', action='store_true')
    parser.add_argument('--training-only', action='store_true', help='Process only the three graph-GRU inputs')
    parser.add_argument('--smoke', action='store_true')
    args = parser.parse_args()
    sources = sorted(args.root.glob('20220901-20230228_*/*.csv'))
    sources += sorted(args.root.glob('20220901-20230228_*/charge_*/*.csv'))
    if not sources or not all((args.root / ZONE / name).is_file() for name in TRAINING):
        parser.error('Expected the UrbanEV root containing both station and zone directories')
    training_paths = {args.root / ZONE / name for name in TRAINING}
    if args.training_only:
        sources = sorted(training_paths)
    else:
        sources.sort(key=lambda path: path not in training_paths)
    password = os.environ.pop('WORKBENCH_DB_PASSWORD', None) or getpass.getpass('Local MySQL password: ')
    args.out.mkdir(parents=True, exist_ok=False)
    imported = {}
    with pymysql.connect(host='127.0.0.1', port=int(os.getenv('WORKBENCH_DB_PORT', '3306')),
                         user=os.getenv('WORKBENCH_DB_USER', 'root'), password=password,
                         database=os.getenv('WORKBENCH_DB_NAME', 'mem_workbench'), charset='utf8mb4') as connection:
        with connection.cursor() as cursor:
            cursor.execute(FILES)
            cursor.execute(ROWS)
        for index, path in enumerate(sources, 1):
            relative = path.relative_to(args.root).as_posix()
            file_id, digest, audit = import_file(connection, path, relative)
            imported[relative] = dict(id=file_id, sha256=digest, **audit)
            if index <= 3 or index % 25 == 0 or index == len(sources):
                print(f'{index}/{len(sources)} files committed', flush=True)
            if args.train and index == len(TRAINING):
                with TemporaryDirectory() as temporary:
                    data = Path(temporary)
                    export_training(connection, args.root, data, imported)
                    (args.out / 'training-input.json').write_text(json.dumps({
                        'source': 'mysql', 'source_rows_equal': True, 'files': imported,
                        'export_sha256': {name: source_hash(data / name) for name in TRAINING},
                    }, indent=2), encoding='utf-8')
                    trainer = Path(__file__).resolve().parents[2] / 'scripts/forecasting/train_direct_fusion.py'
                    command = [sys.executable, '-I', '-X', 'utf8', str(trainer), '--data', str(data),
                               '--out', str(args.out / 'training')]
                    if args.smoke:
                        command.append('--smoke')
                    with (args.out / 'training.log').open('w', encoding='utf-8') as log:
                        training_status = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT).returncode
        (args.out / 'import-audit.json').write_text(json.dumps(imported, ensure_ascii=False, indent=2), encoding='utf-8')
        if args.train and training_status:
            raise SystemExit(training_status)


if __name__ == '__main__':
    main()
