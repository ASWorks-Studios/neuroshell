"""Bounded local project inventory; metadata is not a vulnerability assessment."""
from __future__ import annotations

import os
from pathlib import Path

IGNORED_DIRECTORIES = {'.git', '.venv', 'venv', 'node_modules', '__pycache__', 'build', 'dist'}


def inspect_project(directory: Path, *, limit: int = 2000) -> dict:
    if limit < 1:
        raise ValueError('Inventory limit must be positive')
    root = directory.resolve(strict=True)
    if not root.is_dir():
        raise ValueError('Project target must be a directory')
    files: list[str] = []
    errors: list[str] = []
    truncated = False
    for current, directories, names in os.walk(root, followlinks=False, onerror=lambda exc: errors.append(str(exc))):
        directories[:] = sorted(name for name in directories if name not in IGNORED_DIRECTORIES
                                and not (Path(current) / name).is_symlink()
                                and not getattr(Path(current) / name, 'is_junction', lambda: False)())
        for name in sorted(names):
            path = Path(current) / name
            if path.is_symlink():
                continue
            if len(files) >= limit:
                truncated = True
                break
            files.append(path.relative_to(root).as_posix())
        if truncated:
            break
    lowered = {name.lower() for name in files}
    return {'directory': str(root), 'files': files, 'truncated': truncated, 'errors': errors,
            'has_ci': any(name.startswith('.github/workflows/') and name.endswith(('.yml', '.yaml')) for name in lowered),
            'has_security_policy': bool(lowered & {'security.md', '.github/security.md', 'docs/security.md'}),
            'has_license': bool(lowered & {'license', 'license.md', 'license.txt', 'copying'})}
