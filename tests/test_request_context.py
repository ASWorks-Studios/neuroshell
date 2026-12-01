"""Request boundaries isolate paths, output, and command failure status."""
import io
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from core.ipc_server import NamedPipeServer
from core.request_context import command_errors, command_request, record_command_error, requested_directory
from tests.test_application_contracts import app as application_fixture
from ui.app import NeuroShellUI

app = application_fixture


def test_request_context_restores_nested_state_after_exception():
    streams = sys.stdout, sys.stderr
    with command_request('outer') as outer:
        print('outer text')
        record_command_error('outer error')
        with pytest.raises(RuntimeError), command_request('inner') as inner:
            assert requested_directory() == 'inner'
            print('inner text', file=sys.stderr)
            record_command_error('inner error')
            assert command_errors() == ['inner error']
            raise RuntimeError('fixture')
        assert requested_directory() == 'outer'
        assert command_errors() == ['outer error']
    assert outer.getvalue() == 'outer text\n'
    assert inner.getvalue() == 'inner text\n'
    assert requested_directory() is None and command_errors() == []
    assert (sys.stdout, sys.stderr) == streams


def test_concurrent_requests_and_background_output_are_separate(monkeypatch):
    background = io.StringIO()
    monkeypatch.setattr(sys, 'stdout', background)
    barrier = threading.Barrier(3)

    def request(name):
        with command_request(name) as capture:
            barrier.wait(timeout=5)
            for index in range(30):
                print(f'{name}:{index}')
                print(f'{name}:error:{index}', file=sys.stderr)
            assert requested_directory() == name
            barrier.wait(timeout=5)
        return capture.getvalue()

    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(request, 'first')
        second = workers.submit(request, 'second')
        barrier.wait(timeout=5)
        print('background log')
        barrier.wait(timeout=5)
    assert 'second' not in first.result() and len(first.result().splitlines()) == 60
    assert 'first' not in second.result() and len(second.result().splitlines()) == 60
    assert background.getvalue() == 'background log\n' and sys.stdout is background


def slash(shell, command, directory):
    server = NamedPipeServer(shell)
    try:
        return server._handle_request({'jsonrpc': '2.0', 'method': 'slash', 'id': 9,
                                      'params': {'command': command, 'cwd': directory}})
    finally:
        server.stop()


@pytest.mark.parametrize('command', ['/help\n/git push', '/help\x00', '/help\r', 'help', 2])
def test_invalid_slash_commands_do_not_dispatch(tmp_path, command):
    shell = SimpleNamespace(_handle_slash_command=lambda _: pytest.fail('invalid command dispatched'))
    result = slash(shell, command, str(tmp_path))['result']
    assert result['error'] and not result['handled']


@pytest.mark.parametrize('directory', [None, False, 0, [], {}, 'relative/path'])
def test_invalid_slash_directories_do_not_default_to_daemon_cwd(directory):
    shell = SimpleNamespace(_handle_slash_command=lambda _: pytest.fail('invalid directory dispatched'))
    assert slash(shell, '/help', directory)['result']['error']


@pytest.mark.parametrize('rich', [True, False])
def test_ui_errors_are_structured_command_failures(tmp_path, rich):
    ui = NeuroShellUI()
    if not rich:
        ui.console = None
    def handler(command):
        ui.print_error('fixture failure')
        return True
    result = slash(SimpleNamespace(_handle_slash_command=handler), '/fixture', str(tmp_path))['result']
    assert result['handled'] is True and result['error'] == 'fixture failure'
    assert 'fixture failure' in result['output']


def test_slash_empty_success_and_literal_error_text(tmp_path):
    shell = SimpleNamespace(_handle_slash_command=lambda _: True)
    result = slash(shell, '/fixture', str(tmp_path))['result']
    assert result['handled'] and result['output'] == '' and result['error'] == ''
    shell._handle_slash_command = lambda _: (print('The word error is data'), True)[1]
    result = slash(shell, '/fixture', str(tmp_path))['result']
    assert not result['error'] and 'error is data' in result['output']


def test_real_search_uses_request_directory_without_chdir(app, tmp_path):
    from intelligence.deep_search import DeepSearch
    caller = tmp_path / 'caller'
    caller.mkdir()
    (caller / 'specific-needle.txt').write_text('fixture')
    (tmp_path / 'wrong-needle.txt').write_text('fixture')
    app.deep_search = DeepSearch()
    original = os.getcwd()
    with command_request(str(caller)) as output:
        app._handle_slash_search('needle')
    assert 'specific-' in output.getvalue() and 'wrong-' not in output.getvalue()
    assert os.getcwd() == original and app.executor.cwd == str(tmp_path)


def test_real_git_uses_request_repository(app, tmp_path):
    from operations.git_ops import GitOps
    caller = tmp_path / 'caller'
    caller.mkdir()
    subprocess.run(['git', 'init', '--initial-branch=request-branch', str(caller)], check=True, capture_output=True)
    app.git_ops = GitOps(tmp_path)
    with command_request(str(caller)):
        app._handle_slash_git(['status'])
    assert 'request-branch' in app.ui.print_info.call_args[0][0]
    app.ui.print_error.assert_not_called()
    assert app.git_ops.cwd == tmp_path


def test_git_outside_repository_does_not_report_a_clean_tree(tmp_path):
    from operations.git_ops import GitOps
    with pytest.raises(RuntimeError, match='git status failed'):
        GitOps(tmp_path).status()


