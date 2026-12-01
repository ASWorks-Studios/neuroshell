"""Exercise orchestration with real policy and isolated external boundaries."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from core.executor import ExecutionResult
from core.session_state import RemoteSessionState
from intelligence.modes.plan_mode import PlanModeController
from tests.test_application_contracts import app as app


def result(app, code=0, duration=12001):
    return ExecutionResult('echo fixture', code, 'actual stdout', 'actual stderr' if code else '',
                           duration, 'bash', app.executor.cwd)


@pytest.mark.parametrize('code', [0, 7])
def test_command_outcome_propagates_to_history_recording_metrics_and_notifications(app, code):
    app.executor.execute.return_value = result(app, code)
    app.history = Mock()
    app.ext_memory = Mock()
    app.ext_recorder = Mock(is_recording=True)
    app.runtime_slo = Mock()
    app.ext_notifications = Mock()
    app.workspace_profiles = Mock()
    app.sentiment = Mock()
    app.help = Mock(get_hint=Mock(return_value='fixture hint'))
    app.parser = Mock(parse=Mock(return_value=NS(output_type=NS(value='text'), language_hint='text')))
    app.dep_resolver = Mock(check_command=Mock(return_value=[NS(is_available=False, message='fixture dependency', fix_command='install fixture')]))
    app.network = Mock(warn_if_offline=Mock(return_value='fixture offline warning'))
    app._MAX_MEMORY = 1
    app._conversation_context = [{'input': 'old', 'command': 'old', 'output': 'old'}]
    returned = app._handle_shell_command('echo fixture', 'fixture')
    assert returned.exit_code == code
    stored = app.history.add_command.call_args.args[0]
    assert stored.exit_code == code and stored.cwd == app.executor.cwd
    assert app.ext_memory.record.call_args.kwargs['success'] == (code == 0)
    app.ext_recorder.record_output.assert_called_once_with('actual stdout', exit_code=code)
    app.ext_notifications.on_command_complete.assert_called_once_with('echo fixture', 12001, code == 0)
    app.workspace_profiles.activate.assert_called_once_with(app.executor.cwd)
    assert len(app._conversation_context) == 1
    assert app._last_error_output == ('actual stderr' if code else '')
    assert app.runtime_slo.record_error.called == (code != 0)
    assert app.sentiment.record_error.called == (code != 0)


@pytest.mark.parametrize('component,method', [('history', 'add_command'), ('ext_memory', 'record'),
    ('ext_recorder', 'record_input'), ('runtime_slo', 'record_latency_ms'),
    ('ext_notifications', 'on_command_complete'), ('workspace_profiles', 'activate'),
    ('sentiment', 'record_error'), ('help', 'get_hint')])
def test_optional_hook_failure_does_not_change_the_actual_command_result(app, component, method):
    backend = Mock(is_recording=True)
    getattr(backend, method).side_effect = RuntimeError('optional service unavailable')
    setattr(app, component, backend)
    expected = result(app, 7)
    app.executor.execute.return_value = expected
    assert app._handle_shell_command('echo fixture', 'fixture') is expected
    app.executor.execute.assert_called_once()
    assert app._last_error_output == 'actual stderr'


@pytest.mark.parametrize('fix', ['echo recovery', 'rm -rf /'])
def test_retired_recursive_correction_never_runs_or_learns(app, monkeypatch, fix):
    app.executor.execute.return_value = result(app, 7)
    app.recursive_learner = Mock()
    app.recursive_learner.analyze_result.return_value = NS(suggested_command=fix)
    monkeypatch.delenv('NEUROSHELL_TEST_MODE', raising=False)
    monkeypatch.setattr('sys.stdin', NS(isatty=lambda: True))
    monkeypatch.setattr('builtins.input', lambda _: pytest.fail('retired confirmation requested'))
    app._handle_shell_command('echo failing', 'fixture')
    app.executor.execute.assert_called_once()
    assert app.recursive_learner.mock_calls == []


@pytest.mark.parametrize('query', ['/scope clear', '/mode', '/edition', '/status'])
def test_plan_mode_keeps_session_management_available(app, policy_service, query):
    app.plan_mode = PlanModeController()
    app.session_state = RemoteSessionState(app, policy_service.endpoint)
    app._preview_plan_request = Mock(side_effect=AssertionError('management is not a plan proposal'))
    app._handle_status = Mock()
    policy_service.state.update({'planning': True})
    app.process_input(query)
    assert app.plan_mode.is_active and policy_service.state.snapshot()['planning']
    if 'cyber' in query:
        assert policy_service.state.snapshot()['edition'] == 'cyber'
    if query == '/scope clear':
        assert policy_service.state.snapshot()['scope']['targets'] == []
    app.executor.execute.assert_not_called()


def test_direct_slash_refreshes_remote_planning_before_mutating_features(app, policy_service):
    app.plan_mode = PlanModeController()
    app.session_state = RemoteSessionState(app, policy_service.endpoint)
    app._handle_slash_backup = Mock()
    policy_service.state.update({'planning': True})
    app._handle_slash_command('/backup restore fixture.zip')
    app._handle_slash_backup.assert_not_called()
    assert app.plan_mode.is_active


def test_direct_slash_rejects_lost_authority_before_mutation(app):
    app.session_state = NS(snapshot=Mock(side_effect=PermissionError('service unavailable')))
    app._handle_slash_backup = Mock()
    app._handle_slash_command('/backup restore fixture.zip')
    app._handle_slash_backup.assert_not_called()
    assert 'service unavailable' in str(app.ui.print_error.call_args)


def test_correction_suggestion_is_not_executed_without_interactive_confirmation(app):
    app.executor.execute.return_value = result(app, 7)
    app.fixer = Mock(fix=Mock(return_value=NS(fix_command='echo fix', confidence=.9, explanation='fixture')))
    app._handle_shell_command('echo failing', 'fixture')
    app.executor.execute.assert_called_once()
    app.fixer.fix.assert_called_once_with('actual stderr', 'echo failing')


@pytest.mark.parametrize('state', ['missing', 'error'])
def test_plan_preview_unavailability_never_executes(app, state):
    app.plan_mode = PlanModeController()
    app.plan_mode.enter_plan_mode()
    if state == 'error':
        app.translator = Mock(translate=Mock(side_effect=RuntimeError('translation unavailable')))
    app.process_input('create a temporary report')
    app.executor.execute.assert_not_called()
    assert app.ui.print_error.called or app.ui.print_info.called
