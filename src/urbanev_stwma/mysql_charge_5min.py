from __future__ import annotations

import argparse
import csv
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence

from .mysql_persistence import (
    MySQLConfig,
    _find_dataset_root,
    config_from_env_and_args,
    connect,
    connect_without_database,
    ensure_database,
)


STATION_TABLE = "initial_charge_5min_station_observations"
ZONE_TABLE = "initial_charge_5min_zone_observations"

STATION_COLUMNS = [
    "station_id",
    "observed_at",
    "busy",
    "idle",
    "s_price",
    "e_price",
    "fast_busy",
    "fast_idle",
    "slow_busy",
    "slow_idle",
    "duration",
    "volume",
    "source_file",
]

ZONE_METRIC_FILES = {
    "duration": "duration.csv",
    "e_price": "e_price.csv",
    "occupancy": "occupancy.csv",
    "s_price": "s_price.csv",
    "volume_11kw": "volume-11kw.csv",
    "volume": "volume.csv",
}


def create_charge_5min_schema(mysql_config: MySQLConfig) -> Dict[str, object]:
    conn = connect_without_database(mysql_config)
    try:
        ensure_database(conn, mysql_config.database)
    finally:
        conn.close()

    conn = connect(mysql_config)
    try:
        with conn.cursor() as cur:
            cur.execute(build_station_table_sql())
            cur.execute(build_zone_table_sql())
            conn.commit()
        return {
            "database": mysql_config.database,
            "tables": [
                {"table_name": STATION_TABLE, "grain": "one row per station_id and 5-minute timestamp"},
                {"table_name": ZONE_TABLE, "grain": "one row per zone_id and 5-minute timestamp"},
            ],
        }
    finally:
        conn.close()


def import_charge_5min_unified(
    mysql_config: MySQLConfig,
    raw_dir: str | Path,
    batch_size: int = 5000,
    import_station: bool = True,
    import_zone: bool = True,
    limit_stations: Optional[int] = None,
    limit_time_rows: Optional[int] = None,
) -> Dict[str, object]:
    raw_root = _find_dataset_root(Path(raw_dir))
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    conn = connect_without_database(mysql_config)
    try:
        ensure_database(conn, mysql_config.database)
    finally:
        conn.close()

    conn = connect(mysql_config)
    try:
        with conn.cursor() as cur:
            if import_station:
                cur.execute(f"DROP TABLE IF EXISTS `{STATION_TABLE}`")
            if import_zone:
                cur.execute(f"DROP TABLE IF EXISTS `{ZONE_TABLE}`")
            cur.execute(build_station_table_sql())
            cur.execute(build_zone_table_sql())
            conn.commit()

        result: Dict[str, object] = {"database": mysql_config.database, "run_id": run_id, "tables": []}
        if import_station:
            result["tables"].append(import_station_charge_5min(conn, raw_root, batch_size, limit_stations))
        if import_zone:
            result["tables"].append(import_zone_charge_5min(conn, raw_root, batch_size, limit_time_rows))
        return result
    finally:
        conn.close()


def build_station_table_sql() -> str:
    return f"""
    CREATE TABLE IF NOT EXISTS `{STATION_TABLE}` (
      `_row_id` BIGINT PRIMARY KEY AUTO_INCREMENT,
      `station_id` INT NOT NULL,
      `observed_at` DATETIME NOT NULL,
      `busy` INT NULL,
      `idle` INT NULL,
      `s_price` DOUBLE NULL,
      `e_price` DOUBLE NULL,
      `fast_busy` INT NULL,
      `fast_idle` INT NULL,
      `slow_busy` INT NULL,
      `slow_idle` INT NULL,
      `duration` DOUBLE NULL,
      `volume` DOUBLE NULL,
      `source_file` VARCHAR(255) NOT NULL,
      INDEX `idx_station_time` (`station_id`, `observed_at`),
      INDEX `idx_observed_at` (`observed_at`),
      INDEX `idx_source_file` (`source_file`)
    ) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci
    """


def build_zone_table_sql() -> str:
    return f"""
    CREATE TABLE IF NOT EXISTS `{ZONE_TABLE}` (
      `_row_id` BIGINT PRIMARY KEY AUTO_INCREMENT,
      `zone_id` INT NOT NULL,
      `observed_at` DATETIME NOT NULL,
      `duration` DOUBLE NULL,
      `e_price` DOUBLE NULL,
      `occupancy` DOUBLE NULL,
      `s_price` DOUBLE NULL,
      `volume_11kw` DOUBLE NULL,
      `volume` DOUBLE NULL,
      INDEX `idx_zone_time` (`zone_id`, `observed_at`),
      INDEX `idx_observed_at` (`observed_at`)
    ) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci
    """


def import_station_charge_5min(conn, raw_root: Path, batch_size: int, limit_stations: Optional[int]) -> Dict[str, object]:
    folder = raw_root / "20220901-20230228_station-raw" / "charge_5min"
    files = sorted(folder.glob("*.csv"), key=lambda path: int(path.stem) if path.stem.isdigit() else path.stem)
    if limit_stations is not None:
        files = files[:limit_stations]

    sql = (
        f"INSERT INTO `{STATION_TABLE}` "
        "(`station_id`,`observed_at`,`busy`,`idle`,`s_price`,`e_price`,`fast_busy`,`fast_idle`,"
        "`slow_busy`,`slow_idle`,`duration`,`volume`,`source_file`) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    )
    total = 0
    batch = []
    for path in files:
        station_id = int(path.stem)
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                batch.append(
                    (
                        station_id,
                        row.get("time"),
                        parse_int(row.get("busy")),
                        parse_int(row.get("idle")),
                        parse_float(row.get("s_price")),
                        parse_float(row.get("e_price")),
                        parse_int(row.get("fast_busy")),
                        parse_int(row.get("fast_idle")),
                        parse_int(row.get("slow_busy")),
                        parse_int(row.get("slow_idle")),
                        parse_float(row.get("duration")),
                        parse_float(row.get("volume")),
                        path.name,
                    )
                )
                if len(batch) >= batch_size:
                    total += flush_batch(conn, sql, batch)
                    batch = []
    if batch:
        total += flush_batch(conn, sql, batch)
    return {"table_name": STATION_TABLE, "source_files": len(files), "rows": total}


def import_zone_charge_5min(
    conn,
    raw_root: Path,
    batch_size: int,
    limit_time_rows: Optional[int] = None,
) -> Dict[str, object]:
    folder = raw_root / "20220901-20230228_zone-cleaned-aggregated" / "charge_5min"
    headers, row_iters, opened_files = open_zone_metric_readers(folder)
    time_header, zones = headers
    if time_header != "time":
        raise ValueError(f"Expected first zone metric column to be time, got {time_header!r}")

    sql = (
        f"INSERT INTO `{ZONE_TABLE}` "
        "(`zone_id`,`observed_at`,`duration`,`e_price`,`occupancy`,`s_price`,`volume_11kw`,`volume`) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)"
    )
    total = 0
    batch = []
    try:
        for time_row_index, rows in enumerate(zip(*row_iters), start=1):
            if limit_time_rows is not None and time_row_index > limit_time_rows:
                break
            observed_at = rows[0][0]
            metric_values_by_zone = {metric: row[1:] for metric, row in zip(ZONE_METRIC_FILES, rows)}
            for idx, zone_id in enumerate(zones):
                batch.append(
                    (
                        int(zone_id),
                        observed_at,
                        parse_float(metric_values_by_zone["duration"][idx]),
                        parse_float(metric_values_by_zone["e_price"][idx]),
                        parse_float(metric_values_by_zone["occupancy"][idx]),
                        parse_float(metric_values_by_zone["s_price"][idx]),
                        parse_float(metric_values_by_zone["volume_11kw"][idx]),
                        parse_float(metric_values_by_zone["volume"][idx]),
                    )
                )
                if len(batch) >= batch_size:
                    total += flush_batch(conn, sql, batch)
                    batch = []
        if batch:
            total += flush_batch(conn, sql, batch)
    finally:
        for f in opened_files:
            f.close()
    return {"table_name": ZONE_TABLE, "source_files": len(ZONE_METRIC_FILES), "rows": total}


def open_zone_metric_readers(folder: Path):
    row_iters = []
    expected_header: Optional[List[str]] = None
    opened_files = []
    for _, filename in ZONE_METRIC_FILES.items():
        f = (folder / filename).open("r", encoding="utf-8-sig", newline="")
        opened_files.append(f)
        reader = csv.reader(f)
        header = next(reader)
        if expected_header is None:
            expected_header = header
        elif header != expected_header:
            raise ValueError(f"Zone metric header mismatch in {filename}")
        row_iters.append(reader)
    assert expected_header is not None
    return (expected_header[0], expected_header[1:]), row_iters, opened_files


def flush_batch(conn, sql: str, batch: Sequence[tuple]) -> int:
    with conn.cursor() as cur:
        cur.executemany(sql, batch)
    conn.commit()
    return len(batch)


def parse_float(value: Optional[str]) -> Optional[float]:
    if value is None or value == "":
        return None
    return float(value)


def parse_int(value: Optional[str]) -> Optional[int]:
    if value is None or value == "":
        return None
    return int(float(value))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Create/import unified MySQL tables for UrbanEV charge_5min CSV files")
    parser.add_argument("--raw-dir", required=True)
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--user", default=None)
    parser.add_argument("--password", default=None)
    parser.add_argument("--database", default=None)
    parser.add_argument("--batch-size", type=int, default=5000)
    parser.add_argument("--schema-only", action="store_true")
    parser.add_argument("--station-only", action="store_true")
    parser.add_argument("--zone-only", action="store_true")
    parser.add_argument("--limit-stations", type=int, default=None)
    parser.add_argument("--limit-time-rows", type=int, default=None)
    return parser


def main(argv: Optional[List[str]] = None) -> None:
    args = build_parser().parse_args(argv)
    config = config_from_env_and_args(args)
    if args.schema_only:
        result = create_charge_5min_schema(config)
    else:
        result = import_charge_5min_unified(
            config,
            raw_dir=args.raw_dir,
            batch_size=args.batch_size,
            import_station=not args.zone_only,
            import_zone=not args.station_only,
            limit_stations=args.limit_stations,
            limit_time_rows=args.limit_time_rows,
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
