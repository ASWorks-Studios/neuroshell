"""Isolated decision/argv units; no shell, network or scope service exercised."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from core.command_policy import CommandPlan, assess_command
from core.remote_executor import RemoteExecutor, RemoteTarget
from intelligence.safety import RiskLevel, SafetyChecker


def checker():
    return SafetyChecker(SimpleNamespace(policy_profile="dev", user_role="developer",
                                        enabled=True, confirm_destructive=True))


@pytest.mark.parametrize("command", [
    "echo ready & python task.py", "echo ready & node task.js",
    "echo $(python task.py)", "echo `python task.py`", "echo <(python task.py)",
    "& $runner task.py", "eval 'echo hello'", "exec python task.py",
    "time python task.py", "nice -n 3 python task.py", "xargs python task.py",
    "timeout 2 python task.py", "python", "bash", "powershell",
    "%RUNNER% task.py", "!RUNNER! task.py", "(python task.py)",
    "if true; then python task.py; fi", "for x in one; do python task.py; done",
])
def test_hidden_code_requires_review(command):
    result = assess_command(CommandPlan(command, ".", "bash"), checker())
    assert result.allowed and result.needs_confirmation


@pytest.mark.parametrize("command", ["python --version", "echo ready", "git status", "ls"])
def test_literal_readonly_commands_remain_available(command):
    result = assess_command(CommandPlan(command, ".", "bash"), checker())
    assert result.allowed and not result.needs_confirmation


@pytest.mark.parametrize("changes", [
    {"is_destructive": "false"}, {"is_destructive": None},
    {"cwd": None}, {"cwd": ""}, {"shell": ""}, {"source": None},
])
def test_invalid_plan_metadata_fails_closed(changes):
    fields = {"command": "echo ready", "cwd": ".", "shell": "bash", **changes}
    assert not assess_command(CommandPlan(**fields), checker()).allowed


def test_non_plan_fails_closed():
    assert not assess_command(None, checker()).allowed


@pytest.mark.parametrize("fault", ["allowed_string", "confirm_string", "risk_unknown", "raises"])
def test_remote_gate_rejects_invalid_assessors(fault):
    safety = Mock()
    safety.check.return_value = SimpleNamespace(
        risk_level=RiskLevel.SAFE, reason="test", needs_confirmation=False)
    policy = Mock()
    policy.evaluate.return_value = SimpleNamespace(
        allowed=True, reason="test", requires_confirmation=False)
    if fault == "allowed_string":
        policy.evaluate.return_value.allowed = "false"
    elif fault == "confirm_string":
        safety.check.return_value.needs_confirmation = "false"
    elif fault == "risk_unknown":
        safety.check.return_value.risk_level = "UNKNOWN"
    else:
        safety.check.side_effect = RuntimeError("offline")
    ex = RemoteExecutor(RemoteTarget("localhost"), safety=safety, policy=policy)
    assert not ex.gate("echo ready").allowed


@pytest.mark.parametrize("confirmation", ["false", "true", 1, None])
def test_remote_confirmation_is_strict_boolean(confirmation, monkeypatch):
    ex = RemoteExecutor(RemoteTarget("localhost"))
    ex.gate = Mock(side_effect=AssertionError("must reject before assessment"))
    run = Mock(side_effect=AssertionError("must never launch"))
    monkeypatch.setattr("core.remote_executor.subprocess.run", run)
    result = ex.execute("echo ready", confirmed=confirmation)
    assert not result.executed
    assert "invalid command or confirmation" in result.error
    ex.gate.assert_not_called()
    run.assert_not_called()


@pytest.mark.parametrize("target", [
    {"host": "-oProxyCommand=anything"}, {"host": "host", "user": "-o"},
    {"host": "host\nsecond"}, {"host": "host", "port": True},
    {"host": "host", "port": -1}, {"host": "host", "port": 65536},
    {"host": "host", "port": "22"},
])
def test_direct_remote_target_construction_cannot_inject_options(target):
    with pytest.raises(ValueError):
        RemoteTarget(**target)


@pytest.mark.parametrize("spec", ["deploy@example.com:22", "localhost", "[::1]:22"])
def test_valid_remote_targets_still_parse(spec):
    assert RemoteTarget.parse(spec).host


@pytest.mark.parametrize("command", ["export TEST=value", "cd ..", "echo ready &"])
def test_denied_scope_precedes_builtins_and_background(command, monkeypatch):
    from core.executor import ShellExecutor
    executor = ShellExecutor(SimpleNamespace(default_shell="bash"))
    builtin = Mock()
    background = Mock()
    monkeypatch.setattr(executor, "_handle_builtin", builtin)
    monkeypatch.setattr(executor, "_launch_background", background)
    scope = Mock(side_effect=PermissionError("Scope denied"))
    monkeypatch.setattr("core.scope_client.require_scope", scope)
    result = executor.execute(command)
    assert result.exit_code == 126
    scope.assert_called_once_with("command", command)
    builtin.assert_not_called()
    background.assert_not_called()


def test_rendered_command_is_scope_checked_before_spawn(monkeypatch):
    from core.executor import ShellExecutor
    executor = ShellExecutor(SimpleNamespace(default_shell="powershell"))
    scope = Mock(side_effect=[{}, PermissionError("Wrapper denied")])
    monkeypatch.setattr("core.scope_client.require_scope", scope)
    monkeypatch.setattr(executor, "_preprocess_command", lambda *args: "cmd /d /c echo ready")
    spawn = Mock(side_effect=AssertionError("No process permitted"))
    monkeypatch.setattr("core.executor.subprocess.Popen", spawn)
    result = executor.execute("echo ready")
    assert result.exit_code == 126
    assert scope.call_args_list[-1].args == ("command", "cmd /d /c echo ready")
    spawn.assert_not_called()


@pytest.mark.parametrize("script", [
    'Write-Output "quoted"', "Write-Output 'café & literal | text'",
    'netstat | Select-String "literal"',
])
def test_cmd_powershell_wrapper_preserves_exact_script(script):
    import base64

    from core.executor import ShellExecutor
    executor = ShellExecutor(SimpleNamespace(default_shell="cmd"))
    executor._system = "Windows"
    wrapped = executor._preprocess_command(script, "cmd")
    assert wrapped.startswith("powershell -NoProfile -EncodedCommand ")
    assert base64.b64decode(wrapped.rsplit(" ", 1)[1]).decode("utf-16-le") == script
