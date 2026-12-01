"""Shared session state and scope validation without executing network tools."""
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from core.session_state import SessionState
from editions.cyber.scope_guard import ScopeGuard


@pytest.fixture
def state(monkeypatch):
    from editions.cyber.scope_guard import EngagementScope
    monkeypatch.setattr(ScopeGuard, '_scope', EngagementScope())
    monkeypatch.setattr(ScopeGuard, '_revision', 0)
    return SessionState(SimpleNamespace(edition='standard'))


def test_default_scope_never_authorizes_private_networks(state):
    for target in ('127.0.0.1', '127.4.3.2', 'localhost', '::1'):
        assert ScopeGuard.is_in_scope(target)
    for target in ('10.0.0.1', '172.16.0.1', '192.168.0.1', '198.51.100.1', ''):
        assert not ScopeGuard.is_in_scope(target)


@pytest.mark.parametrize('target,normalized', [
    ('192.0.2.3/24', '192.0.2.0/24'), ('2001:DB8::1', '2001:db8::1'),
    ('https://[2001:db8::1]:8443/path', '2001:db8::1'), ('https://Example.Test:443/a', 'example.test'),
    ('example.test.', 'example.test'), ('[::1]', '::1'), ('*.EXAMPLE.TEST', '*.example.test'),
    ('bücher.test', 'xn--bcher-kva.test'),
])
def test_target_normalization_is_shared_by_add_and_remove(state, target, normalized):
    state.update({'action': 'add', 'targets': [target]})
    assert normalized in state.snapshot()['scope']['targets']
    assert ScopeGuard.remove_target(target)
    assert normalized not in state.snapshot()['scope']['targets']


@pytest.mark.parametrize('target', ['', None, 12, ' ', 'example.test;echo', 'example.test/path',
    'example.test\n', 'example.test other.test', 'http://', 'http://user:secret@example.test',
    'https://[::1', 'https://example.test:99999', '999.1.2.3', '192.0.2.1/999',
    '-example.test', 'example-.test', '*.example.test.evil/', 'a..test', 'a' * 254, '::1%eth0'])
def test_invalid_target_never_partially_changes_scope(state, target):
    before = state.snapshot()
    with pytest.raises((ValueError, UnicodeError)):
        state.update({'action': 'set', 'targets': ['192.0.2.3', target]})
    assert state.snapshot() == before


def test_set_replaces_clear_revokes_and_reset_restores_loopback(state):
    state.update({'action': 'add', 'targets': ['192.0.2.3']})
    state.update({'action': 'set', 'targets': ['198.51.100.4']})
    assert not ScopeGuard.is_in_scope('192.0.2.3')
    assert not ScopeGuard.is_in_scope('127.0.0.1')
    assert ScopeGuard.is_in_scope('198.51.100.4')
    state.update({'action': 'clear'})
    assert state.snapshot()['scope']['targets'] == []
    assert not ScopeGuard.is_in_scope('localhost')
    state.update({'action': 'reset'})
    assert ScopeGuard.is_in_scope('localhost') and not ScopeGuard.is_in_scope('198.51.100.4')


def test_duplicate_cidr_is_idempotent_and_removal_is_atomic(state):
    state.update({'action': 'add', 'targets': ['192.0.2.1/24', '192.0.2.3/24']})
    before = state.snapshot()
    assert state.update({'action': 'add', 'targets': ['192.0.2.0/24']}) == before
    with pytest.raises(ValueError):
        state.update({'action': 'remove', 'targets': ['192.0.2.0/24', 'missing.test']})
    assert state.snapshot() == before


def test_bare_domains_do_not_authorize_subdomains_implicitly(state):
    state.update({'action': 'set', 'targets': ['example.test']})
    assert ScopeGuard.is_in_scope('example.test')
    assert not ScopeGuard.is_in_scope('sub.example.test')
    state.update({'action': 'add', 'targets': ['*.example.test']})
    assert ScopeGuard.is_in_scope('sub.example.test')
    assert not ScopeGuard.is_in_scope('evil-example.test')
    assert not ScopeGuard.is_in_scope('example.test.evil')


def test_explicit_localhost_and_single_label_hosts(state):
    state.update({'edition': 'cyber'})
    state.update({'action': 'set', 'targets': ['localhost', 'testhost']})
    assert state.check('nmap localhost testhost')['allowed']
    assert not state.check('nmap localhost otherhost')['allowed']
    assert not ScopeGuard.is_in_scope('127.0.0.1')


def test_relaxed_scope_cannot_silently_disable_enforcement(state):
    with pytest.raises(ValueError, match='no longer supported'):
        ScopeGuard.set_strict(False)
    assert state.snapshot()['scope']['strict']


@pytest.mark.parametrize('target,allowed', [('192.0.2.0/24', True), ('192.0.2.64/26', True),
    ('192.0.0.0/16', False), ('192.0.2.1', True), ('198.51.100.1', False),
    ('2001:db8::/64', True), ('2001:db8::/32', False), ('https://[2001:db8::2]/a', True)])
def test_network_authorization_checks_the_entire_range(state, target, allowed):
    state.update({'action': 'set', 'targets': ['192.0.2.0/24', '2001:db8::/64']})
    assert ScopeGuard.is_in_scope(target) is allowed


@pytest.mark.parametrize('command', [
    'nmap 198.51.100.1', 'nmap 192.0.2.0/16', 'nmap $TARGET', 'nmap %TARGET%',
    'nmap 192.0.2.1-250', 'nmap -iL targets.txt', 'nmap -iR 10', 'nmap 192.0.2.*',
    'nmap 192.0.2.1; nmap 198.51.100.1', 'nmap --script x $other',
    'nmap 2001:dead::1', 'curl https://[2001:dead::1]/a', 'nmap', 'nmap 999.1.2.3',
    'nmap 192.0.2.1 otherhost', 'nmap 192.0.2.1 -iLtargets.txt',
    'nmap 192.0.2.1 -iR100', 'nmap 192.0.2.1 --target=otherhost',
    '"nmap" 192.0.2.1 otherhost',
])
def test_unverified_or_outside_command_targets_are_blocked(state, command):
    state.update({'edition': 'cyber'})
    state.update({'action': 'set', 'targets': ['192.0.2.0/24', '2001:db8::/64']})
    assert not state.check(command)['allowed']


@pytest.mark.parametrize('command', ['nmap 192.0.2.1', 'nmap 192.0.2.0/25',
    'nmap 2001:db8::2', 'curl https://[2001:db8::2]:443/a', 'nmap --help', 'git status'])
def test_literal_authorized_targets_and_local_commands_remain_usable(state, command):
    state.update({'edition': 'cyber'})
    state.update({'action': 'set', 'targets': ['192.0.2.0/24', '2001:db8::/64']})
    assert state.check(command)['allowed']


@pytest.mark.parametrize('command', [
    'nmap -sV -p 80,443 -oN scan.txt 192.0.2.8',
    'gobuster dir -u https://example.test -w words.txt -t 4',
    'ffuf -u https://example.test/FUZZ -w words.txt -mc 200',
    'nuclei -u https://example.test -severity low -o results.json',
    'nikto -h example.test -p 443',
    'sqlmap -u https://example.test --risk 1',
    'wpscan --url https://example.test --enumerate vp',
    'masscan 192.0.2.8 -p 443 --rate 1',
])
def test_common_scanner_option_values_are_not_mistaken_for_hosts(state, command):
    state.update({'edition': 'cyber'})
    state.update({'action': 'set', 'targets': ['192.0.2.0/24', 'example.test']})
    assert state.check(command)['allowed']
    assert not state.check(command + ' otherhost')['allowed']


@pytest.mark.parametrize('values', [{}, {'edition': 'unknown'}, {'edition': []},
    {'edition': 'cyber', 'action': 'clear'}, {'action': 'unknown'}, {'targets': ['192.0.2.1']},
    {'action': 'set', 'targets': []}, {'action': 'add', 'targets': 'example.test'},
    {'action': 'clear', 'targets': ['example.test']}, {'revision': True}, {'revision': -1}])
def test_invalid_session_payload_does_not_change_state(state, values):
    before = state.snapshot()
    with pytest.raises(ValueError):
        state.update(values)
    assert state.snapshot() == before


def test_concurrent_edits_respect_revision(state):
    before = state.snapshot()['revision']
    barrier = threading.Barrier(2)
    def change(target):
        barrier.wait()
        try:
            state.update({'action': 'set', 'targets': [target], 'revision': before})
            return True
        except ValueError:
            return False
    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(change, ['192.0.2.1', '198.51.100.1'])) == 1


def test_snapshot_cannot_mutate_scope(state):
    state.snapshot()['scope']['targets'].clear()
    ScopeGuard.get_scope().allowed_ips.clear()
    assert ScopeGuard.is_in_scope('127.0.0.1')


def test_python_slash_routes_use_shared_state_and_report_errors(state):
    from main import NeuroShell
    app = NeuroShell.__new__(NeuroShell)
    app.edition, app.ui = 'standard', Mock()
    app.session_state = SessionState(app)
    app._handle_slash_command('/mode cyber', 'fixture')
    assert app.session_state.snapshot()['edition'] == 'standard'
    assert 'retired' in app.ui.print_error.call_args.args[0]
    app.ui.print_error.reset_mock()
    # Legacy restricted state remains enforced without enabling any tooling.
    app.session_state.update({'edition': 'cyber'})
    app._handle_slash_command('/scope set 192.0.2.1 2001:db8::1', 'fixture')
    assert app.session_state.snapshot()['scope']['targets'] == ['192.0.2.1', '2001:db8::1']
    app._handle_slash_command('/scope add invalid/target', 'fixture')
    app.ui.print_error.assert_called_once()
    app._handle_slash_command('/mode nonsense', 'fixture')
    assert app.ui.print_error.call_count == 2


def test_rpc_uses_same_edition_scope_and_decision(state):
    from core.ipc_server import NamedPipeServer
    server = NamedPipeServer(SimpleNamespace(session_state=state))
    try:
        def rpc(method, params):
            return server._handle_request({'jsonrpc': '2.0', 'method': method, 'params': params, 'id': 12})
        assert rpc('session', {})['result']['edition'] == 'standard'
        rpc('session', {'edition': 'cyber'})
        assert not rpc('scope_check', {'command': 'nmap 192.0.2.1'})['result']['allowed']
        rpc('session', {'action': 'add', 'targets': ['192.0.2.1']})
        assert rpc('scope_check', {'command': 'nmap 192.0.2.1'})['result']['allowed']
        assert 'error' in rpc('scope_check', {'extra': True})
    finally:
        server.stop()
