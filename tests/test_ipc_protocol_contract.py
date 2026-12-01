"""Pure protocol tests: no service, filesystem fixture, or command execution."""
import json
from unittest.mock import Mock

import pytest

from core import scope_client
from core.ipc_protocol import decode_message
from core.ipc_server import MAX_BATCH_SIZE, NamedPipeServer


@pytest.mark.parametrize("payload", [
    '{"method":"ping","method":"slash"}',
    '{"x": NaN}', '{"x": Infinity}', '{"x": -Infinity}', '{"x": 1e9999}',
    '{"nested":{"allowed":false,"allowed":true}}', '[' * 1500 + ']' * 1500,
])
def test_ambiguous_json_rejected(payload):
    with pytest.raises(ValueError):
        decode_message(payload)


def test_legitimate_unicode_and_json_values():
    value = {"text": "\u0928\u092e\u0938\u094d\u0924\u0947", "values": [True, None, 0, 0.5]}
    assert decode_message(json.dumps(value)) == value


@pytest.fixture
def server():
    obj = NamedPipeServer(Mock())
    yield obj
    obj.stop()


@pytest.mark.parametrize("message", [
    {"method": "ping", "id": True}, {"method": [], "id": 1},
    {"method": {}, "id": 1}, {"method": "", "id": 1},
    {"method": "ping", "id": {}}, {"method": "ping", "id": []},
])
def test_invalid_envelope_never_dispatches(server, message):
    server._dispatch_method = Mock()
    response = server._handle_request({"jsonrpc": "2.0", **message})
    assert response["error"]["code"] == -32600
    server._dispatch_method.assert_not_called()


def test_oversized_batch_is_atomic_rejection(server):
    server._dispatch_method = Mock()
    request = {"jsonrpc": "2.0", "method": "ping", "id": 1}
    response = server._process_raw_json(json.dumps([request] * (MAX_BATCH_SIZE + 1)))
    assert response["error"]["code"] == -32600
    server._dispatch_method.assert_not_called()


def test_duplicate_method_cannot_dispatch(server):
    server._dispatch_method = Mock()
    response = server._process_raw_json('{"jsonrpc":"2.0","method":"ping","method":"ping","id":1}')
    assert response["error"]["code"] == -32700
    server._dispatch_method.assert_not_called()


@pytest.mark.parametrize("planning,allowed,targets", [(True, True, []), (False, True, [1]), (False, True, [""])])
def test_inconsistent_scope_reply_fails_closed(monkeypatch, planning, allowed, targets):
    monkeypatch.setattr(scope_client, "_local_state", None)
    def exchange(endpoint, payload, timeout):
        request = json.loads(payload)
        return json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": {
            "protocol": 1, "revision": 1, "edition": "standard", "planning": planning,
            "allowed": allowed, "reason": "fixture", "scope": {"enabled": False, "strict": True, "targets": targets}}}).encode()
    monkeypatch.setattr(scope_client, "_exchange", exchange)
    with pytest.raises(PermissionError):
        scope_client.require_scope("command", "echo fixture")


def test_duplicate_allowed_reply_fails_closed(monkeypatch):
    monkeypatch.setattr(scope_client, "_local_state", None)
    def exchange(endpoint, payload, timeout):
        request_id = json.loads(payload)["id"]
        return ('{"jsonrpc":"2.0","id":' + json.dumps(request_id) +
                ',"result":{"protocol":1,"revision":1,"edition":"standard","planning":false,'
                '"scope":{"enabled":false,"strict":true,"targets":[]},"reason":"fixture","allowed":false,"allowed":true}}').encode()
    monkeypatch.setattr(scope_client, "_exchange", exchange)
    with pytest.raises(PermissionError):
        scope_client.require_scope("command", "echo fixture")


@pytest.mark.parametrize("request_id", [1.25, "fixture", 0, None])
def test_supported_rpc_ids_preserved(server, request_id):
    server._dispatch_method = Mock(return_value="pong")
    response = server._handle_request({"jsonrpc": "2.0", "method": "ping", "id": request_id})
    assert response == {"jsonrpc": "2.0", "id": request_id, "result": "pong"}
    server._dispatch_method.assert_called_once_with("ping", {})


def test_depth_limit_ignores_escaped_string_contents():
    value = {"text": '[\\\"' * 100, "nested": ["value"]}
    assert decode_message(json.dumps(value)) == value
    assert decode_message("[" * 64 + "0" + "]" * 64)
    with pytest.raises(ValueError, match="nesting limit"):
        decode_message("[" * 65 + "0" + "]" * 65)


def test_consistent_scope_reply_accepted(monkeypatch):
    monkeypatch.setattr(scope_client, "_local_state", None)
    def exchange(endpoint, payload, timeout):
        request = json.loads(payload)
        return json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": {
            "protocol": 1, "revision": 1, "edition": "standard", "planning": False,
            "scope": {"enabled": False, "strict": True, "targets": []},
            "allowed": True, "reason": "fixture"}}).encode()
    monkeypatch.setattr(scope_client, "_exchange", exchange)
    assert scope_client.require_scope("command", "echo fixture")["allowed"] is True
