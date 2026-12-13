"""Full read-only CSV quality scan of UrbanEV, run with Python -I."""
import argparse
import csv
import hashlib
import json
import sys
import time
from pathlib import Path
import numpy as np
import pandas as pd


def scan(path):
    started = time.perf_counter()
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            digest.update(block)
    frame = pd.read_csv(path)
    numbers = frame.select_dtypes(include='number')
    values = numbers.to_numpy(dtype=float)
    finite_values = values[np.isfinite(values)]
    result = {'file': str(path), 'bytes': path.stat().st_size, 'sha256': digest.hexdigest(), 'rows': len(frame), 'columns': len(frame.columns), 'missing_cells': int(frame.isna().sum().sum()), 'infinite_numeric_cells': int(np.isinf(values).sum()), 'negative_numeric_cells': int((values < 0).sum()), 'numeric_min': float(finite_values.min()) if finite_values.size else None, 'numeric_max': float(finite_values.max()) if finite_values.size else None}
    if 'time' in frame:
        stamps = pd.to_datetime(frame.time, errors='coerce')
        diffs = stamps.diff().dt.total_seconds().dropna()
        result.update(time_start=str(stamps.min()), time_end=str(stamps.max()), invalid_times=int(stamps.isna().sum()), duplicate_times=int(stamps.duplicated().sum()), time_monotonic=bool(stamps.is_monotonic_increasing), min_step_seconds=float(diffs.min()) if len(diffs) else None, max_step_seconds=float(diffs.max()) if len(diffs) else None, gaps_over_5min=int((diffs > 300).sum()), zero_numeric_cells=int((values == 0).sum()))
    result['seconds'] = time.perf_counter()-started
    return result


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser()
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    assert sys.flags.isolated
    args.output.mkdir(parents=True, exist_ok=False)
    files = sorted(args.data.rglob('*.csv'))
    results = []
    with (args.output/'file-audit.jsonl').open('w', encoding='utf-8') as log:
        for i, path in enumerate(files):
            try:
                row = scan(path)
                row['file'] = str(path.relative_to(args.data))
                row['status'] = 'scanned'
            except Exception as exc:
                row = {'file': str(path.relative_to(args.data)), 'status': 'failed', 'error': repr(exc)}
            results.append(row)
            log.write(json.dumps(row, ensure_ascii=False, allow_nan=False)+'\n')
            log.flush()
            if (i+1) % 100 == 0 or i+1 == len(files):
                print(f'Scanned {i+1}/{len(files)} CSV files', flush=True)
    zone = args.data/'20220901-20230228_zone-cleaned-aggregated'
    comparisons = []
    for path in sorted((zone/'charge_1hour').glob('*.csv')):
        hourly = pd.read_csv(path, index_col='time', parse_dates=['time'])
        five = pd.read_csv(zone/'charge_5min'/path.name, index_col='time', parse_dates=['time'])
        assert set(hourly.columns) == set(five.columns)
        five = five[hourly.columns]
        # 核对口径：小时重采样分别测试求和和求均值；下方 1e-6 是一致性判断容差，不用于填补缺失。
        for aggregation in ['sum','mean']:
            reconstructed = getattr(five.resample('h'), aggregation)().reindex(hourly.index)
            delta = reconstructed.to_numpy()-hourly.to_numpy()
            comparisons.append({'file': path.name, 'aggregation': aggregation, 'rows': len(hourly), 'mean_absolute_difference': float(np.nanmean(np.abs(delta))), 'max_absolute_difference': float(np.nanmax(np.abs(delta))), 'allclose_1e-6': bool(np.allclose(reconstructed, hourly, atol=1e-6, rtol=1e-6, equal_nan=True)), 'relative_total_difference': float((reconstructed.to_numpy().sum()-hourly.to_numpy().sum())/max(hourly.to_numpy().sum(),1e-12))})
    pd.DataFrame(comparisons).to_csv(args.output/'five-minute-to-hourly.csv', index=False)
    station = pd.read_csv(zone/'station_information.csv')
    zones = pd.read_csv(zone/'zone-information.csv')
    raw = args.data/'20220901-20230228_station-raw'
    original_stations = pd.read_csv(raw/'station_information.csv')
    piles = pd.read_csv(raw/'pile_rated_power.csv')
    adj = pd.read_csv(zone/'adj.csv')
    dist = pd.read_csv(zone/'distance.csv')
    links = {'clean_station_rows': len(station), 'raw_station_rows': len(original_stations), 'zone_rows': len(zones), 'pile_rows': len(piles), 'clean_station_unique_ids': int(station.station_id.nunique()), 'raw_station_unique_ids': int(original_stations.station_id.nunique()), 'clean_station_unknown_zones': sorted(set(station.TAZID)-set(zones.TAZID)), 'clean_station_ids_absent_from_raw': sorted(set(station.station_id)-set(original_stations.station_id)), 'raw_files_missing_station_metadata': sorted({int(p.stem) for p in (raw/'charge_5min').glob('*.csv')}-set(original_stations.station_id)), 'pile_station_ids_absent_from_raw': sorted(set(piles.station_id)-set(original_stations.station_id)), 'adj_shape': list(adj.shape), 'distance_shape': list(dist.shape), 'adj_distance_columns_equal': list(adj.columns)==list(dist.columns), 'adj_unique_values': np.unique(adj.to_numpy()).tolist(), 'adj_symmetric': bool(np.allclose(adj,adj.T)), 'distance_symmetric': bool(np.allclose(dist,dist.T)), 'distance_diagonal_zero': bool(np.allclose(np.diag(dist),0)), 'zone_row_order_equals_matrix_columns': zones.TAZID.astype(str).tolist()==list(dist.columns), 'invalid_zone_coordinates': zones.loc[~(zones.longitude.between(113,115.5)&zones.latitude.between(22,23.5))].to_dict('records')}
    valid = [r for r in results if r['status']=='scanned']
    raw_series = [r for r in valid if 'station-raw' in r['file'] and 'charge_5min' in r['file']]
    summary = {'status':'completed' if len(valid)==len(results) else 'completed_with_read_failures', 'csv_count':len(results), 'total_bytes':sum(r.get('bytes',0) for r in results), 'read_failures':[r for r in results if r['status']=='failed'], 'files_with_missing_values':sum(r['missing_cells']>0 for r in valid), 'files_with_negative_values':sum(r['negative_numeric_cells']>0 for r in valid), 'files_with_infinite_values':sum(r['infinite_numeric_cells']>0 for r in valid), 'raw_station_time_series': {'files':len(raw_series), 'rows':sum(r['rows'] for r in raw_series), 'files_with_duplicate_times':sum(r.get('duplicate_times',0)>0 for r in raw_series), 'files_with_time_gaps_over_5min':sum(r.get('gaps_over_5min',0)>0 for r in raw_series), 'files_with_missing_cells':sum(r['missing_cells']>0 for r in raw_series)}, 'relations':links, 'aggregation_comparisons':comparisons, 'interpretation':'Readability and consistency audit, not reproduction of upstream cleaning. Missing raw observations and alternative aggregation definitions require interpretation; no raw values were changed.'}
    (args.output/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    print(json.dumps(summary,ensure_ascii=False,indent=2),flush=True)


if __name__=='__main__':
    main()
