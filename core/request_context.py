"""Request-local paths and output capture without changing process-wide cwd."""
from __future__ import annotations

import io
import sys
import threading
from contextlib import contextmanager
from contextvars import ContextVar

_directory: ContextVar[str | None] = ContextVar('request_directory', default=None)
_output: ContextVar[io.StringIO | None] = ContextVar('request_output', default=None)
_errors: ContextVar[list[str] | None] = ContextVar('request_errors', default=None)
_stream_lock = threading.RLock()
_captures = 0


def requested_directory() -> str | None:
    return _directory.get()


def record_command_error(message: str) -> None:
    errors = _errors.get()
    if errors is not None:
        errors.append(message)


def command_errors() -> list[str]:
    return list(_errors.get() or [])


class _RequestStream:
    def __init__(self, original):
        self.original = original

    def write(self, text):
        destination = _output.get()
        return (destination if destination is not None else self.original).write(text)

    def flush(self):
        destination = _output.get()
        return (destination if destination is not None else self.original).flush()

    def __getattr__(self, name):
        return getattr(self.original, name)


@contextmanager
def command_request(directory: str):
    """Capture this request's prints while other threads retain their output."""
    global _captures
    buffer = io.StringIO()
    with _stream_lock:
        if _captures == 0:
            sys.stdout = _RequestStream(sys.stdout)
            sys.stderr = _RequestStream(sys.stderr)
        _captures += 1
    path_token = _directory.set(directory)
    output_token = _output.set(buffer)
    error_token = _errors.set([])
    try:
        yield buffer
    finally:
        _errors.reset(error_token)
        _output.reset(output_token)
        _directory.reset(path_token)
        with _stream_lock:
            _captures -= 1
            if _captures == 0:
                if isinstance(sys.stdout, _RequestStream):
                    sys.stdout = sys.stdout.original
                if isinstance(sys.stderr, _RequestStream):
                    sys.stderr = sys.stderr.original
