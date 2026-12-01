"""Safety decisions and file recovery checked against observable side effects."""
import json
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from config import Config
from core.executor import ShellExecutor
from intelligence.safety import RiskLevel, SafetyChecker


@pytest.fixture
def safety(monkeypatch):
    monkeypatch.delenv('NEUROSHELL_POLICY_PROFILE', raising=False)
    monkeypatch.delenv('NEUROSHELL_USER_ROLE', raising=False)
    return SafetyChecker(Config())


@pytest.fixture
def executor(tmp_path):
    instance = ShellExecutor(Config())
    instance._cwd = str(tmp_path)
    try:
        yield instance
    finally:
        instance.shutdown()


@pytest.mark.parametrize('command', ['rm -rf ./data', 'rmdir ./data', 'docker system prune -a',
    'git push origin main; rm notes.txt', 'git clean -fd && echo done',
    'git push origin main > notes.txt', 'git push --no-dry-run origin main'])
def test_dry_run_never_offers_mutation_or_an_unreviewed_chain(safety, command):
    assert safety._suggest_dry_run(command) == ''


@pytest.mark.parametrize('command,expected', [
    ('git push origin main', 'git push --dry-run origin main'),
    ('git clean -fd ./cache', 'git clean -n -fd ./cache'),
    ('kubectl delete pod example', 'kubectl delete --dry-run=client pod example'),
    ('rsync -av source/ destination/', 'rsync --dry-run -av source/ destination/'),
    ('git pusher origin', ''), ('unknown tool', ''),
])
def test_dry_run_preserves_supported_command_arguments(safety, command, expected):
    assert safety._suggest_dry_run(command) == expected


@pytest.mark.parametrize('profile,role,command', [
    ('dev', 'admin', 'rm -rf /'),
    ('production', 'viewer', 'rm notes.txt'),
    ('production', 'developer', 'terraform destroy'),
])
def test_whitelist_cannot_override_blocked_commands_or_policy(safety, profile, role, command):
    safety.whitelist_add(command)
    safety.set_policy_profile(profile)
    safety.set_user_role(role)
    assert safety.check(command).risk_level is RiskLevel.BLOCKED


def test_whitelist_is_exact_and_removable(safety):
    safety.whitelist_add('rm Draft.txt')
    assert safety.whitelist_list() == ['rm Draft.txt']
    assert not safety.check('rm Draft.txt').needs_confirmation
    assert safety.check('rm draft.txt').needs_confirmation
    safety.whitelist_remove('rm Draft.txt')
    assert safety.whitelist_list() == []
    assert safety.check('rm Draft.txt').needs_confirmation


@pytest.mark.parametrize('reply', [None, [], ['SAFE'], True, 'SAFE', {},
    {'risk_level': None}, {'risk_level': 1}, {'risk_level': 'unknown'},
    {'risk_level': 'SAFE', 'affected_files': 'notes.txt'},
    {'risk_level': 'SAFE', 'is_reversible': 'yes'}, {'risk_level': 'SAFE', 'reason': []}])
def test_invalid_llm_safety_reply_never_approves_execution(safety, reply):
    safety.llm = Mock(generate_json=Mock(return_value=reply))
    # Exercise provider-response validation directly; public check() must
    # now stop unassessed eval before consulting any remote provider.
    result = safety._llm_safety_check('eval "$REQUEST"')
    assert result.risk_level is RiskLevel.CAUTION
    assert result.needs_confirmation


def test_failed_llm_review_returns_conservative_decision(safety):
    safety.llm = Mock(generate_json=Mock(side_effect=TimeoutError('provider offline')))
    # Exercise provider-response validation directly; public check() must
    # now stop unassessed eval before consulting any remote provider.
    result = safety._llm_safety_check('eval "$REQUEST"')
    assert result.risk_level is RiskLevel.CAUTION and result.needs_confirmation


@pytest.mark.parametrize('risk', ['SAFE', 'CAUTION', 'DANGER', 'BLOCKED'])
def test_valid_llm_review_retains_risk_and_affected_files(safety, risk):
    safety.llm = Mock(generate_json=Mock(return_value={
        'risk_level': risk, 'reason': 'fixture review', 'affected_files': ['notes.txt'], 'is_reversible': False}))
    # Exercise provider-response validation directly; public check() must
    # now stop unassessed eval before consulting any remote provider.
    result = safety._llm_safety_check('eval "$REQUEST"')
    assert result.risk_level.value == risk
    assert result.affected.files == ['notes.txt']
    assert not result.is_reversible
    assert result.needs_confirmation == (risk != 'SAFE')
    safety.llm.generate_json.assert_called_once()


@pytest.mark.parametrize('profile,role,command,risk', [
    ('staging', 'operator', 'chmod -R 755 ./project', RiskLevel.DANGER),
    ('staging', 'admin', 'chmod -R 755 ./project', RiskLevel.CAUTION),
    ('production', 'operator', 'chmod -R 755 ./project', RiskLevel.DANGER),
    ('production', 'admin', 'terraform destroy', RiskLevel.DANGER),
    ('production', 'viewer', 'echo ready', RiskLevel.SAFE),
])
def test_profile_and_role_apply_to_actual_risk(safety, profile, role, command, risk):
    safety.set_policy_profile(profile)
    safety.set_user_role(role)
    result = safety.check(command)
    assert result.risk_level is risk
    assert risk.value in result.badge


def test_audit_retention_and_user_actions_preserve_valid_exports(safety, tmp_path):
    safety.MAX_AUDIT_LOG = 3
    for index in range(5):
        safety.check(f'rm file-{index}.txt')
    safety.record_user_action('rm file-3.txt', 'approved')
    safety.record_user_action('rm file-4.txt', 'rejected')
    safety.record_user_action('not present', 'approved')
    rows = safety.get_audit_log()
    assert len(rows) == 3 and rows[0]['command'] == 'rm file-2.txt'
    stats = safety.get_audit_stats()
    assert stats['total'] == 3 and stats['approval_rate'] == 50
    for extension in ('json', 'csv'):
        path = tmp_path / f'audit.{extension}'
        getattr(safety, f'export_audit_{extension}')(str(path))
        assert safety.verify_audit_export(str(path))['ok']
        safety.write_export_digest(str(path))
        assert safety.verify_audit_export(str(path))['digest_ok']


@pytest.mark.parametrize('extension', ['json', 'csv'])
def test_limited_audit_exports_verify_the_retained_chain(safety, tmp_path, extension):
    for index in range(3):
        safety.check(f'rm file-{index}.txt')
    path = tmp_path / f'audit.{extension}'
    assert getattr(safety, f'export_audit_{extension}')(str(path), limit=1) == 1
    result = safety.verify_audit_export(str(path))
    assert result['ok'] and result['entries_checked'] == 1


@pytest.mark.parametrize('payload', [[], {}, {'entries': None}, {'entries': [None]},
    {'entries': 'invalid'}, {'entries': [], 'count': 1}])
def test_malformed_audit_export_cannot_verify_as_empty_success(safety, tmp_path, payload):
    path = tmp_path / 'audit.json'
    path.write_text(json.dumps(payload))
    assert not safety.verify_audit_export(str(path))['ok']


def test_sidecar_mismatch_makes_export_verification_fail(safety, tmp_path):
    path = tmp_path / 'audit.json'
    safety.check('rm notes.txt')
    safety.export_audit_json(str(path))
    path.with_suffix('.json.sha256').write_text('0' * 64)
    result = safety.verify_audit_export(str(path))
    assert not result['ok'] and result['digest_ok'] is False


def test_snapshot_uses_executor_directory_and_restores_binary_contents(executor, tmp_path):
    target = tmp_path / 'sample.bin'
    target.write_bytes(b'\x00original\xff')
    executor._take_snapshot('change sample.bin', ['sample.bin'])
    target.write_bytes(b'changed')
    metadata = executor.get_snapshots()[0]
    assert metadata['files'] == 1 and metadata['size_bytes'] == 10
    command, restored = executor.undo_last()
    assert command == 'change sample.bin' and str(target) in restored
    assert target.read_bytes() == b'\x00original\xff'
    assert executor.undo_last() is None


def test_snapshot_total_cap_applies_to_individual_files_too(executor, tmp_path):
    executor.MAX_SNAPSHOT_TOTAL = 6
    executor.MAX_SNAPSHOT_FILE = 4
    paths = []
    for name in ('first', 'second', 'third'):
        path = tmp_path / name
        path.write_bytes(b'1234')
        paths.append(str(path))
    snapshot = executor._take_snapshot('fixture', paths)
    assert snapshot.total_bytes <= 6
    assert len(snapshot.files) == 1


def test_failed_restore_is_retained_for_retry(executor, tmp_path, monkeypatch):
    target = tmp_path / 'recover.txt'
    target.write_bytes(b'original')
    executor._take_snapshot('fixture', [str(target)])
    target.write_bytes(b'changed')
    with monkeypatch.context() as patch:
        patch.setattr('os.replace', Mock(side_effect=PermissionError('locked')))
        _, restored = executor.undo_last()
    assert not restored and target.read_bytes() == b'changed'
    assert executor.get_snapshots()[0]['files'] == 1
    _, restored = executor.undo_last()
    assert restored == [str(target)] and target.read_bytes() == b'original'


def test_plan_mode_blocks_undo_without_consuming_snapshot(executor, tmp_path, policy_service):
    target = tmp_path / 'recover.txt'
    target.write_bytes(b'original')
    executor._take_snapshot('fixture', [str(target)])
    target.write_bytes(b'changed')
    policy_service.state.update({'planning': True})
    with pytest.raises(PermissionError, match='Plan mode'):
        executor.undo_last()
    assert target.read_bytes() == b'changed' and len(executor.get_snapshots()) == 1


def test_undo_does_not_follow_replaced_parent_symlink(executor, tmp_path):
    parent = tmp_path / 'original'
    parent.mkdir()
    target = parent / 'recover.txt'
    target.write_bytes(b'original')
    executor._take_snapshot('fixture', [str(target)])
    target.unlink()
    parent.rmdir()
    outside = tmp_path / 'unrelated'
    outside.mkdir()
    unrelated = outside / target.name
    unrelated.write_bytes(b'preserve')
    try:
        parent.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip('symlink creation unavailable')
    _, restored = executor.undo_last()
    assert not restored and unrelated.read_bytes() == b'preserve'
    assert executor.get_snapshots()


def test_unassessed_eval_is_never_approved_by_a_provider(safety):
    safety.llm = Mock(generate_json=Mock(return_value={'risk_level': 'SAFE'}))
    result = safety.check('eval "$REQUEST"')
    assert result.risk_level is RiskLevel.CAUTION and result.needs_confirmation
    safety.llm.generate_json.assert_not_called()
