"""Exercise management workflows through the application with isolated state."""
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from tests.test_application_contracts import app


def messages(app, capsys):
    return capsys.readouterr().out + '\n'.join(str(call.args[0]) for call in app.ui.method_calls if call.args)


def test_alias_lifecycle_persists_exact_command(app, tmp_path, monkeypatch, capsys):
    from extensions.alias_manager import AliasManager
    monkeypatch.setattr('extensions.alias_manager.ALIASES_FILE', tmp_path / 'aliases.json')
    app.alias_manager = AliasManager(load_defaults=False)
    app.process_input('alias sample=echo "Quarter  Two"')
    assert app.alias_manager.expand('sample') == 'echo "Quarter  Two"'
    assert AliasManager(load_defaults=False).expand('sample') == 'echo "Quarter  Two"'
    app.process_input('aliases')
    assert 'sample' in messages(app, capsys)
    app.process_input('unalias sample')
    assert app.alias_manager.expand('sample') == 'sample'
    app.process_input('unalias missing')
    app.process_input('alias invalid')
    app.process_input('alias recursive=recursive')
    assert 'Usage' in messages(app, capsys)


def test_environment_lifecycle_is_visible_through_application(app, monkeypatch, capsys):
    from core.env_manager import EnvManager
    app.env_manager = EnvManager()
    monkeypatch.setenv('NEUROSHELL_TEST_VALUE', 'initial')
    app.process_input('setenv NEUROSHELL_TEST_VALUE=Quarter Two')
    app.process_input('env NEUROSHELL_TEST_VALUE')
    assert 'Quarter Two' in messages(app, capsys)
    app.process_input('unsetenv NEUROSHELL_TEST_VALUE')
    assert app.env_manager.get('NEUROSHELL_TEST_VALUE') is None
    app.process_input('unsetenv NEUROSHELL_TEST_VALUE')
    app.process_input('setenv INVALID')
    assert 'Usage' in messages(app, capsys)


@pytest.mark.parametrize('value,expected', [('0.0', 0), ('1.25', 1.25), ('bad', None)])
def test_live_config_changes_are_validated(app, capsys, value, expected):
    from extensions.config_editor import ConfigEditor
    app.config_editor = ConfigEditor(app.config)
    original = app.config.llm.temperature
    app.process_input(f'config set llm.temperature {value}')
    assert app.config.llm.temperature == (original if expected is None else expected)
    app.process_input('config show llm')
    assert 'temperature' in messages(app, capsys).lower()
    app.process_input('config keys')
    app.process_input('config set invalid')
    assert 'Usage' in messages(app, capsys)


def test_bookmark_lifecycle_in_application(app, capsys):
    from intelligence.bookmarks import BookmarkManager
    app.bookmarks = BookmarkManager()
    app.process_input('!save greet echo "{name}"')
    app.process_input('!run greet name="Quarter  Two"')
    assert app.executor.execute.call_args.args[0] == 'echo "Quarter  Two"'
    app.process_input('!list')
    assert 'greet' in messages(app, capsys)
    app.process_input('!delete greet')
    assert not app.bookmarks.list_all()
    app.process_input('!run missing')
    app.process_input('!delete missing')
    app.process_input('!list')
    assert 'not found' in messages(app, capsys)


def test_policy_audit_export_verifies_real_records(app, tmp_path, capsys):
    app.process_input('policy')
    app.process_input('policy audit')
    app.safety.check('rm -rf /')
    app.process_input('policy audit')
    assert 'BLOCKED' in messages(app, capsys)
    target = tmp_path / 'audit.json'
    app.process_input(f'policy audit export {target}')
    assert target.exists()
    app.process_input(f'policy audit verify {target}')
    assert 'passed' in messages(app, capsys)
    target.write_text('broken', encoding='utf-8')
    app.process_input(f'policy audit verify {target}')
    assert 'failed' in messages(app, capsys).lower()
    app.process_input('policy audit verify')


@pytest.mark.parametrize('command', ['deploy rollback', 'deploy drift config.toml',
    'deploy promote prod v1 config manifest checksums key',
    'deploy canary prod v1 config manifest checksums key 1.0',
    'deploy audit', 'deploy audit export report.json', 'deploy audit verify report.json', 'deploy key add key.pem'])
def test_deployment_errors_are_reported_without_executing_shell(app, command, capsys):
    app.deploy_manager = Mock()
    for method in ('rollback', 'detect_drift', 'promote_verified', 'canary_promote', 'get_audit_log',
                   'export_audit_json', 'verify_audit_export', 'add_allowed_key'):
        getattr(app.deploy_manager, method).side_effect = RuntimeError('fixture service error')
    app.runtime_slo = Mock(error_budget_burn=Mock(return_value={}), evaluate_alerts=Mock(return_value=[]))
    app.process_input(command)
    assert 'fixture service error' in messages(app, capsys)
    app.executor.execute.assert_not_called()


@pytest.mark.parametrize('command,method,result,text', [
    ('deploy status', 'current', None, 'No active'),
    ('deploy status', 'current', {'stage': 'prod', 'version': '1', 'config_path': 'fixture'}, 'prod'),
    ('deploy rollback', 'rollback', {'to': {'stage': 'staging', 'version': '1'}}, 'staging'),
    ('deploy drift config', 'detect_drift', {'drift': True}, 'drift detected'),
    ('deploy drift config', 'detect_drift', {'drift': False}, 'No config drift'),
    ('deploy key list', 'get_allowed_key_fingerprints', [], 'No trusted'),
    ('deploy key list', 'get_allowed_key_fingerprints', ['fixture-key'], 'fixture-key'),
    ('deploy key add fixture.pem', 'add_allowed_key', 'fixture-key', 'fixture-key'),
    ('deploy audit', 'get_audit_log', [], 'No deployment'),
    ('deploy audit', 'get_audit_log', [{'action': 'promote', 'timestamp': 1}], 'promote'),
    ('deploy promote prod 1 cfg manifest checksums key', 'promote_verified', {'stage': 'prod', 'version': '1', 'verified_release': {'artifacts_checked': 2}}, 'Verified artifacts: 2'),
    ('deploy canary prod 1 cfg manifest checksums key 1', 'canary_promote', {'rolled_back': True, 'burn_ratio': 2.0}, 'rolled back'),
    ('deploy canary prod 1 cfg manifest checksums key 1', 'canary_promote', {'rolled_back': False, 'burn_ratio': .5}, 'successfully'),
])
def test_deployment_status_reflects_controller_result(app, capsys, command, method, result, text):
    app.deploy_manager = Mock()
    getattr(app.deploy_manager, method).return_value = result
    app.runtime_slo = Mock(error_budget_burn=Mock(return_value={}), evaluate_alerts=Mock(return_value=[]))
    app.process_input(command)
    assert text in messages(app, capsys)
    app.executor.execute.assert_not_called()


@pytest.mark.parametrize('command', ['/plan', '/backup', '/record', '/clip', '/profile', '/git',
    '/dream', '/update', '/notebook', '/search fixture'])
def test_optional_management_services_report_unavailability(app, command, capsys):
    app.process_input(command)
    assert 'unavailable' in messages(app, capsys).lower()
    app.executor.execute.assert_not_called()


def test_plan_workflow_retains_intent_without_execution(app, capsys):
    from intelligence.modes.plan_mode import PlanModeController
    app.plan_mode = PlanModeController()
    app.process_input('/plan start build an app')
    app.process_input('/plan add preserve existing files')
    app.process_input('/plan status')
    assert app.plan_mode.is_active
    assert 'preserve existing files' in messages(app, capsys)
    app.process_input('/plan finish')
    assert not app.plan_mode.is_active
    app.executor.execute.assert_not_called()


@pytest.mark.parametrize('command,method,result,text', [
    ('/record start demo', 'start', False, 'Already recording'),
    ('/record start demo', 'start', True, 'started'),
    ('/record stop', 'stop', None, 'No active'),
    ('/record stop', 'stop', 'fixture.json', 'fixture.json'),
    ('/record list', 'list_recordings', [], 'No session'),
    ('/record list', 'list_recordings', [{'file': 'fixture.json', 'commands': 2, 'duration_s': 3, 'description': 'demo'}], 'fixture.json'),
    ('/record replay fixture', 'replay_text', '', 'not found'),
    ('/record replay fixture', 'replay_text', 'saved contents', 'saved contents'),
])
def test_recording_feedback_reflects_result(app, capsys, command, method, result, text):
    app.ext_recorder = Mock()
    getattr(app.ext_recorder, method).return_value = result
    app.process_input(command)
    assert text in messages(app, capsys)


@pytest.mark.parametrize('result', [None, '', 'job stdout'])
def test_job_output_distinguishes_empty_from_missing(app, capsys, result):
    app.executor.get_job_output.return_value = result
    app.process_input('/jobs output fixture')
    output = messages(app, capsys)
    assert ('No output' in output) == (result is None)
    app.executor.get_job_output.assert_called_once_with('fixture')


@pytest.mark.parametrize('code,continue_after', [(0, False), (7, False), (7, True)])
def test_agent_step_failure_controls_remaining_work(app, code, continue_after):
    from core.executor import ExecutionResult
    from intelligence.agent import AgentPlan, AgentStep
    plan = AgentPlan('fixture', [AgentStep(1, 'shell', 'echo first'), AgentStep(2, 'shell', 'echo second')])
    app.agent = Mock(plan=Mock(return_value=plan))
    app.ui.confirm.side_effect = [True, continue_after]
    app.executor.execute.return_value = ExecutionResult(command='echo first', exit_code=code, stdout='out', stderr='',
        duration_ms=1, shell='bash', cwd=app.executor.cwd)
    app._handle_agent('fixture', 'test-trace')
    app.executor.execute.assert_not_called()
    app.agent.plan.assert_not_called()
    assert plan.status == 'planned'


@pytest.mark.parametrize('confirm', [True, False])
def test_fix_requires_acceptance_and_records_feedback(app, confirm):
    app._last_command, app._last_error_output = 'missing', 'not found'
    app.fixer = Mock(fix=Mock(return_value=NS(fix_command='echo fixed', explanation='fixture', confidence=.9, provenance=None)))
    app.feedback = Mock()
    app.ui.confirm.return_value = confirm
    app._handle_fix('test-trace')
    assert app.executor.execute.called is confirm
    assert app.feedback.record_accept.called is confirm
    assert app.feedback.record_reject.called is not confirm


@pytest.mark.parametrize('confidence,confirm', [(0.9, True), (0.2, False), (0.2, True)])
def test_pipeline_review_can_decline_uncertain_commands(app, confidence, confirm):
    app.pipeline_builder = Mock(build=Mock(return_value=NS(pipeline='echo fixture', confidence=confidence, validation_errors=['missing optional tool'])))
    app.ui.confirm.return_value = confirm
    app._handle_pipeline('fixture', 'test-trace')
    assert app.executor.execute.called is confirm



@pytest.mark.parametrize('command', ['/voice', '/listen', '/voice listen', 'voice', 'voice mode', 'listen'])
def test_voice_commands_are_retired_without_using_engine(app, capsys, command):
    app.ext_voice = Mock()
    app.process_input(command)
    assert 'retired' in messages(app, capsys).lower()
    assert not app.ext_voice.mock_calls
    app.executor.execute.assert_not_called()


def test_real_application_sync_routes_never_execute_shell(app, tmp_path, monkeypatch):
    from extensions.config_transfer import MachineSync
    import json
    monkeypatch.setattr('core.scope_client.require_scope', lambda *args: {})
    app.ext_sync = MachineSync(tmp_path/'state')
    path = tmp_path/'bundle.json'
    path.write_text(json.dumps({'data': {'aliases.json': {'x': 'echo x'}}}))
    app.ui.confirm.return_value = False
    app.process_input('sync import "bundle.json"')
    app.ui.confirm.assert_called_once()
    app.executor.execute.assert_not_called()
    assert not app.ext_sync.config_dir.exists()
