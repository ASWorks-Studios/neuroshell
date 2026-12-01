"""Coverage targets include branches and must distinguish >98 from >=98."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.analyze_coverage import analyze


def report(covered=98):
    return {'totals': {'num_statements': 80, 'num_branches': 20, 'covered_lines': 80,
                      'covered_branches': covered - 80, 'missing_lines': 0, 'missing_branches': 100 - covered},
            'files': {'app.py': {'summary': {'percent_covered': covered, 'missing_lines': 0, 'missing_branches': 100 - covered}}}}


@pytest.mark.parametrize('covered,met,remaining', [(98, False, 1), (99, True, 0), (100, True, 0)])
def test_target_is_strict_and_includes_branch_outcomes(covered, met, remaining):
    result = analyze(report(covered))
    assert result['strict_target_met'] is met
    assert result['additional_outcomes_above_target'] == remaining
    assert result['statement_percent'] == 100
    assert result['combined_percent'] == covered
    assert result['additional_outcomes_for_60_percent'] == 0


@pytest.mark.parametrize('target', [100, -1, float('nan'), float('inf')])
def test_invalid_target(target):
    with pytest.raises(ValueError):
        analyze(report(), target)


def test_empty_source_cannot_be_reported_as_complete():
    empty = report()
    empty['totals'].update(num_statements=0, num_branches=0)
    with pytest.raises(ValueError):
        analyze(empty)


def test_cli_writes_same_measurement_without_modifying_input(tmp_path):
    source = tmp_path / 'coverage.json'
    output = tmp_path / 'gap.json'
    source.write_text(json.dumps(report()))
    command = [sys.executable, str(Path(__file__).resolve().parents[1] / 'scripts/analyze_coverage.py'), str(source), '--output', str(output)]
    completed = subprocess.run(command, capture_output=True, text=True, timeout=20)
    assert completed.returncode == 0, completed.stderr
    assert json.loads(output.read_text())['additional_outcomes_above_target'] == 1
    assert json.loads(source.read_text()) == report()
