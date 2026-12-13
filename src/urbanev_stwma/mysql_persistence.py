from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence

import pymysql


MYSQL_DATETIME_PATTERN = re.compile(
    r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?$"
)

OFFICIAL_CORE_RELATIVE = {
    "20220901-20230228_zone-cleaned-aggregated/adj.csv",
    "20220901-20230228_zone-cleaned-aggregated/distance.csv",
    "20220901-20230228_zone-cleaned-aggregated/station_information.csv",
    "20220901-20230228_zone-cleaned-aggregated/zone-information.csv",
    "20220901-20230228_zone-cleaned-aggregated/charge_1hour/duration.csv",
    "20220901-20230228_zone-cleaned-aggregated/charge_1hour/e_price.csv",
    "20220901-20230228_zone-cleaned-aggregated/charge_1hour/occupancy.csv",
    "20220901-20230228_zone-cleaned-aggregated/charge_1hour/s_price.csv",
    "20220901-20230228_zone-cleaned-aggregated/charge_1hour/volume-11kw.csv",
    "20220901-20230228_zone-cleaned-aggregated/charge_1hour/volume.csv",
}


@dataclass(frozen=True)
class MySQLConfig:
    host: str = "127.0.0.1"
    port: int = 3306
    user: str = "root"
    password: str = ""
    database: str = "urbanev_stwma"
    charset: str = "utf8mb4"


@dataclass(frozen=True)
class CSVImportItem:
    stage: str
    path: Path
    root: Path

    @property
    def relative_path(self) -> str:
        try:
            return self.path.relative_to(self.root).as_posix()
        except ValueError:
            return self.path.name


def persist_csvs_to_mysql(
    mysql_config: MySQLConfig,
    raw_dir: Optional[str | Path],
    output_dir: str | Path,
    raw_scope: str = "official",
    batch_size: int = 1000,
    sample_rows: int = 200,
    max_wide_columns: int = 900,
    run_id: Optional[str] = None,
    skip_existing_run: bool = False,
    dry_run: bool = False,
) -> Dict[str, object]:
    output_root = Path(output_dir)
    items = collect_csv_items(raw_dir, output_root, raw_scope)
    if dry_run:
        return {
            "database": mysql_config.database,
            "dry_run": True,
            "files": [_item_preview(item) for item in items],
        }

    conn = connect_without_database(mysql_config)
    try:
        ensure_database(conn, mysql_config.database)
    finally:
        conn.close()

    conn = connect(mysql_config)
    try:
        ensure_metadata_tables(conn)
        run_id = run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        skipped = 0
        if skip_existing_run:
            existing = get_imported_items(conn, run_id)
            before = len(items)
            items = [item for item in items if (item.stage, item.relative_path) not in existing]
            skipped = before - len(items)
        imported = []
        for item in items:
            imported.append(import_csv_item(conn, item, run_id, batch_size, sample_rows, max_wide_columns))
        return {
            "database": mysql_config.database,
            "run_id": run_id,
            "skipped_files": skipped,
            "imported_files": len(imported),
            "tables": imported,
        }
    finally:
        conn.close()


def collect_csv_items(raw_dir: Optional[str | Path], output_dir: str | Path, raw_scope: str) -> List[CSVImportItem]:
    items: List[CSVImportItem] = []
    if raw_dir:
        raw_root = _find_dataset_root(Path(raw_dir))
        if raw_scope == "all":
            raw_files = sorted(raw_root.rglob("*.csv"))
        else:
            raw_files = []
            for rel in sorted(OFFICIAL_CORE_RELATIVE):
                path = raw_root / rel
                if path.exists():
                    raw_files.append(path)
        items.extend(CSVImportItem("initial", path, raw_root) for path in raw_files)

    output_root = Path(output_dir)
    if output_root.exists():
        for path in sorted(output_root.rglob("*.csv")):
            stage = "intermediate" if "intermediate" in path.parts else "final"
            items.append(CSVImportItem(stage, path, output_root))
    return items


def get_imported_items(conn, run_id: str) -> set[tuple[str, str]]:
    with conn.cursor() as cur:
        cur.execute("SELECT stage, relative_path FROM csv_import_manifest WHERE run_id=%s", (run_id,))
        return {(str(stage), str(relative_path)) for stage, relative_path in cur.fetchall()}


def import_csv_item(
    conn,
    item: CSVImportItem,
    run_id: str,
    batch_size: int,
    sample_rows: int,
    max_wide_columns: int,
) -> Dict[str, object]:
    table_name = make_table_name(item.stage, item.relative_path)
    header, sample = read_header_and_sample(item.path, sample_rows)
    columns = sanitize_columns(header)
    column_types = infer_column_types(sample, columns)
    storage_mode = "wide" if len(columns) <= max_wide_columns else "json_rows"

    with conn.cursor() as cur:
        cur.execute(f"DROP TABLE IF EXISTS `{table_name}`")
        create_sql = (
            build_create_table_sql(table_name, columns, column_types)
            if storage_mode == "wide"
            else build_json_rows_table_sql(table_name)
        )
        cur.execute(create_sql)
        conn.commit()

    if storage_mode == "wide":
        row_count = stream_insert_csv(conn, item.path, table_name, columns, batch_size)
    else:
        row_count = stream_insert_csv_as_json_rows(conn, item.path, table_name, len(columns), batch_size)
    file_size = item.path.stat().st_size
    file_hash = sha256_file(item.path)
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO csv_import_manifest
              (run_id, stage, source_path, relative_path, table_name, row_count, column_count, file_size_bytes, sha256, imported_at_utc)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """,
            (
                run_id,
                item.stage,
                str(item.path),
                item.relative_path,
                table_name,
                row_count,
                len(columns),
                file_size,
                file_hash,
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        cur.executemany(
            """
            INSERT INTO csv_column_manifest
              (run_id, table_name, column_order, original_name, mysql_name, mysql_type)
            VALUES (%s,%s,%s,%s,%s,%s)
            """,
            [
                (run_id, table_name, i + 1, header[i], columns[i], column_types[i])
                for i in range(len(columns))
            ],
        )
        conn.commit()
    return {
        "stage": item.stage,
        "relative_path": item.relative_path,
        "table_name": table_name,
        "rows": row_count,
        "columns": len(columns),
        "storage_mode": storage_mode,
    }


def connect(config: MySQLConfig):
    return pymysql.connect(
        host=config.host,
        port=config.port,
        user=config.user,
        password=config.password,
        database=config.database,
        charset=config.charset,
        autocommit=False,
        local_infile=False,
        ssl={"check_hostname": False},
    )


def connect_without_database(config: MySQLConfig):
    return pymysql.connect(
        host=config.host,
        port=config.port,
        user=config.user,
        password=config.password,
        charset=config.charset,
        autocommit=False,
        ssl={"check_hostname": False},
    )


def ensure_database(conn, database: str) -> None:
    with conn.cursor() as cur:
        cur.execute(
            f"CREATE DATABASE IF NOT EXISTS `{sanitize_identifier(database, 60)}` "
            "CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci"
        )
        conn.commit()


def ensure_metadata_tables(conn) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS csv_import_manifest (
              id BIGINT PRIMARY KEY AUTO_INCREMENT,
              run_id VARCHAR(32) NOT NULL,
              stage VARCHAR(32) NOT NULL,
              source_path TEXT NOT NULL,
              relative_path TEXT NOT NULL,
              table_name VARCHAR(64) NOT NULL,
              row_count BIGINT NOT NULL,
              column_count INT NOT NULL,
              file_size_bytes BIGINT NOT NULL,
              sha256 CHAR(64) NOT NULL,
              imported_at_utc VARCHAR(40) NOT NULL,
              INDEX idx_manifest_run (run_id),
              INDEX idx_manifest_stage (stage),
              INDEX idx_manifest_table (table_name)
            ) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS csv_column_manifest (
              id BIGINT PRIMARY KEY AUTO_INCREMENT,
              run_id VARCHAR(32) NOT NULL,
              table_name VARCHAR(64) NOT NULL,
              column_order INT NOT NULL,
              original_name TEXT NOT NULL,
              mysql_name VARCHAR(64) NOT NULL,
              mysql_type VARCHAR(32) NOT NULL,
              INDEX idx_column_run_table (run_id, table_name)
            ) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci
            """
        )
        conn.commit()


def build_create_table_sql(table_name: str, columns: Sequence[str], column_types: Sequence[str]) -> str:
    definitions = ["`_row_id` BIGINT PRIMARY KEY AUTO_INCREMENT"]
    for name, col_type in zip(columns, column_types):
        definitions.append(f"`{name}` {col_type} NULL")
    return (
        f"CREATE TABLE `{table_name}` (\n  "
        + ",\n  ".join(definitions)
        + "\n) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci"
    )


def build_json_rows_table_sql(table_name: str) -> str:
    return (
        f"CREATE TABLE `{table_name}` (\n"
        "  `_row_id` BIGINT PRIMARY KEY AUTO_INCREMENT,\n"
        "  `csv_row_number` BIGINT NOT NULL,\n"
        "  `row_values_json` LONGTEXT NOT NULL,\n"
        "  INDEX `idx_csv_row_number` (`csv_row_number`)\n"
        ") CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci"
    )


def stream_insert_csv(conn, path: Path, table_name: str, columns: Sequence[str], batch_size: int) -> int:
    placeholders = ",".join(["%s"] * len(columns))
    column_sql = ",".join(f"`{name}`" for name in columns)
    sql = f"INSERT INTO `{table_name}` ({column_sql}) VALUES ({placeholders})"
    total = 0
    batch = []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        next(reader, None)
        for row in reader:
            batch.append(normalize_row(row, len(columns)))
            if len(batch) >= batch_size:
                with conn.cursor() as cur:
                    cur.executemany(sql, batch)
                conn.commit()
                total += len(batch)
                batch = []
        if batch:
            with conn.cursor() as cur:
                cur.executemany(sql, batch)
            conn.commit()
            total += len(batch)
    return total


def stream_insert_csv_as_json_rows(conn, path: Path, table_name: str, column_count: int, batch_size: int) -> int:
    sql = f"INSERT INTO `{table_name}` (`csv_row_number`, `row_values_json`) VALUES (%s,%s)"
    total = 0
    batch = []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        next(reader, None)
        for csv_row_number, row in enumerate(reader, start=2):
            normalized = normalize_row(row, column_count)
            batch.append((csv_row_number, json.dumps(normalized, ensure_ascii=False, separators=(",", ":"))))
            if len(batch) >= batch_size:
                with conn.cursor() as cur:
                    cur.executemany(sql, batch)
                conn.commit()
                total += len(batch)
                batch = []
        if batch:
            with conn.cursor() as cur:
                cur.executemany(sql, batch)
            conn.commit()
            total += len(batch)
    return total


def read_header_and_sample(path: Path, sample_rows: int) -> tuple[List[str], List[List[str]]]:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        header = next(reader, [])
        sample = []
        for _, row in zip(range(sample_rows), reader):
            sample.append(row)
    if not header:
        header = ["value"]
    return header, sample


def infer_column_types(sample: List[List[str]], columns: Sequence[str]) -> List[str]:
    types = []
    for idx, _ in enumerate(columns):
        values = [row[idx].strip() for row in sample if idx < len(row) and row[idx].strip() != ""]
        if not values:
            types.append("TEXT")
        elif all(is_int(value) for value in values):
            types.append("BIGINT")
        elif all(is_float(value) for value in values):
            types.append("DOUBLE")
        elif all(is_datetime(value) for value in values):
            types.append("DATETIME")
        else:
            max_len = max(len(value) for value in values)
            types.append("TEXT" if max_len > 240 else "VARCHAR(255)")
    return types


def normalize_row(row: List[str], length: int) -> List[Optional[str]]:
    if len(row) < length:
        row = row + [""] * (length - len(row))
    elif len(row) > length:
        row = row[:length]
    return [value if value != "" else None for value in row]


def sanitize_columns(header: Sequence[str]) -> List[str]:
    seen: Dict[str, int] = {}
    columns = []
    for index, value in enumerate(header):
        base = sanitize_identifier(value or f"col_{index + 1}", 58)
        count = seen.get(base, 0)
        seen[base] = count + 1
        columns.append(base if count == 0 else sanitize_identifier(f"{base}_{count + 1}", 60))
    return columns


def make_table_name(stage: str, relative_path: str) -> str:
    stem = re.sub(r"\.csv$", "", relative_path.replace("\\", "/"), flags=re.IGNORECASE)
    name = sanitize_identifier(f"{stage}_{stem}", 47)
    digest = hashlib.sha1(relative_path.encode("utf-8")).hexdigest()[:10]
    return sanitize_identifier(f"{name}_{digest}", 64)


def sanitize_identifier(value: str, max_len: int) -> str:
    value = re.sub(r"[^0-9A-Za-z_]+", "_", value.strip())
    value = re.sub(r"_+", "_", value).strip("_").lower()
    if not value:
        value = "col"
    if value[0].isdigit():
        value = f"c_{value}"
    return value[:max_len]


def is_int(value: str) -> bool:
    try:
        int(value)
        return "." not in value and "e" not in value.lower()
    except ValueError:
        return False


def is_float(value: str) -> bool:
    try:
        float(value)
        return True
    except ValueError:
        return False


def is_datetime(value: str) -> bool:
    if not MYSQL_DATETIME_PATTERN.match(value):
        return False
    try:
        datetime.fromisoformat(value)
        return True
    except ValueError:
        return False


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _find_dataset_root(path: Path) -> Path:
    if (path / "20220901-20230228_zone-cleaned-aggregated").exists():
        return path
    nested = path / "UrbanEVDataset"
    if nested.exists() and (nested / "20220901-20230228_zone-cleaned-aggregated").exists():
        return nested
    for candidate in path.glob("**/20220901-20230228_zone-cleaned-aggregated"):
        if candidate.is_dir():
            return candidate.parent
    return path


def _item_preview(item: CSVImportItem) -> Dict[str, object]:
    return {
        "stage": item.stage,
        "path": str(item.path),
        "relative_path": item.relative_path,
        "table_name": make_table_name(item.stage, item.relative_path),
        "size_bytes": item.path.stat().st_size,
    }


def config_from_env_and_args(args) -> MySQLConfig:
    return MySQLConfig(
        host=args.host or os.getenv("MYSQL_HOST", "127.0.0.1"),
        port=args.port or int(os.getenv("MYSQL_PORT", "3306")),
        user=args.user or os.getenv("MYSQL_USER", "root"),
        password=args.password if args.password is not None else os.getenv("MYSQL_PASSWORD", os.getenv("MYSQL_PWD", "")),
        database=args.database or os.getenv("MYSQL_DATABASE", "urbanev_stwma"),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Persist UrbanEV-STWMA CSV files into local MySQL")
    parser.add_argument("--raw-dir", default=None, help="UrbanEV raw dataset directory")
    parser.add_argument("--output-dir", default="outputs_urbanev_real", help="UrbanEV-STWMA output directory")
    parser.add_argument("--raw-scope", choices=["official", "all", "none"], default="official")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--user", default=None)
    parser.add_argument("--password", default=None)
    parser.add_argument("--database", default=None)
    parser.add_argument("--batch-size", type=int, default=1000)
    parser.add_argument("--sample-rows", type=int, default=200)
    parser.add_argument("--max-wide-columns", type=int, default=900)
    parser.add_argument("--run-id", default=None, help="Use an existing or explicit import run id")
    parser.add_argument("--skip-existing-run", action="store_true", help="Skip files already recorded for --run-id")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--summary-only", action="store_true", help="Print a compact stage-level summary")
    return parser


def summarize_result(result: Dict[str, object]) -> Dict[str, object]:
    key = "files" if result.get("dry_run") else "tables"
    items = result.get(key, [])
    by_stage: Dict[str, Dict[str, int]] = {}
    by_storage_mode: Dict[str, int] = {}
    if isinstance(items, list):
        for item in items:
            if not isinstance(item, dict):
                continue
            stage = str(item.get("stage", "unknown"))
            stats = by_stage.setdefault(stage, {"files": 0, "rows": 0, "size_bytes": 0})
            stats["files"] += 1
            stats["rows"] += int(item.get("rows", 0) or 0)
            stats["size_bytes"] += int(item.get("size_bytes", 0) or 0)
            storage_mode = item.get("storage_mode")
            if storage_mode:
                by_storage_mode[str(storage_mode)] = by_storage_mode.get(str(storage_mode), 0) + 1
    return {
        "database": result.get("database"),
        "dry_run": bool(result.get("dry_run", False)),
        "run_id": result.get("run_id"),
        "file_count": len(items) if isinstance(items, list) else result.get("imported_files", 0),
        "by_stage": by_stage,
        "by_storage_mode": by_storage_mode,
    }


def main(argv: Optional[List[str]] = None) -> None:
    args = build_parser().parse_args(argv)
    config = config_from_env_and_args(args)
    raw_dir = None if args.raw_scope == "none" else args.raw_dir
    result = persist_csvs_to_mysql(
        config,
        raw_dir=raw_dir,
        output_dir=args.output_dir,
        raw_scope=args.raw_scope,
        batch_size=args.batch_size,
        sample_rows=args.sample_rows,
        max_wide_columns=args.max_wide_columns,
        run_id=args.run_id,
        skip_existing_run=args.skip_existing_run,
        dry_run=args.dry_run,
    )
    output = summarize_result(result) if args.summary_only else result
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
