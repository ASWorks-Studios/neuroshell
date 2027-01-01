# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""
NeuroShell Production Dual-Engine Cross-Platform IPC Server.
Supports Windows Named Pipes (\\.\\pipe\\neuroshell_ipc) on NT and
Unix Domain Sockets (~/.neuroshell/ipc.sock) on Linux & macOS.
Bounded JSON-RPC 2.0 request/notification support, Multi-Client ThreadPool,
Dynamic Buffer Chunking, and DACL/Permission Access Control.
"""

from __future__ import annotations

import ctypes
import json
import math
import os
import select
import socket
import struct
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from core.ipc_protocol import decode_message

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
for _stream in (sys.stdout, sys.stderr):
    if _stream is not None and hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

if os.name == "nt":
    from core import windows_pipe

    _kernel32 = windows_pipe.kernel32

PIPE_NAME = r"\\.\pipe\neuroshell_ipc"
UNIX_SOCKET_PATH = Path.home() / ".neuroshell" / "ipc.sock"
BUFFER_SIZE = 65536
MAX_BATCH_SIZE = 128
MAX_PAYLOAD_SIZE = 10 * 1024 * 1024  # 10 MB max request threshold

# Windows Constants
PIPE_ACCESS_DUPLEX = 0x00000003
PIPE_TYPE_MESSAGE = 0x00000004
PIPE_READMODE_MESSAGE = 0x00000002
PIPE_WAIT = 0x00000000
INVALID_HANDLE_VALUE = windows_pipe.INVALID_HANDLE_VALUE if os.name == "nt" else -1
ERROR_PIPE_CONNECTED = 535
ERROR_MORE_DATA = 234
ERROR_BROKEN_PIPE = 109
ERROR_NO_DATA = 232


class _MethodNotFoundError(Exception):
    """Raised exclusively when an IPC RPC method name is unknown."""


class NamedPipeServer:
    """
    High-Concurrency Dual-Engine IPC Server for NeuroShell.
    Compliant with JSON-RPC 2.0 standard across Windows, Linux & macOS.
    """

    def __init__(self, neuroshell_instance, max_workers: int = 16, *,
                 pipe_name: str | None = None, socket_path: Path | None = None,
                 client_timeout: float = 30.0, local_authority: bool = False):
        if (type(max_workers) is not int or not 1 <= max_workers <= 254
                or type(client_timeout) not in (int, float)
                or not math.isfinite(client_timeout) or client_timeout <= 0):
            raise ValueError("IPC requires 1-254 workers and a positive client timeout")
        self.shell = neuroshell_instance
        self.max_workers = max_workers
        endpoint = os.environ.get("NEUROSHELL_IPC_ENDPOINT")
        self.pipe_name = pipe_name or (endpoint if os.name == "nt" else None) or PIPE_NAME
        self.socket_path = socket_path or (Path(endpoint) if endpoint and os.name != "nt" else UNIX_SOCKET_PATH)
        self.client_timeout = client_timeout
        self.local_authority = local_authority
        self._stopped = threading.Event()
        self._socket_identity = None
        self._start_error = ""
        self._startup_complete = threading.Event()
        self.owns_endpoint = False
        self.running = False
        self._listener_thread: threading.Thread | None = None
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="IPCWorker")
        self._client_slots = threading.BoundedSemaphore(max_workers)
        self._clients: set[Any] = set()
        self._clients_lock = threading.Lock()
        # Phase 2 (v5.10): daemon → host token-stream ring (lazy attach — the
        # C++ host owns the ring; if it isn't running we degrade gracefully
        # to the blocking ai_pipe response).
        self._stream_ring = None
        self._stream_ring_lock = threading.Lock()
        # NOTE (v5.8): the previous implementation wrapped EVERY dispatch in a
        # single global lock, serializing all clients — one 8-second LLM call
        # blocked even `ping` for everyone. Only genuinely stateful methods
        # (slash-command mutation) now take the lock; read-mostly methods
        # (ping/status/translate/diagnose/ai_pipe) run concurrently.
        self._state_lock = threading.Lock()
        # Move record_translation out of _state_lock so ONNX embedding / SQLite I/O never stalls slash/settings RPCs.
        self._STATEFUL_METHODS = frozenset({
            "slash", "settings", "session", "scope_check", "scope_validate",
        })
        self._server_sock: socket.socket | None = None
        self._models_loading = False
        self._models_lock = threading.Lock()

    def start(self):
        """Start the IPC listener daemon on Windows or POSIX."""
        if self.running:
            return
        if self._stopped.is_set():
            raise RuntimeError("Create a new IPC server after stopping it")
        self.running = True
        if os.name == "nt":
            self._listener_thread = threading.Thread(
                target=self._serve, daemon=True, name="IPCListenerWin"
            )
        else:
            self._listener_thread = threading.Thread(
                target=self._serve, daemon=True, name="IPCListenerUnix"
            )
        self._listener_thread.start()

    def _serve(self):
        try:
            (self._listen_loop_windows if os.name == 'nt' else self._listen_loop_unix)()
        except Exception as exc:
            self._start_error = str(exc)
        finally:
            self.running = False
            self._startup_complete.set()

    def wait_started(self, timeout=5.0):
        if not self._startup_complete.wait(timeout):
            raise TimeoutError('IPC listener startup timed out')
        return self.running and self.owns_endpoint

    def active_client_count(self) -> int:
        with self._clients_lock:
            return len(self._clients)

    def _acquired_endpoint(self):
        self.owns_endpoint = True
        if self.local_authority:
            from core.scope_client import bind_local_server
            bind_local_server(self)
        self._startup_complete.set()

    def stop(self):
        """Gracefully terminate IPC server and drain active worker threads."""
        self.running = False
        self._stopped.set()
        with self._clients_lock:
            clients = list(self._clients)
        for client in clients:
            try:
                if os.name != "nt":
                    client.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        if os.name != "nt":
            if self._server_sock:
                try:
                    self._server_sock.close()
                except Exception:
                    pass
            try:
                if self._socket_identity is not None:
                    current = self.socket_path.stat()
                    if (current.st_dev, current.st_ino) == self._socket_identity:
                        self.socket_path.unlink(missing_ok=True)
            except Exception:
                pass
        if self._listener_thread and self._listener_thread is not threading.current_thread():
            self._listener_thread.join(timeout=2)
        # Terminate llama-server BEFORE draining workers so any in-flight SLM request unblocks immediately.
        try:
            from intelligence.local_slm import shutdown_local_slm
            shutdown_local_slm()
        except Exception:
            pass
        self._pool.shutdown(wait=True, cancel_futures=True)
        with self._stream_ring_lock:
            if self._stream_ring is not None:
                try:
                    self._stream_ring.close()
                except Exception:
                    pass
                self._stream_ring = None

    def _submit_client(self, handler, client):
        """Bound active connections as well as workers; never queue open sockets."""
        if self._stopped.is_set() or not self._client_slots.acquire(blocking=False):
            if os.name == "nt":
                _kernel32.DisconnectNamedPipe(client)
                _kernel32.CloseHandle(client)
            else:
                client.close()
            return
        with self._clients_lock:
            self._clients.add(client)

        def run():
            try:
                handler(client)
            finally:
                with self._clients_lock:
                    self._clients.discard(client)
                self._client_slots.release()
        try:
            self._pool.submit(run)
        except RuntimeError:
            with self._clients_lock:
                self._clients.discard(client)
            self._client_slots.release()
            if os.name == "nt":
                _kernel32.DisconnectNamedPipe(client)
                _kernel32.CloseHandle(client)
            else:
                client.close()

    # ── Unix Domain Sockets Engine (Linux / macOS) ────────────

    def _listen_loop_unix(self):
        """High-performance Unix Domain Socket listener with strict permissions."""
        parent = self.socket_path.parent
        parent_existed = parent.exists()
        parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        if not parent_existed or parent.name == ".neuroshell":
            try:
                os.chmod(str(parent), 0o700)
            except OSError:
                pass

        if self.socket_path.exists():
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as test_sock:
                    test_sock.settimeout(1)
                    test_sock.connect(str(self.socket_path))
                self.running = False
                self._start_error = "Another IPC server already owns this socket"
                return  # Another active server is already bound
            except ConnectionRefusedError:
                self.socket_path.unlink(missing_ok=True)
            except OSError as exc:
                self.running = False
                self._start_error = str(exc)
                return

        # Never mutate process-wide os.umask() — enforce 0o700 parent dir + 0o600 socket chmod before listen().
        try:
            self._server_sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self._server_sock.bind(str(self.socket_path))
            os.chmod(str(self.socket_path), 0o600)
            identity = self.socket_path.stat()
            self._socket_identity = (identity.st_dev, identity.st_ino)
            self._server_sock.listen(128)
        except OSError as exc:
            self.running = False
            self._start_error = str(exc)
            if self._server_sock is not None:
                try:
                    self._server_sock.close()
                except OSError:
                    pass
            return

        self._acquired_endpoint()

        while self.running:
            try:
                r, _, _ = select.select([self._server_sock], [], [], 0.5)
                if not r or not self.running:
                    continue
                client_sock, _ = self._server_sock.accept()
                self._submit_client(self._handle_unix_client, client_sock)
            except Exception:
                break

    @staticmethod
    def _verify_unix_peer(client_sock: socket.socket) -> bool:
        """Verify connecting Unix socket peer runs as the same effective UID (fail closed)."""
        if not isinstance(client_sock, socket.socket):
            return True
        if client_sock.family != getattr(socket, "AF_UNIX", -1):
            return True
        euid = getattr(os, "geteuid", None)
        if euid is None:
            return True
        expected_uid = euid()
        try:
            if hasattr(socket, "SO_PEERCRED"):
                creds = client_sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
                _pid, peer_uid, _gid = struct.unpack("3i", creds)
                return peer_uid == expected_uid
            if hasattr(socket, "LOCAL_PEERCRED"):
                # macOS/BSD struct xucred (76 bytes):
                #   uint32 cr_version, uid_t cr_uid, short cr_ngroups, 2-byte pad, gid_t cr_groups[16]
                xucred_size = struct.calcsize("=IIh2x16I")
                raw = client_sock.getsockopt(0, socket.LOCAL_PEERCRED, xucred_size)
                if len(raw) < xucred_size:
                    return False
                _ver, peer_uid = struct.unpack_from("=II", raw, 0)
                return peer_uid == expected_uid
        except (OSError, struct.error):
            return False
        # Fail closed when platform provides no Unix peer-credential mechanism.
        return False

    def _handle_unix_client(self, client_sock: socket.socket):
        """Handle streaming newline-delimited JSON-RPC over Unix socket."""
        buffer = bytearray()
        try:
            with client_sock:
                if not self._verify_unix_peer(client_sock):
                    return
                deadline = time.monotonic() + self.client_timeout
                while self.running:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    client_sock.settimeout(remaining)
                    data = client_sock.recv(65536)
                    if not data:
                        break
                    buffer.extend(data)

                    while True:
                        nl = buffer.find(b"\n")
                        if nl == -1:
                            break
                        line = bytes(buffer[:nl])
                        del buffer[:nl + 1]
                        if len(line) > MAX_PAYLOAD_SIZE:
                            client_sock.sendall(self._payload_error() + b"\n")
                            return
                        if line.strip():
                            try:
                                request = line.decode("utf-8", errors="strict")
                            except UnicodeDecodeError:
                                client_sock.sendall(b'{"jsonrpc":"2.0","error":{"code":-32700,"message":"Invalid UTF-8"},"id":null}\n')
                                return
                            resp = self._process_raw_json(request.strip())
                            if resp:
                                client_sock.settimeout(self.client_timeout)
                                client_sock.sendall((json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8"))
                        deadline = time.monotonic() + self.client_timeout
                    if len(buffer) > MAX_PAYLOAD_SIZE:
                        client_sock.sendall(self._payload_error() + b"\n")
                        return
        except Exception:
            pass

    # ── Windows Named Pipes Engine (Windows) ──────────────────

    def _listen_loop_windows(self):
        """Windows Named Pipe accept loop with owner-only Protected DACL."""
        kernel32 = _kernel32
        sa, sd_ptr = windows_pipe.create_owner_only_security_attributes()
        first = True
        try:
            while self.running:
                h_pipe = kernel32.CreateNamedPipeW(
                    self.pipe_name,
                    PIPE_ACCESS_DUPLEX | windows_pipe.FILE_FLAG_OVERLAPPED |
                    (windows_pipe.FILE_FLAG_FIRST_PIPE_INSTANCE if first else 0),
                    PIPE_TYPE_MESSAGE | PIPE_READMODE_MESSAGE | PIPE_WAIT | 0x8,  # reject remote clients
                    self.max_workers + 1,
                    BUFFER_SIZE,
                    BUFFER_SIZE,
                    0,
                    ctypes.byref(sa),
                )

                if h_pipe == INVALID_HANDLE_VALUE:
                    if first:
                        self._start_error = "Cannot own the IPC pipe (another server may be running)"
                        self.running = False
                        return
                    self._stopped.wait(0.1)
                    continue
                if first:
                    self._acquired_endpoint()
                first = False
                try:
                    windows_pipe.connect(h_pipe, self._stopped)
                except OSError:
                    kernel32.CloseHandle(h_pipe)
                    continue

                if not self.running:
                    kernel32.DisconnectNamedPipe(h_pipe)
                    kernel32.CloseHandle(h_pipe)
                    break

                self._submit_client(self._handle_win_client, h_pipe)
        finally:
            windows_pipe.free_security_descriptor(sd_ptr)

    def _handle_win_client(self, h_pipe):
        """Process incoming messages from a connected Windows Named Pipe client."""
        kernel32 = _kernel32
        chunks = []
        total_bytes = 0
        rejected = False
        deadline = time.monotonic() + self.client_timeout
        try:
            while self.running:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                data, more = windows_pipe.read(h_pipe, BUFFER_SIZE, self._stopped,
                                               remaining)
                if rejected:
                    # DisconnectNamedPipe discards unread outbound bytes, even
                    # after WriteFile succeeds. Keep the terminal error queued
                    # until the client closes or the fixed deadline expires.
                    # Further input is discarded without dispatch or accumulation.
                    continue
                if data:
                    chunks.append(data)
                    total_bytes += len(data)

                    if total_bytes > MAX_PAYLOAD_SIZE:
                        self._write_win_pipe(h_pipe, self._payload_error())
                        chunks.clear()
                        rejected = True
                        deadline = time.monotonic() + self.client_timeout
                        continue
                if not more:
                    try:
                        full_payload = b"".join(chunks).decode("utf-8", errors="strict")
                    except UnicodeDecodeError:
                        self._write_win_pipe(h_pipe, b'{"jsonrpc":"2.0","error":{"code":-32700,"message":"Invalid UTF-8"},"id":null}')
                        chunks.clear()
                        rejected = True
                        deadline = time.monotonic() + self.client_timeout
                        continue
                    chunks.clear()
                    total_bytes = 0

                    resp = self._process_raw_json(full_payload)
                    if resp:
                        resp_bytes = json.dumps(resp, ensure_ascii=False).encode("utf-8")
                        self._write_win_pipe(h_pipe, resp_bytes)
                    deadline = time.monotonic() + self.client_timeout
        except OSError:
            pass  # timeout, cancellation, or a disconnected peer
        finally:
            kernel32.DisconnectNamedPipe(h_pipe)
            kernel32.CloseHandle(h_pipe)

    def _write_win_pipe(self, h_pipe, data: bytes):
        """Write response bytes into Windows pipe."""
        windows_pipe.write(h_pipe, data, self._stopped, self.client_timeout)

    @staticmethod
    def _payload_error() -> bytes:
        return b'{"jsonrpc":"2.0","error":{"code":-32600,"message":"Payload size exceeded"},"id":null}'

    # ── Unified JSON-RPC 2.0 Protocol Processing ──────────────

    def _process_raw_json(self, raw_str: str) -> dict | list | None:
        """Parse raw JSON string into single or batch request."""
        try:
            parsed = decode_message(raw_str)
        except (ValueError, UnicodeError):
            return {"jsonrpc": "2.0", "error": {"code": -32700, "message": "Parse error (Invalid JSON)"}, "id": None}

        if isinstance(parsed, list):
            if not parsed or len(parsed) > MAX_BATCH_SIZE:
                return {"jsonrpc": "2.0", "error": {"code": -32600, "message": "Invalid batch request"}, "id": None}
            deadline = time.monotonic() + 30.0
            responses: list[dict[str, Any]] = []
            for req in parsed:
                if time.monotonic() > deadline:
                    responses.append({
                        "jsonrpc": "2.0",
                        "error": {"code": -32000, "message": "Batch execution deadline exceeded"},
                        "id": req.get("id") if isinstance(req, dict) else None,
                    })
                    break
                resp = self._execute_single_request(req)
                if resp is not None:
                    responses.append(resp)
            return responses if responses else None
        elif isinstance(parsed, dict):
            return self._execute_single_request(parsed)
        else:
            return {"jsonrpc": "2.0", "error": {"code": -32600, "message": "Invalid Request object"}, "id": None}

    def _execute_single_request(self, req: dict) -> dict | None:
        """Validate and dispatch a single JSON-RPC 2.0 request."""
        if not isinstance(req, dict):
            return {"jsonrpc": "2.0", "error": {"code": -32600, "message": "Request must be an object"}, "id": None}

        req_id = req.get("id")
        is_notification = "id" not in req

        if (isinstance(req_id, bool) or not isinstance(req_id, (str, int, float, type(None)))
                or (isinstance(req_id, float) and not math.isfinite(req_id))):
            return {"jsonrpc": "2.0", "error": {"code": -32600, "message": "Invalid request ID"}, "id": None}

        if req.get("jsonrpc") != "2.0":
            return {
                "jsonrpc": "2.0",
                "error": {"code": -32600, "message": "Invalid JSON-RPC version, expected '2.0'"},
                "id": req_id
            }

        method = req.get("method")
        params = req.get("params", {})

        if not isinstance(method, str) or not method:
            return {
                "jsonrpc": "2.0",
                "error": {"code": -32600, "message": "Method must be a string"},
                "id": req_id
            }

        if not isinstance(params, dict):
            if is_notification:
                return None
            return {
                "jsonrpc": "2.0",
                "error": {"code": -32602, "message": "Params must be an object"},
                "id": req_id
            }

        try:
            # Wait for module readiness OUTSIDE _state_lock so startup stalls
            # never deadlock concurrent stateful callers.
            if method not in ("ping", "readiness", "format_cyber_output", "status"):
                if hasattr(self.shell, "_wait_for_modules"):
                    ready = self.shell._wait_for_modules(timeout=30.0)
                elif hasattr(self.shell, "wait_for_modules"):
                    ready = self.shell.wait_for_modules(timeout=30.0)
                else:
                    ready = True
                if ready is False or isinstance(getattr(self.shell, "_load_error", None), str):
                    raise RuntimeError("NeuroShell modules are unavailable or still loading")
            elif method == "status":
                event = getattr(self.shell, "_modules_ready", None)
                load_err = getattr(self.shell, "_load_error", None)
                if isinstance(load_err, str):
                    result = {"status": "unavailable", "error": load_err, "model_state": "error", "tier1_ready": False, "tier2_ready": False}
                    return None if is_notification else {"jsonrpc": "2.0", "result": result, "id": req_id}
                if event is not None and not event.is_set():
                    result = {"status": "loading", "model": "Model Loading...", "model_state": "loading", "tier1_ready": False, "tier2_ready": False}
                    return None if is_notification else {"jsonrpc": "2.0", "result": result, "id": req_id}

            if method in self._STATEFUL_METHODS:
                with self._state_lock:
                    result = self._dispatch_method(method, params)
            else:
                result = self._dispatch_method(method, params)

            if is_notification:
                return None

            return {"jsonrpc": "2.0", "result": result, "id": req_id}

        except _MethodNotFoundError as e:
            if is_notification:
                return None
            return {
                "jsonrpc": "2.0",
                "error": {"code": -32601, "message": f"Method '{method}' not found ({str(e)})"},
                "id": req_id
            }
        except Exception as e:
            if is_notification:
                return None
            return {
                "jsonrpc": "2.0",
                "error": {"code": -32603, "message": f"Internal error: {str(e)}"},
                "id": req_id
            }

    @staticmethod
    def _scrub_text(text: str) -> str:
        """Apply PII/secret scrubbing best-effort without breaking non-string inputs."""
        if not isinstance(text, str) or not text:
            return text
        try:
            from intelligence.pii_scrubber import scrub
            return scrub(text)
        except Exception:
            return text

    def _active_policy(self):
        """Return active PolicyEngine (or real custom policy wrapper), ignoring MagicMocks."""
        from core.policy_engine import PolicyEngine
        policy_obj = getattr(self.shell, "policy", None)
        if isinstance(policy_obj, PolicyEngine):
            return policy_obj
        if (
            policy_obj is not None
            and type(policy_obj).__module__ != "unittest.mock"
            and callable(getattr(policy_obj, "evaluate", None))
        ):
            return policy_obj
        if os.environ.get("NEUROSHELL_POLICY_FILE", "").strip() or os.environ.get("NEUROSHELL_ROLE", "").strip():
            return PolicyEngine.load_active()
        return None

    def _check_scope_allowed(self, command: str) -> tuple[bool, str]:
        """Enforce active SessionState / ScopeGuard scope on proposed commands."""
        session_mgr = getattr(self.shell, "session_state", None)
        if (
            session_mgr is not None
            and type(session_mgr).__module__ != "unittest.mock"
            and callable(getattr(session_mgr, "check", None))
        ):
            try:
                res = session_mgr.check(command)
                if isinstance(res, dict) and res.get("allowed") is False:
                    return False, str(res.get("reason") or "Command blocked by active scope")
                return True, ""
            except Exception:
                return False, "Unable to verify command scope"
        scope_guard = getattr(self.shell, "scope_guard", None)
        if scope_guard is None and getattr(self.shell, "edition", "standard") == "cyber":
            scope_guard = getattr(self.shell, "cyber_scope", None)
        if (
            scope_guard is not None
            and type(scope_guard).__module__ != "unittest.mock"
            and callable(getattr(scope_guard, "validate_command", None))
        ):
            try:
                is_enabled = getattr(scope_guard, "is_active", None)
                if is_enabled is None:
                    scope_obj = getattr(scope_guard, "get_scope", None)
                    if callable(scope_obj):
                        is_enabled = bool(getattr(scope_obj(), "enabled", False))
                    else:
                        is_enabled = bool(getattr(getattr(scope_guard, "_scope", None), "enabled", False))
                if is_enabled:
                    in_scope, reason = scope_guard.validate_command(command)
                    if not in_scope:
                        return False, str(reason or "Target out of authorized scope")
            except Exception:
                return False, "Unable to verify engagement scope"
        return True, ""

    @staticmethod
    def _is_restricted_ipc_slash(cmd: str) -> bool:
        """Canonical parser blocking control-plane/destructive slash mutations over IPC."""
        import shlex

        stripped = cmd.strip()
        if not stripped.startswith("/"):
            return True
        # Match main._dispatch_slash_command: strip leading '/' and any spaces after it.
        body = stripped[1:].strip()
        if not body:
            return False

        token_sets: list[list[str]] = []
        raw_tokens = [t.strip().strip('"\'').lower() for t in body.split() if t.strip()]
        if raw_tokens:
            token_sets.append(raw_tokens)
        try:
            shlex_tokens = [t.strip().strip('"\'').lower() for t in shlex.split(body, posix=True) if t.strip()]
            if shlex_tokens and shlex_tokens != raw_tokens:
                token_sets.append(shlex_tokens)
        except ValueError:
            pass

        for tokens in token_sets:
            head = tokens[0].lstrip("/")
            sub = tokens[1] if len(tokens) > 1 else ""
            arg = tokens[2] if len(tokens) > 2 else ""

            if head in {"train", "training", "undo", "mode", "edition", "scope", "plan", "backup"}:
                return True
            if head == "jobs" and sub in {"kill", "stop", "cancel", "rm", "remove"}:
                return True
            if head == "profile" and sub in {"create", "delete", "rm", "remove", "switch"}:
                return True
            if head == "update" and sub == "channel":
                return True
            if head == "config":
                if sub in {"reset", "save"}:
                    return True
                if sub == "set":
                    return True
            if head in {"snapshots", "snapshot"} and sub == "undo":
                return True
            if head in {"notebook", "note"} and sub == "save":
                return True
            if head == "git" and sub in {"clone", "commit", "push", "pull"}:
                return True
        return False

    def _handle_request(self, req: dict) -> dict | None:
        """Direct request handler for testing and internal dispatch."""
        return self._execute_single_request(req)

    # ── Phase 2 (v5.10): SHM token streaming ──────────────────

    def _get_stream_ring(self):
        """Lazily attach to the host-owned stream ring; None if unavailable."""
        with self._stream_ring_lock:
            if self._stream_ring is not None and self._stream_ring.is_connected:
                return self._stream_ring
            try:
                from core.shm_bridge import SHMClientBridge

                ring = SHMClientBridge(stream=True)
                if ring.is_connected:
                    self._stream_ring = ring
                    return ring
                ring.close()
            except Exception:
                pass
            self._stream_ring = None
            return None

    @staticmethod
    def _generation_result(response, directive: str) -> dict:
        """Normalize the LLMResponse contract and legacy string providers."""
        error = getattr(response, "error", "")
        text = response if isinstance(response, str) else getattr(response, "text", "")
        if error:
            return {"response": f"AI analysis failed: {error}", "directive": directive, "error": True}
        if not isinstance(text, str) or not text.strip():
            return {"response": "No response generated.", "directive": directive, "error": True}
        return {"response": text.strip(), "directive": directive}

    def _try_local_slm_pipe(self, directive: str, safe_prompt: str, safe_input: str) -> dict | None:
        if os.environ.get("NEUROSHELL_DISABLE_SLM", "").strip().lower() in {"1", "true", "yes"}:
            return None
        llm = getattr(self.shell, "llm", None)
        is_avail = getattr(llm, "is_available", None)
        if callable(is_avail) and is_avail() is not False:
            return None
        try:
            from core.shell_syntax import shell_name
            from intelligence.local_slm import get_local_slm

            slm = get_local_slm()
            if not slm.is_available():
                return None
            cfg = getattr(self.shell, "config", None)
            target_shell = shell_name(getattr(cfg, "default_shell", None), sys.platform)
            if directive == "@fix":
                fix = slm.fix_error("", safe_input, shell=target_shell)
                if fix and (fix.fix_command or fix.explanation):
                    text = fix.fix_command if not fix.explanation else f"{fix.fix_command}\n{fix.explanation}".strip()
                    return {"response": text, "directive": directive}
            else:
                text, _ = slm.explain_command(safe_input or safe_prompt, shell=target_shell)
                if text:
                    return {"response": text, "directive": directive}
        except Exception:
            return None
        return None

    def _run_token_stream(
        self, stream_id: int, full_prompt: str, directive: str,
        *, safe_prompt: str = "", safe_input: str = "",
    ) -> dict:
        """Stream LLM tokens onto the SHM stream ring with cooperative cancel.

        Contract (mirrors cpp_engine/launcher/stream_reader.hpp):
          * every token is published as a TOKEN frame tagged with stream_id;
          * exactly one terminal frame (END or ERROR) closes the stream;
          * between tokens the ring's cancel_stream_id header is polled —
            when it equals this stream's id, generation stops and the
            terminal END frame carries {"cancelled": true};
          * if the ring is unavailable the method still succeeds: it falls
            back to blocking generation and returns the full text (the host
            treats "streamed": false as plain ai_pipe output).
        """
        from core.shm_bridge import FRAME_END, FRAME_ERROR, FRAME_TOKEN

        ring = self._get_stream_ring()
        local_slm_res = self._try_local_slm_pipe(directive, safe_prompt or full_prompt, safe_input)
        if local_slm_res is not None:
            text = self._scrub_text(local_slm_res["response"])
            local_slm_res = {**local_slm_res, "response": text}
            if ring is not None:
                ring.write_frame(FRAME_TOKEN, stream_id, text)
                ring.write_frame(FRAME_END, stream_id, json.dumps({"cancelled": False, "tokens": 1}))
                return {**local_slm_res, "streamed": True, "cancelled": False, "tokens": 1}
            return {**local_slm_res, "streamed": False}

        system_prompt = (
            "You are NeuroShell AI Assistant. Provide precise, actionable developer analysis."
        )

        if ring is None:
            # Graceful degradation: no ring, no streaming — behave like ai_pipe.
            response = self.shell.llm.generate(full_prompt, system_prompt=system_prompt)
            res = self._generation_result(response, directive)
            if isinstance(res.get("response"), str):
                res["response"] = self._scrub_text(res["response"])
            return {**res, "streamed": False}

        cancelled = threading.Event()
        chunks: list[str] = []

        def on_token(token: str) -> None:
            if cancelled.is_set():
                return
            if ring.cancel_requested() == stream_id:
                cancelled.set()
                # Raising aborts provider iteration mid-stream (the LLM
                # client surfaces it as a failed generation, which we treat
                # as a successful cancel below).
                raise InterruptedError("stream cancelled by host")
            safe_token = self._scrub_text(token)
            chunks.append(safe_token)
            # Bounded retry on backpressure: the ring is 8 MB — if the host
            # stops draining (crashed?), give up rather than spin forever.
            for _ in range(50):
                if ring.write_frame(FRAME_TOKEN, stream_id, safe_token):
                    return
                time.sleep(0.01)
            cancelled.set()
            raise InterruptedError("stream ring stalled (host not draining)")

        try:
            result = self.shell.llm.generate_streaming(
                full_prompt, system_prompt=system_prompt, callback=on_token
            )
            if getattr(result, "error", "") and not cancelled.is_set():
                failure = self._generation_result(result, directive)
                failure["response"] = self._scrub_text(failure["response"])
                ring.write_frame(FRAME_ERROR, stream_id, failure["response"])
                return {**failure, "streamed": True}
            full_text = "".join(chunks) or (getattr(result, "text", "") or "")
        except InterruptedError:
            full_text = "".join(chunks)
        except Exception as exc:
            err_msg = self._scrub_text(f"AI analysis failed: {exc}")
            ring.write_frame(FRAME_ERROR, stream_id, err_msg)
            return {
                "response": err_msg,
                "directive": directive,
                "streamed": True,
                "error": True,
            }

        was_cancelled = cancelled.is_set() or ring.cancel_requested() == stream_id
        end_payload = json.dumps({"cancelled": was_cancelled, "tokens": len(chunks)})
        ring.write_frame(FRAME_END, stream_id, end_payload)

        scrubbed_full = self._scrub_text(full_text).strip()
        return {
            "response": scrubbed_full or "No response generated.",
            "directive": directive,
            "streamed": True,
            "cancelled": was_cancelled,
            "tokens": len(chunks),
        }

    def _model_status_snapshot(self) -> dict[str, Any]:
        """Return non-blocking Tier-1/Tier-2 model readiness for desktop HUD."""
        if getattr(self, "_models_loading", False):
            return {
                "tier1_ready": False,
                "tier2_ready": False,
                "model_state": "loading",
                "model_label": "Model Loading...",
                "models_dir": "",
            }

        tier1_ready = False
        tier2_ready = False
        models_dir = ""

        try:
            from intelligence.native_engine import get_native_engine

            translator = getattr(self.shell, "translator", None)
            eng = getattr(translator, "_native_engine", None) if translator is not None else None
            if eng is None:
                eng = get_native_engine()
            st = eng.get_status() if hasattr(eng, "get_status") else {}
            tier1_ready = bool(st.get("ready"))
            models_dir = str(st.get("models_dir") or "")
        except Exception:
            tier1_ready = False

        try:
            from intelligence.local_slm import get_local_slm

            slm = get_local_slm()
            tier2_ready = bool(slm.is_available())
            if not models_dir:
                models_dir = str(getattr(slm, "models_dir", "") or "")
        except Exception:
            tier2_ready = False

        if tier1_ready and tier2_ready:
            model_state = "ready"
            model_label = "Dual-Engine v2"
        elif tier1_ready:
            model_state = "tier1_only"
            model_label = "BGE-Small (Tier-1)"
        else:
            model_state = "missing"
            model_label = "Setup Required"

        return {
            "tier1_ready": tier1_ready,
            "tier2_ready": tier2_ready,
            "model_state": model_state,
            "model_label": model_label,
            "models_dir": models_dir,
        }

    @staticmethod
    def _normalize_ipc_cwd(raw_cwd: Any, shell_hint: Any = None) -> tuple[str, str]:
        """Return (validated_host_dir_or_empty, logical_cwd_for_plan) with MSYS/WSL tolerance."""
        raw = str(raw_cwd or "").strip() or os.getcwd()
        candidate = raw
        if os.name == "nt":
            if len(raw) >= 3 and raw[0] == "/" and raw[1].isalpha() and raw[2] == "/":
                candidate = f"{raw[1].upper()}:/{raw[3:]}"
            elif raw.lower().startswith("/mnt/") and len(raw) >= 7 and raw[5].isalpha() and raw[6] == "/":
                candidate = f"{raw[5].upper()}:/{raw[7:]}"
        try:
            host_abs = os.path.abspath(candidate)
        except Exception:
            host_abs = ""
        if host_abs and os.path.isdir(host_abs):
            return host_abs, host_abs

        # WSL/POSIX sessions running in Linux-native paths (e.g. /home/user/repo)
        # cannot be stat()'d via Windows os.path.isdir, so use host fallback for context
        # while preserving the POSIX path on the CommandPlan when shell is POSIX.
        posix_shells = {"bash", "sh", "zsh", "fish", "dash", "ksh"}
        sh_norm = ""
        if isinstance(shell_hint, str) and shell_hint.strip():
            from core.shell_syntax import shell_name
            sh_norm = shell_name(shell_hint)
        if raw.startswith("/") and sh_norm in posix_shells:
            fallback = os.getcwd()
            return fallback, raw
        return "", raw

    def _dispatch_method(self, method: str, params: dict) -> Any:
        """Route to NeuroShell sub-engines."""
        if method == "ping":
            return "pong"

        if method == 'readiness':
            event = getattr(self.shell, '_modules_ready', None)
            failed = isinstance(getattr(self.shell, '_load_error', None), str)
            status = 'failed' if failed else 'loading' if event is not None and not event.is_set() else 'ready'
            return {'protocol': 1, 'status': status}

        if method == "format_cyber_output":
            return {"formatted": params.get("output", ""), "was_formatted": False,
                    "error": "Cyber formatting and target ingestion are retired"}

        if method == "translate":
            from core.command_policy import CommandPlan, assess_command
            from intelligence.action_contract import destructive_command
            query = params.get("query", "")
            if not isinstance(query, str) or len(query) > 10000:
                return {"command": "", "risk_level": "BLOCKED", "confidence": 0.0,
                        "explanation": "Invalid translation request"}
            translator = getattr(self.shell, "translator", None)
            if translator is None:
                return {"command": "", "risk_level": "BLOCKED", "confidence": 0.0,
                        "explanation": "Translation service is unavailable"}
            from intelligence.translator import Translator
            requested_shell = params.get("shell")
            if requested_shell is not None:
                from core.shell_syntax import shell_name
                if not isinstance(requested_shell, str) or shell_name(requested_shell) not in {"powershell", "pwsh", "cmd", "bash", "sh", "zsh", "fish", "dash", "ksh"}:
                    return {"command": "", "risk_level": "BLOCKED", "confidence": 0.0,
                            "explanation": "Unsupported shell"}
            raw_cwd_param = params.get("cwd")
            directory, logical_cwd = self._normalize_ipc_cwd(raw_cwd_param, requested_shell)
            if isinstance(translator, Translator):
                if not directory:
                    return {"command": "", "risk_level": "BLOCKED", "confidence": 0.0,
                            "explanation": "Working directory is unavailable"}
                translator = translator.for_directory(
                    directory,
                    shell=requested_shell,
                    screen_entities=params.get("screen_entities"),
                )
            translation = translator.translate(query)
            suggestions = list(getattr(translation, "disambiguation", []) or [])
            if not translation or not translation.command or getattr(translation, "needs_disambiguation", False):
                return {"command": "", "risk_level": "BLOCKED", "confidence": 0.0,
                        "needs_clarification": bool(getattr(translation, "needs_disambiguation", False)),
                        "suggestions": suggestions,
                        "explanation": getattr(translation, "explanation", "Could not translate request")}
            destructive = bool(getattr(translation, "is_destructive", False)) or destructive_command(translation.command)
            target_cwd = logical_cwd or directory or str(raw_cwd_param or os.getcwd())
            target_shell = str(params.get("shell") or getattr(getattr(self.shell, "config", None), "default_shell", ""))
            source_name = str(getattr(translation, "source", "translation"))
            active_policy = self._active_policy()
            safety_obj = getattr(self.shell, "safety", None)

            raw_steps = list(getattr(translation, "steps", []) or [])
            if getattr(translation, "is_multi_step", False) and raw_steps:
                if not (2 <= len(raw_steps) <= 4):
                    return {"command": "", "risk_level": "BLOCKED", "confidence": 0.0,
                            "explanation": "Multi-step plan step count out of bounds",
                            "is_destructive": True, "needs_confirmation": True,
                            "is_multi_step": False, "steps": []}
                severity_rank = {"SAFE": 0, "CAUTION": 1, "DANGER": 2}
                worst_risk = "SAFE"
                step_payloads: list[dict] = []
                for idx, step in enumerate(raw_steps, start=1):
                    step_cmd = str(getattr(step, "command", "") or "")
                    step_dest = bool(getattr(step, "is_destructive", False)) or destructive_command(step_cmd)
                    step_plan = CommandPlan(
                        step_cmd, target_cwd, target_shell, step_dest, float(translation.confidence), source_name
                    )
                    step_dec = assess_command(step_plan, safety_obj, active_policy)
                    if not step_dec.allowed or step_dec.risk_level == "BLOCKED":
                        return {"command": "", "risk_level": "BLOCKED", "confidence": 0.0,
                                "explanation": f"Step {idx} blocked: {step_dec.reason}",
                                "is_destructive": True, "needs_confirmation": True,
                                "is_multi_step": False, "steps": []}
                    step_scope_ok, step_scope_reason = self._check_scope_allowed(step_cmd)
                    if not step_scope_ok:
                        return {"command": "", "risk_level": "BLOCKED", "confidence": 0.0,
                                "explanation": f"Step {idx} blocked: {step_scope_reason}",
                                "is_destructive": True, "needs_confirmation": True,
                                "is_multi_step": False, "steps": []}
                    if severity_rank.get(step_dec.risk_level, 2) > severity_rank[worst_risk]:
                        worst_risk = step_dec.risk_level
                    step_payloads.append({
                        "order": int(getattr(step, "order", idx) or idx),
                        "command": step_cmd,
                        "explanation": str(getattr(step, "explanation", "") or ""),
                        "risk_level": step_dec.risk_level,
                        "is_destructive": step_dest,
                    })
                combined_plan = CommandPlan(
                    translation.command, target_cwd, target_shell,
                    any(s["is_destructive"] for s in step_payloads),
                    float(translation.confidence), source_name,
                )
                combined_dec = assess_command(combined_plan, safety_obj, active_policy)
                if not combined_dec.allowed or combined_dec.risk_level == "BLOCKED":
                    return {"command": "", "risk_level": "BLOCKED", "confidence": 0.0,
                            "explanation": f"Combined plan blocked: {combined_dec.reason}",
                            "is_destructive": True, "needs_confirmation": True,
                            "is_multi_step": False, "steps": []}
                combined_scope_ok, combined_scope_reason = self._check_scope_allowed(combined_plan.command)
                if not combined_scope_ok:
                    return {"command": "", "risk_level": "BLOCKED", "confidence": 0.0,
                            "explanation": f"Combined plan blocked: {combined_scope_reason}",
                            "is_destructive": True, "needs_confirmation": True,
                            "is_multi_step": False, "steps": []}
                if severity_rank.get(combined_dec.risk_level, 2) > severity_rank[worst_risk]:
                    worst_risk = combined_dec.risk_level
                return {
                    "command": combined_plan.command,
                    "explanation": translation.explanation,
                    "risk_level": worst_risk,
                    "confidence": combined_plan.confidence,
                    "is_destructive": any(s["is_destructive"] for s in step_payloads),
                    "needs_confirmation": True,
                    "plan_id": combined_plan.fingerprint,
                    "cwd": combined_plan.cwd,
                    "shell": combined_plan.shell,
                    "source": source_name,
                    "latency_ms": round(float(getattr(getattr(translation, "provenance", None), "latency_ms", 0.0) or 0.0), 1),
                    "is_multi_step": True,
                    "steps": step_payloads,
                }

            command_plan = CommandPlan(translation.command, target_cwd, target_shell,
                                       destructive, float(translation.confidence), source_name)
            decision = assess_command(
                command_plan,
                safety_obj,
                active_policy,
            )
            allowed = bool(decision.allowed)
            risk_level = decision.risk_level
            explanation = translation.explanation if allowed else decision.reason
            needs_confirmation = decision.needs_confirmation
            if allowed:
                scope_ok, scope_reason = self._check_scope_allowed(command_plan.command)
                if not scope_ok:
                    allowed = False
                    risk_level = "BLOCKED"
                    explanation = scope_reason
                    needs_confirmation = True
            return {"command": command_plan.command if allowed else "",
                    "explanation": explanation,
                    "risk_level": risk_level, "confidence": command_plan.confidence,
                    "is_destructive": destructive, "needs_confirmation": needs_confirmation,
                    "needs_clarification": False,
                    "suggestions": suggestions,
                    "plan_id": command_plan.fingerprint, "cwd": command_plan.cwd, "shell": command_plan.shell,
                    "source": source_name,
                    "latency_ms": round(float(getattr(getattr(translation, "provenance", None), "latency_ms", 0.0) or 0.0), 1)}

        elif method == "slash":
            cmd = params.get("command", "")
            raw_dir = params.get("cwd", "")
            shell_hint = params.get("shell")
            if raw_dir == "":
                raw_dir = os.getcwd()
            if (not isinstance(cmd, str) or not cmd.startswith("/") or len(cmd) > 10000
                or any(char in cmd for char in ('\x00', '\r', '\n'))
                or not isinstance(raw_dir, str)):
                return {"handled": False, "command": cmd if isinstance(cmd, str) else "", "output": "",
                        "error": "Invalid slash command or working directory"}
            is_abs_raw = os.path.isabs(raw_dir) or raw_dir.startswith("/")
            directory, _ = self._normalize_ipc_cwd(raw_dir, shell_hint)
            if not is_abs_raw or not directory or not os.path.isdir(directory):
                return {"handled": False, "command": cmd, "output": "",
                        "error": "Invalid slash command or working directory"}
            # Disallow control-plane/destructive mutations over IPC using canonical token parsing.
            if self._is_restricted_ipc_slash(cmd):
                return {"handled": False, "command": cmd, "output": "",
                        "error": "Command is restricted to the local interactive console"}
            from core.request_context import command_errors, command_request
            with command_request(os.path.abspath(directory)) as buf:
                handled = self.shell._handle_slash_command(cmd)
                errors = command_errors()
            return {
                "handled": handled,
                "command": cmd,
                "output": buf.getvalue(),
                "error": "\n".join(errors),
            }

        elif method == "diagnose_error":
            command = params.get("command", "")
            output = params.get("output", "")
            exit_code = params.get("exit_code", 1)
            shell = str(params.get("shell") or getattr(getattr(self.shell, "config", None), "default_shell", "") or "")

            try:
                fixer = getattr(self.shell, "fixer", None)
                if not fixer:
                    from intelligence.error_fixer import ErrorFixer
                    fixer = ErrorFixer(self.shell.llm, self.shell.history, self.shell.context)
                fix_result = fixer.fix(output, command, shell=shell)
                if fix_result:
                    auto_fix = getattr(fix_result, "fix_command", "") or getattr(fix_result, "fixed_command", "")
                    explanation = getattr(fix_result, "explanation", "") or getattr(fix_result, "root_cause", "Command failed with error")
                    category = getattr(fix_result, "root_cause", "") or getattr(fix_result, "category", "execution_error")
                    conf = float(getattr(fix_result, "confidence", 0.9) or 0.0)
                    risk_level = "SAFE"
                    needs_confirmation = False
                    if auto_fix:
                        try:
                            from intelligence.sanitizer import LLMSanitizer
                            san = LLMSanitizer().sanitize(auto_fix, user_input=command)
                            if not san.is_safe:
                                auto_fix = ""
                        except Exception:
                            auto_fix = ""
                    if auto_fix:
                        safety = getattr(self.shell, "safety", None)
                        if safety is not None:
                            try:
                                from intelligence.safety import RiskLevel
                                sres = safety.check(auto_fix)
                                risk_level = str(getattr(sres.risk_level, "value", sres.risk_level)).upper()
                                needs_confirmation = bool(sres.needs_confirmation) or risk_level in {"CAUTION", "DANGER"}
                                if sres.risk_level == RiskLevel.BLOCKED:
                                    auto_fix = ""
                            except Exception:
                                auto_fix = ""
                    if auto_fix:
                        active_policy = self._active_policy()
                        if active_policy is not None:
                            try:
                                policy_res = active_policy.evaluate(auto_fix)
                                if not getattr(policy_res, "allowed", False):
                                    auto_fix = ""
                            except Exception:
                                auto_fix = ""
                    if auto_fix:
                        scope_ok, _scope_reason = self._check_scope_allowed(auto_fix)
                        if not scope_ok:
                            auto_fix = ""
                    return {
                        "category": category,
                        "root_cause": explanation,
                        "auto_fix": auto_fix,
                        "confidence": conf,
                        "risk_level": risk_level,
                        "needs_confirmation": needs_confirmation,
                    }
            except Exception:
                pass

            return {
                "category": "general_error",
                "root_cause": f"Command '{command}' failed with exit code {exit_code}",
                "auto_fix": "",
                "confidence": 0.0,
            }

        elif method == "agent_plan":
            return {"task": params.get("task", ""), "steps": [],
                    "error": "Agent planning is retired; use supported local commands."}

        elif method == "ai_pipe":
            directive = params.get("directive", "@ai")
            prompt = params.get("prompt", "Analyze the following command output:")
            input_text = params.get("input_text", "")
            if not isinstance(directive, str) or not isinstance(prompt, str) or not isinstance(input_text, str):
                raise ValueError("directive, prompt, and input_text must be strings")
            if len(directive) > 64 or len(prompt) > 4000 or len(input_text) > 200_000:
                raise ValueError("ai_pipe input exceeds size limits")
            try:
                from intelligence.pii_scrubber import scrub
                safe_input = scrub(input_text[-4000:])
                safe_prompt = scrub(prompt)
            except Exception:
                safe_input = input_text[-4000:]
                safe_prompt = prompt

            full_prompt = f"{safe_prompt}\n\n```\n{safe_input}\n```" if safe_input.strip() else safe_prompt
            if directive == "@fix":
                full_prompt = f"Analyze the following compiler / execution error and provide ONLY the corrected command or patch instructions:\n\n```\n{safe_input}\n```"

            try:
                result = self._try_local_slm_pipe(directive, safe_prompt, safe_input)
                if result is None:
                    response = self.shell.llm.generate(
                        full_prompt,
                        system_prompt="You are NeuroShell AI Assistant. Provide precise, actionable developer analysis."
                    )
                    result = self._generation_result(response, directive)
                try:
                    from intelligence.pii_scrubber import scrub
                    if isinstance(result.get("response"), str):
                        result["response"] = scrub(result["response"])
                except Exception:
                    pass
                return result
            except Exception as exc:
                return {
                    "response": f"AI analysis failed: {str(exc)}",
                    "directive": directive,
                    "error": True,
                }

        elif method == "ai_pipe_stream":
            # Phase 2 (v5.10): token-streamed variant of ai_pipe. Tokens are
            # published on the SHM stream ring as they arrive from the LLM;
            # the JSON-RPC response returns AFTER the stream ends and carries
            # the full text as a fallback/verification copy.
            directive = params.get("directive", "@ai")
            prompt = params.get("prompt", "Analyze the following command output:")
            input_text = params.get("input_text", "")
            stream_id = params.get("stream_id", 0)
            if not isinstance(directive, str) or not isinstance(prompt, str) or not isinstance(input_text, str):
                raise ValueError("directive, prompt, and input_text must be strings")
            if len(directive) > 64 or len(prompt) > 4000 or len(input_text) > 200_000:
                raise ValueError("ai_pipe_stream input exceeds size limits")
            if type(stream_id) is not int or not (0 < stream_id <= 0xFFFFFFFF):
                raise ValueError("stream_id must be a positive uint32")
            try:
                from intelligence.pii_scrubber import scrub
                safe_input = scrub(input_text[-4000:])
                safe_prompt = scrub(prompt)
            except Exception:
                safe_input = input_text[-4000:]
                safe_prompt = prompt

            full_prompt = f"{safe_prompt}\n\n```\n{safe_input}\n```" if safe_input.strip() else safe_prompt
            if directive == "@fix":
                full_prompt = (
                    "Analyze the following compiler / execution error and provide "
                    f"ONLY the corrected command or patch instructions:\n\n```\n{safe_input}\n```"
                )

            return self._run_token_stream(
                stream_id, full_prompt, directive,
                safe_prompt=safe_prompt, safe_input=safe_input,
            )

        elif method in {'session', 'scope_check', 'scope_validate'}:
            manager = getattr(self.shell, 'session_state', None)
            if manager is None:
                raise RuntimeError('Session state unavailable; restart the Python service')
            if method == 'scope_validate':
                if set(params) != {'kind', 'value'}:
                    raise ValueError('scope_validate requires kind and value')
                return manager.validate(params['kind'], params['value'])
            if method == 'scope_check':
                if 'command' not in params or set(params) - {'command', 'cyber'}:
                    raise ValueError('scope_check requires a command')
                return manager.check(params['command'], params.get('cyber', False))
            return manager.update(params) if params else manager.snapshot()

        elif method == "settings":
            manager = getattr(self.shell, 'runtime_settings', None)
            if manager is None:
                raise RuntimeError('Settings service is unavailable; restart the Python service')
            return manager.update(params) if params else manager.snapshot()

        elif method == "status":
            snap = self._model_status_snapshot()
            return {
                "status": "ready",
                "provider": getattr(getattr(self.shell, "config", None), "llm", None)
                and getattr(self.shell.config.llm, "provider", "unknown")
                or "local",
                "model": snap["model_label"],
                "edition": getattr(self.shell, "edition", "standard"),
                "platform": sys.platform,
                "tier1_ready": snap["tier1_ready"],
                "tier2_ready": snap["tier2_ready"],
                "model_state": snap["model_state"],
                "models_dir": snap["models_dir"],
            }

        elif method == "reload_models":
            with self._models_lock:
                self._models_loading = True
                try:
                    from intelligence.local_slm import reload_local_slm
                    from intelligence.native_engine import reload_native_engine

                    engine = reload_native_engine()
                    reload_local_slm()
                    translator = getattr(self.shell, "translator", None)
                    if translator is not None:
                        translator._native_engine = engine
                finally:
                    self._models_loading = False
            snap = self._model_status_snapshot()
            return {
                "status": "ready",
                "provider": getattr(getattr(self.shell, "config", None), "llm", None)
                and getattr(self.shell.config.llm, "provider", "unknown")
                or "local",
                "model": snap["model_label"],
                "edition": getattr(self.shell, "edition", "standard"),
                "platform": sys.platform,
                "tier1_ready": snap["tier1_ready"],
                "tier2_ready": snap["tier2_ready"],
                "model_state": snap["model_state"],
                "models_dir": snap["models_dir"],
            }

        elif method == "explain_command":
            command = str(params.get("command") or "").strip()
            shell = str(params.get("shell") or getattr(getattr(self.shell, "config", None), "default_shell", "powershell"))
            if not command or len(command) > 4000 or "\x00" in command:
                raise ValueError("Invalid command to explain")
            # 1. Instant 0.1 ms offline Explainer database BEFORE waking 400 MB llama-server.
            has_pipe_chain = any(op in command for op in ("|", "&&", "||", ";", "$("))
            if not has_pipe_chain:
                try:
                    from intelligence.explainer import Explainer
                    exp = getattr(self.shell, "explainer", None) or Explainer()
                    offline = exp.explain(command)
                    if offline and offline.source not in {"none", "llm"} and offline.summary:
                        return {"explanation": offline.summary, "latency_ms": 0.2, "source": f"explainer:{offline.source}"}
                except Exception:
                    pass
            llm_cfg = getattr(getattr(self.shell, "config", None), "llm", None)
            slm_allowed = (
                os.environ.get("NEUROSHELL_DISABLE_SLM", "").strip().lower() not in {"1", "true", "yes"}
                and (llm_cfg is None or getattr(llm_cfg, "slm_enabled", True))
            )
            if slm_allowed:
                try:
                    from intelligence.local_slm import get_local_slm
                    slm = get_local_slm()
                    if slm.is_available():
                        expl, ms = slm.explain_command(command, shell=shell)
                        if expl:
                            return {"explanation": expl, "latency_ms": round(ms, 1), "source": "explainer_lora"}
                except Exception:
                    pass
            try:
                from intelligence.explainer import Explainer
                exp = getattr(self.shell, "explainer", None) or Explainer()
                offline = exp.explain(command)
                if offline and offline.source != "none" and offline.summary:
                    return {"explanation": offline.summary, "latency_ms": 0.2, "source": f"explainer:{offline.source}"}
            except Exception:
                pass
            safety = getattr(self.shell, "safety", None)
            risk_hint = safety.check(command).reason if safety else "Inspect arguments and flags before running."
            return {"explanation": f"Runs in {shell}: {risk_hint}", "latency_ms": 0.1, "source": "heuristic"}

        elif method == "assess_command":
            from core.command_policy import CommandPlan, assess_command
            from intelligence.action_contract import destructive_command
            command = str(params.get("command") or "").strip()
            if not command or len(command) > 10000 or "\x00" in command:
                return {"allowed": False, "risk_level": "BLOCKED", "needs_confirmation": True,
                        "is_destructive": True, "reason": "Empty or invalid command"}
            shell = str(params.get("shell") or getattr(getattr(self.shell, "config", None), "default_shell", "powershell"))
            norm_dir, logical_dir = self._normalize_ipc_cwd(params.get("cwd"), shell)
            cwd = logical_dir or norm_dir or os.getcwd()
            destructive = destructive_command(command)
            plan = CommandPlan(command, cwd, shell, destructive, 1.0, "user_edit")
            active_policy = self._active_policy()
            decision = assess_command(plan, getattr(self.shell, "safety", None), active_policy)
            allowed = bool(decision.allowed)
            risk_level = decision.risk_level
            needs_confirmation = bool(decision.needs_confirmation)
            reason = decision.reason
            if allowed:
                scope_ok, scope_reason = self._check_scope_allowed(command)
                if not scope_ok:
                    allowed = False
                    risk_level = "BLOCKED"
                    needs_confirmation = True
                    reason = scope_reason
            return {
                "allowed": allowed,
                "risk_level": risk_level,
                "needs_confirmation": needs_confirmation,
                "is_destructive": destructive,
                "reason": reason,
            }

        elif method == "record_translation":
            query = str(params.get("query") or "").strip()
            command = str(params.get("command") or "").strip()
            shell = str(params.get("shell") or getattr(getattr(self.shell, "config", None), "default_shell", "powershell"))
            raw_exit = params.get("exit_code", 0)
            if raw_exit is None or raw_exit == "":
                exit_code = 0
            elif isinstance(raw_exit, bool):
                raise ValueError("exit_code must be an integer")
            elif isinstance(raw_exit, int):
                exit_code = raw_exit
            elif isinstance(raw_exit, str) and raw_exit.strip().lstrip("+-").isdigit():
                exit_code = int(raw_exit.strip())
            else:
                raise ValueError("exit_code must be an integer")
            translator = getattr(self.shell, "translator", None)
            recorded = False
            if translator is not None:
                if hasattr(translator, "set_last_execution"):
                    translator.set_last_execution(command, exit_code)
                if exit_code == 0 and query and command and hasattr(translator, "record_successful_translation"):
                    recorded = bool(translator.record_successful_translation(query, command, shell=shell))
            return {"recorded": recorded}

        else:
            raise _MethodNotFoundError(f"Unsupported method '{method}'")


def _runtime_fingerprint() -> tuple[tuple[str, int, int], ...]:
    """Capture mtime/size of core daemon/model files to auto-recycle stale processes."""
    root = Path(__file__).resolve().parent.parent
    watched = (
        "models/native_ai/manifest.json",
        "core/ipc_server.py",
        "intelligence/translator.py",
        "intelligence/native_engine.py",
        "intelligence/local_slm.py",
        "intelligence/safety.py",
        "config.py",
    )
    entries: list[tuple[str, int, int]] = []
    for rel in watched:
        path = root / rel
        try:
            st = path.stat()
            entries.append((rel, int(st.st_mtime_ns), int(st.st_size)))
        except OSError:
            entries.append((rel, -1, -1))
    return tuple(entries)


if __name__ == "__main__":
    from main import NeuroShell

    app = NeuroShell(start_ipc=False)
    # One listener owns the endpoint; a second process fails ownership without
    # making a blocking probe against the existing daemon.
    server = NamedPipeServer(app, local_authority=True)
    app.ipc_server = server
    server.start()

    def _warm_local_models() -> None:
        with server._models_lock:
            server._models_loading = True
            try:
                from intelligence.local_slm import get_local_slm
                from intelligence.native_engine import get_native_engine

                engine = get_native_engine()
                get_local_slm()
                translator = getattr(app, "translator", None)
                if translator is not None:
                    translator._native_engine = engine
            except Exception:
                pass
            finally:
                server._models_loading = False

    threading.Thread(target=_warm_local_models, daemon=True, name="ModelWarmup").start()
    boot_fingerprint = _runtime_fingerprint()
    ticks = 0

    try:
        while server.running:
            time.sleep(1)
            ticks += 1
            if ticks % 2 == 0 and server.active_client_count() == 0:
                if _runtime_fingerprint() != boot_fingerprint:
                    break
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        server.stop()
        app._stop_background_services()
