"""Legacy project agents cannot bypass the local-first execution boundary."""
import asyncio
import importlib
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('method', ['construct', 'plan', 'execute', 'format_plan'])
def test_legacy_agent_never_invokes_dependencies(method):
    from extensions.agent_mode import AgentPlan, AgentStep, AutonomousAgent, RetiredAgentError
    executor, recovery, callback = Mock(), Mock(), Mock()
    if method == 'construct':
        def operation():
            return AutonomousAgent(executor=executor, recovery=recovery)
    else:
        # Old deserialized instances must not retain an executable path either.
        agent = object.__new__(AutonomousAgent)
        agent.executor, agent.recovery = executor, recovery
        agent._plans = []
        plan = AgentPlan('legacy', [AgentStep('unsafe', 'echo must-not-run')])
        operation = (lambda: agent.plan('set up a react app named fixture')) if method == 'plan' else (
            lambda: agent.execute(plan, on_step=callback)) if method == 'execute' else lambda: agent.format_plan(plan)
    with pytest.raises(RetiredAgentError, match='retired'):
        operation()
    assert not executor.mock_calls and not recovery.mock_calls and not callback.mock_calls
    assert not hasattr(AutonomousAgent, 'TASK_TEMPLATES')


@pytest.mark.parametrize('action', ['create', 'list', 'status', 'stop', None, 'unknown'])
def test_retired_worker_tool_never_touches_even_supplied_manager(action):
    from intelligence.tools.task_tools import TaskSystemTool
    manager = Mock()
    tool = TaskSystemTool(manager)
    async def collect():
        return [event async for event in tool.call(action=action, goal='run arbitrary work', task_id='old')]
    events = asyncio.run(collect())
    assert len(events) == 1 and events[0]['type'] == 'error'
    assert 'retired' in events[0]['message']
    assert not tool.can_use_tool(action=action)
    assert not manager.mock_calls
    assert 'Dispatch' not in tool.description
    assert tool.input_schema['additionalProperties'] is False


def test_extension_import_is_lazy_and_does_not_advertise_agent(tmp_path):
    code = '''
import json, sys
import extensions
initial = sorted(n for n in sys.modules if n.startswith('extensions.'))
assert 'AutonomousAgent' not in extensions.__all__
assert 'AutonomousAgent' not in dir(extensions)
try:
    extensions.AutonomousAgent
except AttributeError:
    pass
else:
    raise AssertionError('retired public export survived')
from extensions import SmartErrorRecovery
assert SmartErrorRecovery is extensions.SmartErrorRecovery
assert 'extensions.agent_mode' not in sys.modules
assert 'extensions.platform_features' not in sys.modules
print(json.dumps(initial))
'''
    env = {**os.environ, 'NEUROSHELL_DATA_DIR': str(tmp_path), 'HOME': str(tmp_path), 'USERPROFILE': str(tmp_path)}
    result = subprocess.run([sys.executable, '-c', code], cwd=ROOT, env=env,
                            capture_output=True, text=True, timeout=8)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == []


def test_remaining_public_exports_resolve_lazily():
    import extensions
    for name, module in extensions._EXPORTS.items():
        assert getattr(extensions, name) is getattr(importlib.import_module(module[0]), module[1])


@pytest.mark.parametrize('windows,command,error,exit_code,expected', [
    (False, 'python app.py', "ModuleNotFoundError: No module named 'pytest'", 1, 'pip install pytest'),
    (True, 'missing', "'missing' is not recognized as an internal or external command", 1, 'where missing 2>nul || echo "missing not found in PATH"'),
    (True, 'bad', "'foo; calc' is not recognized as an internal or external command", 1, None),
    (False, 'echo ok', '', 0, None),
    (False, 'unknown', 'unrecognized fixture failure', 1, None),
])
def test_local_recovery_survives_without_execution(windows, command, error, exit_code, expected, monkeypatch):
    from extensions.agent_mode import SmartErrorRecovery as CompatibilityRecovery
    from extensions.error_recovery import SmartErrorRecovery
    assert SmartErrorRecovery is CompatibilityRecovery
    def forbidden(*args, **kwargs):
        raise AssertionError('diagnosis must not execute a command')
    monkeypatch.setattr(subprocess, 'Popen', forbidden)
    monkeypatch.setattr(os, 'system', forbidden)
    recovery = SmartErrorRecovery(windows)
    assert recovery.diagnose(command, error, exit_code) == expected
    assert recovery.get_recovery_stats()['total_recoveries'] == (1 if expected else 0)


def test_application_boot_imports_recovery_not_retired_agent():
    source = (ROOT / 'main.py').read_text(encoding='utf-8')
    assert 'from extensions.agent_mode import' not in source
    assert 'from extensions.error_recovery import SmartErrorRecovery' in source


def test_voice_facade_never_imports_recognition_or_uses_injected_engine(monkeypatch):
    import builtins

    from extensions.platform_features import VoiceCommandEngine
    original = builtins.__import__
    def guarded(name, *args, **kwargs):
        if name.startswith(('speech_recognition', 'pyaudio', 'whisper')):
            raise AssertionError('retired voice engine imported')
        return original(name, *args, **kwargs)
    monkeypatch.setattr(builtins, '__import__', guarded)
    engine = VoiceCommandEngine()
    spy = Mock()
    engine._recognizer = engine._microphone = spy
    engine._available = True  # Legacy instance state must not restore a route.
    engine._init_engine()
    assert engine.available is False
    assert engine.listen() is None and engine.listen_with_whisper() is None
    assert 'retired' in engine.install_hint()
    assert not spy.mock_calls


def test_voice_handler_never_uses_legacy_engine():
    from types import SimpleNamespace

    from main import NeuroShell
    ui, engine = Mock(), Mock()
    app = SimpleNamespace(ui=ui, ext_voice=engine)
    NeuroShell._handle_slash_voice(app, ['listen'])
    assert 'retired' in ui.print_info.call_args.args[0]
    assert not engine.mock_calls


def test_voice_is_not_advertised_or_initialized():
    import extensions
    assert 'VoiceCommandEngine' not in extensions.__all__
    source = (ROOT / 'main.py').read_text(encoding='utf-8')
    assert 'VoiceCommandEngine' not in source
    assert '/voice [listen|toggle]' not in source
    platform_source = (ROOT / 'extensions/platform_features.py').read_text(encoding='utf-8')
    assert 'recognize_google' not in platform_source and 'speech_recognition' not in platform_source
