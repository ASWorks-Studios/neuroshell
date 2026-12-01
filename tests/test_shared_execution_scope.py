"""Real IPC/HTTP boundaries and mocked process boundaries for shared scope."""
import json
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from core import scope_client
from core.scope_client import check_scope, require_scope
from editions.cyber.scope_guard import EngagementScope, ScopeGuard


@pytest.fixture
def cyber(policy_service, monkeypatch):
    monkeypatch.setattr(ScopeGuard, '_scope', EngagementScope())
    monkeypatch.setattr(ScopeGuard, '_revision', 0)
    policy_service.state.update({'edition': 'cyber'})
    return policy_service.state


@pytest.mark.parametrize('url', ['https://example.test/path/other.test?to=evil.test',
    'https://example.test:8443/a?x=1&y=2', 'https://[2001:db8::1]/a', 'https://bücher.test/a'])
def test_structured_url_checks_host_not_path_or_shell_tokens(cyber, url):
    cyber.update({'action': 'set', 'targets': ['example.test', '2001:db8::1', 'bücher.test']})
    assert require_scope('url', url)['allowed']


@pytest.mark.parametrize('url', ['https://example.test.evil/a', 'https://sub.example.test/a',
    'https://[2001:dead::1]/a', 'ftp://example.test/a'])
def test_structured_url_rejects_unauthorized_hosts_and_unconfined_ftp(cyber, url):
    cyber.update({'action': 'set', 'targets': ['example.test']})
    with pytest.raises(PermissionError, match='Scope blocked'):
        require_scope('url', url)


@pytest.mark.parametrize('url', ['file:///tmp/a', 'https://', 'https://user:secret@example.test/',
    'https://[::1', 'https://example.test:65536/', 'https://example.test\n.evil/', 'https://@example.test/'])
def test_invalid_urls_never_receive_authorization(cyber, url):
    with pytest.raises(PermissionError):
        require_scope('url', url)


def test_scope_changes_take_effect_on_existing_clients(cyber):
    with pytest.raises(PermissionError):
        require_scope('command', 'nmap 192.0.2.1')
    cyber.update({'action': 'add', 'targets': ['192.0.2.1']})
    require_scope('command', 'nmap 192.0.2.1')
    cyber.update({'action': 'clear'})
    with pytest.raises(PermissionError):
        require_scope('command', 'nmap 192.0.2.1')


def test_forced_cyber_check_never_mutates_or_weakens_shared_edition(policy_service):
    state = policy_service.state
    assert not state.check('nmap 198.51.100.1', cyber=True)['allowed']
    assert state.snapshot()['edition'] == 'standard'
    state.update({'edition': 'cyber'})
    assert not state.check('nmap 198.51.100.1', cyber=False)['allowed']


def test_concurrent_clients_receive_independent_decisions(cyber):
    commands = ['nmap 127.0.0.1', 'nmap 198.51.100.1'] * 24
    with ThreadPoolExecutor(8) as pool:
        decisions = list(pool.map(lambda cmd: check_scope('command', cmd)['allowed'], commands))
    assert decisions == [True, False] * 24


@pytest.mark.parametrize('change', [
    lambda r: r.update(id='another-request'), lambda r: r.update(error={'code': -32601}),
    lambda r: r['result'].update(allowed='true'), lambda r: r['result'].update(protocol=True),
    lambda r: r['result'].update(revision=-1), lambda r: r['result'].update(edition='unknown'),
    lambda r: r['result'].update(scope={}), lambda r: r['result']['scope'].update(targets=[42]),
])
def test_malformed_or_old_service_never_authorizes(monkeypatch, policy_service, change):
    def exchange(endpoint, payload, timeout):
        request = json.loads(payload)
        response = {'jsonrpc': '2.0', 'id': request['id'], 'result': policy_service.state.check('echo safe')}
        change(response)
        return json.dumps(response).encode()
    monkeypatch.setattr(scope_client, '_exchange', exchange)
    with pytest.raises(PermissionError, match='unavailable or incompatible'):
        require_scope('command', 'echo safe')


def test_service_failure_does_not_fall_back_to_standard(monkeypatch):
    monkeypatch.setattr(scope_client, '_exchange', Mock(side_effect=TimeoutError))
    with pytest.raises(PermissionError, match='review the session scope'):
        require_scope('command', 'echo harmless')


@pytest.mark.parametrize('timeout', [0, -1, float('inf'), float('nan')])
def test_unbounded_timeouts_are_rejected(timeout):
    with pytest.raises(ValueError):
        check_scope('command', 'echo safe', timeout=timeout)


@pytest.mark.parametrize('reply', [b'', b'not json', b'[]', b'{"jsonrpc":"2.0"}'])
def test_incomplete_service_response_fails_closed(monkeypatch, reply):
    monkeypatch.setattr(scope_client, '_exchange', lambda *args: reply)
    with pytest.raises(PermissionError):
        require_scope('command', 'echo safe')


def test_ipc_reply_limit_prevents_unbounded_allocation(monkeypatch):
    monkeypatch.setattr(scope_client, 'MAX_REPLY', 8)
    with pytest.raises(PermissionError):
        require_scope('command', 'echo safe')


def test_daemon_threads_use_local_authority_without_recursive_rpc(cyber, monkeypatch):
    scope_client.bind_local_state(cyber)
    exchange = Mock(side_effect=AssertionError('recursive RPC'))
    monkeypatch.setattr(scope_client, '_exchange', exchange)
    with ThreadPoolExecutor(1) as pool:
        result = pool.submit(check_scope, 'command', 'nmap 198.51.100.1').result()
    assert not result['allowed']
    exchange.assert_not_called()


@pytest.fixture
def http_boundary():
    calls = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args): pass
        def do_HEAD(self): self.serve(False)
        def do_GET(self): self.serve(True)
        def serve(self, body):
            calls.append((self.command, self.path))
            if self.path == '/redirect':
                self.send_response(302)
                self.send_header('Location', f'http://127.0.0.1:{self.server.server_port}/forbidden')
                self.end_headers()
                return
            content = (f'<a href="http://127.0.0.1:{self.server.server_port}/forbidden.pdf">PDF</a>'
                       if self.path == '/links' else 'fixture bytes').encode()
            self.send_response(200)
            self.send_header('Content-Length', str(len(content)))
            self.end_headers()
            if body:
                self.wfile.write(content)
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield NS(base=f'http://localhost:{server.server_port}', calls=calls)
    finally:
        server.shutdown()
        server.server_close()
        worker.join(2)


def test_redirect_is_denied_before_destination_receives_a_request(cyber, http_boundary, tmp_path):
    from operations.downloader import UniversalDownloader
    cyber.update({'action': 'set', 'targets': ['localhost']})
    destination = tmp_path / 'keep.bin'
    destination.write_bytes(b'original')
    result = UniversalDownloader().download(http_boundary.base + '/redirect', destination, show_progress=False)
    assert not result.success and 'Scope blocked' in result.error_message
    assert destination.read_bytes() == b'original'
    assert http_boundary.calls
    assert all(path == '/redirect' for _, path in http_boundary.calls)


def test_retired_network_services_do_not_contact_any_host(cyber, http_boundary, tmp_path):
    from core.retired_features import RetiredFeatureError
    from operations.harvester import TerminalHarvester
    from operations.scraper import WebScraper
    for service in (TerminalHarvester, WebScraper):
        with pytest.raises(RetiredFeatureError):
            service(tmp_path)
    assert http_boundary.calls == []


def test_revocation_between_requests_denies_next_request(cyber, http_boundary):
    from core.scoped_network import urlopen
    with urlopen(http_boundary.base + '/first') as response:
        assert response.read() == b'fixture bytes'
    cyber.update({'action': 'clear'})
    with pytest.raises(PermissionError):
        urlopen(http_boundary.base + '/second')
    assert http_boundary.calls == [('GET', '/first')]


@pytest.mark.parametrize('feature', ['run', 'git', 'package'])
def test_opaque_subprocess_features_fail_before_starting(cyber, tmp_path, monkeypatch, feature):
    process = Mock(side_effect=AssertionError('Must not start a subprocess'))
    monkeypatch.setattr(subprocess, 'run', process)
    if feature == 'run':
        from operations.code_runner import UniversalCodeRunner
        program = tmp_path / 'program.py'
        program.write_text('print("should not run")')
        result = UniversalCodeRunner(cwd=tmp_path).run(str(program))
        assert not result.success and 'Scope cannot verify' in result.error
    else:
        from operations.downloader import UniversalDownloader
        result = UniversalDownloader().download('owner/repo' if feature == 'git' else 'python')
        assert not result.success and 'Scope cannot verify' in result.error_message
    process.assert_not_called()


def mcp(tmp_path):
    from config import Config
    from core.mcp_server import MCPServer
    from core.policy_engine import PolicyEngine, UserRole
    from intelligence.safety import SafetyChecker
    config = Config()
    executor = Mock(cwd=str(tmp_path))
    executor.execute.return_value = NS(stdout='fixture', stderr='', exit_code=0, cwd=str(tmp_path),
                                       shell=config.default_shell, duration_ms=1)
    engine = NS(config=config, executor=executor, safety=SafetyChecker(config),
                policy=PolicyEngine(UserRole.DEVELOPER), history=Mock())
    return MCPServer(engine=engine, audit_path=tmp_path / 'audit.jsonl')


def test_mcp_checks_scope_even_for_commands_marked_safe(cyber, tmp_path):
    from tests.test_mcp_server import tool
    server = mcp(tmp_path)
    result, error = tool(server, 'neuroshell_execute', {'command': 'echo https://example.test/a'})
    assert error and 'SCOPE' in result['error']
    server.engine.executor.execute.assert_not_called()


def test_mcp_confirm_cannot_skip_preview_or_reuse_ticket(tmp_path):
    from tests.test_mcp_server import tool
    server = mcp(tmp_path)
    command = 'rm -rf fixture-directory'
    assert tool(server, 'neuroshell_execute', {'command': command, 'confirm': True})[1]
    preview, error = tool(server, 'neuroshell_execute', {'command': command})
    assert error and 'approval_ticket' in preview
    args = {'command': command, 'confirm': True, 'approval_ticket': preview['approval_ticket']}
    assert not tool(server, 'neuroshell_execute', args)[1]
    assert tool(server, 'neuroshell_execute', args)[1]
    assert server.engine.executor.execute.call_count == 1


def test_mcp_ticket_cannot_approve_a_different_command(tmp_path):
    from tests.test_mcp_server import tool
    server = mcp(tmp_path)
    preview, _ = tool(server, 'neuroshell_execute', {'command': 'rm -rf first'})
    _, error = tool(server, 'neuroshell_execute', {'command': 'rm -rf second', 'confirm': True,
                                                 'approval_ticket': preview['approval_ticket']})
    assert error
    server.engine.executor.execute.assert_not_called()


def test_mcp_revalidates_scope_when_preview_is_confirmed(cyber, tmp_path):
    from tests.test_mcp_server import tool
    server = mcp(tmp_path)
    command = 'echo https://example.test/a'
    safety = server.engine.safety.check(command)
    safety.needs_confirmation = True
    server.engine.safety = NS(check=lambda _: safety)
    cyber.update({'action': 'add', 'targets': ['example.test']})
    preview, _ = tool(server, 'neuroshell_execute', {'command': command})
    cyber.update({'action': 'clear'})
    result, error = tool(server, 'neuroshell_execute', {'command': command, 'confirm': True,
                                                      'approval_ticket': preview['approval_ticket']})
    assert error and 'SCOPE' in result['error']
    server.engine.executor.execute.assert_not_called()


def test_mcp_ticket_is_bound_to_cwd_and_expiry(tmp_path, monkeypatch):
    from tests.test_mcp_server import tool
    server = mcp(tmp_path)
    command = 'rm -rf first'
    preview, _ = tool(server, 'neuroshell_execute', {'command': command})
    other = tmp_path / 'other'
    other.mkdir()
    assert tool(server, 'neuroshell_execute', {'command': command, 'cwd': str(other), 'confirm': True,
                                             'approval_ticket': preview['approval_ticket']})[1]
    server.approvals.ttl = -1
    preview, _ = tool(server, 'neuroshell_execute', {'command': command})
    assert tool(server, 'neuroshell_execute', {'command': command, 'confirm': True,
                                             'approval_ticket': preview['approval_ticket']})[1]
    server.engine.executor.execute.assert_not_called()




def test_native_batch_and_features_obey_same_live_scope(cyber, tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    configured = os.environ.get('NEUROSHELL_TEST_HOST')
    host = Path(configured) if configured else root / 'build/Release/NeuroShell.exe'
    if not host.is_file() or (os.name != 'nt' and not configured):
        pytest.skip('Compiled native host required')
    monkeypatch.setenv('NEUROSHELL_ROOT', str(root))
    monkeypatch.setenv('NEUROSHELL_PYTHON', sys.executable)
    def invoke(*args):
        return subprocess.run([str(host), *args], cwd=tmp_path, capture_output=True, text=True,
                              encoding='utf-8', timeout=15)
    result = invoke('-c', 'echo https://example.test/a')
    assert result.returncode != 0 and 'SCOPE' in result.stderr
    cyber.update({'action': 'add', 'targets': ['example.test']})
    result = invoke('-c', 'echo https://example.test/a')
    assert result.returncode == 0, result.stdout + result.stderr
    program = tmp_path / 'fixture.py'
    program.write_text('raise RuntimeError("must not run")')
    result = invoke('--feature', 'run', str(program))
    assert result.returncode != 0 and 'Scope cannot verify' in result.stdout + result.stderr
    result = invoke('--feature', 'read', str(program))
    assert result.returncode == 0
