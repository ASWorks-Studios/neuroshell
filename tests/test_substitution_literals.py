import pytest

from config import Config
from core.executor import ShellExecutor


@pytest.mark.parametrize('shell', ['powershell', 'pwsh', 'bash', 'zsh', 'sh'])
@pytest.mark.parametrize('command,blocked', [
    ("echo '$(literal)'", False),
    ("echo '`literal`'", False),
    ('echo "$(whoami)"', True),
    ("echo 'literal'; echo $(whoami)", True),
    ('echo "\'$(whoami)\'"', True),
    ("echo 'unterminated $(whoami)", True),
    ("echo 'nul\x00literal'", True),
])
def test_guard_distinguishes_literals_from_evaluated_substitutions(shell, command, blocked):
    assert bool(ShellExecutor(Config())._check_injection(command, shell=shell)) is blocked


def test_cmd_single_quotes_are_not_assumed_to_quote():
    assert ShellExecutor(Config())._check_injection("echo '$(whoami)'", shell='cmd')


def test_powershell_doubled_apostrophe_remains_literal():
    assert ShellExecutor(Config())._check_injection("Write-Output 'O''Brien $(literal)'", shell='powershell') is None


def test_bash_escaped_apostrophe_does_not_open_literal():
    assert ShellExecutor(Config())._check_injection("echo \\'$(whoami)", shell='bash')
