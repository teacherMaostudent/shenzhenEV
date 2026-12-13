"""Re-rank the archived feasible fusion layouts for four preference scenarios."""
import argparse
import csv
import math
from pathlib import Path

# 调参：权重顺序为成本、覆盖、距离；只对同一批 30 个可行归档布局重排序，不重新选址。
PROFILES = {
    'balanced': (0.34, 0.42, 0.24),
    'coverage': (0.25, 0.55, 0.20),
    'distance': (0.25, 0.30, 0.45),
    'cost': (0.55, 0.30, 0.15),
}
METRICS = ('cost', 'coverage', 'distance_km')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ranking', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    with args.ranking.open(encoding='utf-8-sig', newline='') as source:
        rows = [row for row in csv.DictReader(source) if row['feasible'] == 'True']
    if sorted(int(row['rank']) for row in rows) != list(range(1, 31)):
        raise ValueError('Expected the 30 independently checked fusion layouts')
    columns = [[float(row[key]) for row in rows] for key in METRICS]
    norms = [math.hypot(*column) for column in columns]
    with args.output.open('w', encoding='utf-8', newline='') as target:
        writer = csv.writer(target)
        writer.writerow(['profile', 'cost_weight', 'coverage_weight', 'distance_weight',
                         'profile_rank', 'original_rank', 'site_ids', 'chargers',
                         'cost_cny', 'modeled_coverage_fraction', 'modeled_distance_km', 'topsis'])
        for profile, weights in PROFILES.items():
            weighted = [[value / norm * weight for value in column]
                        for column, norm, weight in zip(columns, norms, weights)]
            positive = (min(weighted[0]), max(weighted[1]), min(weighted[2]))
            negative = (max(weighted[0]), min(weighted[1]), max(weighted[2]))
            scores = []
            for row, point in zip(rows, zip(*weighted)):
                best = math.dist(point, positive)
                worst = math.dist(point, negative)
                scores.append((worst / (best + worst), row))
            scores.sort(key=lambda item: (-item[0], int(item[1]['rank'])))
            for rank, (score, row) in enumerate(scores, 1):
                writer.writerow([profile, *weights, rank, row['rank'], row['site_ids'],
                                 row['chargers'], *(row[key] for key in METRICS), f'{score:.10f}'])


if __name__ == '__main__':
    main()
