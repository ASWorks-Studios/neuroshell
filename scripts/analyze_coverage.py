"""Explain a coverage.py JSON report without changing its source set or gate."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path


def analyze(report: dict, target: float = 98.0) -> dict:
    if not math.isfinite(target) or not 0 <= target < 100:
        raise ValueError('Strict target must be between zero and 100 (exclusive)')
    totals = report['totals']
    statements, branches = totals['num_statements'], totals['num_branches']
    covered = totals['covered_lines'] + totals['covered_branches']
    possible = statements + branches
    if possible <= 0:
        raise ValueError('Cannot measure coverage of an empty source set')
    rows = []
    for path, data in report['files'].items():
        summary = data['summary']
        rows.append({'path': path.replace('\\', '/'), 'percent_covered': summary['percent_covered'],
                     'missing_statements': summary['missing_lines'], 'missing_branches': summary['missing_branches'],
                     'missing_outcomes': summary['missing_lines'] + summary['missing_branches']})
    rows.sort(key=lambda row: (-row['missing_outcomes'], row['path']))
    return {'combined_percent': 100 * covered / possible,
            'statement_percent': 100 * totals['covered_lines'] / statements if statements else None,
            'branch_percent': 100 * totals['covered_branches'] / branches if branches else None,
            'covered_outcomes': covered, 'total_outcomes': possible,
            'additional_outcomes_for_60_percent': max(0, math.ceil(possible * .60) - covered),
            'strict_target_percent': target, 'strict_target_met': 100 * covered / possible > target,
            'additional_outcomes_above_target': max(0, math.floor(possible * target / 100) + 1 - covered),
            'missing_statements': totals['missing_lines'], 'missing_branches': totals['missing_branches'],
            'files': rows,
            'interpretation': 'Statement-plus-branch coverage measures executed code outcomes, not correctness or English accuracy. Missing outcomes are counts at this source revision; do not append stale measurements after code changes.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--target', type=float, default=98)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    result = analyze(json.loads(args.report.read_text(encoding='utf-8')), args.target)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({key: value for key, value in result.items() if key != 'files'}, indent=2))
    for row in result['files'][:20]:
        print(f"{row['path']}: {row['percent_covered']:.2f}%; missing {row['missing_statements']} statements + {row['missing_branches']} branches")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
