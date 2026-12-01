"""Legacy Python plugin retirement must not affect explicit project/WASM commands."""
import inspect
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path
from unittest.mock import Mock

import pytest

from core.retired_python_plugins import RetiredPythonPluginError, is_retired_python_plugin_request

ROOT = Path(__file__).resolve().parents[1]
RETIRED = ['/plugins', '/plugin', '/plugins list', '/plugin load demo', '/plugins trust sha256:abc',
           '/plugins reload', '/plugins unknown', ' /PLUGINS\tload demo ', '/plugin "../../escape"']
LITERAL = ['plugins', 'plugin --help', 'python plugin.py', 'npm run plugins', 'neuroshell-plugin list',
           '/plugins.py', '/plugins/run', 'echo "/plugins load demo"', 'git status', 'run plugin.py']


@pytest.mark.parametrize('command', RETIRED)
def test_rejection_does_not_need_model_or_state(command):
    from core.retired_features import is_retired_request, retirement_message
    from intelligence.translator import Translator
    assert is_retired_request(command)
    assert 'Python plugins are retired' in retirement_message(command)
    result = Translator.__new__(Translator).translate(command)
    assert result.source == 'retired' and not result.command
    from main import NeuroShell
    app = NeuroShell.__new__(NeuroShell)
    app.ui, app.session_state, app.plugin_system = Mock(), Mock(), Mock()
    app._process_input(command, "fixture")
    assert 'Python plugins are retired' in app.ui.print_info.call_args.args[0]
    assert not app.session_state.mock_calls and not app.plugin_system.mock_calls
    assert app._handle_slash_command(command)
    assert 'Python plugins are retired' in app.ui.print_error.call_args.args[0]
    assert not app.session_state.mock_calls and not app.plugin_system.mock_calls


@pytest.mark.parametrize('command', LITERAL)
def test_only_owned_slash_commands_retire(command):
    assert not is_retired_python_plugin_request(command)


@pytest.mark.parametrize('method', ['__init__', 'discover', 'load', 'unload', 'reload', 'reload_stale',
    'load_all', 'register_hook', 'trigger_hook', 'execute_command', 'trust_plugin', 'untrust_plugin',
    'list_trusted_plugins', 'get_all_commands', 'list_plugins', '_load_trusted_plugins',
    '_save_trusted_plugins', '_plugin_sha256', '_is_trusted_plugin', '_can_register_hook'])
def test_compatibility_methods_refuse_without_work(method, tmp_path, monkeypatch):
    from extensions.plugin_system import PluginSystem
    def forbidden(*args, **kwargs):raise AssertionError('Retired Python plugin performed work')
    import socket
    monkeypatch.setattr(subprocess, 'Popen', forbidden)
    monkeypatch.setattr(socket, 'socket', forbidden)
    monkeypatch.setattr(Path, 'read_text', forbidden)
    monkeypatch.setattr(Path, 'write_text', forbidden)
    monkeypatch.setenv('NEUROSHELL_ALLOW_UNTRUSTED_PLUGINS', '1')
    obj = PluginSystem.__new__(PluginSystem)
    with pytest.raises(RetiredPythonPluginError, match='retired'):
        getattr(obj, method)('demo')


def test_startup_and_help_do_not_offer_python_plugin_loader():
    import extensions
    from main import NeuroShell
    assert 'PluginSystem' not in extensions.__all__
    assert not hasattr(extensions, 'PluginSystem')
    source = inspect.getsource(NeuroShell)
    assert 'PluginSystem()' not in source
    assert 'from extensions.plugin_system' not in source
    assert 'Hot-reloadable plugin' not in source
    app = NeuroShell.__new__(NeuroShell)
    app.ui, app.plugin_system = Mock(), Mock()
    app._handle_slash_plugins(['load', 'demo'])
    assert 'Python plugins are retired' in app.ui.print_error.call_args.args[0]
    assert not app.plugin_system.mock_calls


def test_fresh_import_and_legacy_trust_cannot_execute_user_plugin(tmp_path):
    store=tmp_path/'state';plugins=store/'plugins';plugins.mkdir(parents=True)
    marker=tmp_path/'executed'
    plugin=plugins/'demo.py';plugin.write_text(f'from pathlib import Path; Path({str(marker)!r}).touch()')
    trust=store/'trusted_plugins.json';trust.write_text(json.dumps(['demo']))
    before={p.name:p.read_bytes() for p in [plugin,trust]}
    code=f"""import sys,importlib.abc,socket,subprocess,threading
sys.path.insert(0,{str(ROOT)!r})
class Block(importlib.abc.MetaPathFinder):
 def find_spec(self,fullname,path=None,target=None):
  if fullname in ('config','observability','llm','core.executor'):raise AssertionError(fullname)
sys.meta_path.insert(0,Block())
def blocked(*a,**k):raise AssertionError('side effect')
socket.socket=subprocess.Popen=threading.Thread.start=blocked
from extensions.plugin_system import PluginSystem
from core.retired_python_plugins import RetiredPythonPluginError
try:PluginSystem()
except RetiredPythonPluginError:pass
else:raise AssertionError('loader restored')
"""
    result=subprocess.run([sys.executable,'-I','-S','-c',code],cwd=tmp_path,
        env={**os.environ,'NEUROSHELL_DATA_DIR':str(store),'NEUROSHELL_ALLOW_UNTRUSTED_PLUGINS':'1'},
        capture_output=True,text=True,timeout=5)
    assert result.returncode==0,result.stderr
    assert not marker.exists()
    assert before=={p.name:p.read_bytes() for p in [plugin,trust]}


@pytest.mark.parametrize('command', RETIRED)
def test_native_offline_cli_retirement(tmp_path, command):
    configured=os.environ.get('NEUROSHELL_TEST_HOST')
    host=Path(configured) if configured else ROOT/'build/Release/NeuroShell.exe'
    if not host.is_file() or (os.name!='nt' and not configured):pytest.skip('Compiled native host required')
    endpoint=rf'\\.\pipe\ns-plugin-{uuid.uuid4().hex}' if os.name=='nt' else f'/tmp/ns-plugin-{uuid.uuid4().hex}.sock'
    result=subprocess.run([str(host),'--slash',command],cwd=tmp_path,
        env={**os.environ,'NEUROSHELL_IPC_ENDPOINT':endpoint,'NEUROSHELL_PYTHON':str(tmp_path/'missing-python'),
             'NEUROSHELL_DATA_DIR':str(tmp_path/'state'),'HOME':str(tmp_path),'USERPROFILE':str(tmp_path)},
        text=True,capture_output=True,timeout=3)
    assert result.returncode==2 and 'Python plugins are retired' in result.stderr
    assert not (tmp_path/'state').exists()


def test_core_public_exports_remain_compatible():
    import core
    from core.context import ContextManager
    from core.executor import ShellExecutor
    from core.history import CommandRecord, HistoryStore
    from core.output_parser import OutputParser
    assert [getattr(core, name) for name in core.__all__] == [ShellExecutor, ContextManager, HistoryStore, CommandRecord, OutputParser]
    with pytest.raises(AttributeError):
        getattr(core, 'missing_export')
