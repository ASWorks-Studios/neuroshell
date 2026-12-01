"""Cancellable Windows message-pipe I/O with explicit pointer-sized ABI types.

Imported only on Windows. Each operation owns its OVERLAPPED storage until the
kernel has completed or acknowledged cancellation, including during shutdown.
"""
from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes


class OVERLAPPED(ctypes.Structure):
    _fields_ = [("Internal", ctypes.c_size_t), ("InternalHigh", ctypes.c_size_t),
                ("Offset", wintypes.DWORD), ("OffsetHigh", wintypes.DWORD),
                ("hEvent", wintypes.HANDLE)]


class SECURITY_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("nLength", wintypes.DWORD),
                ("lpSecurityDescriptor", ctypes.c_void_p),
                ("bInheritHandle", wintypes.BOOL)]


class _SID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD)]


class _TOKEN_USER(ctypes.Structure):
    _fields_ = [("User", _SID_AND_ATTRIBUTES)]


kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
_SIGNATURES = {
    "CreateFileW": (wintypes.HANDLE, [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
        ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]),
    "SetNamedPipeHandleState": (wintypes.BOOL, [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD)]),
    "CreateNamedPipeW": (wintypes.HANDLE, [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
        wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]),
    "CreateEventW": (wintypes.HANDLE, [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]),
    "ConnectNamedPipe": (wintypes.BOOL, [wintypes.HANDLE, ctypes.POINTER(OVERLAPPED)]),
    "CancelIoEx": (wintypes.BOOL, [wintypes.HANDLE, ctypes.POINTER(OVERLAPPED)]),
    "GetOverlappedResult": (wintypes.BOOL, [wintypes.HANDLE, ctypes.POINTER(OVERLAPPED),
        ctypes.POINTER(wintypes.DWORD), wintypes.BOOL]),
    "WaitForSingleObject": (wintypes.DWORD, [wintypes.HANDLE, wintypes.DWORD]),
    "DisconnectNamedPipe": (wintypes.BOOL, [wintypes.HANDLE]),
    "CloseHandle": (wintypes.BOOL, [wintypes.HANDLE]),
    "GetCurrentProcess": (wintypes.HANDLE, []),
    "LocalFree": (ctypes.c_void_p, [ctypes.c_void_p]),
}
for _name in ("ReadFile", "WriteFile"):
    _SIGNATURES[_name] = (wintypes.BOOL, [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(OVERLAPPED)])
for _name, (_restype, _argtypes) in _SIGNATURES.items():
    getattr(kernel32, _name).restype = _restype
    getattr(kernel32, _name).argtypes = _argtypes

_ADVAPI_SIGNATURES = {
    "OpenProcessToken": (wintypes.BOOL, [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]),
    "GetTokenInformation": (wintypes.BOOL, [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p,
        wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]),
    "ConvertSidToStringSidW": (wintypes.BOOL, [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]),
    "ConvertStringSecurityDescriptorToSecurityDescriptorW": (wintypes.BOOL, [wintypes.LPCWSTR,
        wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.DWORD)]),
    "GetSecurityInfo": (wintypes.DWORD, [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p)]),
    "EqualSid": (wintypes.BOOL, [ctypes.c_void_p, ctypes.c_void_p]),
}
for _name, (_restype, _argtypes) in _ADVAPI_SIGNATURES.items():
    getattr(advapi32, _name).restype = _restype
    getattr(advapi32, _name).argtypes = _argtypes

INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
FILE_FLAG_OVERLAPPED = 0x40000000
FILE_FLAG_FIRST_PIPE_INSTANCE = 0x00080000
SECURITY_SQOS_PRESENT = 0x00100000
SECURITY_ANONYMOUS = 0x00000000
SDDL_REVISION_1 = 1
TOKEN_QUERY = 0x0008
TOKEN_USER_INFO_CLASS = 1
SE_KERNEL_OBJECT = 6
OWNER_SECURITY_INFORMATION = 0x00000001
ERROR_IO_PENDING = 997
ERROR_MORE_DATA = 234
ERROR_PIPE_CONNECTED = 535


def _current_user_token_buffer():
    """Return a ctypes buffer holding TOKEN_USER for the current process."""
    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), TOKEN_QUERY, ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        needed = wintypes.DWORD(0)
        advapi32.GetTokenInformation(token, TOKEN_USER_INFO_CLASS, None, 0, ctypes.byref(needed))
        if needed.value == 0:
            raise ctypes.WinError(ctypes.get_last_error())
        buf = ctypes.create_string_buffer(needed.value)
        if not advapi32.GetTokenInformation(token, TOKEN_USER_INFO_CLASS, buf, needed.value, ctypes.byref(needed)):
            raise ctypes.WinError(ctypes.get_last_error())
        return buf
    finally:
        kernel32.CloseHandle(token)


def current_user_sid_string() -> str:
    """Return the SDDL string SID (e.g. 'S-1-5-21-...') of the current user."""
    buf = _current_user_token_buffer()
    tu = ctypes.cast(buf, ctypes.POINTER(_TOKEN_USER)).contents
    sid_str_ptr = wintypes.LPWSTR()
    if not advapi32.ConvertSidToStringSidW(tu.User.Sid, ctypes.byref(sid_str_ptr)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return str(sid_str_ptr.value)
    finally:
        kernel32.LocalFree(ctypes.cast(sid_str_ptr, ctypes.c_void_p))


def create_owner_only_security_attributes() -> tuple[SECURITY_ATTRIBUTES, ctypes.c_void_p]:
    """Build SECURITY_ATTRIBUTES with a Protected DACL granting access only to the current user."""
    sid_str = current_user_sid_string()
    # Protected DACL ('P') blocks inherited ACEs; only the current user SID has generic access.
    sddl = f"D:P(A;;GA;;;{sid_str})"
    sd_ptr = ctypes.c_void_p()
    if not advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
        sddl, SDDL_REVISION_1, ctypes.byref(sd_ptr), None
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    sa = SECURITY_ATTRIBUTES(
        nLength=ctypes.sizeof(SECURITY_ATTRIBUTES),
        lpSecurityDescriptor=sd_ptr.value,
        bInheritHandle=False,
    )
    return sa, sd_ptr


def free_security_descriptor(sd_ptr: ctypes.c_void_p | None) -> None:
    if sd_ptr and sd_ptr.value:
        kernel32.LocalFree(sd_ptr)


def verify_handle_owner(handle) -> None:
    """Verify a kernel object handle (such as a Named Pipe) is owned by the current user."""
    owner_sid = ctypes.c_void_p()
    sd_ptr = ctypes.c_void_p()
    err = advapi32.GetSecurityInfo(
        handle,
        SE_KERNEL_OBJECT,
        OWNER_SECURITY_INFORMATION,
        ctypes.byref(owner_sid),
        None,
        None,
        None,
        ctypes.byref(sd_ptr),
    )
    if err != 0:
        raise ctypes.WinError(err)
    try:
        if not owner_sid.value:
            raise PermissionError("IPC endpoint owner could not be verified")
        buf = _current_user_token_buffer()
        tu = ctypes.cast(buf, ctypes.POINTER(_TOKEN_USER)).contents
        if not advapi32.EqualSid(owner_sid, tu.User.Sid):
            raise PermissionError("IPC endpoint is not owned by the current user")
    finally:
        if sd_ptr.value:
            kernel32.LocalFree(sd_ptr)


def _operation(handle, stopped: threading.Event, timeout: float | None, initiate):
    event = kernel32.CreateEventW(None, True, False, None)
    if not event:
        raise ctypes.WinError(ctypes.get_last_error())
    overlapped = OVERLAPPED(hEvent=event)
    transferred = wintypes.DWORD()
    pending = False
    try:
        if stopped.is_set():
            raise InterruptedError("IPC server stopped")
        success = initiate(ctypes.byref(overlapped), ctypes.byref(transferred))
        error = 0 if success else ctypes.get_last_error()
        if error in (0, ERROR_MORE_DATA):
            # ReadFile may leave its byte-count output at zero when an
            # overlapped message completes immediately with ERROR_MORE_DATA.
            # The completion record is authoritative for the partial chunk.
            success = kernel32.GetOverlappedResult(handle, ctypes.byref(overlapped),
                                                 ctypes.byref(transferred), False)
            error = 0 if success else ctypes.get_last_error()
        if error == ERROR_IO_PENDING:
            pending = True
            deadline = None if timeout is None else time.monotonic() + timeout
            while True:
                if stopped.is_set():
                    raise InterruptedError("IPC server stopped")
                if deadline is not None and time.monotonic() >= deadline:
                    raise TimeoutError("IPC client timed out")
                wait = kernel32.WaitForSingleObject(event, 50)
                if wait == 0:
                    success = kernel32.GetOverlappedResult(handle, ctypes.byref(overlapped),
                                                         ctypes.byref(transferred), False)
                    error = 0 if success else ctypes.get_last_error()
                    pending = False
                    break
                if wait != 258:  # WAIT_TIMEOUT
                    raise ctypes.WinError(ctypes.get_last_error())
        if error not in (0, ERROR_MORE_DATA, ERROR_PIPE_CONNECTED):
            raise ctypes.WinError(error)
        return transferred.value, error
    finally:
        if pending:
            kernel32.CancelIoEx(handle, ctypes.byref(overlapped))
            # The kernel must release both the OVERLAPPED and the data buffer
            # before Python can free them or close their completion event.
            kernel32.GetOverlappedResult(handle, ctypes.byref(overlapped), ctypes.byref(transferred), True)
        kernel32.CloseHandle(event)


def connect(handle, stopped: threading.Event):
    _operation(handle, stopped, None, lambda ov, count: kernel32.ConnectNamedPipe(handle, ov))


def read(handle, size: int, stopped: threading.Event, timeout: float) -> tuple[bytes, bool]:
    buffer = ctypes.create_string_buffer(size)
    count, error = _operation(handle, stopped, timeout,
        lambda ov, transferred: kernel32.ReadFile(handle, buffer, size, transferred, ov))
    return buffer.raw[:count], error == ERROR_MORE_DATA


def write(handle, data: bytes, stopped: threading.Event, timeout: float):
    count, _ = _operation(handle, stopped, timeout,
        lambda ov, transferred: kernel32.WriteFile(handle, data, len(data), transferred, ov))
    if count != len(data):
        raise OSError("Incomplete IPC message write")
