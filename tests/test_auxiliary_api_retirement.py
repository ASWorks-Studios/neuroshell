"""The retired duplicate HTTP API cannot bind a port or invoke translation."""
import os
import socket
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from core.retired_auxiliary import RetiredAuxiliaryAPIError, is_retired_api_request

ROOT = Path(__file__).resolve().parents[1]
RETIRED = ['/api', '/api start', '/API status', 'api start', 'start api', 'api stop',
           'stop api', 'api status', 'api restart', 'restart api', ' API\tSTART --port 9999 ']
LITERAL = ['api-key', '/api-key', 'api.py', 'api start.sh', 'start api.py', 'start api-client',
           'curl http://127.0.0.1:9876', 'python api.py', 'npm run api', 'git status',
           'echo "api start"', 'sync export', '/api/v1', 'uvicorn api:app', '/api-client start']


@pytest.mark.parametrize('command', RETIRED)
def test_retirement_matches_only_owned_commands(command):
    from core.retired_features import is_retired_request, retirement_message
    assert is_retired_api_request(command)
    assert is_retired_request(command)
    assert 'auxiliary HTTP API is retired' in retirement_message(command)


@pytest.mark.parametrize('command', LITERAL)
def test_ordinary_tools_and_api_projects_remain_available(command):
    assert not is_retired_api_request(command)


@pytest.mark.parametrize('method', ['construct', 'start'])
def test_api_tombstone_never_binds_or_touches_translator(monkeypatch, method):
    from extensions.platform_features import NeuroShellAPI
    def forbidden(*args, **kwargs):
        raise AssertionError('retired API performed work')
    monkeypatch.setattr(socket, 'socket', forbidden)
    monkeypatch.setattr(threading.Thread, 'start', forbidden)
    translator = Mock()
    with pytest.raises(RetiredAuxiliaryAPIError, match='retired'):
        if method == 'construct':
            NeuroShellAPI(translator=translator, host='0.0.0.0', port=9876)
        else:
            service = object.__new__(NeuroShellAPI)
            service.translator = translator
            service.host, service.port = '0.0.0.0', 9876
            getattr(service, method)()
    assert not translator.mock_calls
    assert 'curl' not in NeuroShellAPI.usage_hint()


@pytest.mark.parametrize('command', RETIRED)
def test_application_rejects_before_policy_models_or_injected_server(command):
    from main import NeuroShell
    ui, state, planner, server, translator, executor = [Mock() for _ in range(6)]
    app = SimpleNamespace(ui=ui, session_state=state, plan_mode=planner,
                          ext_api=server, translator=translator, executor=executor)
    NeuroShell._process_input(app, command, 'fixture')
    assert 'retired' in ui.print_info.call_args.args[0]
    assert not any(x.mock_calls for x in (state, planner, server, translator, executor))


@pytest.mark.parametrize('command', RETIRED)
def test_direct_translator_rejects_before_model_or_context(command):
    from intelligence.translator import Translator
    translator = object.__new__(Translator)
    translator.llm = Mock()
    result = translator.translate(command)
    assert not result.command and result.source == 'retired'
    translator.llm.generate.assert_not_called()


def test_package_export_and_boot_no_longer_expose_auxiliary_api():
    import extensions
    assert 'NeuroShellAPI' not in extensions.__all__
    assert not hasattr(extensions, 'NeuroShellAPI')
    source = (ROOT/'main.py').read_text(encoding='utf-8')
    assert 'NeuroShellAPI' not in source and 'API running on' not in source
    source = (ROOT/'extensions/platform_features.py').read_text(encoding='utf-8')
    assert 'HTTPServer' not in source and 'serve_forever' not in source


@pytest.mark.parametrize('command', ['/api', '/api start', '/api status', '/api restart'])
def test_slash_retires_before_session_or_service_access(command):
    from main import NeuroShell
    shell = NeuroShell.__new__(NeuroShell)
    shell.ui, shell.ext_api, shell.session_state = Mock(), Mock(), Mock()
    assert shell._handle_slash_command(command)
    assert 'retired' in shell.ui.print_error.call_args.args[0]
    assert not shell.ext_api.mock_calls and not shell.session_state.mock_calls


@pytest.mark.parametrize('command', RETIRED)
def test_native_cli_retirement_needs_no_daemon(tmp_path, command):
    configured = os.environ.get('NEUROSHELL_TEST_HOST')
    host = Path(configured) if configured else ROOT/'build/Release/NeuroShell.exe'
    if not host.is_file() or (os.name != 'nt' and not configured):
        pytest.skip('Set NEUROSHELL_TEST_HOST to compiled native host')
    import uuid
    endpoint = (rf'\\.\pipe\ns-retired-api-{uuid.uuid4().hex}' if os.name == 'nt'
                else f'/tmp/ns-retired-api-{uuid.uuid4().hex}.sock')
    env = {**os.environ, 'NEUROSHELL_IPC_ENDPOINT': endpoint,
           'NEUROSHELL_PYTHON': str(tmp_path/'no-python'), 'NEUROSHELL_DATA_DIR': str(tmp_path/'state'),
           'HOME': str(tmp_path), 'USERPROFILE': str(tmp_path)}
    result = subprocess.run([str(host), '--slash', command], env=env, cwd=tmp_path,
                            text=True, capture_output=True, timeout=3)
    assert result.returncode == 2
    assert 'auxiliary HTTP API is retired' in result.stderr
    assert not (tmp_path/'state').exists()
