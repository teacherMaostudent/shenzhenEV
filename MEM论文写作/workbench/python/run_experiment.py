"""Allowlisted adapters; overrides are confined to this worker process."""
import json
from pathlib import Path
import sys


def main():
    kind, data, directory, *parent = sys.argv[1:]
    data, directory = Path(data), Path(directory)
    parameters = json.loads((directory / 'parameters.json').read_text(encoding='utf8'))
    values = parameters['values']
    out = directory / 'artifacts'
    volume = data / 'charge_1hour/volume.csv'
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root))
    if kind == 'graph-gru' and values.get('autoTune'):
        from workbench.python.tune_graph_gru import tune
        tune(Path(__file__).resolve(), data, directory, values)
        return
    if kind in ('graph-gru', 'graph-gru-validation'):
        from scripts.forecasting import train_direct_fusion as task
        task.HIDDEN, task.BATCH, task.EPOCHS, task.STRIDE = (values[k] for k in ('hidden', 'batch', 'epochs', 'stride'))
        task.LOOKBACK = values.get('lookback', 24)
        task.DISTANCE_SCALE = values.get('distanceScale', 50) / 10
        task.LAYERS = values.get('layers', 1)
        task.DROPOUT = values.get('dropoutPercent', 0) / 100
        task.OPTIMIZER = ('Adam', 'AdamW', 'RMSprop')[values.get('optimizer', 0)]
        task.LEARNING_RATE = values.get('learningRate', 300) / 100000
        task.FUSION_LEARNING_RATE = values.get('fusionLearningRate', 2500) / 100000
        task.WEIGHT_DECAY = values.get('weightDecay', 0) / 100000
        task.CLIP_NORM = values.get('clipNorm', 50) / 10
        task.PEAK_WEIGHT = values.get('peakWeight', 15) / 100
        task.SELF_EDGE = values.get('selfEdge', 10) / 10
        task.NEIGHBOR_EDGE = values.get('neighborEdge', 10) / 10
        task.PEAK_QUANTILE = values.get('peakPercentile', 90) / 100
        task.SPATIAL_SMOOTH = values.get('spatialSmooth', 0) / 100
        task.DAY_INIT = values.get('dayInit', 30) / 100
        task.WEEK_INIT = values.get('weekInit', 70) / 100
        task.FUSION_INIT = values.get('fusionInit', 80) / 100
        seed = values.get('seed', 42)
        task.SEEDS = tuple(range(seed, seed + values.get('seedCount', 3)))
        args = ['--data', str(data), '--out', str(out), '--threads', str(values['threads'])]
        if values['smoke']:
            args.append('--smoke')
        if kind == 'graph-gru-validation':
            args.append('--validation-only')
    elif kind == 'phase-wma':
        import numpy as np
        from scripts.forecasting import calibrate_phase_wma as task
        task.GRID = np.linspace(0, 1, values['gridPoints'])
        args = ['--volume', str(volume), '--neural-run', parent[0], '--out', str(out)]
        for key, flag, default in [('dayWindow', '--day-window', 14), ('weekWindow', '--week-window', 4),
                                   ('levelWindow', '--level-window', 24), ('wmaPower', '--power-tenths', 10)]:
            args.extend((flag, str(values.get(key, default))))
    elif kind == 'residual-wma':
        from scripts.forecasting import evaluate_residual_wma as task
        task.TUNE_WEEKS, task.TEST_WEEKS = values['tuneWeeks'], values['testWeeks']
        args = ['--volume', str(volume), '--out', str(out)]
    elif kind == 'publish':
        from scripts.forecasting import issue_phase_wma_forecast as task
        branch = ('day14_wma', 'week4_wma', 'level24_wma', 'day14_sma', 'week4_sma')[values['branch']]
        scheme = ('global', 'three_band')[values['scheme']]
        args = ['--scenario', '--data', str(data), '--neural-run', parent[0], '--phase-run', parent[1],
                '--out', str(out), '--branch', branch, '--scheme', scheme, '--threads', str(values['threads'])]
        if values['manualPercent'] >= 0:
            args += ['--manual-percent', str(values['manualPercent'])]
        if values.get('ensembleMode') == 1:
            args += ['--ensemble-weights', *(str(values[k]) for k in ('ensembleFirst', 'ensembleSecond', 'ensembleThird'))]
    elif kind == 'capacity':
        from scripts.data import derive_pile_throughput as task
        args = ['--raw', str(data), '--output', str(out), '--min-days', str(values['minDays']),
                '--min-piles', str(values['minPiles']), '--percentiles', *(str(values[k]) for k in ('low', 'mid', 'high'))]
    elif kind == 'spatial':
        from scripts.siting import validate_spatial_baselines as task
        keys = {'sites': 'sites', 'radiusM': 'radius-m', 'historyWeeks': 'history-weeks', 'coveragePercent': 'coverage-percent',
                'population': 'population', 'generations': 'generations', 'seed': 'seed', 'seedCount': 'seed-count'}
        args = ['--data-dir', str(data), '--output', str(out)]
        for key, flag in keys.items():
            args += ['--' + flag, str(values[key])]
    elif kind == 'siting':
        from scripts.siting import rerun_phase_wma_siting as task
        config = directory / 'siting-config.json'
        siting_config = dict(values)
        if 'capacityInput' in parameters:
            siting_config['capacityInput'] = parameters['capacityInput']
        config.write_text(json.dumps(siting_config, indent=2), encoding='utf8')
        paths = json.loads((root / 'project-paths.json').read_text(encoding='utf-8-sig'))
        args = ['--scenario-config', str(config), '--source', str((root / paths['solverSource']).resolve()),
                '--archive', str((root / paths['fullSystemArchive']).resolve()), '--data', str(data),
                '--forecast', parent[0], '--out', str(out)]
    else:
        raise ValueError('Unknown experiment type')
    sys.argv = [task.__file__, *args]
    task.main()


if __name__ == '__main__':
    main()
