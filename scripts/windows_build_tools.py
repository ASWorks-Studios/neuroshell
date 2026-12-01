"""Build-only pip shim for Windows restricted-token Python 3.12 temp ACLs.

This never changes global/site Python. Its temporary directories are forced
under an explicit, owned build directory with inherited ACLs (mode 0755).
No runtime/installer uses this shim. All install commands must use --target.
"""
from __future__ import annotations

import os
import runpy
import sys
import tempfile
import uuid
from pathlib import Path


def main() -> None:
    root = Path(sys.argv[1]).resolve()
    if not root.is_dir() or root.is_symlink():
        raise ValueError('Existing owned build temp required')
    arguments = sys.argv[2:]
    if 'install' in arguments and '--target' not in arguments and '--dry-run' not in arguments:
        raise ValueError('Build pip install must use --target or --dry-run')
    for name in ('TEMP', 'TMP', 'TMPDIR'):
        os.environ[name] = str(root)
    tempfile.tempdir = str(root)

    def temporary(suffix=None, prefix=None, dir=None):
        # pip/PEP517 descendants get inherited TEMP, but nested PEP517 runs are
        # avoided by explicit --no-build-isolation after staging build deps.
        parent = Path(dir).resolve() if dir is not None else root
        if not parent.is_relative_to(root) or parent.is_symlink():
            raise ValueError('Temp directory escaped owned build workspace')
        for part in (suffix, prefix):
            if part and any(c in str(part) for c in '/\\:'):
                raise ValueError('Unsafe temporary directory name')
        path = parent / ((prefix or 'tmp') + uuid.uuid4().hex + (suffix or ''))
        path.mkdir(mode=0o755)
        return str(path)

    tempfile.mkdtemp = temporary
    buildtools = root / 'buildtools'
    if buildtools.is_dir():
        sys.path.insert(0, str(buildtools))
        os.environ['PYTHONPATH'] = str(buildtools)
    sys.argv = ['pip', '--isolated', '--disable-pip-version-check', *arguments]
    runpy.run_module('pip', run_name='__main__')


if __name__ == '__main__':
    main()
