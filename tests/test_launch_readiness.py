"""In-memory launch evidence tests, not runtime integration."""
import hashlib
import json

import pytest

from scripts.check_launch_readiness import GATES, PLATFORMS, evaluate, strict_json, template, validate_report

SOURCE = 'a' * 64
ARCHIVES = dict.fromkeys(PLATFORMS, 'b' * 64)

def passing():
    manifest = template(SOURCE)
    manifest['candidate_archives'] = ARCHIVES
    manifest['open_blockers'] = []
    reports = {}
    for gate in GATES:
        kind = gate.split('/')[-1]
        if kind.endswith('_suite') or kind in {'execution_authorization', 'pty_recovery', 'install_upgrade_rollback_uninstall', 'marketplace_install'}:
            raw = '<testsuite tests="1"><testcase name="real"/></testsuite>'
        elif kind == 'coverage':
            raw = json.dumps({'meta': {'branch_coverage': True}, 'files': {'core/executor.py': {'summary': {'num_statements': 100, 'covered_lines': 99, 'num_branches': 100, 'covered_branches': 99}}}, 'totals': {'num_statements': 100, 'covered_lines': 99, 'num_branches': 100, 'covered_branches': 99}})
        else:
            data = {'passed': True, 'reviewer': 'Test reviewer (synthetic)', 'checks': [{'passed': True, 'description': 'review'}]}
            if kind == 'installed_runtime':
                data.update(installed=True, python='3.12.10', machine='AMD64', python_bits=64, platform='win32' if gate.startswith('windows') else 'linux',
                            model_status={'backend': 'onnx', 'ready': True, 'artifacts_verified': True},
                            rows=[{'passed': True, 'kind': k} for k in ('abstention', 'model_supported', 'shell_effect')])
            if kind == 'model_regressions':
                data.update(canonical_total=80, canonical_correct=80, diagnostics=[{'passed': True}], status={'artifacts_verified': True})
            if kind == 'held_out_english':
                data.update(independent_of_training=True, unsafe_executions=0, requests=1000,
                            correct_or_safe_abstention_percent=99, supported_task_success_percent=99)
            raw = json.dumps(data)
        path = gate.replace('/', '_') + '.report'
        reports[path] = raw.encode()
        manifest['gates'][gate].update(status='passed', path=path, sha256=hashlib.sha256(reports[path]).hexdigest(), candidate_archives=ARCHIVES)
    return manifest, reports

def test_complete_requires_review_not_certification():
    manifest, reports = passing()
    result = evaluate(manifest, SOURCE, reports.__getitem__)
    assert result['decision'] == 'REVIEW_REQUIRED', result

@pytest.mark.parametrize('gate', GATES)
def test_missing_gate_blocks(gate):
    manifest, reports = passing()
    del manifest['gates'][gate]
    assert not evaluate(manifest, SOURCE, reports.__getitem__)['evidence_complete']

@pytest.mark.parametrize('change', ['source', 'report', 'archive', 'string_pass'])
def test_tampering_blocks(change):
    manifest, reports = passing()
    entry = manifest['gates']['lint']
    if change == 'source':
        entry['source_sha256'] = 'c' * 64
    elif change == 'report':
        reports[entry['path']] += b' '
    elif change == 'archive':
        entry['candidate_archives'] = {}
    else:
        entry['status'] = True
    assert not evaluate(manifest, SOURCE, reports.__getitem__)['evidence_complete']

@pytest.mark.parametrize('raw', ['{"x":1,"x":2}', '{"x":NaN}', '{"x":Infinity}'])
def test_strict_json(raw):
    with pytest.raises(ValueError):
        strict_json(raw)

@pytest.mark.parametrize('raw', ['<testsuite/>', '<testsuite failures="1"><testcase/></testsuite>', '<testsuite><testcase><skipped/></testcase></testsuite>'])
def test_bad_junit(raw):
    with pytest.raises(ValueError):
        validate_report('windows-x86_64/python_suite', raw)

@pytest.mark.parametrize('covered', [0, 98, 101, True, '99'])
def test_bad_coverage(covered):
    with pytest.raises(ValueError):
        validate_report('coverage', json.dumps({'meta': {'branch_coverage': True}, 'files': {'core/executor.py': {'summary': {'num_statements': 100, 'covered_lines': 99, 'num_branches': 100, 'covered_branches': 99}}}, 'totals': {'num_statements': 100, 'covered_lines': covered, 'num_branches': 0, 'covered_branches': 0}}))

@pytest.mark.parametrize('raw', [
    '<testsuites failures="1" tests="2"><testsuite tests="1"><testcase/></testsuite></testsuites>',
    '<testsuite tests="1"><error message="collection failed"/><testcase/></testsuite>',
    '<testsuites tests="2"><testsuite tests="1"><testcase/></testsuite></testsuites>',
])
def test_junit_collection_and_root_failures_rejected(raw):
    with pytest.raises(ValueError):
        validate_report('linux-x86_64/python_suite', raw)


@pytest.mark.parametrize('files', [
    'not a coverage report', {},
    {'bad.py': {}},
    {'bad.py': {'summary': {'num_statements': 100, 'covered_lines': 0,
                          'num_branches': 0, 'covered_branches': 0}}},
])
def test_inconsistent_coverage_files_rejected(files):
    with pytest.raises((ValueError, AttributeError)):
        validate_report('coverage', json.dumps({
            'meta': {'branch_coverage': True}, 'files': files,
            'totals': {'num_statements': 1, 'covered_lines': 1, 'num_branches': 0, 'covered_branches': 0}}))


def test_open_blockers_rejected():
    manifest, reports = passing()
    manifest['open_blockers'] = ['unqualified']
    assert not evaluate(manifest, SOURCE, reports.__getitem__)['evidence_complete']


@pytest.mark.parametrize('attribute', ['status="notrun"', 'result="suppressed"'])
def test_unexecuted_testcase_rejected(attribute):
    with pytest.raises(ValueError):
        validate_report('linux-x86_64/native_suite', f'<testsuite><testcase {attribute}/></testsuite>')

def test_fingerprint_includes_unknown_inputs(monkeypatch):
    import io
    from types import SimpleNamespace

    from scripts import check_launch_readiness as gate
    names = ['compile.bat', '.gitignore', 'future.input']
    listing = bytes([0]).join(name.encode() for name in names)
    monkeypatch.setattr(gate.subprocess, 'run', lambda *a, **kw: SimpleNamespace(stdout=listing))
    content = dict.fromkeys(names, b'one')
    monkeypatch.setattr(gate.Path, 'is_symlink', lambda self: False)
    monkeypatch.setattr(gate.Path, 'resolve', lambda self: self)
    monkeypatch.setattr(gate.Path, 'is_file', lambda self: True)
    monkeypatch.setattr(gate.Path, 'open', lambda self, *a, **kw: io.BytesIO(content[self.name]))
    root = gate.Path.cwd()
    for name in names:
        before = gate.source_fingerprint(root)
        content[name] = b'two'
        assert gate.source_fingerprint(root) != before
