"""Verify the recommended-site totals cited by the current official manuscript."""
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]


def main():
    config = json.loads((ROOT / 'project-paths.json').read_text(encoding='utf-8'))
    manuscript = ROOT / config['manuscript']
    location = manuscript / 'chapters/location-optimization.tex'
    text = location.read_text(encoding='utf-8')
    opening = re.escape(chr(92) + 'begin{table}')
    closing = re.escape(chr(92) + 'end{table}')
    floats = re.findall(opening + '.*?' + closing, text, re.S)
    matches = [table for table in floats if r'\label{tab:recommended-sites}' in table]
    if len(matches) != 1:
        raise SystemExit('Expected exactly one tab:recommended-sites in the official manuscript.')
    sites = re.findall(r'^\s*(C\d+)\s*&\s*\d+\s*&\s*(\d+)\s*&', matches[0], re.M)
    if not sites or len({site for site, _ in sites}) != len(sites):
        raise SystemExit('The recommendation table has no recognized rows or has duplicate site IDs.')
    expected = (len(sites), sum(int(piles) for _, piles in sites))
    claims = []
    for relative in ('main.tex', 'chapters/location-optimization.tex',
                     'chapters/urbanev-stwma-system.tex', 'chapters/conclusion.tex'):
        for lineno, line in enumerate((manuscript / relative).read_text(encoding='utf-8').splitlines(), 1):
            if line.lstrip().startswith('%'):
                continue
            m = re.search(r'平衡方案推荐\s*(\d+)\s*(?:个\s*站点|站)[、，,]\s*(\d+)\s*(?:个\s*)?桩', line)
            if m:
                counts = (int(m[1]), int(m[2]))
                claims.append({'file': relative, 'line': lineno, 'sites': counts[0],
                               'piles': counts[1], 'matches_table': counts == expected})
    valid = bool(claims) and all(item['matches_table'] for item in claims)
    print(json.dumps({'valid': valid, 'manuscript': config['manuscript'],
                      'table': 'tab:recommended-sites', 'recommended_station_count': expected[0],
                      'total_piles': expected[1], 'claims': claims,
                      'scope': 'Recommendation totals only; not a reproduction of experimental evidence.'},
                     ensure_ascii=False, indent=2))
    return 0 if valid else 1


if __name__ == '__main__':
    raise SystemExit(main())
