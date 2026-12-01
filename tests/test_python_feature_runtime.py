"""Python-generated feature commands execute in the selected real shell."""
import json
import os
import shutil
import subprocess
import sys

import pytest

from core.python_runtime import module_arguments, module_command


SHELLS = ['powershell', 'cmd'] if os.name == 'nt' else ['sh', 'bash']


@pytest.mark.parametrize('shell', SHELLS)
def test_python_module_runtime_is_independent_of_caller(tmp_path, shell):
    executable = shutil.which(shell)
    if not executable:
        pytest.skip('shell is not installed')
    hostile = tmp_path / 'core'
    hostile.mkdir()
    (hostile / '__init__.py').write_text("raise RuntimeError('untrusted caller module')")
    command = module_command('core.native_commands', ['json', '-'], shell)
    from core.executor import ShellExecutor
    executor = ShellExecutor.__new__(ShellExecutor)
    executor._system = 'Windows' if os.name == 'nt' else 'Linux'
    args, _ = executor._build_shell_command(command, shell)
    result = subprocess.run(args, cwd=tmp_path, input='{"fixture": "café"}',
                            env={**os.environ, 'PYTHONPATH': str(tmp_path)},
                            capture_output=True, text=True, encoding='utf-8', timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout) == {'fixture': 'café'}
    assert module_arguments('core.native_commands', ['list'])[0] == sys.executable


@pytest.mark.parametrize('shell', [name for name in SHELLS if name != 'cmd'])
def test_python_feature_keeps_literal_whitespace_and_shell_expressions(tmp_path, shell):
    executable = shutil.which(shell)
    if not executable:
        pytest.skip('shell is not installed')
    filename = "Quarter  Two's;$(literal).json"
    (tmp_path / filename).write_text('{"literal": true}')
    command = module_command('core.native_commands', ['json', filename], shell)
    args = [executable, '-NoProfile', '-NonInteractive', '-Command', command] if shell == 'powershell' else [executable, '-c', command]
    result = subprocess.run(args, cwd=tmp_path, capture_output=True, text=True, encoding='utf-8', timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout) == {'literal': True}


def test_cmd_rejects_unrepresentable_python_feature_arguments():
    with pytest.raises(ValueError):
        module_command('core.native_commands', ['read', '%PATH%.md'], 'cmd')


def test_installed_module_arguments_do_not_add_source_directory(tmp_path, monkeypatch):
    import core.python_runtime as runtime
    monkeypatch.setattr(runtime, '__file__', str(tmp_path / 'site-packages' / 'core' / 'python_runtime.py'))
    assert runtime.module_arguments('core.native_commands', ['list']) == [sys.executable, '-I', '-X', 'utf8', '-m', 'core.native_commands', 'list']
