"""Output inspection must display literal output and report actual actions."""
import io
import os
import subprocess
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from operations.pager import TerminalPager
from ui.dashboard import Dashboard


def test_dashboard_treats_history_and_project_text_as_literal():
    from rich.console import Console
    text = '[/bad] [red]literal[/red]'
    history = Mock(get_recent=Mock(return_value=[NS(command=text, exit_code=0, duration_ms=12)]))
    dashboard = Dashboard(history_store=history, metrics_tracker=Mock(summary=Mock(return_value={'commands': 1})),
                          project_detector=Mock(get_startup_message=Mock(return_value='[/project]')))
    output = io.StringIO()
    dashboard.console = Console(file=output, width=120, color_system=None)
    dashboard.show()
    # The fixed-width panel may wrap a command. Check literal markup tokens
    # independently of terminal line layout, and the complete source text too.
    assert text in dashboard._recent_commands_panel()
    assert all(token in output.getvalue() for token in ('[/bad]', '[red]literal[/red]', '[/project]'))


@pytest.mark.parametrize('stats,expected', [('commands: 3', 'commands: 3'), ({'errors': 2}, 'errors: 2'), ({}, 'No data')])
def test_dashboard_reports_stats(stats, expected):
    dashboard = Dashboard(metrics_tracker=Mock(summary=Mock(return_value=stats)))
    assert expected in dashboard._session_stats_panel()


def test_dashboard_handles_unavailable_services(monkeypatch, capsys):
    import ui.dashboard as module
    dashboard = Dashboard(history_store=Mock(get_recent=Mock(side_effect=OSError('database unavailable'))),
                          metrics_tracker=Mock(summary=Mock(side_effect=OSError('metrics unavailable'))))
    assert 'No commands' in dashboard._recent_commands_panel()
    assert 'No metrics' in dashboard._session_stats_panel()
    monkeypatch.setattr(module, 'psutil', None)
    assert 'not available' in dashboard._system_metrics_panel()
    monkeypatch.setattr(module, 'HAS_RICH', False)
    dashboard.show()
    assert 'Dashboard' in capsys.readouterr().out


def test_dashboard_metrics_failure_is_visible(monkeypatch):
    import ui.dashboard as module
    monkeypatch.setattr(module.psutil, 'disk_usage', Mock(side_effect=OSError('disk unavailable')))
    assert 'unavailable' in Dashboard()._system_metrics_panel().lower()


def test_empty_dashboard_has_explicit_empty_states():
    dashboard = Dashboard()
    assert 'No history' in dashboard._recent_commands_panel()
    assert 'No metrics' in dashboard._session_stats_panel()


def test_pager_noninteractive_preserves_all_output(monkeypatch, capsys):
    monkeypatch.setattr('sys.stdin', io.StringIO())
    TerminalPager('first\nsecond\n').run()
    assert capsys.readouterr().out == 'first\nsecond\n'


def test_pager_navigation_and_repeated_search(monkeypatch):
    pager = TerminalPager([f'row {i}'+(' MATCH' if i in {2, 12} else '') for i in range(30)])
    pager._move_cursor(100, 10)
    assert (pager.selected_line, pager.top_line) == (29, 20)
    pager._page_up(10)
    assert pager.selected_line == 19 and pager.top_line == 10
    pager._page_down(10)
    assert pager.selected_line == 29 and pager.top_line == 20
    pager._move_cursor(-100, 10)
    assert (pager.selected_line, pager.top_line) == (0, 0)
    monkeypatch.setattr('sys.stdin', io.StringIO('match\n'))
    pager._prompt_search(80, 24)
    assert pager.selected_line == 2
    pager._handle_key('n', 10, 80, 24)
    assert pager.selected_line == 12
    pager._handle_key('n', 10, 80, 24)
    assert pager.selected_line == 2
    pager._handle_key('G', 10, 80, 24)
    assert (pager.selected_line, pager.top_line) == (29, 20)
    pager._handle_key('g', 10, 80, 24)
    assert (pager.selected_line, pager.top_line) == (0, 0)
    pager._handle_key('q', 10, 80, 24)
    assert not pager.is_running


def test_empty_pager_navigation_never_selects_negative_line():
    pager = TerminalPager('')
    pager._page_down(10)
    assert pager.selected_line == pager.top_line == 0


@pytest.mark.parametrize('line,expected', [('ERROR: fixture', 'Line 1'), ('all fine', 'No critical error')])
def test_line_inspection_reports_selected_literal_line(line, expected):
    pager = TerminalPager('\x1b[31m' + line + '\x1b[0m')
    pager._inspect_current_line()
    assert line in pager.ai_insight and expected in pager.ai_insight


def test_pager_search_and_inspection_render_without_losing_rows(capsys):
    pager = TerminalPager('one\nERROR\nlast', title='Test output')
    pager.search_term = 'error'
    pager.selected_line = 1
    pager._inspect_current_line()
    pager._render(100, 24)
    output = capsys.readouterr().out
    assert 'Test output' in output and 'ERROR' in output and 'last' in output
    assert 'Search:' in output


@pytest.mark.parametrize('returncode,expected', [(0, 'copied'), (7, 'failed')])
def test_clipboard_success_depends_on_process_result(monkeypatch, returncode, expected):
    import operations.pager as module
    monkeypatch.setattr(module.shutil, 'which', lambda name: '/tools/' + name)
    run = Mock(return_value=subprocess.CompletedProcess([], returncode, b'', b'fixture failure'))
    monkeypatch.setattr(subprocess, 'run', run)
    monkeypatch.setattr(subprocess, 'Popen', Mock())
    pager = TerminalPager('\x1b[31mred\x1b[0m\nplain')
    pager._copy_to_clipboard()
    assert expected in pager.ai_insight.lower()
    sent = run.call_args.kwargs['input']
    assert sent.decode('utf-16' if os.name == 'nt' else 'utf-8') == 'red\nplain'


def test_clipboard_without_tool_reports_unavailability(monkeypatch):
    monkeypatch.setattr('operations.pager.shutil.which', lambda _: None)
    monkeypatch.setattr(subprocess, 'Popen', Mock())
    pager = TerminalPager('fixture')
    pager._copy_to_clipboard()
    assert 'unavailable' in pager.ai_insight.lower()
