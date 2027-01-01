"""Live checks against the daemon's temporary engagement authority.

No cached grants, fallback editions, or automatic daemon restarts: losing the
authority during an operation must never reset a cyber session to standard.
"""
from __future__ import annotations

import json
import math
import os
import socket
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from core.ipc_protocol import decode_message

_local_state: Any = None
MAX_REPLY = 1024 * 1024


def bind_local_state(state: Any) -> None:
    """The daemon checks locally, including work delegated to its own threads."""
    global _local_state
    _local_state = state


class _ServerAuthority:
    def __init__(self, server: Any):
        self.server = server

    def validate(self, kind: str, value: str) -> dict:
        if not self.server.running:
            raise RuntimeError('Local scope service stopped')
        return self.server.shell.session_state.validate(kind, value)


def bind_local_server(server: Any) -> None:
    """Called only after this process has acquired endpoint ownership."""
    bind_local_state(_ServerAuthority(server))


def _verify_unix_peer_uid(sock: socket.socket) -> None:
    """Verify the connected AF_UNIX peer process runs as the current effective UID.

    Eliminates the lstat-then-connect TOCTOU race by querying kernel peer credentials
    on the live connected socket before transmitting any request bytes.
    """
    if not hasattr(os, 'geteuid'):
        return
    expected_uid = os.geteuid()

    # Linux: SO_PEERCRED -> struct ucred { pid_t pid; uid_t uid; gid_t gid; }
    if hasattr(socket, 'SO_PEERCRED'):
        import struct
        creds = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('=iII'))
        _pid, peer_uid, _peer_gid = struct.unpack('=iII', creds)
        if peer_uid != expected_uid:
            raise PermissionError(
                f'IPC peer UID mismatch: connected peer uid {peer_uid} != current uid {expected_uid}'
            )
        return

    # macOS / BSD: getpeereid(fd, &euid, &egid) via libc, or LOCAL_PEERCRED
    import ctypes
    import ctypes.util

    libc_name = ctypes.util.find_library('c') or ('libSystem.B.dylib' if sys.platform == 'darwin' else 'libc.so')
    try:
        libc = ctypes.CDLL(libc_name, use_errno=True)
        getpeereid = getattr(libc, 'getpeereid', None)
        if getpeereid is not None:
            getpeereid.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32)]
            getpeereid.restype = ctypes.c_int
            euid = ctypes.c_uint32()
            egid = ctypes.c_uint32()
            if getpeereid(sock.fileno(), ctypes.byref(euid), ctypes.byref(egid)) != 0:
                err = ctypes.get_errno()
                raise PermissionError(f'Failed to verify IPC peer credentials via getpeereid (errno={err})')
            if euid.value != expected_uid:
                raise PermissionError(
                    f'IPC peer UID mismatch: connected peer uid {euid.value} != current uid {expected_uid}'
                )
            return
    except PermissionError:
        raise
    except Exception as exc:
        raise PermissionError(f'Unable to verify IPC peer credentials on {sys.platform}: {exc}') from exc

    raise PermissionError(f'Platform {sys.platform} does not expose Unix socket peer credentials')


def _exchange(endpoint: str, payload: bytes, timeout: float) -> bytes:
    deadline = time.monotonic() + timeout

    def remaining() -> float:
        value = deadline - time.monotonic()
        if value <= 0:
            raise TimeoutError('Scope service timed out')
        return value

    if sys.platform != 'win32':
        import stat
        st = os.lstat(endpoint)
        if not stat.S_ISSOCK(st.st_mode):
            raise PermissionError('IPC endpoint is not a Unix domain socket')
        if hasattr(os, 'geteuid') and st.st_uid != os.geteuid():
            raise PermissionError('IPC endpoint is not owned by the current user')
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(remaining())
            client.connect(endpoint)
            _verify_unix_peer_uid(client)
            client.settimeout(remaining())
            client.sendall(payload + b'\n')
            reply = bytearray()
            while b'\n' not in reply:
                client.settimeout(remaining())
                chunk = client.recv(min(65536, MAX_REPLY + 1 - len(reply)))
                if not chunk:
                    raise OSError('Scope service closed without a complete response')
                reply.extend(chunk)
                if len(reply) > MAX_REPLY:
                    raise ValueError('Scope response is too large')
            return bytes(reply).split(b'\n', 1)[0]

    import ctypes
    from ctypes import wintypes

    from core import windows_pipe as pipe
    # SECURITY_SQOS_PRESENT | SECURITY_ANONYMOUS prevents a spoofed pipe server from impersonating the client.
    open_flags = pipe.FILE_FLAG_OVERLAPPED | pipe.SECURITY_SQOS_PRESENT | pipe.SECURITY_ANONYMOUS
    while True:
        handle = pipe.kernel32.CreateFileW(endpoint, 0xC0000000, 0, None, 3, open_flags, None)
        if handle != pipe.INVALID_HANDLE_VALUE:
            break
        error = ctypes.get_last_error()
        if error not in (2, 231):  # A listener may be between pipe instances. Never replay an issued request.
            raise ctypes.WinError(error)
        time.sleep(min(.01, remaining()))
    try:
        pipe.verify_handle_owner(handle)
        mode = wintypes.DWORD(2)  # PIPE_READMODE_MESSAGE
        if not pipe.kernel32.SetNamedPipeHandleState(handle, ctypes.byref(mode), None, None):
            raise ctypes.WinError(ctypes.get_last_error())
        stopped = threading.Event()
        pipe.write(handle, payload, stopped, remaining())
        reply = bytearray()
        while True:
            chunk, more = pipe.read(handle, min(65536, MAX_REPLY + 1 - len(reply)), stopped, remaining())
            reply.extend(chunk)
            if len(reply) > MAX_REPLY:
                raise ValueError('Scope response is too large')
            if not more:
                return bytes(reply)
    finally:
        pipe.kernel32.CloseHandle(handle)


def _request(method: str, params: dict, endpoint: str | None, timeout: float) -> dict:
    address = endpoint or os.environ.get('NEUROSHELL_IPC_ENDPOINT') or (
        r'\\.\pipe\neuroshell_ipc' if os.name == 'nt' else str(Path.home() / '.neuroshell' / 'ipc.sock'))
    request_id = uuid.uuid4().hex
    request = {'jsonrpc': '2.0', 'id': request_id, 'method': method, 'params': params}
    response = decode_message(_exchange(address, json.dumps(request).encode('utf-8'), timeout))
    if not isinstance(response, dict) or response.get('jsonrpc') != '2.0' or response.get('id') != request_id:
        raise ValueError('Invalid scope-service response')
    if 'error' in response:
        error = response['error']
        raise ValueError(error.get('message', 'Session request rejected') if isinstance(error, dict) else 'Invalid service error')
    return _validate_state(response.get('result'))


def _validate_state(result: Any) -> dict:
    if (not isinstance(result, dict) or type(result.get('protocol')) is not int
            or result['protocol'] != 1 or type(result.get('revision')) is not int or result['revision'] < 0
            or result.get('edition') not in ('standard', 'cyber')
            or type(result.get('planning')) is not bool
            or not isinstance(result.get('scope'), dict)
            or type(result['scope'].get('enabled')) is not bool
            or type(result['scope'].get('strict')) is not bool
            or not isinstance(result['scope'].get('targets'), list)
            or not all(isinstance(target, str) and target for target in result['scope']['targets'])):
        raise ValueError('Invalid session state')
    return result


def session_request(values: dict | None = None, *, endpoint: str | None = None, timeout: float = 5.0) -> dict:
    """Read/update the selected authority. A failed mutation is never replayed."""
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError('Scope timeout must be positive and finite')
    try:
        return _request('session', {} if values is None else values, endpoint, timeout)
    except OSError as exc:
        raise PermissionError('Session service unavailable; reconnect before changing edition or scope') from exc


def check_scope(kind: str, value: str, *, endpoint: str | None = None, timeout: float = 5.0) -> dict:
    """Return a validated live decision; unavailable/old services fail closed."""
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError('Scope timeout must be positive and finite')
    try:
        if _local_state is not None and endpoint is None:
            result = _local_state.validate(kind, value)
        else:
            result = _request('scope_validate', {'kind': kind, 'value': value}, endpoint, timeout)
        result = _validate_state(result)
        if (type(result.get('allowed')) is not bool or not isinstance(result.get('reason'), str)
                or (result['planning'] and result['allowed'])):
            raise ValueError('Invalid scope decision')
        return result
    except Exception as exc:
        raise PermissionError('Scope service unavailable or incompatible; start or restart the Python '
                              'service and review the session scope before retrying') from exc


def require_scope(kind: str, value: str) -> dict:
    result = check_scope(kind, value)
    if not result['allowed']:
        raise PermissionError(result['reason'])
    return result
