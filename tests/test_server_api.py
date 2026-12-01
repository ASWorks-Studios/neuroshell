"""Negative contracts for the retired browser terminal; no web dependencies needed."""
import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import server

ROOT = Path(__file__).resolve().parents[1]


def invoke(scope):
    messages = []
    async def receive():
        raise AssertionError("Retired HTTP/WebSocket routes must not consume input")
    async def send(message):
        messages.append(message)
    asyncio.run(server.app(scope, receive, send))
    return messages


@pytest.mark.parametrize('path', ['/', '/assets/terminal.js', '/api/dashboard', '/api/settings',
    '/api/safety/rules', '/api/config', '/api/unknown', '/ws/terminal'])
@pytest.mark.parametrize('method', ['GET', 'POST', 'OPTIONS', 'DELETE'])
def test_all_http_routes_are_gone_without_authority(path, method, monkeypatch):
    monkeypatch.setenv('NEUROSHELL_API_KEY', 'legacy-secret')
    messages = invoke({'type': 'http', 'path': path, 'method': method,
        'headers': [(b'x-api-key', b'legacy-secret'), (b'origin', b'http://localhost:5173')]})
    start, body = messages
    assert start['type'] == 'http.response.start' and start['status'] == 410
    assert (b'cache-control', b'no-store') in start['headers']
    assert not any(name == b'access-control-allow-origin' for name, _ in start['headers'])
    assert json.loads(body['body'])['error'] == 'retired_capability'
    assert b'retired' in body['body']


@pytest.mark.parametrize('path', ['/ws/terminal', '/ws/events', '/'])
@pytest.mark.parametrize('headers', [[], [(b'authorization', b'Bearer old-token')]])
def test_websocket_never_accepts_or_creates_execution_session(path, headers):
    assert invoke({'type': 'websocket', 'path': path, 'headers': headers}) == [
        {'type': 'websocket.close', 'code': 1008, 'reason': server.MESSAGE}]


def test_asgi_lifespan_has_no_startup_services():
    requests = iter([{'type': 'lifespan.startup'}, {'type': 'lifespan.shutdown'}])
    messages = []
    async def receive():
        return next(requests)
    async def send(message):
        messages.append(message)
    asyncio.run(server.app({'type': 'lifespan'}, receive, send))
    assert messages == [{'type': 'lifespan.startup.complete'}, {'type': 'lifespan.shutdown.complete'}]


def test_import_and_main_are_inert_in_dependency_free_process(tmp_path):
    # -S excludes installed frameworks; the audit hook forbids even attempted
    # file writes, network/process/SQLite activity, including model/data startup.
    code = r"""
import sys
sys.dont_write_bytecode = True
sys.path.insert(0, sys.argv[1])
def audit(event, args):
    if event.startswith(('socket.', 'subprocess.', 'sqlite3.')) or event in ('os.system', 'os.mkdir'):
        raise AssertionError(event)
    if event == 'open':
        mode, flags = args[1:]
        if (isinstance(mode, str) and any(c in mode for c in 'wax+')) or (flags & (1 | 2 | 64 | 512 | 1024)):
            raise AssertionError('file write')
sys.addaudithook(audit)
import server
assert not any(n.split('.')[0] in {'fastapi','uvicorn','httpx','core','config','llm','intelligence'} for n in sys.modules)
assert not any(hasattr(server, n) for n in ('executor','history','llm_client','config','manager','_terminal_workers','create_terminal_session'))
assert server.main() == 2
"""
    env = {**os.environ, 'NEUROSHELL_DATA_DIR': str(tmp_path/'state'),
           'HOME': str(tmp_path), 'USERPROFILE': str(tmp_path)}
    result = subprocess.run([sys.executable, '-I', '-S', '-c', code, str(ROOT)], cwd=tmp_path,
                            env=env, capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stderr
    assert 'browser terminal is retired' in result.stderr
    assert not (tmp_path/'state').exists()


@pytest.mark.parametrize('args', [[], ['--host', '0.0.0.0'], ['--help'], ['--port', '8000']])
def test_legacy_script_cannot_start_a_listener(tmp_path, args):
    result = subprocess.run([sys.executable, '-I', '-S', str(ROOT/'server.py'), *args],
        cwd=tmp_path, env={**os.environ, 'NEUROSHELL_DATA_DIR': str(tmp_path/'state')},
        capture_output=True, text=True, timeout=5)
    assert result.returncode == 2
    assert 'browser terminal is retired' in result.stderr
    assert not (tmp_path/'state').exists()


def test_native_release_does_not_request_browser_dependencies_or_assets():
    import tomllib
    metadata = tomllib.loads((ROOT/'pyproject.toml').read_text(encoding='utf-8'))
    extras = metadata['project']['optional-dependencies']
    assert extras['server'] == []
    deps = metadata['project']['dependencies'] + extras['native'] + extras['full']
    assert not any(dep.startswith(('fastapi', 'uvicorn', 'starlette')) for dep in deps)
    assert 'ui' not in metadata['tool']['setuptools']['package-data']
    for name in ('index.html', 'assets/terminal.js', 'assets/terminal.css'):
        assert not (ROOT/'ui/web'/name).exists()
    for name in ('scripts/prepare_release.py', 'scripts/install_runtime.py', 'Dockerfile'):
        source = (ROOT/name).read_text(encoding='utf-8')
        assert '[native,server]' not in source
        assert '[native]' in source


@pytest.mark.parametrize('command', ['uvicorn app:app', 'python server.py', 'npm run dev',
    'docker compose up', 'curl http://localhost:8000', 'start dev server', 'git status'])
def test_ordinary_developer_server_commands_are_not_retired(command):
    from core.retired_features import is_retired_request
    assert not is_retired_request(command)


def test_shared_safety_contract_remains_available_after_web_removal():
    from config import Config
    from core.command_policy import CommandPlan, assess_command
    from intelligence.safety import SafetyChecker
    result = assess_command(CommandPlan('docker system prune -af', '.', 'bash', True), SafetyChecker(Config()))
    assert result.risk_level == 'DANGER'
    assert result.needs_confirmation
