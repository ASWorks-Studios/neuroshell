"""Enforce a visible per-module/type-error budget for existing typing debt."""
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def main():
    command = [sys.executable, '-m', 'mypy', 'config.py', 'main.py', 'nlp/', 'operations/',
               '--ignore-missing-imports', '--no-error-summary', '--no-pretty', '--platform', 'win32']
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    if result.returncode not in (0, 1):
        print(result.stdout, result.stderr)
        return result.returncode
    if result.returncode and not re.search(r':\d+(?::\d+)?: error:', result.stdout):
        print(result.stdout, result.stderr)
        print("Type checker did not produce diagnostics; the check did not complete.")
        return result.returncode
    actual = Counter()
    for line in result.stdout.splitlines():
        match = re.match(r'(.+?):\d+(?::\d+)?: error: .*?\[([^]]+)\]$', line)
        if match:
            actual[match[1].replace('\\', '/') + '|' + match[2]] += 1
        elif ': error:' in line:
            print(line)
            return 1
    baseline = json.loads((ROOT/'scripts/type_debt.json').read_text(encoding='utf-8'))
    new = {key: count - baseline.get(key, 0) for key, count in actual.items() if count > baseline.get(key, 0)}
    print(f'Existing mypy debt: {sum(actual.values())} diagnostics (budget {sum(baseline.values())}).')
    if new:
        print(result.stdout)
        print('New or increased typing debt:', json.dumps(new, indent=2))
        return 1
    # New execution contracts must typecheck without inheriting the legacy budget.
    return subprocess.call([sys.executable, '-m', 'mypy', '--follow-imports=skip',
        'core/mcp_transport.py', 'core/command_policy.py', 'core/scope_client.py', 'core/scoped_network.py', 'core/session_state.py',
        'intelligence/action_contract.py', 'intelligence/model_artifacts.py', 'intelligence/local_slm.py',
        'scripts/install_runtime.py', 'scripts/prepare_release.py', 'scripts/build_release.py',
        'scripts/archive_release.py', 'scripts/build_windows_msi.py'], cwd=ROOT)

if __name__ == '__main__':
    raise SystemExit(main())
