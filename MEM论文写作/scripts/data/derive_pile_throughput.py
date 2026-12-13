"""Derive observed per-pile daily energy throughput from raw UrbanEV data.

Read-only. `volume` is kWh dispensed per 5-minute interval at a station;
`charge_count` is that station's pile count. Daily throughput per pile =
(total observed volume) / (distinct days with data x pile count). Missing
volume intervals are treated as zero energy, so this is a demand-limited
lower bound, not a rated grid capacity.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path
import numpy as np
import pandas as pd


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--raw', type=Path, required=True, help='.../20220901-20230228_station-raw')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--percentiles', type=int, nargs='+', default=[5, 10, 25, 50, 75, 90, 95])
    parser.add_argument('--min-days', type=int, default=1, help='Require this many days with measured volume')
    parser.add_argument('--min-piles', type=int, default=1)
    args = parser.parse_args()
    if not all(1 <= p <= 99 for p in args.percentiles) or not 1 <= args.min_days <= 181 or not 1 <= args.min_piles <= 200:
        parser.error('Invalid percentiles or station filter')
    raw = args.raw.resolve()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    si = pd.read_csv(raw/'station_information.csv', dtype={'station_id': str, 'TAZID': str})
    pp = pd.read_csv(raw/'pile_rated_power.csv', dtype={'station_id': str})
    charge_dir = raw/'charge_5min'
    files = sorted(charge_dir.glob('*.csv'), key=lambda p: int(p.stem))
    if not files:
        raise ValueError('No station CSV files in charge_5min')
    print(f'Reading {len(files)} station files', flush=True)
    rows = []
    for index, path in enumerate(files, 1):
        station_id = path.stem
        frame = pd.read_csv(path, usecols=['time', 'volume'])
        volume = pd.to_numeric(frame['volume'], errors='coerce').to_numpy()
        times = pd.to_datetime(frame['time'], errors='coerce')
        present = ~np.isnan(volume)
        total_volume = float(np.nansum(volume))
        distinct_days = times[present].dt.normalize().nunique() if present.any() else 0
        rows.append({'station_id': station_id, 'total_volume_kwh': total_volume,
                     'present_intervals': int(present.sum()), 'total_intervals': int(len(volume)),
                     'distinct_days': int(distinct_days)})
        if index % 100 == 0 or index == len(files):
            print(f'Read {index}/{len(files)} station files', flush=True)
    throughput = pd.DataFrame(rows).merge(si[['station_id', 'charge_count', 'slow_count', 'fast_count']], on='station_id', how='left')
    throughput['has_data'] = throughput.distinct_days > 0
    # 有效站点必须有观测日且桩数大于零；日均以有记录的日期数作分母，不以整个日历跨度作分母。
    valid = throughput[(throughput.distinct_days >= args.min_days) & (throughput.charge_count >= args.min_piles)].copy()
    if valid.empty:
        raise ValueError('No stations meet the observed-day and pile-count filters')
    valid['daily_per_pile_kwh'] = valid.total_volume_kwh / (valid.distinct_days * valid.charge_count)
    valid['daily_per_station_kwh'] = valid.total_volume_kwh / valid.distinct_days
    # 汇报分位数；重建选址的情景分位数另外由 schema/reconstruction.config.json 控制。
    percentiles = sorted(set(args.percentiles))
    def quantiles(series):
        return {f'p{int(p)}': float(series.quantile(p / 100)) for p in percentiles}
    per_pile = valid.daily_per_pile_kwh
    per_station = valid.daily_per_station_kwh
    dc_power = pp[pp.pileType == 'DC'].power
    ac_power = pp[pp.pileType == 'AC'].power
    total_volume_all = float(throughput.total_volume_kwh.sum())
    report = {
        'scope': 'Observed energy throughput per pile, derived from raw 5-minute volume and station pile counts; demand-limited lower bound, not rated capacity',
        'station_files': len(files),
        'station_metadata_rows': len(si),
        'stations_with_any_volume_data': int(throughput.has_data.sum()),
        'stations_without_volume_data': int((~throughput.has_data).sum()),
        'stations_zero_or_missing_charge_count': int((throughput.charge_count.fillna(0) <= 0).sum()),
        'valid_stations_for_throughput': len(valid),
        'station_filters': {'min_days': args.min_days, 'min_piles': args.min_piles},
        'reported_percentiles': percentiles,
        'missing_volume_intervals_treated_as_zero': True,
        'total_observed_volume_kwh_over_period': total_volume_all,
        'period_approx_days': 181,
        'per_pile_daily_throughput_kwh': {
            'mean': float(per_pile.mean()), 'median': float(per_pile.median()),
            'min': float(per_pile.min()), 'max': float(per_pile.max()), **quantiles(per_pile)},
        'per_station_daily_throughput_kwh': {
            'mean': float(per_station.mean()), 'median': float(per_station.median()),
            'min': float(per_station.min()), 'max': float(per_station.max()), **quantiles(per_station)},
        'rated_power_kw': {
            'all_mean': float(pp.power.mean()), 'all_median': float(pp.power.median()),
            'dc_mean': float(dc_power.mean()), 'dc_median': float(dc_power.median()),
            'ac_mean': float(ac_power.mean()), 'ac_median': float(ac_power.median()),
            'dc_count': int(len(dc_power)), 'ac_count': int(len(ac_power))},
        'input_sha256': {'station_information.csv': sha(raw/'station_information.csv'),
                        'pile_rated_power.csv': sha(raw/'pile_rated_power.csv')},
    }
    valid.sort_values('daily_per_pile_kwh', ascending=False).to_csv(output/'per-station-throughput.csv', index=False)
    (output/'summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
