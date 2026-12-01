"""Application-level execution contracts; process boundaries never run real tools."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from config import Config
from core.executor import ExecutionResult
from intelligence.agent import AgentPlan, AgentStep
from intelligence.chain_builder import ChainPlan, ChainStep
from intelligence.safety import RiskLevel, SafetyChecker
from main import NeuroShell


@pytest.fixture
def app(tmp_path, monkeypatch):
    # Avoid the interactive constructor, background daemons, and operator state.
    shell = NeuroShell.__new__(NeuroShell)
    shell.config = Config()
    shell.config.default_shell = 'bash'
    shell.ui = Mock()
    shell.ui.confirm.return_value = False
    shell.tracer = Mock()
    shell.tracer.start_trace.return_value = 'test-trace'
    shell.metrics = Mock()
    shell.logger = Mock()
    shell._command_count = 0
    shell._degraded = False
    shell.edition = 'standard'
    shell._RiskLevel = RiskLevel
    shell.safety = SafetyChecker(shell.config)
    shell.executor = Mock()
    shell.executor.cwd = str(tmp_path)
    shell.executor.execute.return_value = ExecutionResult(command='echo ok', exit_code=0,
        stdout='ok', stderr='', duration_ms=1, shell='bash', cwd=str(tmp_path))
    shell._conversation_context = []
    shell._MAX_MEMORY = 5
    shell.session_id = 'test-session'
    shell._last_error_output = ''
    shell._last_command = ''
    monkeypatch.setenv('NEUROSHELL_TEST_MODE', '1')
    return shell


@pytest.mark.parametrize('checker', [None, Mock(check=Mock(side_effect=RuntimeError('unavailable'))),
    Mock(check=Mock(return_value=SimpleNamespace(risk_level='INVALID', needs_confirmation=False, reason='bad')))])
def test_unavailable_or_invalid_safety_cannot_execute(app, checker):
    app.safety = checker
    app._handle_shell_command('echo should-not-run', 'test-trace')
    app.executor.execute.assert_not_called()


def test_timed_command_still_passes_safety(app):
    app.command_timer = Mock()
    app.process_input('time rm -rf /')
    app.command_timer.time_command.assert_not_called()
    app.executor.execute.assert_not_called()


@pytest.mark.parametrize('query', ['open notes.txt after I confirm', 'launch server in dry-run mode',
    'read notes.txt without executing anything', 'tell me what git reset does'])
def test_language_constraints_precede_convenience_handlers(app, query):
    app._handle_open_command = Mock()
    app._handle_read_command = Mock()
    app._handle_natural_language = Mock()
    app.process_input(query)
    app._handle_open_command.assert_not_called()
    app._handle_read_command.assert_not_called()
    app.executor.execute.assert_not_called()
    assert app.ui.print_info.called or app.ui.print_error.called


def test_trace_closes_once_when_handler_raises(app):
    app._handle_fix = Mock(side_effect=RuntimeError('broken handler'))
    with pytest.raises(RuntimeError, match='broken handler'):
        app.process_input('fix')
    app.tracer.end_trace.assert_called_once_with('test-trace')


def test_explicit_explain_feature_remains_available_without_execution(app):
    app._handle_explain = Mock()
    app.process_input('explain rm -rf /')
    app._handle_explain.assert_called_once_with('rm -rf /', 'test-trace')
    app.executor.execute.assert_not_called()


def test_chain_cannot_bypass_safety_or_continue_after_denial(app):
    plan = ChainPlan(steps=[ChainStep(1, 'rm -rf /'), ChainStep(2, 'echo dependent')])
    app.chain_builder = Mock(build=Mock(return_value=plan))
    app.ui.confirm.return_value = True
    app._handle_chain('a then b', 'test-trace')
    app.executor.execute.assert_not_called()
    assert plan.steps[0].status in {'blocked', 'skipped', 'failed'}
    assert plan.steps[1].status == 'pending'


def test_agent_stops_when_a_required_step_is_denied(app):
    plan = AgentPlan('fixture', [AgentStep(1, 'shell', 'rm -rf /'), AgentStep(2, 'shell', 'echo dependent')])
    app.agent = Mock(plan=Mock(return_value=plan))
    app.ui.confirm.return_value = True
    app._handle_agent('fixture', 'test-trace')
    app.executor.execute.assert_not_called()
    assert plan.steps[1].status == 'pending'


def test_low_confidence_and_declared_side_effects_require_confirmation(app):
    app._handle_shell_command('echo harmless-looking', 'test-trace', is_destructive=True, confidence=.4)
    app.ui.confirm.assert_called_once()
    app.executor.execute.assert_not_called()


def test_successful_command_returns_result_and_records_actual_cwd(app):
    app.history = Mock()
    result = app._handle_shell_command('echo ok', 'test-trace')
    assert result is app.executor.execute.return_value
    record = app.history.add_command.call_args.args[0]
    assert record.cwd == app.executor.cwd
    assert record.exit_code == 0


@pytest.mark.parametrize('slash', [False, True])
def test_scanner_steps_use_session_cwd_and_cannot_bypass_safety(app, slash):
    app.ext_scanner = Mock()
    app.ext_scanner.get_scan_commands.return_value = [('fixture', 'rm -rf /'), ('dependent', 'echo done')]
    if slash:
        app._handle_slash_security(['scan'])
    else:
        app.process_input('scan')
    app.ext_scanner.get_scan_commands.assert_called_once_with(app.executor.cwd)
    app.executor.execute.assert_not_called()


@pytest.mark.parametrize('query,expected', [
    ('could you please create file "Quarter  Two.txt"', "touch -- 'Quarter  Two.txt'"),
    ('create file "before dry-run.txt"', "touch -- 'before dry-run.txt'"),
    ('create file "Quarter  Two.txt" after I confirm', None),
    ('list files in dry-run mode', None),
])
def test_full_application_english_route_preserves_literals_and_constraints(app, tmp_path, query, expected):
    from intelligence.native_engine import NativeEngine
    from intelligence.translator import Translator
    from nlp.entity_extractor import EntityExtractor
    from nlp.intent_classifier import IntentClassifier
    app.intent_classifier = IntentClassifier()
    app.entity_extractor = EntityExtractor()
    app.sentiment = Mock()
    app._FOLLOWUP_WORDS = set()
    app.alias_manager = Mock(expand=lambda text: text)
    app.fuzzy_corrector = Mock(correct=Mock(return_value=None))
    app.chain_builder = Mock(is_chain_request=Mock(return_value=False))
    app.feedback = Mock()
    app.provenance = Mock()
    app.ui.confirm.return_value = True
    llm = Mock(generate_json=Mock(return_value=None))
    history = Mock(search_commands=Mock(return_value=[]))
    app.translator = Translator(llm, SimpleNamespace(config=app.config,
        working_directory=str(tmp_path), get_context_summary=lambda: 'bash'), history)
    app.translator._native_engine = NativeEngine(tmp_path / 'no-model')
    app.process_input(query)
    if expected:
        assert app.executor.execute.call_args.args[0] == expected
        assert app.executor.execute.call_args.kwargs['shell'] == 'bash'
    else:
        app.executor.execute.assert_not_called()


def test_generated_script_uses_session_directory_and_literal_path(app, tmp_path):
    from intelligence.script_generator import ScriptResult
    target = tmp_path / 'space ; literal.sh'
    script = ScriptResult(target.name, 'echo fixture', 'bash')
    app.script_generator = Mock(generate=Mock(return_value=script), save=Mock(return_value=str(target)))
    app.ui.confirm.return_value = True
    app._handle_shell_command = Mock()
    app._handle_script('fixture', 'test-trace')
    app.script_generator.save.assert_called_once_with(script, directory=app.executor.cwd)
    assert app._handle_shell_command.call_args.args[0] == f"bash '{target}'"
