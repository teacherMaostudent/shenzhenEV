"""Independently recompute exported spatial metrics using Python stdlib only."""
import argparse
import csv
import json
import math
from pathlib import Path
from collections import defaultdict


def read(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def distance(a, b):
    lon1, lat1 = map(math.radians, a)
    lon2, lat2 = map(math.radians, b)
    h = math.sin((lat2-lat1)/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin((lon2-lon1)/2)**2
    return 2*6371.0088*math.asin(math.sqrt(min(1, max(0, h))))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--results', type=Path, required=True)
    args = parser.parse_args()
    zones = {r['TAZID']: (float(r['longitude']), float(r['latitude'])) for r in read(args.data/'zone-information.csv')}
    stations = {r['station_id']: (float(r['longitude']), float(r['latitude'])) for r in read(args.data/'station_information.csv')}
    weights = read(args.results/'zone_weights.csv')
    assert len(weights) == 274 and all(r['TAZID'] != '348' for r in weights)
    choices = defaultdict(list)
    for r in read(args.results/'selected_sites.csv'):
        choices[r['method'], r['seed']].append(r['station_id'])
    assert len(choices) == 7
    nearest = {}
    for key, sites in choices.items():
        assert len(sites) == len(set(sites)) == 12
        nearest[key] = [min(distance(zones[r['TAZID']], stations[s]) for s in sites) for r in weights]
    errors = []
    rows = read(args.results/'metrics.csv')
    assert len(rows) == 42
    for row in rows:
        ds = nearest[row['method'], row['seed']]
        w = [float(r['planning_demand' if row['split'] == 'planning' else 'test_demand']) for r in weights]
        radius = float(row['radius_km'])
        covered = [i for i, d in enumerate(ds) if d <= radius]
        mass = sum(w[i] for i in covered)
        expected = {'coverage_rate': mass / sum(w), 'global_weighted_distance_km': sum(a*b for a,b in zip(ds,w))/sum(w), 'max_distance_km': max(ds)}
        if mass > 0:
            expected['covered_weighted_distance_km'] = sum(w[i]*ds[i] for i in covered)/mass
        else:
            assert row['covered_weighted_distance_km'] == ''
        for metric, value in expected.items():
            err = abs(float(row[metric])-value)
            assert err < 1e-8, (row['method'], row['seed'], metric, err)
            errors.append(err)
    report = {'status': 'passed', 'method_seed_combinations': len(choices), 'verified_metric_rows': len(rows), 'max_absolute_metric_difference': max(errors), 'method': 'Independent stdlib CSV + scalar Haversine, original coordinates and exported selected station IDs/weights; no import of benchmark implementation', 'boundary': 'Checks spatial metric calculation; forecasting leakage and random-seed reproducibility checked separately in benchmark self-tests.'}
    (args.results/'independent-verification.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
