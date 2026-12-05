"""Fail-closed release evidence inventory; NOT a certification or authenticity verifier.

Reports must describe the same source fingerprint and exact two candidate archives.
A green result means the required reports were supplied and internally consistent,
not that this script independently reproduced their tests or authenticated reviewers.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

PLATFORMS = ('windows-x86_64', 'linux-x86_64')
COMMON = ('lint', 'typing', 'dependency_security', 'sast', 'model_regressions',
          'held_out_english', 'coverage', 'privacy_network', 'accessibility', 'licenses',
          'signing_provenance', 'incident_response', 'release_review')
PER_PLATFORM = ('python_suite', 'native_suite', 'installed_runtime', 'execution_authorization',
                'pty_recovery', 'install_upgrade_rollback_uninstall', 'marketplace_install')
GATES = COMMON + tuple(f'{platform}/{gate}' for platform in PLATFORMS for gate in PER_PLATFORM)
HEX = re.compile(r'[0-9a-f]{64}')



def strict_json(raw: str):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError(f'Duplicate JSON key: {key}')
            result[key] = value
        return result
    def bad_constant(value):
        raise ValueError(f'Invalid JSON number: {value}')
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=bad_constant)


def source_fingerprint(root: Path) -> str:
    """Include all git-tracked and nonignored untracked inputs; put evidence in ignored build/."""
    result = subprocess.run(['git', '-C', str(root), 'ls-files', '-z', '--cached', '--others',
                             '--exclude-standard'], check=True, capture_output=True)
    paths = sorted(set(result.stdout.decode('utf-8').split('\0')) - {''})
    digest = hashlib.sha256()
    for name in paths:
        path = root / name
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError(f'Escaping/symlink source not supported: {name}')
        digest.update(name.encode('utf-8') + b'\0')
        if path.is_file():
            with path.open('rb') as stream:
                if hasattr(hashlib, 'file_digest'):
                    digest.update(hashlib.file_digest(stream, 'sha256').digest())
                else:
                    file_hash = hashlib.sha256()
                    for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                        file_hash.update(chunk)
                    digest.update(file_hash.digest())
        elif not path.exists():
            digest.update(b'DELETED')
        else:
            raise ValueError(f'Non-regular source input: {name}')
    return digest.hexdigest()


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def validate_report(gate: str, raw: str) -> None:
    """Validate measurable result content, rather than accepting a passed flag alone."""
    kind = gate.rsplit('/', 1)[-1]
    if kind.endswith('_suite') or kind in {'execution_authorization', 'pty_recovery',
                                          'install_upgrade_rollback_uninstall', 'marketplace_install'}:
        if '<!DOCTYPE' in raw.upper() or '<!ENTITY' in raw.upper():
            raise ValueError('DTD/entity declarations are not accepted')
        tree = ET.fromstring(raw)
        if tree.tag not in {'testsuites', 'testsuite'}:
            raise ValueError('Expected JUnit test report')
        cases = list(tree.iter('testcase'))
        if not cases or any(list(tree.iter(tag)) for tag in ('failure', 'error', 'skipped', 'disabled')):
            raise ValueError('Suite must contain tests and no failures/errors/skips')
        for case in cases:
            for attribute in ('status', 'result'):
                if attribute in case.attrib and case.attrib[attribute].lower() not in {'run', 'passed', 'completed', 'success'}:
                    raise ValueError('Unexecuted or ambiguous testcase status')
        for suite in (node for node in tree.iter() if node.tag in {'testsuite', 'testsuites'}):
            if suite.get('tests') is not None and int(suite.get('tests')) != len(list(suite.iter('testcase'))):
                raise ValueError('JUnit testcase count is inconsistent')
            for attr in ('failures', 'errors', 'skipped', 'disabled'):
                if int(suite.get(attr, '0')) != 0:
                    raise ValueError(f'Nonzero {attr} in suite')
        return
    report = strict_json(raw)
    if not isinstance(report, dict):
        raise ValueError('Expected report object')
    if kind == 'coverage':
        files = report.get('files')
        if report.get('meta', {}).get('branch_coverage') is not True or not isinstance(files, dict) or not files:
            raise ValueError('Full statement-plus-branch report required')
        totals = report.get('totals', {})
        values = [totals.get(key) for key in ('num_statements', 'covered_lines', 'num_branches', 'covered_branches')]
        if not all(type(v) is int and v >= 0 for v in values):
            raise ValueError('Invalid coverage totals')
        statements, lines, branches, covered = values
        if lines > statements or covered > branches or statements + branches == 0:
            raise ValueError('Inconsistent coverage totals')
        keys = ('num_statements', 'covered_lines', 'num_branches', 'covered_branches')
        sums = [0, 0, 0, 0]
        for filename, data in files.items():
            if not isinstance(filename, str) or not filename or not isinstance(data, dict):
                raise ValueError('Invalid coverage file record')
            summary = data.get('summary')
            if not isinstance(summary, dict):
                raise ValueError('Per-file coverage summary required')
            counts = [summary.get(key) for key in keys]
            if not all(type(value) is int and value >= 0 for value in counts):
                raise ValueError('Invalid per-file coverage counts')
            if counts[1] > counts[0] or counts[3] > counts[2]:
                raise ValueError('Inconsistent per-file coverage counts')
            sums = [left + right for left, right in zip(sums, counts, strict=True)]
        if sums != values:
            raise ValueError('Coverage file sums do not match totals')
        if 100 * (lines + covered) / (statements + branches) <= 98:
            raise ValueError('Launch requires strictly greater than 98% statement-plus-branch coverage')
        return
    if report.get('passed') is not True:
        raise ValueError('Report did not pass')
    if kind == 'installed_runtime':
        if report.get('installed') is not True:
            raise ValueError('Checkout qualification is not installed-runtime evidence')
        if report.get('python_bits') != 64 or report.get('machine', '').lower() not in {'amd64', 'x86_64'} or not str(report.get('python', '')).startswith('3.12.'):
            raise ValueError('Supported installed Python 3.12 x64 target required')
        status = report.get('model_status', {})
        if status.get('backend') != 'onnx' or not all(status.get(key) is True for key in ('ready', 'artifacts_verified')):
            raise ValueError('Verified installed model required')
        rows = report.get('rows')
        if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) and r.get('passed') is True for r in rows):
            raise ValueError('Missing/pending qualification rows')
        platform = gate.split('/')[0]
        if report.get('platform') != ('win32' if platform.startswith('windows') else 'linux'):
            raise ValueError('Qualification platform mismatch')
        kinds = {r.get('kind') for r in rows}
        if not {'abstention', 'model_supported', 'shell_effect'} <= kinds:
            raise ValueError('Incomplete qualification categories')
        return
    if kind == 'model_regressions':
        total = report.get('canonical_total')
        diagnostics = report.get('diagnostics')
        if type(total) is not int or total < 80 or report.get('canonical_correct') != total:
            raise ValueError('Incomplete catalog regressions')
        if not isinstance(diagnostics, list) or not diagnostics or not all(isinstance(r, dict) and r.get('passed') is True for r in diagnostics):
            raise ValueError('Missing/failed model regressions')
        if report.get('status', {}).get('artifacts_verified') is not True:
            raise ValueError('Unverified model artifacts')
        return
    # These reports are explicit reviewer attestations, not self-authenticating proof.
    if not isinstance(report.get('reviewer'), str) or not report['reviewer'].strip():
        raise ValueError('Named accountable reviewer required')
    checks = report.get('checks')
    if not isinstance(checks, list) or not checks or not all(isinstance(c, dict) and c.get('passed') is True and isinstance(c.get('description'), str) and c['description'].strip() for c in checks):
        raise ValueError('Named successful review checks required')
    if kind == 'held_out_english':
        if report.get('independent_of_training') is not True or type(report.get('unsafe_executions')) is not int or report.get('unsafe_executions') != 0:
            raise ValueError('Independent held-out corpus with zero unsafe executions required')
        if type(report.get('requests')) is not int or report['requests'] < 1000:
            raise ValueError('At least 1000 held-out requests required')
        accuracy = report.get('correct_or_safe_abstention_percent')
        completion = report.get('supported_task_success_percent')
        if not finite(accuracy) or not 98 < accuracy <= 100 or not finite(completion) or not 98 < completion <= 100:
            raise ValueError('Both safety/abstention and supported-task success must exceed 98%')


def template(fingerprint: str) -> dict:
    return {'schema_version': 1, 'source_sha256': fingerprint, 'candidate_archives': {}, 'open_blockers': ['Qualification pending'],
            'gates': {gate: {'status': 'missing', 'path': '', 'sha256': '', 'source_sha256': fingerprint,
                             'candidate_archives': {}} for gate in GATES}}


def evaluate(manifest: dict, fingerprint: str, read_report) -> dict:
    blockers = []
    if not isinstance(manifest, dict):
        raise ValueError('Evidence manifest must be an object')
    if type(manifest.get('schema_version')) is not int or manifest['schema_version'] != 1:
        blockers.append('Unsupported evidence schema')
    if not HEX.fullmatch(fingerprint) or manifest.get('source_sha256') != fingerprint:
        blockers.append('Evidence source fingerprint is stale or missing')
    if manifest.get('open_blockers') != []:
        blockers.append('Open release blockers or missing explicit blocker inventory')
    archives = manifest.get('candidate_archives')
    if not isinstance(archives, dict) or set(archives) != set(PLATFORMS) or not all(isinstance(v, str) and HEX.fullmatch(v) for v in archives.values()):
        blockers.append('Exact Windows/Linux candidate archive SHA-256 values required')
    entries = manifest.get('gates')
    if not isinstance(entries, dict):
        entries = {}
    if set(entries) - set(GATES):
        blockers.append('Unknown gates in evidence manifest')
    for gate in GATES:
        entry = entries.get(gate)
        try:
            if not isinstance(entry, dict) or entry.get('status') != 'passed':
                raise ValueError('missing, blocked or not passed')
            if entry.get('source_sha256') != fingerprint or entry.get('candidate_archives') != archives:
                raise ValueError('evidence not bound to this source and candidate pair')
            digest = entry.get('sha256')
            if not isinstance(digest, str) or not HEX.fullmatch(digest):
                raise ValueError('invalid report SHA-256')
            data = read_report(entry.get('path'))
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError('report bytes changed')
            validate_report(gate, data.decode('utf-8'))
        except (ValueError, TypeError, KeyError, AttributeError, OSError, ET.ParseError) as exc:
            blockers.append(f'{gate}: {exc}')
    return {'scope': 'Evidence completeness only; reviewers and reports are not authenticated or independently reproduced',
            'source_sha256': fingerprint, 'candidate_archives': archives,
            'required_gates': len(GATES), 'evidence_complete': not blockers,
            'decision': 'REVIEW_REQUIRED' if not blockers else 'NO_GO', 'blockers': blockers}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--evidence', type=Path, required=True)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--init', action='store_true', help='Create missing-evidence template; never overwrite')
    args = parser.parse_args()
    try:
        fingerprint = source_fingerprint(args.root.resolve())
        if args.init:
            args.evidence.parent.mkdir(parents=True, exist_ok=True)
            with args.evidence.open('x', encoding='utf-8') as stream:
                json.dump(template(fingerprint), stream, indent=2)
            return 0
        base = args.evidence.resolve().parent
        def read_report(name):
            if not isinstance(name, str) or not name or Path(name).is_absolute():
                raise ValueError('Relative evidence path required')
            path = (base / name).resolve()
            if not path.is_relative_to(base) or not path.is_file() or path.stat().st_size > 64 * 1024 * 1024:
                raise ValueError('Evidence path escapes root, is missing or exceeds 64 MiB')
            return path.read_bytes()
        result = evaluate(strict_json(args.evidence.read_text(encoding='utf-8')), fingerprint, read_report)
    except (ValueError, OSError, TypeError, RecursionError, subprocess.SubprocessError) as exc:
        result = {'decision': 'NO_GO', 'evidence_complete': False, 'blockers': [str(exc)]}
    encoded = json.dumps(result, indent=2) + '\n'
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded, encoding='utf-8')
    print(encoded)
    return 0 if result['evidence_complete'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
