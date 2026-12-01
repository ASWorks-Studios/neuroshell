"""Render NeuroShell's own Python modules independently of the caller's cwd."""
from __future__ import annotations

import re
import sys
from pathlib import Path

from core.shell_syntax import quote_argument, shell_name

_VALID_MODULE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*$")


def module_arguments(module: str, arguments: list[str]) -> list[str]:
    if not isinstance(module, str) or not _VALID_MODULE_RE.fullmatch(module):
        raise ValueError(f"Invalid Python module name: {module!r}")
    root = Path(__file__).resolve().parents[1]
    command = [sys.executable, '-I', '-X', 'utf8']
    if (root / 'pyproject.toml').is_file() and (root / 'main.py').is_file():
        command += ['-c', "import runpy,sys; sys.path.insert(0,sys.argv.pop(1)); runpy.run_module(sys.argv.pop(1),run_name='__main__',alter_sys=True)", str(root), module]
    else:
        command += ['-m', module]
    return [*command, *arguments]


def module_command(module: str, arguments: list[str], shell: str) -> str:
    command = ' '.join(quote_argument(value, shell) for value in module_arguments(module, arguments))
    return ('& ' if shell_name(shell) in {'powershell', 'pwsh'} else '') + command
