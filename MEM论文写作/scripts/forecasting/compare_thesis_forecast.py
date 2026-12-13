"""Compare the archived thesis forecaster and saved Graph-GRU+WMA predictions."""
import argparse
import csv
from dataclasses import replace
from hashlib import file_digest
import json
from pathlib import Path
import sys

import numpy as np

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT.parent / 'src'))
from urbanev_stwma.data import load_dataset_from_directory
from urbanev_stwma.forecasting import STGATBiGRUForecaster
from urbanev_stwma.governance import build_multi_view_graph


def score(truth, forecast, peak):
    error = np.abs(forecast - truth)
    return np.array([error.mean(), error[peak].mean(), np.sqrt(np.square(error).mean())])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('data', 'trained', 'archive', 'out'):
        parser.add_argument(f'--{name}', type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads((args.trained / 'manifest.json').read_text(encoding='utf-8'))
    for key, path in [('volume', 'charge_1hour/volume.csv'), ('adj', 'adj.csv'), ('distance', 'distance.csv')]:
        with (args.data / path).open('rb') as stream:
            if file_digest(stream, 'sha256').hexdigest() != manifest['data_hashes'][key]:
                raise ValueError(f'Training data hash differs for {path}')
    dataset = load_dataset_from_directory(args.data)
    graph = build_multi_view_graph(dataset)
    forecaster = STGATBiGRUForecaster()
    with (args.archive / 'intermediate/05_stgnn_backtest_metrics.csv').open(encoding='utf-8-sig', newline='') as stream:
        archived = {row['metric']: float(row['value']) for row in csv.DictReader(stream)}
    backtest = forecaster.backtest(dataset, graph, horizon=24)
    for key in ('MAE', 'RMSE', 'Peak-MAE'):
        np.testing.assert_allclose(backtest[key], archived[key], rtol=0, atol=0.000051, err_msg=key)

    dates = np.array(dataset.times, dtype='datetime64[ns]')
    zone_index = {int(zone.district.removeprefix('TAZ-')): i for i, zone in enumerate(dataset.zones)}
    demand = np.asarray(dataset.demand)
    seeds = manifest['seeds']
    peak_quantile = manifest.get('peak_quantile', 0.90)
    with np.load(args.trained / 'predictions.npz', allow_pickle=False) as saved:
        columns = [zone_index[zone] for zone in saved['tazid']]
        timestamps = saved['test_timestamps']
        origins = np.searchsorted(dates, timestamps[:, 0])
        horizon = timestamps.shape[1]
        indices = origins[:, None] + np.arange(horizon)
        np.testing.assert_array_equal(dates[indices], timestamps)
        truth = saved['test_truth']
        np.testing.assert_allclose(demand[indices][:, :, columns], truth, rtol=0, atol=1e-10)
        peak = saved['test_peak']
        thresholds = np.stack([np.quantile(demand[:origin, columns], peak_quantile, axis=0) for origin in origins])
        threshold_grid = thresholds[:, None, :]
        away_from_threshold = ~np.isclose(truth, threshold_grid, rtol=0, atol=1e-10)
        np.testing.assert_array_equal(peak[away_from_threshold], (truth >= threshold_grid)[away_from_threshold])
        new_predictions = [saved[f'graph_gru_wma_{seed}_test'] for seed in seeds]

    old_predictions = []
    for origin in origins:
        history = replace(dataset, times=dataset.times[:origin], demand=dataset.demand[:origin])
        old_predictions.append(forecaster.fit(history, graph).predict(horizon).demand_hat)
    old_predictions = np.asarray(old_predictions)[:, :, columns]
    rows = []
    for period, selection in [('all', slice(None)), *[(str(date)[:10], i) for i, date in enumerate(timestamps[:, 0])]]:
        actual, mask = truth[selection], peak[selection]
        baseline = score(actual, old_predictions[selection], mask)
        individual = np.array([score(actual, prediction[selection], mask) for prediction in new_predictions])
        candidate = individual.mean(axis=0)
        for metric, old, new, wins in zip(('MAE', 'Peak MAE', 'RMSE'), baseline, candidate, (individual < baseline).sum(axis=0)):
            rows.append(dict(period=period, metric=metric, thesis=old, graph_gru_wma=new,
                             change_pct=100 * (new / old - 1), seeds_improved=wins, seeds_total=len(seeds)))
    args.out.mkdir(parents=True, exist_ok=False)
    with (args.out / 'comparison.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    notes = dict(thesis_archive=str(args.archive), trained_artifacts=str(args.trained),
                 archived_24h_reproduction=backtest, test_start=str(timestamps[0, 0]),
                 test_end=str(timestamps[-1, -1]), horizon=horizon, weeks=len(origins), zones=len(columns),
                 peak_quantile=peak_quantile, seeds=seeds)
    (args.out / 'comparison_metadata.json').write_text(json.dumps(notes, indent=2), encoding='utf-8')
    for row in rows[:3]:
        print('{metric}: {thesis:.4f} -> {graph_gru_wma:.4f} ({change_pct:+.2f}%)'.format(**row))


if __name__ == '__main__':
    main()
