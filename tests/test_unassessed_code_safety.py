"""Unknown program contents require informed approval, not a SAFE label."""
from unittest.mock import Mock

import pytest

from config import Config
from core.command_policy import CommandPlan, assess_command
from intelligence.safety import RiskLevel, SafetyChecker


@pytest.mark.parametrize('command', [
    'python cleanup.py', 'python3.12 cleanup.py', 'node maintenance.js', './cleanup.sh',
    '.\\cleanup.ps1', 'pwsh -File cleanup.ps1', 'cmd /c cleanup.cmd',
    'python -m local_module', 'python -c "print(1)"', 'bash -c "echo hello"',
    'source ./activate.sh', '. ./activate.sh', 'env MODE=dev python cleanup.py',
    'command python cleanup.py', '& "C:\\Program Files\\Python\\python.exe" cleanup.py',
    'npm test', 'npm run build', 'npx example', 'make', 'cmake --build build',
    'cmake -S . -B build', 'npm --prefix project test', 'yarn custom-task',
    'env -u NAME python cleanup.py', 'sudo -u root python cleanup.py',
    'uv run maintenance.py', 'poetry run python maintenance.py', 'python -v cleanup.py',
    'echo ready && python cleanup.py', 'echo ready | node maintenance.js',
])
def test_unassessed_code_requires_confirmation(command):
    checker = SafetyChecker(Config())
    checker._log_audit = Mock()
    result = checker.check(command)
    assert result.risk_level in {RiskLevel.CAUTION, RiskLevel.DANGER}
    assert result.needs_confirmation
    decision = assess_command(CommandPlan(command, '.', 'bash'), checker)
    assert decision.allowed and decision.needs_confirmation


@pytest.mark.parametrize('command', [
    'echo cleanup.py', 'ls', 'git status', 'python --version', 'node --version',
    'python -h', 'cmake --version', 'npm --version', 'cat notes.txt',
])
def test_read_only_commands_remain_fast_and_unprompted(command):
    result = SafetyChecker(Config()).check(command)
    assert result.risk_level == RiskLevel.SAFE
    assert not result.needs_confirmation


def test_exact_development_preapproval_is_preserved():
    checker = SafetyChecker(Config())
    checker._log_audit = Mock()
    checker._whitelist.add('python cleanup.py')
    assert not checker.check('python cleanup.py').needs_confirmation
    assert checker.check('python other.py').needs_confirmation
