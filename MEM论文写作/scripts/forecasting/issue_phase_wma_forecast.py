"""Issue a 168-hour Shenzhen forecast with the frozen phase-WMA model."""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import torch

# Support both isolated file execution and package imports from the project root.
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.forecasting.calibrate_phase_wma import BRANCHES, BANDS, branch, choose
from scripts.forecasting import train_direct_fusion as training
from scripts.forecasting.train_direct_fusion import GraphGRU, H, build, forecast, matrix, normalized, sha


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--neural-run', type=Path, required=True)
    parser.add_argument('--phase-run', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--scenario', action='store_true', help='Release an exploratory scenario, not the locked thesis forecast')
    parser.add_argument('--branch', choices=BRANCHES, default='day14_wma')
    parser.add_argument('--scheme', choices=BANDS, default='global')
    parser.add_argument('--manual-percent', type=int, choices=range(101))
    parser.add_argument('--threads', type=int, default=6)
    parser.add_argument('--ensemble-weights', type=int, nargs=3, metavar='WEIGHT')
    args = parser.parse_args()
    if not args.scenario and (args.branch, args.scheme, args.manual_percent, args.ensemble_weights) != ('day14_wma', 'global', None, None):
        parser.error('Changing forecast weights requires --scenario')
    if args.manual_percent is not None and args.scheme != 'global':
        parser.error('Manual weights use the global scheme')
    if not 1 <= args.threads <= 16:
        parser.error('--threads must be between 1 and 16')
    torch.set_num_threads(args.threads)
    torch.set_num_interop_threads(1)
    torch.use_deterministic_algorithms(True)

    neural = json.loads((args.neural_run / 'manifest.json').read_text(encoding='utf8'))
    phase = json.loads((args.phase_run / 'manifest.json').read_text(encoding='utf8'))
    historical = args.neural_run / 'predictions.npz'
    assert sha(historical) == phase['neural_predictions_sha256']
    paths = {name: args.data / file for name, file in (
        ('volume', 'charge_1hour/volume.csv'), ('adj', 'adj.csv'), ('distance', 'distance.csv')
    )}
    hashes = {key: sha(path) for key, path in paths.items()}
    assert hashes == neural['data_hashes'] and hashes['volume'] == phase['volume_sha256']
    assert neural['seeds'] == phase['seeds'] and not neural['smoke']
    # 归档深圳发布入口读取验证期锁定的 60% WMA。调权重先运行校准脚本。
    weights = pd.read_csv(args.phase_run / 'fusion_weights.csv')
    chosen = weights[weights['model'] == f'{args.branch}_{args.scheme}'].sort_values('lead')
    if args.manual_percent is None:
        np.testing.assert_array_equal(chosen['lead'], np.arange(1, H + 1))
        shares = chosen['wma_share'].to_numpy(dtype=float)
    else:
        shares = np.full(H, args.manual_percent / 100)
    if not np.all(np.isfinite(shares) & (shares >= 0) & (shares <= 1)):
        raise ValueError('Invalid fusion weights')
    weight = float(shares[0])
    if not args.scenario:
        assert np.isclose(weight, 0.60) and (shares == weight).all()

    data = pd.read_csv(paths['volume'])
    dates = pd.DatetimeIndex(pd.to_datetime(data.pop('time')))
    assert (dates[1:] - dates[:-1] == pd.Timedelta(hours=1)).all()
    ids = sorted(data.columns, key=int)
    y = data[ids].to_numpy(dtype='float64')
    origin = dates[-1] + pd.Timedelta(hours=1)
    assert origin == pd.Timestamp('2023-03-01 00:00:00') and y.shape == (4344, 275)
    scale = np.maximum(y[dates < pd.Timestamp(neural['validation_start'])].mean(axis=0), 1.0)
    adjacency = matrix(paths['adj'], ids)
    distance_km = matrix(paths['distance'], ids) / 1000
    distance_scale = neural.get('distance_scale_km', training.DISTANCE_SCALE)
    lookback = neural.get('lookback', training.LOOKBACK)
    adj = training.adjacency_channels(adjacency, neural.get('self_edge', 1), neural.get('neighbor_edge', 1))
    dist = normalized(np.exp(-distance_km / distance_scale))

    # The training feature builder expects a target array. Mark unobserved targets
    # as NaNs, then verify that the inputs are independent of these placeholders.
    origins = [len(y) - H, len(y)]
    inference = build(np.vstack((y, np.full((H, len(ids)), np.nan))), origins, scale, adj, dist, lookback=lookback)
    alternate = build(np.vstack((y, np.full((H, len(ids)), 1e6))), origins, scale, adj, dist, lookback=lookback)
    assert all(torch.equal(a, b) for a, b in zip(inference[:-1], alternate[:-1], strict=True))
    branches, wma_power = phase.get('branches', BRANCHES), phase.get('wma_power', 1)
    auxiliary = branch(y, args.branch, branches, wma_power)
    ensemble = None
    if args.ensemble_weights is not None:
        if len(neural['seeds']) != 3 or min(args.ensemble_weights) < 0 or not sum(args.ensemble_weights):
            parser.error('Manual checkpoint weights require three checkpoints and nonnegative weights with a positive sum')
        ensemble = np.asarray(args.ensemble_weights, dtype=float) / sum(args.ensemble_weights)
    tune_ensemble_fusion = ensemble is not None and args.manual_percent is None
    bare, checkpoints = [], {}
    with np.load(historical) as prior:
        np.testing.assert_array_equal(prior['tazid'], np.array(ids, dtype=int))
        np.testing.assert_array_equal(prior['test_timestamps'][-1], dates[-H:].to_numpy())
        for seed in neural['seeds']:
            path = args.neural_run / f'graph_gru-{seed}.pt'
            checkpoint = torch.load(path, map_location='cpu', weights_only=True)
            hidden = int(checkpoint['state']['encoder.weight_hh_l0'].shape[1])
            model = GraphGRU(graph=True, fuse=False, hidden=hidden, layers=neural.get('gru_layers', 1))
            model.load_state_dict(checkpoint['state'])
            backtest, issued = forecast(model, inference, scale, batch=neural.get('batch'))
            np.testing.assert_allclose(backtest, prior[f'graph_gru_{seed}_test'][-1], rtol=3e-6, atol=3e-5)
            bare.append(issued)
            checkpoints[str(seed)] = {'epoch': checkpoint['epoch'], 'sha256': sha(path)}
        if tune_ensemble_fusion:
            val_seeds = np.stack([prior[f'graph_gru_{seed}_val'] for seed in neural['seeds']])
            val_origins = dates.get_indexer(prior['val_timestamps'][:, 0])
            assert (val_origins >= 0).all()
            val_aux = np.stack([branch(y[:o], args.branch, branches, wma_power) for o in val_origins])
            val_ensemble = np.average(val_seeds, axis=0, weights=ensemble)[None, ...]
            shares, ensemble_grid = choose(val_ensemble, val_aux, prior['val_truth'], args.scheme,
                                           grid=phase.get('weight_grid'))
            weight = float(shares[0])
    bare = np.stack(bare)
    fused = (1 - shares[None, :, None]) * bare + shares[None, :, None] * auxiliary[None, :, :]
    results = {'graph_gru': np.average(bare, axis=0, weights=ensemble), 'same_hour_wma': auxiliary,
               'phase_fusion': np.average(fused, axis=0, weights=ensemble)}
    dates_out = pd.date_range(origin, periods=H, freq='h')
    assert all(p.shape == (H, 275) and np.isfinite(p).all() and (p >= 0).all() for p in results.values())

    args.out.mkdir(parents=True, exist_ok=False)
    for name, prediction in results.items():
        pd.DataFrame(prediction, index=dates_out, columns=ids).rename_axis('time').to_csv(args.out / f'{name}_hourly.csv')
    pd.DataFrame({'tazid': np.array(ids, dtype=int), **{name: p.sum(axis=0) for name, p in results.items()}}).to_csv(args.out / 'weekly_totals.csv', index=False)
    np.savez_compressed(args.out / 'seed_forecasts.npz', tazid=np.array(ids, dtype=int), timestamps=dates_out.to_numpy(), bare=bare, fused=fused)
    summary = dict(start=str(origin), end=str(dates_out[-1]), zones=275, hours=H,
                   seeds=neural['seeds'], ensemble='arithmetic mean of the frozen checkpoints',
                   wma_share=weight, weights_sha256=sha(args.phase_run / 'fusion_weights.csv'), data_sha256=hashes,
                   checkpoints=checkpoints, final_backtest_reproduced=True, unobserved_targets_excluded=True,
                   observed_future=False, forecast_sums={name: float(p.sum()) for name, p in results.items()})
    if args.scenario:
        summary.update(scenario=True, branch=args.branch, scheme=args.scheme, wma_branch_config=branches[args.branch], wma_power=wma_power,
                       ensemble='equal' if ensemble is None else 'manual relative weights',
                       ensemble_weights=dict(zip(map(str, neural['seeds']),
                           [1 / len(neural['seeds'])] * len(neural['seeds']) if ensemble is None else ensemble.tolist())),
                       weight_source=('manual' if args.manual_percent is not None else
                                      'validation_weighted_ensemble' if tune_ensemble_fusion else 'validation'),
                       wma_share=weight if (shares == weight).all() else None, wma_share_by_lead=shares.tolist())
        if tune_ensemble_fusion:
            summary['ensemble_validation_grid'] = ensemble_grid
    (args.out / 'manifest.json').write_text(json.dumps(summary, indent=2), encoding='utf8')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
