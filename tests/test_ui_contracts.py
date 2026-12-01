"""Exercise actual terminal rendering and approval, without a GUI or subprocess."""
import io
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from rich.console import Console

from ui.app import NeuroShellUI


@pytest.fixture(params=[True, False], ids=['rich', 'plain'])
def ui(request):
    view = NeuroShellUI()
    view.console = Console(file=io.StringIO(), width=160, color_system=None) if request.param else None
    return view


def output(ui, capsys):
    return ui.console.file.getvalue() if ui.console else capsys.readouterr().out


@pytest.mark.parametrize('stream', [None, io.StringIO(), NS(isatty=lambda: False), NS()])
def test_no_input_device_cannot_approve(ui, monkeypatch, stream):
    monkeypatch.setattr('sys.stdin', stream)
    read = Mock(side_effect=AssertionError('must not read from unavailable input'))
    monkeypatch.setattr('builtins.input', read)
    assert ui.confirm('Execute?') is False
    read.assert_not_called()


@pytest.mark.parametrize('reply,approved', [('y', True), (' YES ', True), ('n', False), ('', False), ('maybe', False)])
def test_only_explicit_yes_approves(ui, monkeypatch, reply, approved):
    monkeypatch.setattr('sys.stdin', NS(isatty=lambda: True))
    monkeypatch.setattr('builtins.input', lambda _: reply)
    assert ui.confirm('Execute?') is approved


@pytest.mark.parametrize('error', [EOFError, OSError, ValueError, KeyboardInterrupt])
def test_failed_prompt_denies(ui, monkeypatch, error):
    monkeypatch.setattr('sys.stdin', NS(isatty=lambda: True))
    monkeypatch.setattr('builtins.input', Mock(side_effect=error))
    assert ui.confirm('Execute?') is False


@pytest.mark.parametrize('method', ['print_info', 'print_error', 'print_success', 'print_hint', 'toast'])
def test_messages_display_literal_brackets(ui, capsys, method):
    text = 'file [red]report[/red] [not-a-style] café'
    getattr(ui, method)(text)
    assert text in output(ui, capsys)


@pytest.mark.parametrize('method', ['print_translation', 'print_fix', 'print_pipeline', 'print_explanation', 'print_safety'])
def test_command_review_cannot_hide_shell_text_in_markup(ui, capsys, method):
    command = 'echo [red]literal[/red] [/unmatched]'
    provenance = NS(source=NS(value='LLM'), badge='[LLM]')
    value = NS(command=command, confidence=.75, provenance=provenance, explanation=command,
        fix_command=command, pipeline=command, from_template=False, steps=[{'command': command, 'purpose': command}],
        validation_errors=[command], summary=command, source='local', breakdown=[{'part': command, 'meaning': command}],
        risks=[command], examples=[command], related_commands=[command], badge='[CAUTION]', reason=command,
        risk_level=NS(value='CAUTION'))
    getattr(ui, method)(value)
    assert command in output(ui, capsys)


@pytest.mark.parametrize('method', ['print_paged', 'print_highlighted'])
def test_command_output_is_literal(ui, capsys, method):
    text = '[red]data[/red] [/unmatched]'
    getattr(ui, method)(text)
    assert text in output(ui, capsys)


@pytest.mark.parametrize('reply', ['q', '', EOFError, KeyboardInterrupt])
def test_pagination_respects_input(ui, capsys, monkeypatch, reply):
    monkeypatch.setattr('sys.stdin', NS(isatty=lambda: True))
    monkeypatch.setattr('builtins.input', Mock(side_effect=reply) if isinstance(reply, type) else lambda _: reply)
    ui.print_paged('alpha\nbeta\ngamma', page_size=1)
    rendered = output(ui, capsys)
    assert 'alpha' in rendered
    assert ('gamma' in rendered) == (reply == '')


def test_piped_pagination_prints_all_lines_without_reading(ui, capsys, monkeypatch):
    monkeypatch.setattr('sys.stdin', io.StringIO())
    monkeypatch.setattr('builtins.input', Mock(side_effect=AssertionError('no prompt')))
    ui.print_paged('alpha\nbeta\ngamma', page_size=1)
    assert 'gamma' in output(ui, capsys)


@pytest.mark.parametrize('kind,data,text,rendered', [
    ('json', {'name': 'café'}, '', True), ('json', None, '', False),
    ('key_value', {'name': '[red]literal[/red]'}, '', True), ('key_value', [], '', False),
    ('key_value', {}, '', False), ('csv', None, 'name,value\nalpha,7', True),
    ('table', None, 'Name  Value\nalpha  7', True), ('table', None, '| Name | Value |\n| a | 7 |', True),
    ('table', None, 'one column', False), ('table', None, 'alpha\nbeta', False),
    ('log', None, 'ERROR [/unmatched]\nWARN x\nINFO y\nDEBUG z\nplain', True), ('log', None, '', False),
    ('unknown', None, 'text', False),
])
def test_structured_output(kind, data, text, rendered):
    view = NeuroShellUI()
    view.console = Console(file=io.StringIO(), width=160, color_system=None)
    assert view._print_structured_output(NS(output_type=NS(value=kind), structured_data=data), text) is rendered
    if rendered:
        assert view.console.file.getvalue()
    if kind == 'key_value' and data:
        assert '[red]literal[/red]' in view.console.file.getvalue()


def test_banner_health_and_code(ui, capsys):
    ui.print_banner()
    ui.print_health_report(NS(checks=[NS(healthy=True, component='encoder', message='ready'),
        NS(healthy=False, component='provider', message='offline')], summary=lambda: 'encoder ready; provider offline'))
    ui.print_code('print("café")', 'python')
    ui.print_highlighted('{"ok": true}', 'json')
    text = output(ui, capsys)
    assert 'NeuroShell' in text and 'encoder' in text and 'café' in text


@pytest.mark.parametrize('code', [0, 7])
def test_execution_result_reports_failure(ui, capsys, code):
    ui.print_result('echo test', NS(stdout='streamed', stderr='[/unmatched]', exit_code=code, duration_ms=12),
        provenance=NS(source=NS(value='UNKNOWN'), badge='[TEST]'))
    if ui.console and code:
        assert 'exit 7' in ui.console.file.getvalue()
        assert '[/unmatched]' in ui.console.file.getvalue()


def test_prompt_does_not_abbreviate_unrelated_home_prefix(ui, monkeypatch):
    monkeypatch.setattr('os.path.expanduser', lambda _: '/users/al')
    assert '/users/alice/project' in ui.get_prompt('/users/alice/project')
    assert '~/project' in ui.get_prompt('/users/al/project', 'main', 'venv', network=False)

