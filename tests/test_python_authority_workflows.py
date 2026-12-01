"""Authority ownership, honest tool results, and execution boundary regressions."""
import asyncio
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from core import scope_client
from core.session_state import RemoteSessionState
from editions.cyber.scope_guard import EngagementScope, ScopeGuard
from tests.test_application_contracts import app as app


@pytest.fixture
def authority(policy_service, monkeypatch):
    monkeypatch.setattr(ScopeGuard, '_scope', EngagementScope())
    monkeypatch.setattr(ScopeGuard, '_revision', 0)
    return policy_service


def test_remote_consoles_share_updates_and_refresh_their_edition(authority):
    first = RemoteSessionState(NS(edition='cyber'), authority.endpoint)
    second = RemoteSessionState(NS(edition='standard'), authority.endpoint)
    assert first.snapshot()['edition'] == first.shell.edition == 'standard'
    first.update({'edition': 'cyber'})
    first.update({'action': 'set', 'targets': ['192.0.2.1']})
    assert second.check('nmap 192.0.2.1')['allowed']
    assert second.shell.edition == 'cyber'
    second.update({'action': 'clear'})
    assert not first.check('nmap 192.0.2.1')['allowed']


def test_stale_remote_update_is_rejected_without_partial_mutation(authority):
    remote = RemoteSessionState(NS(edition='standard'), authority.endpoint)
    revision = remote.snapshot()['revision']
    authority.state.update({'action': 'add', 'targets': ['192.0.2.1']})
    before = authority.state.snapshot()
    with pytest.raises(ValueError, match='changed'):
        remote.update({'revision': revision, 'action': 'clear'})
    assert authority.state.snapshot() == before


def test_remote_mutation_is_sent_once_and_no_fallback_is_created(authority, monkeypatch):
    remote = RemoteSessionState(NS(edition='cyber'), authority.endpoint)
    exchange = Mock(side_effect=TimeoutError)
    monkeypatch.setattr(scope_client, '_exchange', exchange)
    with pytest.raises(PermissionError):
        remote.update({'edition': 'standard'})
    assert remote.shell.edition == 'cyber'
    assert exchange.call_count == 1


def test_separate_python_process_updates_the_same_authority(authority, tmp_path):
    script = 'from core.scope_client import session_request; session_request({"edition":"cyber"}); session_request({"action":"set","targets":["192.0.2.1"]})'
    # The standard runtime launcher keeps imports independent of the child cwd.
    root = str(Path(__file__).resolve().parents[1])
    result = subprocess.run([sys.executable, '-I', '-c', 'import sys;sys.path.insert(0,sys.argv[1]);exec(sys.argv[2])', root, script],
                            cwd=tmp_path, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    assert authority.state.snapshot()['edition'] == 'cyber'
    assert authority.state.check('nmap 192.0.2.1')['allowed']


def test_failed_listener_cannot_replace_existing_authority(authority):
    from core.ipc_server import NamedPipeServer
    second = NamedPipeServer(NS(), pipe_name=authority.endpoint if os.name == 'nt' else None,
        socket_path=Path(authority.endpoint) if os.name != 'nt' else None, local_authority=True)
    try:
        second.start()
        assert not second.wait_started()
        assert not second.owns_endpoint and scope_client._local_state is None
        assert scope_client.session_request()['edition'] == 'standard'
    finally:
        second.stop()


def test_listener_startup_exception_is_reported_and_unblocks_waiters(monkeypatch):
    from core.ipc_server import NamedPipeServer
    server = NamedPipeServer(NS())
    monkeypatch.setattr(server, '_listen_loop_windows' if os.name == 'nt' else '_listen_loop_unix',
                        Mock(side_effect=OSError('fixture failure')))
    try:
        server.start()
        assert not server.wait_started()
        assert server._start_error == 'fixture failure'
    finally:
        server.stop()


def test_console_refreshes_before_dispatch_and_uses_remote_scope(authority, app):
    app.session_state = RemoteSessionState(app, authority.endpoint)
    authority.state.update({'edition': 'cyber'})
    authority.state.update({'action': 'set', 'targets': ['192.0.2.1']})
    app.cyber_scope = Mock(validate_command_string=Mock(side_effect=AssertionError('stale local scope')))
    app._handle_shell_command('echo 192.0.2.1', 'fixture')
    assert app.edition == 'cyber'
    app.executor.execute.assert_called_once()
    authority.state.update({'action': 'clear'})
    app._handle_shell_command('echo 192.0.2.1', 'fixture')
    assert app.executor.execute.call_count == 1


@pytest.mark.parametrize('query', ['open browser', '/gh install', 'git push', 'rm -rf build', 'download example.test'])
def test_plan_mode_never_dispatches_convenience_handlers_or_processes(app, query):
    from intelligence.modes.plan_mode import PlanModeController
    app.plan_mode = PlanModeController()
    app.plan_mode.enter_plan_mode()
    app.translator = Mock(translate=Mock(return_value=NS(command='echo proposal', explanation='fixture')))
    app._handle_smart_open = Mock(side_effect=AssertionError('must not open'))
    app.process_input(query)
    app.executor.execute.assert_not_called()
    assert 'echo proposal' in app.plan_mode.get_current_plan()


def test_plan_mode_still_blocks_direct_execution_handler(app):
    from intelligence.modes.plan_mode import PlanModeController
    app.plan_mode = PlanModeController()
    app.plan_mode.enter_plan_mode()
    app._handle_shell_command('echo blocked', 'fixture')
    app.executor.execute.assert_not_called()


@pytest.mark.parametrize('background', [False, True])
def test_direct_executor_enforces_scope_before_any_process(authority, tmp_path, monkeypatch, background):
    from config import Config
    from core.executor import ShellExecutor
    authority.state.update({'edition': 'cyber'})
    executor = ShellExecutor(Config())
    executor._cwd = str(tmp_path)
    process = Mock(side_effect=AssertionError('process must not start'))
    monkeypatch.setattr(subprocess, 'Popen', process)
    try:
        result = executor.execute('echo 198.51.100.1' + (' &' if background else ''))
        assert result.exit_code != 0 and 'SCOPE' in result.stderr
        process.assert_not_called()
        assert not executor.list_jobs()
    finally:
        executor.shutdown()


def test_background_build_failure_is_a_result_and_cleans_script(tmp_path, monkeypatch):
    from config import Config
    from core.executor import ShellExecutor
    executor = ShellExecutor(Config())
    script = tmp_path / 'fixture.cmd'
    script.write_text('echo fixture')
    def fail(*args):
        executor._pending_temp_files.append(str(script))
        raise FileNotFoundError('missing shell')
    monkeypatch.setattr(executor, '_build_shell_command', fail)
    try:
        result = executor.execute('echo fixture &')
        assert result.exit_code != 0 and 'missing shell' in result.stderr
        assert not script.exists()
    finally:
        executor.shutdown()


@pytest.mark.skipif(os.name != 'nt', reason='CMD temporary scripts')
def test_background_multiline_script_survives_until_child_reads_it(tmp_path):
    from config import Config
    from core.executor import ShellExecutor
    executor = ShellExecutor(Config())
    executor._cwd = str(tmp_path)
    try:
        result = executor.execute('@echo off\nping -n 2 127.0.0.1 >nul\necho fixture>result.txt &', shell='cmd')
        assert result.exit_code == 0
        job = next(iter(executor._bg_jobs.values()))
        assert job.process.wait(timeout=10) == 0
        assert (tmp_path / 'result.txt').read_text().strip() == 'fixture'
    finally:
        executor.shutdown()


def test_retired_teammate_and_worker_queue_cannot_report_fake_completion(monkeypatch):
    from intelligence.tasks.task_manager import TaskManager
    from intelligence.tools.teammate_tool import TeammateTool
    process = Mock(side_effect=AssertionError('must not create worktrees'))
    monkeypatch.setattr(subprocess, 'run', process)
    async def run():
        assert not TeammateTool().can_use_tool(goal='test')
        assert [row['type'] async for row in TeammateTool().call(goal='test')] == ['error']
        queue = TaskManager()
        with pytest.raises(RuntimeError, match='unavailable'):
            await queue.create_task('test')
        assert await queue.list_tasks() == []
        assert await queue.get_task('missing') == {}
        assert not await queue.stop_task('missing')
    asyncio.run(run())
    process.assert_not_called()


@pytest.mark.parametrize('query', ['git clone example', 'commit all git changes', 'unsupported request'])
def test_coordinator_does_not_substitute_status_or_fake_fallback(query):
    from intelligence.coordinator import Coordinator
    coordinator = Coordinator.__new__(Coordinator)
    tool = Mock()
    coordinator._tools_registry = {'git_tool': tool}
    async def run(): return [event async for event in coordinator.route_request(query)]
    assert asyncio.run(run())[-1]['type'] == 'error'
    tool.call.assert_not_called()


@pytest.mark.parametrize('action', ['clone', 'commit', 'push', 'pull'])
def test_git_tool_enforces_confirmation_at_call_boundary(action):
    from operations.git_ops import GitTool
    git = Mock()
    tool = GitTool(git)
    async def run(): return [event async for event in tool.call(action=action, url='owner/repo', message='fixture')]
    assert asyncio.run(run())[-1]['type'] == 'error'
    assert not git.mock_calls


def test_git_tool_uses_injected_repository_instead_of_process_cwd():
    from operations.git_ops import GitTool
    git = Mock()
    git.status.return_value.summary.return_value = 'correct repository'
    async def run(): return [event async for event in GitTool(git).call(action='status')]
    assert asyncio.run(run())[-1]['data'] == 'correct repository'
    git.status.assert_called_once()


@pytest.mark.parametrize('review', ['', 'UNSAFE', 'maybe safe', 'SAFE with warnings', 'not SAFE'])
def test_swarm_requires_unambiguous_static_review_and_never_executes(review, monkeypatch):
    from intelligence.swarm import SwarmOrchestrator
    process = Mock(side_effect=AssertionError('must not run a trial'))
    monkeypatch.setattr(subprocess, 'run', process)
    llm = Mock(generate=Mock(side_effect=[NS(success=True, text='plan'), NS(success=True, text='echo fixture'),
                                         NS(success=True, text=review)]))
    result = SwarmOrchestrator(llm).route_task('say hello')
    assert not result.is_safe and not result.final_command
    process.assert_not_called()


def test_swarm_returns_proposal_without_trial_or_git_mutation(monkeypatch):
    from intelligence.swarm import SwarmOrchestrator
    process = Mock(side_effect=AssertionError('must not execute or apply worktrees'))
    monkeypatch.setattr(subprocess, 'run', process)
    llm = Mock(generate=Mock(side_effect=[NS(success=True, text='plan'), NS(success=True, text='```sh\necho fixture\n```'),
                                         NS(success=True, text='SAFE')]))
    result = SwarmOrchestrator(llm).route_task('say hello')
    assert not result.is_safe and not result.final_command
    llm.generate.assert_not_called()
    assert 'retired' in result.explanation
    process.assert_not_called()


@pytest.mark.parametrize('kind,value', [('command', 'echo safe'), ('url', 'https://example.test'),
    ('unconfined', 'program'), ('local_write', 'delete')])
def test_planning_state_is_enforced_by_shared_authority(authority, kind, value):
    authority.state.update({'planning': True})
    assert authority.state.snapshot()['planning']
    with pytest.raises(PermissionError, match='Plan mode'):
        scope_client.require_scope(kind, value)
    authority.state.update({'planning': False})
    assert scope_client.require_scope(kind, value)['allowed']


def test_remote_console_plan_commands_update_global_state(authority, app):
    from intelligence.modes.plan_mode import PlanModeController
    app.plan_mode = PlanModeController()
    app.session_state = RemoteSessionState(app, authority.endpoint)
    app._handle_slash_plan(['start', 'review'])
    assert authority.state.snapshot()['planning'] and app.plan_mode.is_active
    authority.state.update({'planning': False})
    app.session_state.snapshot()
    assert not app.plan_mode.is_active


def test_slash_tool_cannot_bypass_plan_mode(app):
    from intelligence.modes.plan_mode import PlanModeController
    app.plan_mode = PlanModeController()
    app.plan_mode.enter_plan_mode()
    app._handle_slash_backup = Mock(side_effect=AssertionError('must not restore'))
    assert app._handle_slash_command('/backup restore fixture')
    app._handle_slash_backup.assert_not_called()


def test_plan_mode_preserves_deletion_targets_and_still_allows_dry_run(authority, tmp_path):
    from operations.deleter import AssetDeleter
    target = tmp_path / 'keep.txt'
    target.write_text('preserve')
    authority.state.update({'planning': True})
    deleter = AssetDeleter(cwd=tmp_path)
    result = deleter.delete('keep.txt', force=True)
    assert not result.success and 'Plan mode' in result.error_message
    assert target.read_text() == 'preserve'
    assert deleter.delete('keep.txt', force=True, dry_run=True).success


@pytest.mark.parametrize('operation', ['clone', 'commit', 'push', 'pull', 'add'])
def test_git_transport_and_hook_operations_check_scope(authority, monkeypatch, operation):
    from operations.git_ops import GitOps
    authority.state.update({'edition': 'cyber'})
    process = Mock(side_effect=AssertionError('must not launch git'))
    monkeypatch.setattr(subprocess, 'run', process)
    with pytest.raises(PermissionError, match='Scope cannot verify'):
        GitOps()._run([operation])
    process.assert_not_called()


def test_remote_shell_cannot_ignore_scope(authority, tmp_path, monkeypatch):
    from core.mcp_server import MCPAuditLog
    from core.remote_executor import RemoteExecutor, RemoteTarget
    authority.state.update({'edition': 'cyber'})
    remote = RemoteExecutor(RemoteTarget.parse('localhost'), transport_argv=['fixture-ssh'])
    remote._audit = MCPAuditLog(tmp_path / 'remote.jsonl')
    process = Mock(side_effect=AssertionError('must not start SSH'))
    monkeypatch.setattr(subprocess, 'run', process)
    result = remote.execute('echo fixture', confirmed=True)
    assert not result.executed and 'Scope cannot verify' in result.error
    process.assert_not_called()


def test_retired_recon_rejects_even_with_scope(policy_service):
    from editions.cyber.recon.nmap_runner import NmapRunner
    from core.retired_cyber import RetiredCyberError
    with pytest.raises(RetiredCyberError):
        NmapRunner().scan('192.0.2.1', extra_flags='198.51.100.1')


def test_native_batch_and_deletion_follow_plan_mode(authority, tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    configured = os.environ.get('NEUROSHELL_TEST_HOST')
    host = Path(configured) if configured else root / 'build/Release/NeuroShell.exe'
    if not host.is_file() or (os.name != 'nt' and not configured):
        pytest.skip('Compiled native host required')
    monkeypatch.setenv('NEUROSHELL_ROOT', str(root))
    monkeypatch.setenv('NEUROSHELL_PYTHON', sys.executable)
    authority.state.update({'planning': True})
    target = tmp_path / 'keep.txt'
    target.write_text('preserve')
    for args in [('-c', 'echo fixture'), ('--feature', 'delete', '--force', 'keep.txt')]:
        result = subprocess.run([str(host), *args], cwd=tmp_path, capture_output=True, text=True, timeout=20)
        assert result.returncode != 0 and 'Plan mode' in result.stdout + result.stderr
    assert target.read_text() == 'preserve'
