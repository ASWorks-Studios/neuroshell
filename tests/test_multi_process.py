"""Verify NeuroShell background jobs with a barrier, independent of CPU speed."""
import os
import sys
import time
import uuid
from pathlib import Path

import psutil
import pytest

from config import Config
from core.executor import ExecutionStatus, ShellExecutor
from core.shell_syntax import quote_argument


@pytest.fixture
def executor(tmp_path):
    instance = ShellExecutor(Config())
    instance._cwd = str(tmp_path)
    try:
        yield instance
    finally:
        instance.shutdown()


def launch(executor, script):
    shell = 'powershell' if os.name == 'nt' else 'bash'
    program = Path(executor.cwd) / f'job-{uuid.uuid4().hex}.py'
    program.write_text(script, encoding='utf-8')
    command = ' '.join(quote_argument(value, shell) for value in [sys.executable, str(program)])
    if shell == 'powershell':
        command = '& ' + command
    result = executor.execute(command + ' &', shell=shell)
    assert result.status == ExecutionStatus.BACKGROUND, result.stderr
    return executor.list_jobs()[-1]['job_id']


def wait_until(condition):
    deadline = time.monotonic() + 20
    while not condition():
        if time.monotonic() >= deadline:
            pytest.fail('Background job did not reach the expected state')
        time.sleep(.02)


def test_concurrent_subprocesses_execution(executor, tmp_path):
    ids = []
    for index in range(3):
        script = (f'from pathlib import Path\nimport time\nPath("ready{index}").touch()\n'
                  'while not Path("release").exists(): time.sleep(.02)\n'
                  f'print("Task {index} complete",flush=True)\n')
        ids.append(launch(executor, script))
    wait_until(lambda: all((tmp_path / f'ready{index}').exists() for index in range(3)))
    assert all(job['running'] for job in executor.list_jobs())
    (tmp_path / 'release').touch()
    wait_until(lambda: all(not job['running'] for job in executor.list_jobs()))
    wait_until(lambda: all(f'Task {index} complete' in (executor.get_job_output(job_id) or '')
                           for index, job_id in enumerate(ids)))
    assert all(job['exit_code'] == 0 for job in executor.list_jobs())


def test_process_tree_termination(executor, tmp_path):
    job_id = launch(executor, 'from pathlib import Path; import os,time; Path("child.pid").write_text(str(os.getpid())); time.sleep(60)')
    marker = tmp_path / 'child.pid'
    wait_until(lambda: marker.exists() and bool(marker.read_text()))
    child_pid = int(marker.read_text())
    assert executor.kill_job(job_id)
    def stopped():
        try:
            child = psutil.Process(child_pid)
            return not child.is_running() or child.status() == psutil.STATUS_ZOMBIE
        except psutil.NoSuchProcess:
            return True
    wait_until(stopped)
    assert not executor.list_jobs()[0]['running']
