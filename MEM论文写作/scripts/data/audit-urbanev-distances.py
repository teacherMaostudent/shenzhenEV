"""Read-only UrbanEV distance audit; run with python -I and explicit data path."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
from statistics import mean, median


def haversine(lon1, lat1, lon2, lat2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0088 * 2 * math.asin(math.sqrt(min(1, max(0, a))))


def stats(values):
    values = sorted(values)
    return {"min": values[0], "median": median(values), "mean": mean(values), "max": values[-1]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    def records(name):
        with (args.data / name).open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))
    zones = records("zone-information.csv")
    stations = records("station_information.csv")
    lookup = {r["TAZID"]: (float(r["longitude"]), float(r["latitude"])) for r in zones}
    assert len(lookup) == len(zones)
    with (args.data / "distance.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    ids, matrix = rows[0], [[float(v) for v in r] for r in rows[1:]]
    n = len(ids)
    assert len(matrix) == n and all(len(r) == n for r in matrix)
    assert set(ids) == set(lookup)
    # 距离核验研究边界（经纬度）；改变范围会改变有效分区两两比较样本。
    invalid_ids = [key for key, (lon, lat) in lookup.items() if not (113 < lon < 115.5 and 22 < lat < 23.5)]
    provided, calculated, ratios, errors, examples = [], [], [], [], []
    valid_distances, valid_errors, valid_ratios = [], [], []
    for i in range(n):
        for j in range(i + 1, n):
            km = haversine(*lookup[ids[i]], *lookup[ids[j]])
            raw = matrix[i][j]
            assert math.isfinite(raw) and raw >= 0
            provided.append(raw)
            calculated.append(km)
            if ids[i] not in invalid_ids and ids[j] not in invalid_ids:
                valid_distances.append(km)
                valid_errors.append(abs(raw / 1000 - km))
                valid_ratios.append(raw / (km * 1000))
            if km > 0:
                ratios.append(raw / (km * 1000))
                errors.append(abs(raw / 1000 - km))
            if len(examples) < 5:
                examples.append({"zone_a": ids[i], "zone_b": ids[j], "provided_m": raw, "provided_km": raw / 1000, "haversine_km": km})
    station_distances = []
    for r in stations:
        lon, lat = float(r["longitude"]), float(r["latitude"])
        assert 113 < lon < 115.5 and 22 < lat < 23.5, r
        station_distances.extend(haversine(lon, lat, *point) for point in lookup.values())
    invalid_details = []
    for key in invalid_ids:
        i = ids.index(key)
        peers = [r for r in stations if r['TAZID'] == key]
        invalid_details.append({
            'TAZID': key, 'coordinate': lookup[key],
            'station_count_in_zone': len(peers), 'stations_in_zone': peers,
            'coordinate_to_all_stations_km': stats([haversine(*lookup[key], float(r['longitude']), float(r['latitude'])) for r in stations]),
            'provided_matrix_to_other_zones_km': stats([matrix[i][j] / 1000 for j in range(n) if j != i]),
        })
    with (args.data / 'charge_1hour/volume.csv').open(encoding='utf-8-sig', newline='') as f:
        demand = list(csv.DictReader(f))
    shares = {}
    for name, subset in [('all_hours', demand), ('last_168_hours', demand[-168:])]:
        total = sum(float(r[key]) for r in subset for key in ids)
        invalid = sum(float(r[key]) for r in subset for key in invalid_ids)
        shares[name] = {'total_kwh': total, 'invalid_coordinate_zone_kwh': invalid, 'excluded_fraction': invalid / total}
    report = {
        'invalid_coordinate_zones': invalid_details,
        'invalid_coordinate_demand_share': shares,
        'valid_zone_pair_haversine_km': stats(valid_distances),
        'valid_zone_pair_absolute_difference_km': stats(valid_errors),
        'valid_zone_provided_to_haversine_ratio': stats(valid_ratios),
        "scope": "Independent input audit; does not identify the cause in unavailable original baseline code.",
        "distance_units_documented": "meters",
        "zones": n,
        "stations": len(stations),
        "matrix_row_order_hypothesis": "Rows follow column TAZID ordering; checked numerically against ID-aligned coordinates, not assumed from zone CSV row order.",
        "zone_csv_order_equals_distance_header": [r["TAZID"] for r in zones] == ids,
        "matrix_diagonal_max_abs_m": max(abs(matrix[i][i]) for i in range(n)),
        "matrix_asymmetry_max_m": max(abs(matrix[i][j] - matrix[j][i]) for i in range(n) for j in range(n)),
        "provided_offdiagonal_m": stats(provided),
        "coordinate_offdiagonal_km": stats(calculated),
        "provided_to_haversine_ratio_after_meter_conversion": stats(ratios),
        "absolute_difference_km": stats(errors),
        "all_zone_to_station_haversine_km": stats(station_distances),
        "examples": examples,
        "sha256": {name: hashlib.sha256((args.data / name).read_bytes()).hexdigest() for name in ["distance.csv", "zone-information.csv", "station_information.csv"]},
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
