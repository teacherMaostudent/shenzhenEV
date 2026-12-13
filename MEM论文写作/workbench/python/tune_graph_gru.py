"""Bounded, validation-only search followed by one full evaluation."""
import json
from statistics import mean
import subprocess
import sys
from time import perf_counter


# Interleave parameters so smaller budgets still probe different causes of error.
PROPOSALS = (
    {'learningRate': 100}, {'hidden': 32}, {'lookback': 48}, {'peakWeight': 30},
    {'distanceScale': 100}, {'weightDecay': 10}, {'layers': 2, 'dropoutPercent': 10},
    {'batch': 16}, {'stride': 6}, {'optimizer': 1}, {'clipNorm': 25},
    {'dayInit': 50}, {'weekInit': 50}, {'selfEdge': 20}, {'neighborEdge': 5},
    {'spatialSmooth': 5}, {'learningRate': 600}, {'hidden': 64},
    {'lookback': 72}, {'distanceScale': 25}, {'peakWeight': 50}, {'batch': 4},
    {'stride': 24}, {'weightDecay': 100}, {'optimizer': 2}, {'clipNorm': 100},
    {'layers': 1, 'dropoutPercent': 0}, {'layers': 2, 'dropoutPercent': 0},
    {'hidden': 8}, {'lookback': 12}, {'learningRate': 200}, {'dayInit': 15},
    {'weekInit': 85}, {'peakWeight': 0}, {'clipNorm': 0}, {'batch': 8},
    {'distanceScale': 50}, {'stride': 12}, {'weightDecay': 0}, {'optimizer': 0},
)


def write_json(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf8')


def tune(worker, data, directory, submitted):
    budget = submitted['autoTrials']
    tolerance = submitted['autoPeakTolerance'] / 100
    baseline = {key: value for key, value in submitted.items() if not key.startswith('auto')}
    baseline['smoke'] = 0
    work = directory / 'tuning'
    work.mkdir()

    def execute(name, values, validation_only):
        trial = work / name
        trial.mkdir()
        write_json(trial / 'parameters.json', {'values': values})
        mode = 'graph-gru-validation' if validation_only else 'graph-gru'
        print(f'[tuning] {name}: {json.dumps(values)}', flush=True)
        started = perf_counter()
        subprocess.run([sys.executable, '-I', '-X', 'utf8', str(worker), mode, str(data), str(trial)], check=True)
        return trial / 'artifacts', round(perf_counter() - started, 2)

    def evaluate(name, values, seed_count):
        artifacts, seconds = execute(name, dict(values, seedCount=seed_count), True)
        rows = json.loads((artifacts / 'validation.json').read_text(encoding='utf8'))
        result = dict(trial=name, values=values, seeds=rows, seconds=seconds,
                      mae=mean(row['MAE'] for row in rows), peak_mae=mean(row['Peak_MAE'] for row in rows))
        print(f"[tuning] {name}: validation MAE={result['mae']:.3f}, Peak MAE={result['peak_mae']:.3f}", flush=True)
        return result

    screening_base = evaluate('screen-01', baseline, 1)
    screening = [screening_base]
    screen_peak_limit = screening_base['peak_mae'] * (1 + tolerance)
    incumbent = screening_base
    visited = {tuple(sorted(baseline.items()))}
    for changes in PROPOSALS:
        if len(screening) >= budget:
            break
        candidate = dict(incumbent['values'], **changes)
        signature = tuple(sorted(candidate.items()))
        if signature in visited:
            continue
        visited.add(signature)
        result = evaluate(f'screen-{len(screening) + 1:02d}', candidate, 1)
        screening.append(result)
        if result['peak_mae'] <= screen_peak_limit and result['mae'] < incumbent['mae']:
            incumbent = result

    # Re-evaluate the same configurations on the same seeds before selecting.
    ranked = sorted(screening[1:], key=lambda row: (row['peak_mae'] > screen_peak_limit, row['mae']))
    finalists = [screening_base, *ranked[:2]]
    seed_count = baseline['seedCount']
    confirmed = []
    for index, trial in enumerate(finalists, 1):
        result = trial.copy() if seed_count == 1 else evaluate(f'confirm-{index:02d}', trial['values'], seed_count)
        result['screen_trial'] = trial['trial']
        confirmed.append(result)
    peak_limit = confirmed[0]['peak_mae'] * (1 + tolerance)
    winner = min((row for row in confirmed if row['peak_mae'] <= peak_limit), key=lambda row: row['mae'])
    report = dict(metric='mean validation MAE across seeds', peak_tolerance_percent=submitted['autoPeakTolerance'],
                  confirmation_peak_limit=peak_limit, screening_budget=budget, screening=screening,
                  confirmation=confirmed, winner=winner)
    write_json(work / 'selection.json', report)
    print(f"[tuning] winner: {winner['trial']}; running full training and test evaluation", flush=True)
    artifacts, seconds = execute('final', winner['values'], False)
    report['final_seconds'] = seconds
    write_json(artifacts / 'tuning_report.json', report)
    artifacts.rename(directory / 'artifacts')
