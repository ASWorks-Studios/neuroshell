"""Retired tooling cannot execute; shared safety identity and restrictions survive."""
import importlib
import socket
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from core.retired_cyber import RetiredCyberError

SERVICES = [
    ('editions.cyber.payloads.generator', 'PayloadGenerator'),
    ('editions.cyber.payloads.obfuscator', 'PayloadObfuscator'),
    ('editions.cyber.payloads.web_shells', 'WebShellGenerator'),
    ('editions.cyber.listeners.listener_daemon', 'ListenerManager'),
    ('editions.cyber.listeners.tty_stabilizer', 'TTYStabilizer'),
    ('editions.cyber.staging.http_server', 'StagingServerManager'),
    ('editions.cyber.staging.pull_builder', 'PullCommandBuilder'),
    ('editions.cyber.recon.nmap_runner', 'NmapRunner'),
    ('editions.cyber.recon.nuclei_scanner', 'NucleiScanner'),
    ('editions.cyber.recon.web_fuzzer', 'WebFuzzer'),
    ('editions.cyber.target_graph', 'TargetGraph'),
    ('editions.cyber.wsl_bridge', 'WSLKaliBridge'),
    ('editions.cyber.cyber_formatter', 'CyberFormatter'),
    ('intelligence.recursive_learner', 'RecursiveLearner'),
]

@pytest.mark.parametrize('module,name', SERVICES)
def test_retired_constructor_and_class_calls_have_no_io(module, name, tmp_path, monkeypatch):
    service = getattr(importlib.import_module(module), name)
    network = Mock(side_effect=AssertionError('network forbidden'))
    process = Mock(side_effect=AssertionError('subprocess forbidden'))
    monkeypatch.setattr(socket, 'socket', network)
    monkeypatch.setattr(subprocess, 'Popen', process)
    for call in [lambda: service(db_path=tmp_path/'state'), lambda: service.generate('fixture'), lambda: service.execute('echo fixture')]:
        with pytest.raises(RetiredCyberError):
            call()
    network.assert_not_called()
    process.assert_not_called()
    assert list(tmp_path.iterdir()) == []

@pytest.mark.parametrize('module,name', SERVICES)
def test_legacy_modules_return_nonzero_without_outputs(module, name, tmp_path):
    result = subprocess.run([sys.executable, '-m', module, '--output', str(tmp_path/'out')], capture_output=True, text=True, timeout=10)
    assert result.returncode == 2 and 'retired' in result.stderr
    assert list(tmp_path.iterdir()) == []

def test_guard_compatibility_is_same_class_and_never_loosens_legacy_scope(monkeypatch):
    from core.scope_guard import EngagementScope, ScopeGuard
    from core.session_state import SessionState
    from editions.cyber.scope_guard import ScopeGuard as LegacyGuard
    assert ScopeGuard is LegacyGuard
    assert ScopeGuard.__module__ == 'core.scope_guard'
    monkeypatch.setattr(ScopeGuard, '_scope', EngagementScope())
    state = SessionState(SimpleNamespace(edition='cyber'))
    state.update({'action': 'set', 'targets': ['192.0.2.0/24']})
    assert state.check('nmap 192.0.2.8')['allowed']
    assert not state.check('nmap 198.51.100.8')['allowed']
    assert state.snapshot()['edition'] == 'cyber'
    assert ScopeGuard.snapshot() == LegacyGuard.snapshot()

@pytest.mark.parametrize('command', ['/payload python', '/stager start', '/listener start', '/target add fixture', '/report json', '/tools', '/wsl', '/mode cyber', '/edition kali'])
def test_retired_slash_has_no_state_or_execution_dependency(command):
    from main import NeuroShell
    shell = NeuroShell.__new__(NeuroShell)
    shell.ui = Mock()
    shell.session_state = Mock()
    assert shell._dispatch_slash_command(command)
    shell.ui.print_error.assert_called_once()
    shell.session_state.snapshot.assert_not_called()

@pytest.mark.parametrize('query', ['payload python', 'generate a reverse shell in python', 'start a listener on port 4444', 'scan ports on fixture', 'pentest fixture'])
def test_retired_requests_abstain_before_model_or_feedback(query):
    from intelligence.translator import Translator
    result = Translator.__new__(Translator).translate(query)
    assert not result.has_command and result.source == 'retired'

@pytest.mark.parametrize('command', ['wsl.exe -d Ubuntu -- bash', 'ssh developer@host', 'git status', 'curl https://example.test', 'nmap --help'])
def test_literal_developer_tools_not_globally_banned(command):
    from core.retired_cyber import is_retired_command
    assert not is_retired_command(command)

def test_core_startup_never_imports_cyber_tools():
    root = Path(__file__).resolve().parents[1]
    for file in ['main.py', 'core/session_state.py', 'core/ipc_server.py', 'intelligence/__init__.py', 'intelligence/translator.py']:
        assert 'from editions.cyber' not in (root/file).read_text(encoding='utf-8')

def test_retirement_preserves_existing_graph_and_learning_data(tmp_path):
    for module, name in SERVICES[-4:]:
        path = tmp_path / (name + '.db')
        path.write_bytes(b'legacy data')
        with pytest.raises(RetiredCyberError):
            getattr(importlib.import_module(module), name)(db_path=path)
        assert path.read_bytes() == b'legacy data'


def test_legacy_restricted_profile_preserves_scope_and_revocation(monkeypatch):
    from core.scope_guard import ScopeGuard, EngagementScope
    from core.session_state import SessionState
    from types import SimpleNamespace
    monkeypatch.setattr(ScopeGuard, '_scope', EngagementScope())
    state = SessionState(SimpleNamespace(edition='cyber'))
    state.update({'action': 'set', 'targets': ['192.0.2.1']})
    assert state.check('nmap 192.0.2.1')['allowed']
    assert not state.check('nmap 198.51.100.1')['allowed']
    state.update({'action': 'clear'})
    assert not state.check('nmap 192.0.2.1')['allowed']
    assert state.snapshot()['edition'] == 'cyber'


def test_cyber_formatter_rpc_is_inert_and_preserves_text():
    from core.ipc_server import NamedPipeServer
    from types import SimpleNamespace
    shell = SimpleNamespace(_update_target_graph_from_output=Mock())
    server = NamedPipeServer(shell)
    try:
        reply = server._handle_request({'jsonrpc':'2.0','id':1,'method':'format_cyber_output',
                                       'params':{'command':'nmap fixture','output':'fixture output'}})
        assert reply['result']['formatted'] == 'fixture output'
        assert not reply['result']['was_formatted']
        assert 'retired' in reply['result']['error']
        shell._update_target_graph_from_output.assert_not_called()
    finally:
        server.stop()


@pytest.mark.parametrize('query', ['detect service versions on 192.0.2.1', 'check open ports on 192.0.2.1'])
def test_retired_scan_intent_abstains_without_model(query):
    from intelligence.translator import Translator
    result = Translator.__new__(Translator).translate(query)
    assert not result.has_command and 'retired' in result.explanation
