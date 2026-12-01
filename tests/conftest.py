"""
conftest.py — Shared pytest fixtures for NeuroShell test suite.
"""
import os
import sys

import pytest

# Ensure the neuroshell package root is on the path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture(scope='session')
def _policy_service():
    """A real, test-owned IPC authority; tests must never use operator scope."""
    import tempfile
    import time
    import uuid
    from pathlib import Path
    from types import SimpleNamespace

    from core.ipc_server import NamedPipeServer
    from core.scope_client import check_scope
    from core.session_state import SessionState
    endpoint = (r'\\.\pipe\ns-policy-' + uuid.uuid4().hex if os.name == 'nt' else
                str(Path(tempfile.gettempdir()) / ('ns-policy-' + uuid.uuid4().hex + '.sock')))
    shell = SimpleNamespace(edition='standard')
    shell.session_state = SessionState(shell)
    service = NamedPipeServer(shell, pipe_name=endpoint if os.name == 'nt' else None,
                              socket_path=Path(endpoint) if os.name != 'nt' else None)
    service.start()
    try:
        deadline = time.monotonic() + 5
        while True:
            try:
                check_scope('command', 'echo ready', endpoint=endpoint)
                break
            except PermissionError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(.02)
        yield SimpleNamespace(server=service, endpoint=endpoint, state=shell.session_state)
    finally:
        service.stop()


@pytest.fixture(autouse=True)
def policy_service(_policy_service, monkeypatch):
    from core import scope_client
    monkeypatch.setenv('NEUROSHELL_IPC_ENDPOINT', _policy_service.endpoint)
    monkeypatch.setattr(scope_client, '_local_state', None)
    monkeypatch.setattr(_policy_service.state.shell, 'edition', 'standard')
    monkeypatch.setattr(_policy_service.state.shell, 'plan_mode', None, raising=False)
    return _policy_service


@pytest.fixture()
def tmp_secrets_file(tmp_path, monkeypatch):
    """Redirect the secrets file to a temp directory for each test."""
    import config as cfg_module
    fake_secrets = tmp_path / ".neuroshell_secrets.json"
    monkeypatch.setattr(cfg_module, "SECRETS_FILE", fake_secrets)
    yield fake_secrets


@pytest.fixture()
def mock_config(tmp_path):
    """Return a minimal Config-like object for tests that need config."""
    from unittest.mock import MagicMock
    cfg = MagicMock()
    cfg.default_shell = "powershell" if os.name == "nt" else "bash"
    cfg.max_tokens = 512
    cfg.temperature = 0.7
    cfg.model = "llama3"
    cfg.undo_snapshots = 5
    return cfg
