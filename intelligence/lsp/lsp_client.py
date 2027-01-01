"""Bounded, thread-safe JSON-RPC transport for local language servers."""
import json
import logging
import queue
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from typing import IO, Any

_log = logging.getLogger(__name__)


class LSPClient:
    MAX_MESSAGE = 4 * 1024 * 1024
    MAX_PENDING = 64

    def __init__(self, server_command: list[str]):
        self.server_command = server_command
        self.process: subprocess.Popen[bytes] | None = None
        self._request_id = 1
        self._callbacks: dict[int, Callable[[dict[str, Any]], None]] = {}
        self._lock = threading.Lock()
        self._writes: queue.Queue[bytes | None] = queue.Queue(maxsize=self.MAX_PENDING)
        self._reader_thread: threading.Thread | None = None
        self._writer_thread: threading.Thread | None = None

    def start(self):
        if self.process is not None:
            raise RuntimeError('Language server is already started')
        self._writes = queue.Queue(maxsize=self.MAX_PENDING)
        process = subprocess.Popen(self.server_command, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0)
        self.process = process
        self._reader_thread = threading.Thread(target=self._read_loop, args=(process,), daemon=True)
        self._writer_thread = threading.Thread(target=self._write_loop, args=(process, self._writes), daemon=True)
        self._reader_thread.start()
        self._writer_thread.start()

    def _fail_pending(self, message: str):
        with self._lock:
            callbacks = list(self._callbacks.values())
            self._callbacks.clear()
        for callback in callbacks:
            callback({'error': message})

    def stop(self):
        process = self.process
        if process is None:
            return
        self.process = None
        self._fail_pending('LSP server stopped')
        try:
            self._writes.put_nowait(None)
        except queue.Full:
            pass
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
        for thread in (self._reader_thread, self._writer_thread):
            if thread is not None and thread is not threading.current_thread():
                thread.join(timeout=2)
        for pipe in (process.stdin, process.stdout):
            if pipe:
                pipe.close()

    @classmethod
    def _read_frame(cls, stream: IO[bytes]) -> dict[str, Any] | None:
        headers: dict[bytes, bytes] = {}
        header_bytes = 0
        while True:
            line = stream.readline(8193)
            if not line:
                if not headers:
                    return None
                raise EOFError('Incomplete LSP header')
            header_bytes += len(line)
            if len(line) > 8192 or header_bytes > 32768:
                raise ValueError('LSP header exceeds limit')
            if line in (b'\r\n', b'\n'):
                break
            name, value = line.split(b':', 1)
            key = name.strip().lower()
            if key in headers:
                raise ValueError('Duplicate LSP header')
            headers[key] = value.strip()
        length = int(headers.get(b'content-length', b'-1'))
        if not 0 <= length <= cls.MAX_MESSAGE:
            raise ValueError('Invalid LSP Content-Length')
        body = bytearray()
        while len(body) < length:
            chunk = stream.read(length-len(body))
            if not chunk:
                raise EOFError('Incomplete LSP body')
            body.extend(chunk)
        data = json.loads(body)
        if not isinstance(data, dict):
            raise ValueError('LSP message must be an object')
        return data

    def _read_loop(self, process: subprocess.Popen[bytes]):
        assert process.stdout is not None
        try:
            while True:
                data = self._read_frame(process.stdout)
                if data is None:
                    break
                request_id = data.get('id')
                with self._lock:
                    callback = self._callbacks.pop(request_id, None) if isinstance(request_id, int) else None
                if callback:
                    callback(data)
        except (ValueError, OSError, EOFError) as exc:
            _log.warning('Language server transport closed: %s', exc)
            if process.poll() is None:
                process.terminate()
        finally:
            self._fail_pending('Language server connection closed')

    def _write_loop(self, process: subprocess.Popen[bytes], writes: queue.Queue[bytes | None]):
        assert process.stdin is not None
        try:
            while process.poll() is None:
                try:
                    frame = writes.get(timeout=.1)
                except queue.Empty:
                    continue
                if frame is None:
                    break
                process.stdin.write(frame)
                process.stdin.flush()
        except (OSError, ValueError):
            self._fail_pending('Language server write failed')

    def send_request(self, method: str, params: dict, timeout=5) -> dict[str, Any]:
        process = self.process
        if process is None or process.poll() is not None:
            return {'error': 'LSP server not running'}
        responses: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=1)
        deadline = time.monotonic()+max(0, timeout)
        with self._lock:
            if len(self._callbacks) >= self.MAX_PENDING:
                return {'error': 'Language server is busy'}
            request_id = self._request_id
            self._request_id += 1
            self._callbacks[request_id] = responses.put_nowait
        try:
            body = json.dumps({'jsonrpc':'2.0','id':request_id,'method':method,'params':params},
                              ensure_ascii=False).encode('utf-8')
            if len(body) > self.MAX_MESSAGE:
                return {'error': 'LSP request exceeds limit'}
            frame = f'Content-Length: {len(body)}\r\n\r\n'.encode('ascii')+body
            self._writes.put(frame, timeout=max(0,deadline-time.monotonic()))
            return responses.get(timeout=max(0,deadline-time.monotonic()))
        except (queue.Empty, queue.Full):
            return {'error': 'Timeout'}
        finally:
            with self._lock:
                self._callbacks.pop(request_id, None)

    def initialize(self, root_uri: str):
        return self.send_request('initialize', {'processId': None, 'rootUri':root_uri, 'capabilities':{}})

    def get_definition(self, file_uri: str, line: int, character: int):
        return self.send_request('textDocument/definition', {
            'textDocument': {'uri':file_uri}, 'position':{'line':line,'character':character}})

    def get_references(self, file_uri: str, line: int, character: int, include_declaration: bool = True):
        return self.send_request('textDocument/references', {
            'textDocument': {'uri': file_uri},
            'position': {'line': line, 'character': character},
            'context': {'includeDeclaration': include_declaration},
        })
