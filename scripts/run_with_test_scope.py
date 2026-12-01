"""Run a native test against a private real scope service, never operator state."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.ipc_server import NamedPipeServer
from core.scope_client import check_scope
from core.session_state import SessionState


def main(argv=None):
    command = list(sys.argv[1:] if argv is None else argv)
    if not command:
        raise ValueError('A native test command is required')
    with tempfile.TemporaryDirectory(prefix='ns-native-scope-') as temporary:
        endpoint = (r'\\.\pipe\ns-native-' + uuid.uuid4().hex if os.name == 'nt' else
                    str(Path(temporary) / 'ipc.sock'))
        shell = SimpleNamespace(edition='standard')
        shell.session_state = SessionState(shell)
        service = NamedPipeServer(shell, pipe_name=endpoint if os.name == 'nt' else None,
                                  socket_path=Path(endpoint) if os.name != 'nt' else None)
        service.start()
        try:
            deadline = time.monotonic() + 5
            while True:
                try:
                    check_scope('command', 'echo ready', endpoint=endpoint, timeout=.5)
                    break
                except PermissionError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(.02)
            env = {**os.environ, 'NEUROSHELL_IPC_ENDPOINT': endpoint, 'NEUROSHELL_PYTHON': sys.executable,
                   'NEUROSHELL_ROOT': str(ROOT), 'NEUROSHELL_DATA_DIR': temporary,
                   'USERPROFILE': temporary, 'HOME': temporary}
            # Explicit pipes preserve native diagnostics under CREATE_NO_WINDOW.
            result = subprocess.run(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    creationflags=(subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0))
            sys.stdout.flush()
            sys.stdout.buffer.write(result.stdout)
            sys.stdout.buffer.flush()
            if result.returncode:
                print(f'Native test exited with status {result.returncode} (0x{result.returncode & 0xffffffff:08x})', file=sys.stderr)
            return result.returncode
        finally:
            service.stop()


if __name__ == '__main__':
    raise SystemExit(main())
