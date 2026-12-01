"""IPC regressions: framing, lifecycle, and the command contract (no execution)."""
import json
import os
import socket
import threading
import time
import uuid
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from config import Config
from core.ipc_server import NamedPipeServer
from intelligence.safety import SafetyChecker
from intelligence.translator import TranslationResult
from llm.client import LLMResponse


@pytest.fixture
def server(tmp_path):
    shell = SimpleNamespace(config=Config(), safety=SafetyChecker(Config()),
        translator=Mock(), llm=Mock(), agent=Mock())
    shell.translator.translate.return_value = TranslationResult(
        command="", confidence=0, explanation="Unresolved request", needs_disambiguation=True)
    instance = NamedPipeServer(shell)
    yield instance
    instance.stop()


def rpc(server, method, **params):
    return server._handle_request({"jsonrpc": "2.0", "method": method, "params": params, "id": 1})


@pytest.mark.parametrize("stream", [False, True])
def test_ai_pipe_accepts_real_response_contract(server, stream):
    server.shell.llm.generate.return_value = LLMResponse("  Analysis complete.  ", "test", 1)
    server._get_stream_ring = lambda: None
    result = rpc(server, "ai_pipe_stream" if stream else "ai_pipe", stream_id=1)
    assert result["result"]["response"] == "Analysis complete."


@pytest.mark.parametrize("stream", [False, True])
def test_ai_pipe_reports_provider_failure(server, stream):
    server.shell.llm.generate.return_value = LLMResponse("partial", "test", 1, error="provider unavailable")
    server._get_stream_ring = lambda: None
    result = rpc(server, "ai_pipe_stream" if stream else "ai_pipe", stream_id=1)["result"]
    assert result["error"] is True
    assert "provider unavailable" in result["response"]


def test_unresolved_agent_request_is_never_a_raw_command(server, tmp_path):
    server.shell.agent.plan.return_value = None
    result = rpc(server, "agent_plan", task="prepare an unknown environment", cwd=str(tmp_path))["result"]
    assert result["steps"] == []


def test_retired_agent_methods_never_call_attached_planner(server, tmp_path):
    result = rpc(server, 'agent_plan', task='echo unsafe', cwd=str(tmp_path))['result']
    assert result['steps'] == [] and 'retired' in result['error']
    server.shell.agent.plan.assert_not_called()


def test_blocked_step_invalidates_whole_agent_plan(server, tmp_path):
    from intelligence.agent import AgentPlan, AgentStep
    server.shell.agent.plan.return_value = AgentPlan("test", steps=[
        AgentStep(1, "shell", "echo ok"), AgentStep(2, "shell", "rm -rf /")])
    result = rpc(server, "agent_plan", task="test", cwd=str(tmp_path))["result"]
    assert result["steps"] == []


def test_invalid_notification_has_no_response(server):
    assert server._handle_request({"jsonrpc": "2.0", "method": "ping", "params": []}) is None


@pytest.mark.parametrize("request_id", [True, [], {}, float("nan"), float("inf")])
def test_invalid_request_ids_rejected(server, request_id):
    response = server._handle_request({"jsonrpc": "2.0", "method": "ping", "id": request_id})
    assert response["error"]["code"] == -32600
    assert response["id"] is None


def test_each_unix_frame_has_a_byte_limit(server, monkeypatch):
    import core.ipc_server as ipc
    monkeypatch.setattr(ipc, "MAX_PAYLOAD_SIZE", 100)
    # Two complete frames in one receive: only the first used to be checked.
    good = b'{"jsonrpc":"2.0","method":"ping","id":1}\n'
    oversized = b'{"jsonrpc":"2.0","method":"ping","id":"' + b'x' * 150 + b'"}\n'
    client = Mock()
    client.__enter__ = Mock(return_value=client)
    client.__exit__ = Mock(return_value=False)
    client.recv.side_effect = [good + oversized, b'']
    server.running = True
    server._handle_unix_client(client)
    responses = [json.loads(call.args[0]) for call in client.sendall.call_args_list]
    assert responses[0]["result"] == "pong"
    assert responses[1]["error"]["code"] == -32600


def test_unicode_survives_fragmented_unix_frames(server):
    request = json.dumps({"jsonrpc": "2.0", "method": "ping", "id": "नमस्ते😀"}, ensure_ascii=False).encode()
    left, right = socket.socketpair()
    right.settimeout(2)
    server.running = True
    worker = threading.Thread(target=server._handle_unix_client, args=(left,), daemon=True)
    worker.start()
    try:
        for byte in request + b'\n':
            right.sendall(bytes([byte]))
        response = b''
        while not response.endswith(b'\n'):
            response += right.recv(1024)
        assert json.loads(response)["id"] == "नमस्ते😀"
    finally:
        right.close()
        worker.join(2)
    assert not worker.is_alive()


@pytest.fixture
def win_server():
    if os.name != "nt":
        pytest.skip("Windows named pipes")
    instance = NamedPipeServer(SimpleNamespace(), max_workers=2,
        pipe_name=rf"\\.\pipe\neuroshell_test_{uuid.uuid4().hex}", client_timeout=.5)
    instance.start()
    yield instance
    instance.stop()
    assert not instance._listener_thread.is_alive()
    for worker in instance._pool._threads:
        worker.join(2)
        assert not worker.is_alive(), "IPC worker survived shutdown"


@contextmanager
def pipe_client(instance):
    import ctypes
    from ctypes import wintypes
    from core import windows_pipe
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
        ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    api.CreateFileW.restype = wintypes.HANDLE
    api.SetNamedPipeHandleState.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD),
        ctypes.c_void_p, ctypes.c_void_p]
    api.SetNamedPipeHandleState.restype = wintypes.BOOL
    deadline = time.monotonic() + 2
    while True:
        handle = api.CreateFileW(instance.pipe_name, 0xC0000000, 0, None, 3,
            windows_pipe.FILE_FLAG_OVERLAPPED, None)
        if handle != windows_pipe.INVALID_HANDLE_VALUE:
            break
        if time.monotonic() >= deadline:
            raise ctypes.WinError(ctypes.get_last_error())
        time.sleep(.01)
    try:
        mode = wintypes.DWORD(2)
        if not api.SetNamedPipeHandleState(handle, ctypes.byref(mode), None, None):
            raise ctypes.WinError(ctypes.get_last_error())
        yield handle
    finally:
        windows_pipe.kernel32.CloseHandle(handle)


def pipe_request(handle, data):
    from core import windows_pipe
    event = threading.Event()
    windows_pipe.write(handle, data, event, 2)
    chunks = []
    while True:
        data, more = windows_pipe.read(handle, 65536, event, 2)
        chunks.append(data)
        if not more:
            return json.loads(b''.join(chunks))


def test_real_windows_pipe_chunking_and_unicode(win_server):
    # Forces message continuation on both sides of the pipe.
    request_id = "नमस्ते😀" * 6000
    request = json.dumps({"jsonrpc": "2.0", "method": "ping", "id": request_id}, ensure_ascii=False).encode()
    with pipe_client(win_server) as handle:
        response = pipe_request(handle, request)
        assert response == {"jsonrpc": "2.0", "result": "pong", "id": request_id}
        assert pipe_request(handle, b'{"jsonrpc":"2.0","method":"ping","id":2}')["id"] == 2


def test_real_windows_pipe_invalid_utf8_and_size_limit(win_server, monkeypatch):
    import core.ipc_server as ipc
    monkeypatch.setattr(ipc, "MAX_PAYLOAD_SIZE", 100)
    with pipe_client(win_server) as handle:
        assert pipe_request(handle, b'\xff')["error"]["code"] == -32700
    with pipe_client(win_server) as handle:
        assert pipe_request(handle, b'x' * 101)["error"]["code"] == -32600


@pytest.mark.parametrize('payload,code', [(b'\xff', -32700), (b'x' * 101, -32600)])
def test_windows_rejection_remains_readable_until_client_closes(win_server, monkeypatch, payload, code):
    import core.ipc_server as ipc
    from core import windows_pipe
    monkeypatch.setattr(ipc, "MAX_PAYLOAD_SIZE", 100)
    with pipe_client(win_server) as handle:
        event = threading.Event()
        windows_pipe.write(handle, payload, event, 2)
        # A successful WriteFile only queues the response. Give the server time
        # to finish rejection before this client tries to consume its reply.
        time.sleep(.075)
        data, more = windows_pipe.read(handle, 65536, event, 2)
        assert not more
        assert json.loads(data)['error']['code'] == code


def test_windows_rejected_connection_cannot_dispatch_more_requests(win_server, monkeypatch):
    import core.ipc_server as ipc
    from core import windows_pipe
    monkeypatch.setattr(ipc, "MAX_PAYLOAD_SIZE", 100)
    dispatched = []
    win_server._process_raw_json = lambda request: dispatched.append(request)
    with pipe_client(win_server) as handle:
        assert pipe_request(handle, b'x' * 101)['error']['code'] == -32600
        try:
            windows_pipe.write(handle, b'{"jsonrpc":"2.0","method":"ping","id":1}', threading.Event(), 2)
        except OSError:
            pass  # Closing the rejected connection is also valid.
        else:
            with pytest.raises(OSError):
                windows_pipe.read(handle, 65536, threading.Event(), 2)
        assert not dispatched


def test_windows_stop_cancels_idle_clients(win_server):
    with pipe_client(win_server):
        time.sleep(.05)
        start = time.monotonic()
        win_server.stop()
        assert time.monotonic() - start < 1


def test_windows_idle_timeout_releases_capacity(win_server):
    from core import windows_pipe
    with pipe_client(win_server) as handle:
        with pytest.raises(OSError):
            windows_pipe.read(handle, 1024, threading.Event(), 2)
    with pipe_client(win_server) as handle:
        assert pipe_request(handle, b'{"jsonrpc":"2.0","method":"ping","id":1}')["result"] == "pong"


def test_windows_stop_cancels_a_blocked_response_write(win_server):
    from core import windows_pipe
    handled = threading.Event()
    def large_response(request):
        handled.set()
        return {"jsonrpc": "2.0", "result": "x" * 2_000_000, "id": 1}
    win_server._process_raw_json = large_response
    with pipe_client(win_server) as handle:
        windows_pipe.write(handle, b'{}', threading.Event(), 2)
        assert handled.wait(1)
        # Leave the response unread, filling the pipe's output buffer.
        time.sleep(.05)
        win_server.stop()


def test_windows_connections_are_bounded_without_queueing(win_server):
    with pipe_client(win_server), pipe_client(win_server):
        deadline = time.monotonic() + 1
        while len(win_server._clients) < 2 and time.monotonic() < deadline:
            time.sleep(.01)
        assert len(win_server._clients) == 2
        # A capacity rejection can close the handle during setup or first I/O.
        with pytest.raises(OSError):
            with pipe_client(win_server) as extra:
                pipe_request(extra, b'{"jsonrpc":"2.0","method":"ping","id":1}')
        assert len(win_server._clients) <= 2


def test_windows_second_listener_cannot_own_same_pipe(win_server):
    with pipe_client(win_server) as handle:
        assert pipe_request(handle, b'{"jsonrpc":"2.0","method":"ping","id":1}')["result"] == "pong"
        second = NamedPipeServer(SimpleNamespace(), pipe_name=win_server.pipe_name)
        try:
            second.start()
            second._listener_thread.join(1)
            assert not second.running and second._start_error
        finally:
            second.stop()
        assert pipe_request(handle, b'{"jsonrpc":"2.0","method":"ping","id":2}')["id"] == 2


@pytest.mark.skipif(os.name == "nt", reason="POSIX socket ownership")
def test_second_unix_listener_cannot_unlink_live_endpoint(tmp_path):
    endpoint = tmp_path / 'ipc.sock'
    first = NamedPipeServer(SimpleNamespace(), socket_path=endpoint)
    second = NamedPipeServer(SimpleNamespace(), socket_path=endpoint)
    try:
        first.start()
        deadline = time.monotonic() + 2
        while not endpoint.exists() and time.monotonic() < deadline:
            time.sleep(.01)
        second.start()
        second._listener_thread.join(2)
        second.stop()
        assert endpoint.exists()
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(2)
            client.connect(str(endpoint))
            client.sendall(b'{"jsonrpc":"2.0","method":"ping","id":1}\n')
            assert json.loads(client.recv(1024))["result"] == "pong"
    finally:
        first.stop()
        second.stop()


def test_agent_planner_does_not_execute_english_as_offline_fallback(tmp_path):
    from intelligence.agent import AgentPlanner
    assert AgentPlanner().plan("prepare project", cwd=str(tmp_path)) is None


@pytest.mark.parametrize("steps", [[{"command": None}], [{"command": "echo ok", "condition": "on_failure"}],
    [{"command": "echo ok", "action": "install"}], [{"command": "echo ok"}] * 11])
def test_agent_planner_rejects_malformed_or_truncated_plans(tmp_path, steps):
    from intelligence.agent import AgentPlanner
    llm = Mock()
    llm.generate_json.return_value = {"steps": steps}
    assert AgentPlanner(llm).plan("prepare project", cwd=str(tmp_path)) is None


def test_agent_planner_uses_requested_context(tmp_path):
    from intelligence.agent import AgentPlanner
    llm = Mock()
    llm.generate_json.return_value = {"steps": [{"command": "echo ok"}]}
    plan = AgentPlanner(llm).plan("prepare project", cwd=str(tmp_path), shell="cmd")
    assert plan is None
    llm.generate_json.assert_not_called()


def test_loading_failure_is_not_reported_ready(server):
    server.shell._load_error = "module initialization failed"
    assert rpc(server, "status")["result"]["status"] == "unavailable"
    assert "error" in rpc(server, "translate", query="list files")


def test_retired_correction_memory_does_not_create_state(tmp_path):
    from intelligence.recursive_learner import RecursiveLearner
    from core.retired_cyber import RetiredCyberError
    with pytest.raises(RetiredCyberError):
        RecursiveLearner(db_path=tmp_path / 'retired.db')
    assert not (tmp_path / 'retired.db').exists()


def test_scope_status_reports_actual_authorized_targets():
    from editions.cyber.scope_guard import ScopeGuard
    guard = ScopeGuard(allowed_targets=["192.0.2.9"])
    assert "192.0.2.9" in guard.format_scope_status()
    assert "192.168.0.0/16" not in guard.format_scope_status()
