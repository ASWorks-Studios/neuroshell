"""Run benign scripts through a built native executable in a temporary workspace."""
from __future__ import annotations

import argparse
import json
import os
import shutil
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


def verify(host: Path, output: Path) -> int:
    from config import Config
    from core.ipc_server import NamedPipeServer
    from core.session_state import SessionState
    from intelligence.safety import SafetyChecker

    host = host.resolve()
    candidates = ['powershell', 'pwsh', 'cmd', 'C:/Program Files/Git/bin/bash.exe'] if os.name == 'nt' else ['sh', 'bash', 'zsh']
    rows = []
    with tempfile.TemporaryDirectory(prefix='neuroshell_native_') as state:
        root = Path(state)
        data_dir = root / 'data'
        data_dir.mkdir(parents=True, exist_ok=True)
        endpoint = rf'\\.\pipe\nsh_native_{uuid.uuid4().hex}' if os.name == 'nt' else str(root / 'ipc.sock')

        old_data_dir = os.environ.get('NEUROSHELL_DATA_DIR')
        os.environ['NEUROSHELL_DATA_DIR'] = str(data_dir)
        config = Config()
        shell_stub = SimpleNamespace(
            config=config,
            safety=SafetyChecker(config),
            edition='standard',
        )
        shell_stub.session_state = SessionState(shell_stub)
        service = NamedPipeServer(
            shell_stub,
            pipe_name=endpoint if os.name == 'nt' else None,
            socket_path=Path(endpoint) if os.name != 'nt' else None,
        )
        env = dict(
            os.environ,
            NEUROSHELL_IPC_ENDPOINT=endpoint,
            NEUROSHELL_DATA_DIR=str(data_dir),
            HF_HUB_OFFLINE='1',
            TRANSFORMERS_OFFLINE='1',
        )
        try:
            service.start()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if os.name == 'nt':
                    import ctypes
                    ready = ctypes.windll.kernel32.WaitNamedPipeW(endpoint, 50)
                else:
                    ready = Path(endpoint).exists()
                if ready:
                    break
                if service._start_error:
                    raise RuntimeError(service._start_error)
                time.sleep(0.02)
            else:
                raise RuntimeError('Isolated IPC listener did not become ready')

            for shell in candidates:
                if not shutil.which(shell):
                    continue
                dialect = Path(shell).stem.lower()
                ps = dialect in {'powershell', 'pwsh'}
                cmd = dialect == 'cmd'
                scripts = [
                    ('literal_semicolon', "Write-Output 'a;b'" if ps else 'echo a;b' if cmd else "printf '%s' 'a;b'", 'a;b', 0),
                    ('multiline', "Write-Output alpha\nWrite-Output beta" if ps else '@echo off\necho alpha\necho beta' if cmd else "printf 'alpha\\n'\nprintf 'beta\\n'", 'beta', 0),
                    ('unicode', "Write-Output 'नमस्ते café'" if ps else 'echo नमस्ते café' if cmd else "printf '%s' 'नमस्ते café'", 'नमस्ते café', 0),
                    ('exit_status', 'exit /b 7' if cmd else 'exit 7', '', 7),
                    ('option_literal', 'echo --cyber', '--cyber', 0),
                    ('create_literal', "New-Item -ItemType File -Path 'café;two words.txt' | Out-Null" if ps else 'type nul > "café;two words.txt"' if cmd else "touch -- 'café;two words.txt'", '', 0),
                ]
                for name, script, expected, code in scripts:
                    target = root / 'café;two words.txt'
                    if name == 'create_literal' and target.exists():
                        target.unlink()
                    try:
                        result = subprocess.run(
                            [str(host), '--shell', shell, '-c', script],
                            cwd=root,
                            env=env,
                            stdin=subprocess.DEVNULL,
                            capture_output=True,
                            text=True,
                            encoding='utf-8',
                            errors='replace',
                            timeout=15,
                        )
                        passed = result.returncode == code and expected in result.stdout
                        if name == 'create_literal':
                            passed = passed and target.is_file()
                        rows.append({
                            'shell': shell,
                            'case': name,
                            'passed': passed,
                            'exit_code': result.returncode,
                            'stdout': result.stdout,
                            'stderr': result.stderr,
                        })
                    except subprocess.TimeoutExpired:
                        rows.append({'shell': shell, 'case': name, 'passed': False, 'error': 'timeout'})
        finally:
            service.stop()
            service._pool.shutdown(wait=True)
            if old_data_dir is None:
                os.environ.pop('NEUROSHELL_DATA_DIR', None)
            else:
                os.environ['NEUROSHELL_DATA_DIR'] = old_data_dir

    report = {'host': str(host), 'passed': sum(row['passed'] for row in rows), 'total': len(rows), 'rows': rows}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps({'passed': report['passed'], 'total': report['total']}))
    return 0 if rows and all(row['passed'] for row in rows) else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    raise SystemExit(verify(args.host, args.output))
