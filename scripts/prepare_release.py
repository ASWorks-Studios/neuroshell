"""Assemble a complete platform bundle without exposing partial build output."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from __version__ import __version__
from intelligence.model_artifacts import REQUIRED, validate_manifest
from scripts.install_runtime import (
    clean_environment,
    is_link,
    machine_name,
    sha256,
    validate_supported_runtime,
    verify_bundle,
    verify_wheel_retirement,
)


def stage_model(destination: Path, model_dir: Path | None = None) -> None:
    from intelligence.model_artifacts import SLM_FILES

    required = REQUIRED | {'manifest.json'}
    destination.mkdir(parents=True)
    if model_dir is not None:
        if is_link(model_dir) or any(is_link(model_dir / name) for name in required):
            raise ValueError('Linked model artifacts are unsupported')
        validate_manifest(model_dir)
        for name in required:
            shutil.copyfile(model_dir / name, destination / name)
        for name in SLM_FILES:
            src = model_dir / name
            if src.exists() and not is_link(src):
                shutil.copyfile(src, destination / name)
    else:
        url = os.environ.get('NEUROSHELL_MODEL_BUNDLE_URL', '')
        expected = os.environ.get('NEUROSHELL_MODEL_BUNDLE_SHA256', '')
        if not url.startswith('https://') or not re.fullmatch('[0-9a-fA-F]{64}', expected):
            raise ValueError('Set a trusted HTTPS model bundle URL and SHA256, or pass --model-dir')
        with tempfile.TemporaryFile() as archive:
            digest = hashlib.sha256()
            with urllib.request.urlopen(url, timeout=60) as response:
                if not response.geturl().startswith('https://'):
                    raise ValueError('Model download redirected away from HTTPS')
                size = 0
                while chunk := response.read(1024 * 1024):
                    size += len(chunk)
                    if size > 1024**3:
                        raise ValueError('Model archive exceeds 1 GiB')
                    archive.write(chunk)
                    digest.update(chunk)
            if digest.hexdigest() != expected.lower():
                raise ValueError('Model archive checksum mismatch')
            archive.seek(0)
            with zipfile.ZipFile(archive) as bundle:
                if set(bundle.namelist()) != required or len(bundle.infolist()) != len(required):
                    raise ValueError('Model archive must contain exactly the five runtime files')
                if sum(entry.file_size for entry in bundle.infolist()) > 2 * 1024**3:
                    raise ValueError('Expanded model archive exceeds 2 GiB')
                for name in required:
                    with bundle.open(name) as source, (destination / name).open('wb') as target:
                        shutil.copyfileobj(source, target)
    validate_manifest(destination)


def stage_wheels(destination: Path, wheelhouse: Path | None = None) -> None:
    destination.mkdir()
    env = clean_environment(destination.parent)
    pip = [sys.executable, '-I', '-m', 'pip', '--isolated', '--disable-pip-version-check']
    if wheelhouse is None:
        subprocess.run([*pip, 'wheel', str(ROOT), '--no-deps', '--wheel-dir', str(destination)], check=True, env=env, timeout=600)
    else:
        if is_link(wheelhouse):
            raise ValueError('Linked wheelhouse is unsupported')
        for wheel in wheelhouse.iterdir():
            if not wheel.is_file() or is_link(wheel) or wheel.suffix != '.whl':
                raise ValueError(f'Wheelhouse must contain only regular wheel files: {wheel.name}')
            shutil.copyfile(wheel, destination / wheel.name)
    wheels = list(destination.glob('neuroshell-*.whl'))
    if len(wheels) != 1 or not wheels[0].name.startswith(f'neuroshell-{__version__}-'):
        raise ValueError('A unique NeuroShell wheel matching the source version is required')
    verify_wheel_retirement(list(destination.glob('*.whl')))
    requirement = f'{wheels[0]}[native]'
    if wheelhouse is None:
        download_cmd = [*pip, 'download', requirement, '--only-binary=:all:', '--dest', str(destination)]
        constraints_file = ROOT / 'scripts' / 'windows-runtime-constraints.txt'
        if os.name == 'nt' and constraints_file.is_file():
            download_cmd += ['-c', str(constraints_file)]
        subprocess.run(download_cmd, check=True, env=env, timeout=600)
    # Recheck newly downloaded transitive wheels before the offline resolver.
    verify_wheel_retirement(list(destination.glob('*.whl')))
    # Resolve all transitive dependencies from these exact files before publishing.
    subprocess.run([*pip, 'install', '--dry-run', '--ignore-installed', '--no-index',
                    '--find-links', str(destination), requirement], check=True, env=env, timeout=120)


def assemble_bundle(host: Path, output: Path, *, model_dir: Path | None = None,
                    wheelhouse: Path | None = None) -> Path:
    validate_supported_runtime()
    if is_link(host) or not host.is_file():
        raise ValueError('An existing regular native host is required')
    host = host.resolve()
    output = output.absolute()
    if output.exists() or is_link(output):
        raise FileExistsError(f'Output already exists: {output}')
    result = subprocess.run([str(host), '--version'], check=True, capture_output=True, text=True, timeout=15)
    if not result.stdout.startswith(f'NeuroShell v{__version__} '):
        raise ValueError('Native host version does not match the source version')
    output.parent.mkdir(parents=True, exist_ok=True)
    lock = output.parent / f'.{output.name}.build.lock'
    with lock.open('x', encoding='utf-8') as stream:
        stream.write(str(os.getpid()))
    try:
        with tempfile.TemporaryDirectory(prefix=f'.{output.name}-', dir=output.parent) as temporary:
            staged = Path(temporary) / 'bundle'
            staged.mkdir()
            stage_model(staged / 'models/native_ai', model_dir)
            stage_wheels(staged / 'wheels', wheelhouse)
            host_name = 'NeuroShell.exe' if os.name == 'nt' else 'neuroshell-host'
            shutil.copy2(host, staged / host_name)
            shutil.copyfile(ROOT / 'scripts/install_runtime.py', staged / 'install_runtime.py')
            shutil.copyfile(ROOT / 'docs/PRODUCTION.md', staged / 'README.md')
            shutil.copyfile(ROOT / 'LICENSE.txt', staged / 'LICENSE.txt')
            notices_file = ROOT / 'THIRD_PARTY_NOTICES.md'
            if notices_file.is_file():
                shutil.copyfile(notices_file, staged / 'THIRD_PARTY_NOTICES.md')
            (staged / 'bundle-info.json').write_text(json.dumps({'schema': 1, 'version': __version__,
                'python': '3.12', 'platform': sys.platform, 'machine': machine_name()}, indent=2), encoding='utf-8')
            if os.name != 'nt':
                launcher = staged / 'neuroshell'
                launcher.write_text(
                    '#!/bin/sh\n'
                    'set -eu\n'
                    'self="$0"\n'
                    'while [ -L "$self" ]; do\n'
                    '  link=$(readlink "$self")\n'
                    '  case "$link" in\n'
                    '    /*) self="$link" ;;\n'
                    '    *)  self="$(dirname -- "$self")/$link" ;;\n'
                    '  esac\n'
                    'done\n'
                    'root=$(CDPATH= cd -- "$(dirname -- "$self")" && pwd)\n'
                    'export NEUROSHELL_PYTHON="$root/.venv/bin/python"\n'
                    'export NEUROSHELL_MODEL_DIR="$root/models/native_ai"\n'
                    'exec "$root/neuroshell-host" "$@"\n',
                    encoding='utf-8',
                )
                launcher.chmod(0o755)
            inventory = {p.relative_to(staged).as_posix(): sha256(p) for p in sorted(staged.rglob('*')) if p.is_file()}
            (staged / 'bundle-files.json').write_text(json.dumps(inventory, indent=2) + '\n', encoding='utf-8')
            verify_bundle(staged)
            if output.exists() or is_link(output):
                raise FileExistsError(f'Output appeared during build: {output}')
            staged.rename(output)
    finally:
        lock.unlink()
    return output


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', type=Path, required=True, help='Host built and tested for this source revision')
    parser.add_argument('--output', type=Path, required=True, help='New bundle directory; existing output is preserved')
    parser.add_argument('--model-dir', type=Path, help='Trusted local model directory with a valid manifest')
    parser.add_argument('--wheelhouse', type=Path, help='Complete local wheel set for offline assembly')
    args = parser.parse_args(argv)
    try:
        print(assemble_bundle(args.host, args.output, model_dir=args.model_dir, wheelhouse=args.wheelhouse))
    except (OSError, ValueError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
        print(f'Bundle assembly failed: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
