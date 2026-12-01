"""Real disposable child processes verify output, cancellation and job cleanup."""
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from config import Config
from core.command_policy import ApprovalStore, CommandPlan, assess_command
from core.executor import ExecutionStatus, ShellExecutor
from intelligence.safety import SafetyChecker


@pytest.fixture
def runner(tmp_path, monkeypatch):
    executor = ShellExecutor(Config())
    executor._cwd = str(tmp_path)
    script = tmp_path / 'child.py'
    monkeypatch.setattr(executor, '_build_shell_command', lambda *args: ([sys.executable, '-I', '-X', 'utf8', str(script)], sys.executable))
    def run(source, **kwargs):
        script.write_text(source, encoding='utf-8')
        return executor.execute('fixture-child', **kwargs)
    try:
        yield executor, run
    finally:
        executor.cancel()
        executor.shutdown()


def test_binary_safe_unicode_input_and_separate_output_streams(runner):
    executor, run = runner
    result = run('import sys\nprint(sys.stdin.read())\nprint("fixture error", file=sys.stderr)\nsys.exit(7)',
                 stdin_data='café\nline two')
    assert result.exit_code == 7 and result.status is ExecutionStatus.FAILED
    assert 'café\nline two' in result.stdout and 'fixture error' in result.stderr
    assert not result.success and result.has_error
    assert executor._active_process is None


def test_explicit_empty_stdin_is_a_pipe_closed_at_eof(runner, monkeypatch):
    _, run = runner
    original = subprocess.Popen
    calls = []
    def create(*args, **kwargs):
        calls.append(kwargs['stdin'])
        return original(*args, **kwargs)
    monkeypatch.setattr(subprocess, 'Popen', create)
    result = run('import sys\nprint("eof=" + repr(sys.stdin.read()))', stdin_data='', timeout=5)
    assert result.success and "eof=''" in result.stdout
    assert calls == [subprocess.PIPE]


def test_output_limit_bounds_unicode_and_reports_truncation(runner):
    executor, run = runner
    executor.MAX_OUTPUT_BUFFER = 257
    result = run('import sys\nprint("é" * 10000)\nprint("error" * 10000, file=sys.stderr)')
    assert result.success
    assert len(result.stdout.encode('utf-8')) <= 257
    assert 'output truncated' in result.stderr
    assert '\ufffd' not in result.stdout


@pytest.mark.parametrize('cancel_method', ['event', 'executor'])
def test_cancel_stops_child_and_preserves_output_already_received(runner, cancel_method):
    executor, run = runner
    stop = threading.Event()
    seen = []
    def output(line):
        seen.append(line)
        (stop.set if cancel_method == 'event' else executor.cancel)()
    result = run('import time\nprint("started", flush=True)\ntime.sleep(30)',
                 stream_callback=output, cancellation_event=stop, timeout=5)
    assert seen == ['started']
    assert result.was_cancelled and result.status is ExecutionStatus.CANCELLED
    assert 'started' in result.stdout and not result.success
    assert executor._active_process is None


def test_timeout_stops_child_and_preserves_early_diagnostics(runner):
    _, run = runner
    result = run('import sys,time\nprint("started",flush=True)\nprint("waiting",file=sys.stderr,flush=True)\ntime.sleep(30)', timeout=1)
    assert result.was_timeout and result.status is ExecutionStatus.TIMEOUT
    assert 'started' in result.stdout and 'waiting' in result.stderr
    assert not result.success


def test_callback_failure_stops_child_and_becomes_a_failed_result(runner):
    executor, run = runner
    result = run('import time\nprint("started",flush=True)\ntime.sleep(30)',
                 stream_callback=Mock(side_effect=RuntimeError('renderer failed')), timeout=5)
    assert result.status is ExecutionStatus.FAILED and 'renderer failed' in result.stderr
    assert executor._active_process is None


@pytest.mark.parametrize('failure,code', [(FileNotFoundError('missing'), 127),
    (PermissionError('denied'), 126), (OSError('resource unavailable'), 1)])
def test_launch_failure_is_structured_and_does_not_leave_active_process(runner, monkeypatch, failure, code):
    executor, run = runner
    monkeypatch.setattr(subprocess, 'Popen', Mock(side_effect=failure))
    result = run('print("never")')
    assert result.exit_code == code and not result.success
    assert result.status is ExecutionStatus.FAILED and executor._active_process is None


def test_background_output_is_retained_then_job_handles_are_closed(runner):
    executor, run = runner
    script = Path(executor.cwd) / 'child.py'
    script.write_text('print("job output",flush=True)')
    result = executor.execute('fixture-child &')
    assert result.status is ExecutionStatus.BACKGROUND
    job = next(iter(executor._bg_jobs.values()))
    job.process.wait(timeout=5)
    deadline = time.monotonic() + 3
    while 'job output' not in (executor.get_job_output(job.job_id) or '') and time.monotonic() < deadline:
        time.sleep(.01)
    assert 'job output' in executor.get_job_output(job.job_id)
    assert executor.list_jobs()[0]['exit_code'] == 0
    assert not executor.kill_job(job.job_id)
    job.start_time -= executor._JOB_RETAIN_S + 1
    assert executor.list_jobs() == []
    assert executor.get_job_output(job.job_id) is None
    assert job.process.stdout.closed and job.process.stderr.closed


@pytest.mark.parametrize('command', ['', '\x00', None, 42])
def test_invalid_command_plan_fails_closed_without_assessment(command):
    safety = Mock(side_effect=AssertionError('must not assess invalid input'))
    decision = assess_command(CommandPlan(command, '.', 'bash'), safety)
    assert not decision.allowed and not decision.needs_confirmation
    assert not safety.mock_calls


@pytest.mark.parametrize('confidence', [float('nan'), float('inf'), -1, 1.1, None, '0.95', True])
def test_invalid_confidence_cannot_authorize_execution(confidence):
    decision = assess_command(CommandPlan('echo ready', '.', 'bash', confidence=confidence), SafetyChecker(Config()))
    assert not decision.allowed


def test_extremely_large_confidence_is_rejected_without_raising():
    decision = assess_command(CommandPlan('echo ready', '.', 'bash', confidence=10 ** 1000), SafetyChecker(Config()))
    assert not decision.allowed


@pytest.mark.parametrize('confirmation', [None, '', 0, 'false', [], True])
def test_safety_decision_requires_a_boolean_confirmation_flag(confirmation):
    safety = NS(check=lambda _: NS(risk_level='SAFE', needs_confirmation=confirmation, reason='fixture'))
    decision = assess_command(CommandPlan('echo ready', '.', 'bash'), safety)
    if confirmation is True:
        assert decision.allowed and decision.needs_confirmation
    else:
        assert not decision.allowed


@pytest.mark.parametrize('allowed', ['false', 1, None])
def test_malformed_role_policy_cannot_authorize_execution(allowed):
    policy = NS(evaluate=lambda _: NS(allowed=allowed, reason='fixture', requires_confirmation=False))
    decision = assess_command(CommandPlan('echo ready', '.', 'bash'), SafetyChecker(Config()), policy)
    assert not decision.allowed


def test_policy_denial_precedes_safety_and_does_not_issue_approval():
    safety = Mock()
    policy = NS(evaluate=lambda _: NS(allowed=False, reason='role denied', requires_confirmation=False))
    result = assess_command(CommandPlan('echo ready', '.', 'bash'), safety, policy)
    assert not result.allowed and result.reason == 'role denied'
    safety.check.assert_not_called()


def test_approval_capacity_expiry_and_wrong_context_are_one_use(tmp_path, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr('core.command_policy.time.monotonic', lambda: clock[0])
    store = ApprovalStore(ttl=5, capacity=1)
    plan = CommandPlan('echo ready', str(tmp_path), 'bash')
    ticket = store.issue(plan)
    with pytest.raises(ValueError, match='pending'):
        store.issue(plan)
    assert store.consume(ticket, str(tmp_path), 'powershell') is None
    assert store.consume(ticket, str(tmp_path), 'bash') is None
    expired = store.issue(plan)
    clock[0] = 105
    assert store.consume(expired, str(tmp_path), 'bash') is None
    fresh = store.issue(plan)
    assert store.consume(fresh, str(tmp_path / '.'), 'bash') == plan
    assert store.consume(fresh, str(tmp_path), 'bash') is None
