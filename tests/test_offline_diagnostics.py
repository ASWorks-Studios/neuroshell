"""Offline information must not spawn Python, load models, or consult session policy."""
import os
import subprocess
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.ipc_server import NamedPipeServer

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def host(tmp_path):
    configured = os.environ.get('NEUROSHELL_TEST_HOST')
    executable = Path(configured) if configured else ROOT / 'build' / 'Release' / 'NeuroShell.exe'
    if not executable.is_file() or (os.name != 'nt' and not configured):
        pytest.skip('Set NEUROSHELL_TEST_HOST to the compiled native host')
    endpoint = (rf'\\.\pipe\ns-diagnostics-{uuid.uuid4().hex}' if os.name == 'nt'
                else f'/tmp/ns-diagnostics-{uuid.uuid4().hex}.sock')
    env = {**os.environ, 'NEUROSHELL_IPC_ENDPOINT': endpoint,
           'NEUROSHELL_PYTHON': str(tmp_path / 'missing-python'),
           'NEUROSHELL_ROOT': str(ROOT), 'NEUROSHELL_DATA_DIR': str(tmp_path / 'state'),
           'HOME': str(tmp_path), 'USERPROFILE': str(tmp_path)}

    def invoke(*args):
        start = time.monotonic()
        result = subprocess.run([str(executable), *args], env=env, cwd=tmp_path,
                                capture_output=True, text=True, encoding='utf-8', timeout=5)
        return result, time.monotonic() - start
    return invoke, endpoint


@pytest.mark.parametrize('args,expected', [
    (('--help',), 'Command Reference'), (('-h',), 'Command Reference'),
    (('help',), 'Usage: neuroshell'), (('--version',), 'NeuroShell v'),
    *((('--slash', command), 'Command Reference') for command in ['/', '/?', '/help', ' HELP ']),
    *((('--slash', command), 'Polyglot Code Runner') for command in ['run', '/run', ' RUN ']),
])
def test_help_and_usage_without_daemon(host, tmp_path, args, expected):
    invoke, _ = host
    result, elapsed = invoke(*args)
    assert result.returncode == 0, result.stderr
    assert expected in result.stdout
    if args in [('--help',), ('-h',), ('help',)]:
        assert '--shell' in result.stdout and '--status' in result.stdout
    assert 'Translating:' not in result.stdout
    assert elapsed < 2
    assert not (tmp_path / 'state').exists()


@pytest.mark.parametrize('args', [('--status',), ('--doctor',),
    *(('--slash', command) for command in ['/status', '/doctor', '/health', ' /STATUS '])])
def test_offline_status_is_bounded_and_nonzero(host, tmp_path, args):
    result, elapsed = host[0](*args)
    assert result.returncode == 1
    assert 'Daemon: unavailable' in result.stdout
    assert 'execution remains blocked' in result.stdout
    assert elapsed < 2
    assert not (tmp_path / 'state').exists()


@pytest.mark.parametrize('state', ['ready', 'unavailable', 'malformed', 'slow', 'secret'])
def test_status_only_reads_bounded_status_rpc(host, state):
    invoke, endpoint = host
    service = NamedPipeServer(SimpleNamespace())
    if os.name == 'nt':
        service.pipe_name = endpoint
    else:
        service.socket_path = Path(endpoint)
    calls = []
    def dispatch(method, params):
        calls.append((method, params))
        if state == 'slow':
            time.sleep(1.5)
        if state == 'unavailable':
            return {'status': 'unavailable', 'error': 'Modules are still loading'}
        if state == 'secret':
            return {'status': 'unavailable', 'error': 'api_key=sk-abcdefghijklmnopqrstuvwxyz12345678901234567890'}
        if state == 'malformed':
            return {'status': 'ready', 'provider': False, 'model': 'not-valid'}
        return {'status': 'ready', 'provider': 'native', 'model': 'fixture-local'}
    service._dispatch_method = dispatch
    service.start()
    try:
        assert service.wait_started(3)
        if state == 'ready':
            for args in [('--help',), ('--slash', '/'), ('--slash', 'run')]:
                result, _ = invoke(*args)
                assert result.returncode == 0
            assert calls == []
        result, elapsed = invoke('--status')
        assert calls == [('status', {})]
        assert elapsed < 2
        assert result.returncode == (0 if state == 'ready' else 1)
        if state == 'ready':
            assert 'Configured provider: native | Model: fixture-local' in result.stdout
            assert 'Model inference readiness: not probed' in result.stdout
        else:
            assert 'execution remains blocked' in result.stdout
        if state == 'unavailable':
            assert 'Modules are still loading' in result.stdout
        if state == 'secret':
            assert 'Details:' in result.stdout
            assert 'sk-abcdefghijklmnopqrstuvwxyz12345678901234567890' not in result.stdout
    finally:
        service.stop()



def test_session_read_deadline_preserves_fail_closed_policy(host):
    invoke, endpoint = host
    service = NamedPipeServer(SimpleNamespace())
    if os.name == 'nt':
        service.pipe_name = endpoint
    else:
        service.socket_path = Path(endpoint)
    calls = []
    def dispatch(method, params):
        calls.append(method)
        if method == 'ping':
            return 'pong'
        if method == 'readiness':
            return {'protocol': 1, 'status': 'ready'}
        assert method == 'session' and params == {}
        time.sleep(2.5)
        return {}
    service._dispatch_method = dispatch
    service.start()
    try:
        assert service.wait_started(3)
        result, elapsed = invoke('--session')
        assert result.returncode == 1
        assert 'No valid session policy response' in result.stderr
        assert elapsed < 2
        assert calls == ['ping', 'readiness', 'session']
    finally:
        service.stop()
