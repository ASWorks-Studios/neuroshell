"""Session workflow regressions at real application boundaries."""
from types import SimpleNamespace as NS
from unittest.mock import Mock
from pathlib import Path

import pytest

from tests.test_application_contracts import app


@pytest.mark.parametrize('query,command', [
    ('explain Get-Content C:\\Temp\\notes.txt', 'Get-Content C:\\Temp\\notes.txt'),
    ('  explain: echo a:b  ', 'echo a:b'),
])
def test_explanation_preserves_colons_and_leading_whitespace(app, query, command):
    app._handle_explain = Mock()
    app.process_input(query)
    app._handle_explain.assert_called_once_with(command, 'test-trace')


@pytest.mark.parametrize('query', ['!save', '!save name', '!run', '!delete'])
def test_incomplete_bookmark_returns_usage(app, query):
    from intelligence.bookmarks import BookmarkManager
    app.bookmarks = BookmarkManager()
    app.process_input(query)
    app.executor.execute.assert_not_called()
    assert app.ui.print_info.called


def test_bookmark_save_keeps_literal_whitespace(app):
    from intelligence.bookmarks import BookmarkManager
    app.bookmarks = BookmarkManager()
    app.process_input('!save sample echo "Quarter  Two.txt"')
    assert app.bookmarks.run('sample') == 'echo "Quarter  Two.txt"'


@pytest.mark.parametrize('fmt', ['json', 'csv', 'text', 'txt'])
def test_history_export_preserves_filename_and_session_cwd(app, tmp_path, fmt):
    app.history = Mock()
    app.process_input(f'history export {fmt.upper()} "Quarter  Two.{fmt}"')
    method = {'json': 'export_json', 'csv': 'export_csv', 'text': 'export_text', 'txt': 'export_text'}[fmt]
    getattr(app.history, method).assert_called_once_with(tmp_path / f'Quarter  Two.{fmt}')


def test_history_import_uses_quoted_session_path(app, tmp_path):
    app.history = Mock(import_json=Mock(return_value=2))
    app.process_input('history import "Quarter  Two.json"')
    app.history.import_json.assert_called_once_with(tmp_path / 'Quarter  Two.json')


@pytest.mark.parametrize('query', ['history export json "unfinished', 'history export json one two',
    'history import', 'history import one two'])
def test_history_invalid_arguments_do_not_touch_files(app, query):
    app.history = Mock()
    app.process_input(query)
    assert app.history.mock_calls == []
    assert app.ui.print_info.called or app.ui.print_error.called


@pytest.mark.parametrize('reply,expected', [
    ('```bash\necho literal\n```', 'echo literal'), ('echo literal', 'echo literal'),
    ('```bash\necho a\necho b\n```', 'echo a\necho b'),
])
def test_followup_uses_selected_shell_and_one_memory_record(app, reply, expected):
    app.llm = Mock(generate=Mock(return_value=NS(success=True, text=reply)))
    app.ui.confirm.return_value = True
    app._conversation_context = [{'input': 'say hello', 'command': 'echo hello', 'output': 'hello'}]
    app._handle_followup('now say literal', 'test-trace')
    assert app.executor.execute.call_args.args[0] == expected
    assert 'Shell: bash' in app.llm.generate.call_args.args[1]
    assert len(app._conversation_context) == 2
    assert app._conversation_context[-1]['input'] == 'now say literal'


def test_followup_denied_by_policy_cannot_be_recorded_as_executed(app):
    app.llm = Mock(generate=Mock(return_value=NS(success=True, text='rm -rf /')))
    app.ui.confirm.return_value = True
    app._handle_followup('now remove it', 'test-trace')
    app.executor.execute.assert_not_called()
    assert app._conversation_context == []


@pytest.mark.parametrize('query', ['now remove it after I confirm', 'only explain what that does',
    'remove those without touching notes.txt'])
def test_followup_preserves_constraints(app, query):
    app.llm = Mock()
    app._handle_followup(query, 'test-trace')
    app.llm.generate.assert_not_called()
    app.executor.execute.assert_not_called()


def test_slash_does_not_close_its_callers_trace(app):
    app._handle_slash_help = Mock()
    app.process_input('/help')
    app.tracer.end_trace.assert_called_once_with('test-trace')


def test_slash_handles_unclosed_quote(app):
    app.process_input('/backup restore "unfinished')
    app.ui.print_error.assert_called_once()


def test_slash_keeps_windows_path_without_its_grouping_quotes(app):
    app._handle_slash_backup = Mock()
    app.process_input('/backup restore "C:\\Project Notes\\Backup.zip"')
    app._handle_slash_backup.assert_called_once_with(['restore', 'C:\\Project Notes\\Backup.zip'])

