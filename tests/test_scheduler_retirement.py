"""Scheduler retirement preserves OS tools while blocking legacy automation."""
import os
import socket
import subprocess
import threading
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from core.retired_scheduler import RetiredSchedulerError, is_retired_schedule_request

ROOT = Path(__file__).resolve().parents[1]
RETIRED = ['schedule', '/schedule', '/workflow', 'schedule every day at 9 run tests',
           'every day at 2pm echo "Keep CASE,a;b"', 'every monday at 25:99 echo X',
           'every 0 minutes echo X', 'every 999 hours echo X', 'EVERY\t15\tMINUTES echo X',
           '/schedule stop old', '/workflow status', 'every sunday at 00:00 echo X']
LITERAL = ['crontab -l', 'schtasks /query', 'systemctl --user list-timers', 'at 09:00',
           'python schedule.py', 'npm run schedule', 'schedule.py', '/schedule.sh',
           'every.py', 'every-file', 'every --help', 'echo "every day at 9"', 'git status',
           'run schedule.py', 'start scheduler', 'every 5m echo X']


@pytest.mark.parametrize('command', RETIRED)
def test_owned_scheduler_requests_retire_without_model(command):
    from core.retired_features import is_retired_request, retirement_message
    from intelligence.translator import Translator
    assert is_retired_schedule_request(command)
    assert is_retired_request(command)
    assert 'scheduling is retired' in retirement_message(command)
    result = Translator.__new__(Translator).translate(command)
    assert not result.command and result.source == 'retired'


@pytest.mark.parametrize('command', LITERAL)
def test_literal_tools_and_scripts_are_not_retired(command):
    assert not is_retired_schedule_request(command)


@pytest.mark.parametrize('method', ['construct', 'parse', '_parse_time', '_build_task', 'get_install_command'])
def test_legacy_scheduler_cannot_generate_or_install_commands(method, monkeypatch):
    from extensions.enterprise import WorkflowEngine, WorkflowTask
    def blocked(*args, **kwargs):
        raise AssertionError('retired scheduler performed work')
    monkeypatch.setattr(subprocess, 'Popen', blocked)
    monkeypatch.setattr(os, 'system', blocked)
    monkeypatch.setattr(socket, 'socket', blocked)
    monkeypatch.setattr(threading.Thread, 'start', blocked)
    with pytest.raises(RetiredSchedulerError, match='retired'):
        if method == 'construct':
            WorkflowEngine()
        else:
            legacy = object.__new__(WorkflowEngine)
            legacy._workflows = []
            args = (WorkflowTask('x', 'daily', '9', ['echo X']),) if method == 'get_install_command' else ('fixture',)
            getattr(legacy, method)(*args)


@pytest.mark.parametrize('command', RETIRED)
def test_application_rejects_before_state_or_injected_engine(command):
    from main import NeuroShell
    ui, state, planner, engine, translator, executor = [Mock() for _ in range(6)]
    app = SimpleNamespace(ui=ui, session_state=state, plan_mode=planner,
                          ext_workflow=engine, translator=translator, executor=executor)
    NeuroShell._process_input(app, command, 'fixture')
    assert 'scheduling is retired' in ui.print_info.call_args.args[0]
    assert not any(x.mock_calls for x in (state, planner, engine, translator, executor))


@pytest.mark.parametrize('command', ['/schedule', '/schedule stop x', '/workflow status'])
def test_slash_rejection_does_not_read_session(command):
    from main import NeuroShell
    app = NeuroShell.__new__(NeuroShell)
    app.ui, app.session_state, app.ext_workflow = Mock(), Mock(), Mock()
    assert app._handle_slash_command(command)
    assert 'scheduling is retired' in app.ui.print_error.call_args.args[0]
    assert not app.session_state.mock_calls and not app.ext_workflow.mock_calls


def test_package_exports_and_boot_do_not_offer_scheduler():
    import extensions
    assert 'WorkflowEngine' not in extensions.__all__
    assert not hasattr(extensions, 'WorkflowEngine')
    source = (ROOT/'main.py').read_text(encoding='utf-8')
    assert 'WorkflowEngine' not in source and 'ext_workflow' not in source
    source = (ROOT/'extensions/enterprise.py').read_text(encoding='utf-8')
    assert 'schtasks /create' not in source and 'crontab -l' not in source
    assert 'WORKFLOW_PATTERNS' not in source


@pytest.mark.parametrize('command', RETIRED)
def test_native_cli_rejects_offline(tmp_path, command):
    configured = os.environ.get('NEUROSHELL_TEST_HOST')
    host = Path(configured) if configured else ROOT/'build/Release/NeuroShell.exe'
    if not host.is_file() or (os.name != 'nt' and not configured):
        pytest.skip('Set NEUROSHELL_TEST_HOST to compiled native host')
    endpoint = (rf'\\.\pipe\ns-retired-schedule-{uuid.uuid4().hex}' if os.name == 'nt'
                else f'/tmp/ns-retired-schedule-{uuid.uuid4().hex}.sock')
    env = {**os.environ, 'NEUROSHELL_IPC_ENDPOINT': endpoint,
           'NEUROSHELL_PYTHON': str(tmp_path/'missing-python'), 'NEUROSHELL_DATA_DIR': str(tmp_path/'state'),
           'HOME': str(tmp_path), 'USERPROFILE': str(tmp_path)}
    result = subprocess.run([str(host), '--slash', command], cwd=tmp_path, env=env,
                            text=True, capture_output=True, timeout=3)
    assert result.returncode == 2
    assert 'scheduling is retired' in result.stderr
    assert not (tmp_path/'state').exists()
