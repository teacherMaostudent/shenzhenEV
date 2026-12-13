from __future__ import annotations

import csv
import math
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Iterable, List, Optional


@dataclass(frozen=True)
class Zone:
    zone_id: int
    district: str
    lat: float
    lon: float
    poi: Dict[str, float]


@dataclass(frozen=True)
class Station:
    station_id: int
    zone_id: int
    lat: float
    lon: float
    chargers: int
    utilization: float


@dataclass(frozen=True)
class ZoneConstraint:
    zone_id: int
    grid_capacity_kw: float
    land_price: float
    land_available: bool
    planning_allowed: bool


@dataclass
class UrbanEVDataset:
    times: List[datetime]
    zones: List[Zone]
    demand: List[List[float]]
    stations: List[Station]
    constraints: Dict[int, ZoneConstraint]
    adjacency: List[List[float]] = field(default_factory=list)
    distance_km: List[List[float]] = field(default_factory=list)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return radius * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def build_distance_matrix(zones: List[Zone]) -> List[List[float]]:
    matrix: List[List[float]] = []
    for z1 in zones:
        row = []
        for z2 in zones:
            row.append(haversine_km(z1.lat, z1.lon, z2.lat, z2.lon))
        matrix.append(row)
    return matrix


def build_knn_adjacency(distance_km: List[List[float]], k: int = 6) -> List[List[float]]:
    n = len(distance_km)
    adjacency = [[0.0 for _ in range(n)] for _ in range(n)]
    for i, row in enumerate(distance_km):
        neighbors = sorted((dist, j) for j, dist in enumerate(row) if i != j)[:k]
        for _, j in neighbors:
            adjacency[i][j] = 1.0
            adjacency[j][i] = 1.0
    for i in range(n):
        adjacency[i][i] = 1.0
    return adjacency


def generate_synthetic_dataset(
    zone_count: int = 275,
    days: int = 60,
    station_count: int = 1682,
    seed: int = 42,
) -> UrbanEVDataset:
    rng = random.Random(seed)
    districts = ["南山", "福田", "罗湖", "宝安", "龙岗", "龙华", "坪山", "光明", "盐田", "大鹏"]
    poi_keys = ["parking", "commercial", "residential", "transit", "office"]
    zones: List[Zone] = []

    for zone_id in range(zone_count):
        lat = 22.45 + rng.random() * 0.45
        lon = 113.78 + rng.random() * 0.70
        poi = {key: rng.randint(0, 120) for key in poi_keys}
        zones.append(Zone(zone_id, rng.choice(districts), lat, lon, poi))

    distance_km = build_distance_matrix(zones)
    adjacency = build_knn_adjacency(distance_km, k=min(6, max(1, zone_count - 1)))

    stations: List[Station] = []
    zone_weights = []
    for z in zones:
        weight = 1.0 + z.poi["commercial"] * 0.02 + z.poi["transit"] * 0.018 + z.poi["office"] * 0.01
        zone_weights.append(weight)
    total_weight = sum(zone_weights)
    for station_id in range(station_count):
        pick = rng.random() * total_weight
        running = 0.0
        zone_id = 0
        for i, weight in enumerate(zone_weights):
            running += weight
            if running >= pick:
                zone_id = i
                break
        zone = zones[zone_id]
        stations.append(
            Station(
                station_id=station_id,
                zone_id=zone_id,
                lat=zone.lat + rng.uniform(-0.01, 0.01),
                lon=zone.lon + rng.uniform(-0.01, 0.01),
                chargers=rng.randint(4, 40),
                utilization=round(rng.uniform(0.15, 0.88), 3),
            )
        )

    station_counts_by_zone = [0 for _ in zones]
    for station in stations:
        station_counts_by_zone[station.zone_id] += 1

    constraints: Dict[int, ZoneConstraint] = {}
    for z in zones:
        grid = 800 + z.poi["commercial"] * 16 + z.poi["transit"] * 12 + rng.uniform(0, 1800)
        land_price = 1300 + z.poi["office"] * 18 + z.poi["commercial"] * 22 + rng.uniform(0, 2800)
        constraints[z.zone_id] = ZoneConstraint(
            zone_id=z.zone_id,
            grid_capacity_kw=round(grid, 2),
            land_price=round(land_price, 2),
            land_available=rng.random() > 0.08,
            planning_allowed=rng.random() > 0.05,
        )

    start = datetime(2022, 9, 1)
    times = [start + timedelta(hours=i) for i in range(days * 24)]
    demand: List[List[float]] = []
    for t in times:
        hour = t.hour
        weekday = t.weekday()
        morning_peak = math.exp(-((hour - 8) ** 2) / 10)
        evening_peak = math.exp(-((hour - 19) ** 2) / 12)
        weekend = 0.9 if weekday >= 5 else 1.0
        weather_noise = 1.0 + 0.08 * math.sin(t.timetuple().tm_yday / 9)
        row = []
        for z in zones:
            poi_factor = (
                1
                + z.poi["commercial"] * 0.006
                + z.poi["residential"] * 0.004
                + z.poi["transit"] * 0.005
            )
            station_supply_drag = 1 - min(0.28, station_counts_by_zone[z.zone_id] / 120)
            base = 16 * poi_factor * station_supply_drag
            value = base * (0.72 + 0.55 * morning_peak + 0.8 * evening_peak) * weekend * weather_noise
            value += rng.uniform(-1.8, 2.8)
            row.append(round(max(0.1, value), 3))
        demand.append(row)

    return UrbanEVDataset(
        times=times,
        zones=zones,
        demand=demand,
        stations=stations,
        constraints=constraints,
        adjacency=adjacency,
        distance_km=distance_km,
    )


def load_dataset_from_directory(path: str | Path) -> UrbanEVDataset:
    """Load a normalized UrbanEV directory.

    This loader is intentionally small and strict. It supports common CSV files and leaves
    project-specific raw UrbanEV conversions to an upstream ETL step.
    """
    root = Path(path)
    official_root = _find_official_urbanev_root(root)
    if official_root:
        return load_official_urbanev_dataset(official_root)

    zones = _load_zones(root / "zones.csv")
    stations = _load_stations(root / "stations.csv")
    constraints = _load_constraints(root / "constraints.csv")
    times, demand = _load_demand(root / "demand_hourly.csv", zones)
    distance = _load_square_matrix(root / "distance.csv")
    adjacency = _load_square_matrix(root / "adjacency.csv")
    if not distance:
        distance = build_distance_matrix(zones)
    if not adjacency:
        adjacency = build_knn_adjacency(distance)
    return UrbanEVDataset(times, zones, demand, stations, constraints, adjacency, distance)


def load_official_urbanev_dataset(path: str | Path) -> UrbanEVDataset:
    """Load the Dryad UrbanEV Shenzhen dataset directory.

    Expected structure:

    - 20220901-20230228_zone-cleaned-aggregated/charge_1hour/volume.csv
    - 20220901-20230228_zone-cleaned-aggregated/adj.csv
    - 20220901-20230228_zone-cleaned-aggregated/distance.csv
    - 20220901-20230228_zone-cleaned-aggregated/zone-information.csv
    - 20220901-20230228_zone-cleaned-aggregated/station_information.csv
    """
    root = Path(path)
    volume_path = root / "charge_1hour" / "volume.csv"
    if not volume_path.exists():
        raise FileNotFoundError(f"UrbanEV hourly demand file not found: {volume_path}")

    zone_ids, times, demand = _load_wide_time_series(volume_path)
    zone_id_to_index = {zone_id: i for i, zone_id in enumerate(zone_ids)}
    zone_info = _read_by_key(root / "zone-information.csv", "TAZID")
    station_rows = _read_csv(root / "station_information.csv")

    zones: List[Zone] = []
    for index, tazid in enumerate(zone_ids):
        row = zone_info.get(str(tazid), {})
        lon = _float_or_default(row.get("longitude"), 113.9)
        lat = _float_or_default(row.get("latitude"), 22.55)
        charge_count = _float_or_default(row.get("charge_count"), 0.0)
        area = _float_or_default(row.get("area"), 0.0)
        perimeter = _float_or_default(row.get("perimeter"), 0.0)
        zones.append(
            Zone(
                zone_id=index,
                district=f"TAZ-{tazid}",
                lat=lat,
                lon=lon,
                poi={
                    "existing_chargers": charge_count,
                    "area": area,
                    "perimeter": perimeter,
                    "commercial": 0.0,
                    "parking": 0.0,
                    "residential": 0.0,
                    "transit": 0.0,
                    "office": 0.0,
                },
            )
        )

    stations: List[Station] = []
    for row in station_rows:
        taz_raw = row.get("TAZID", "")
        if not taz_raw:
            continue
        tazid = int(float(taz_raw))
        if tazid not in zone_id_to_index:
            continue
        chargers = int(_float_or_default(row.get("charge_count"), 0.0))
        stations.append(
            Station(
                station_id=int(float(row["station_id"])),
                zone_id=zone_id_to_index[tazid],
                lat=_float_or_default(row.get("latitude"), zones[zone_id_to_index[tazid]].lat),
                lon=_float_or_default(row.get("longitude"), zones[zone_id_to_index[tazid]].lon),
                chargers=chargers,
                utilization=0.55,
            )
        )

    constraints: Dict[int, ZoneConstraint] = {}
    station_chargers_by_zone = [0 for _ in zones]
    for station in stations:
        station_chargers_by_zone[station.zone_id] += station.chargers
    for zone in zones:
        area = zone.poi.get("area", 0.0)
        chargers = max(zone.poi.get("existing_chargers", 0.0), station_chargers_by_zone[zone.zone_id])
        grid_capacity_kw = max(480.0, chargers * 90.0 + 900.0)
        land_price = 1800.0 + min(5200.0, area / 1000.0)
        constraints[zone.zone_id] = ZoneConstraint(
            zone_id=zone.zone_id,
            grid_capacity_kw=round(grid_capacity_kw, 2),
            land_price=round(land_price, 2),
            land_available=True,
            planning_allowed=True,
        )

    adjacency = _load_official_matrix(root / "adj.csv", zone_ids)
    distance = _load_official_matrix(root / "distance.csv", zone_ids)
    distance = _meters_to_km_if_needed(distance)
    if not adjacency:
        adjacency = build_knn_adjacency(distance)
    if not distance:
        distance = build_distance_matrix(zones)

    return UrbanEVDataset(
        times=times,
        zones=zones,
        demand=demand,
        stations=stations,
        constraints=constraints,
        adjacency=adjacency,
        distance_km=distance,
    )


def _find_official_urbanev_root(root: Path) -> Optional[Path]:
    candidates = [root]
    candidates.extend(path for path in root.glob("**/20220901-20230228_zone-cleaned-aggregated") if path.is_dir())
    for candidate in candidates:
        if (candidate / "charge_1hour" / "volume.csv").exists() and (candidate / "zone-information.csv").exists():
            return candidate
    return None


def _load_wide_time_series(path: Path) -> tuple[List[int], List[datetime], List[List[float]]]:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        header = next(reader)
        zone_ids = [int(float(value)) for value in header[1:]]
        times: List[datetime] = []
        values: List[List[float]] = []
        for row in reader:
            if not row:
                continue
            times.append(datetime.fromisoformat(row[0]))
            values.append([float(value) if value else 0.0 for value in row[1:]])
    return zone_ids, times, values


def _load_official_matrix(path: Path, zone_ids: List[int]) -> List[List[float]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        header = next(reader)
        matrix_zone_ids = [int(float(value)) for value in header]
        raw_rows = [[float(value) if value else 0.0 for value in row] for row in reader if row]
    if matrix_zone_ids == zone_ids:
        return raw_rows
    source_index = {zone_id: i for i, zone_id in enumerate(matrix_zone_ids)}
    reordered: List[List[float]] = []
    for zone_id in zone_ids:
        row = raw_rows[source_index[zone_id]]
        reordered.append([row[source_index[col_zone_id]] for col_zone_id in zone_ids])
    return reordered


def _meters_to_km_if_needed(matrix: List[List[float]]) -> List[List[float]]:
    if not matrix:
        return matrix
    sample = [value for row in matrix[:10] for value in row[:10] if value > 0]
    if sample and sum(sample) / len(sample) > 100:
        return [[value / 1000.0 for value in row] for row in matrix]
    return matrix


def _read_by_key(path: Path, key: str) -> Dict[str, Dict[str, str]]:
    return {row[key]: row for row in _read_csv(path) if key in row}


def _float_or_default(value: Optional[str], default: float) -> float:
    if value in (None, ""):
        return default
    try:
        return float(value)
    except ValueError:
        return default


def _load_zones(path: Path) -> List[Zone]:
    rows = _read_csv(path)
    zones = []
    for row in rows:
        poi = {k.removeprefix("poi_"): float(v) for k, v in row.items() if k.startswith("poi_") and v != ""}
        zones.append(Zone(int(row["zone_id"]), row.get("district", ""), float(row["lat"]), float(row["lon"]), poi))
    return sorted(zones, key=lambda z: z.zone_id)


def _load_stations(path: Path) -> List[Station]:
    return [
        Station(
            station_id=int(row["station_id"]),
            zone_id=int(row["zone_id"]),
            lat=float(row["lat"]),
            lon=float(row["lon"]),
            chargers=int(float(row["chargers"])),
            utilization=float(row.get("utilization", 0.0)),
        )
        for row in _read_csv(path)
    ]


def _load_constraints(path: Path) -> Dict[int, ZoneConstraint]:
    constraints = {}
    for row in _read_csv(path):
        zone_id = int(row["zone_id"])
        constraints[zone_id] = ZoneConstraint(
            zone_id=zone_id,
            grid_capacity_kw=float(row["grid_capacity_kw"]),
            land_price=float(row["land_price"]),
            land_available=row.get("land_available", "1") not in {"0", "false", "False"},
            planning_allowed=row.get("planning_allowed", "1") not in {"0", "false", "False"},
        )
    return constraints


def _load_demand(path: Path, zones: List[Zone]) -> tuple[List[datetime], List[List[float]]]:
    rows = _read_csv(path)
    zone_index = {z.zone_id: i for i, z in enumerate(zones)}
    by_time: Dict[str, List[float]] = {}
    for row in rows:
        time_key = row["time"]
        by_time.setdefault(time_key, [0.0 for _ in zones])
        by_time[time_key][zone_index[int(row["zone_id"])]] = float(row["demand"])
    sorted_keys = sorted(by_time, key=lambda key: datetime.fromisoformat(key))
    times = [datetime.fromisoformat(key) for key in sorted_keys]
    demand = [by_time[key] for key in sorted_keys]
    return times, demand


def _load_square_matrix(path: Path) -> List[List[float]]:
    if not path.exists():
        return []
    rows = _read_csv(path, has_header=False)
    return [[float(cell) for cell in row.values()] for row in rows]


def _read_csv(path: Path, has_header: bool = True) -> List[Dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        if has_header:
            return list(csv.DictReader(f))
        reader = csv.reader(f)
        return [{str(i): value for i, value in enumerate(row)} for row in reader]


def write_csv(path: str | Path, rows: Iterable[Dict[str, object]], fieldnames: List[str]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
