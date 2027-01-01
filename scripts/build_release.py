"""Build and test the C++ host, then assemble a complete runtime bundle."""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.install_runtime import validate_supported_runtime
from scripts.prepare_release import assemble_bundle


def build_host(build: Path, jobs: int = 2) -> Path:
    if jobs < 1:
        raise ValueError('Build jobs must be positive')
    build.mkdir(parents=True, exist_ok=False)
    cmake_cmd = [
        'cmake', '-S', str(ROOT), '-B', str(build), '-DCMAKE_BUILD_TYPE=Release',
        '-DNEUROSHELL_BUILD_TESTS=ON', f'-DPython3_EXECUTABLE={sys.executable}',
    ]
    pubkey = (
        os.environ.get('NEUROSHELL_UPDATE_PUBKEY')
        or os.environ.get('NEUROSHELL_RELEASE_PUBLIC_KEY')
        or ''
    ).strip()
    if pubkey:
        if len(pubkey) != 64 or any(c not in '0123456789abcdefABCDEF' for c in pubkey):
            raise ValueError('NEUROSHELL_UPDATE_PUBKEY must be a 64-character hex Ed25519 public key')
        cmake_cmd.append(f'-DNEUROSHELL_UPDATE_PUBKEY={pubkey.lower()}')
    subprocess.run(cmake_cmd, check=True)
    subprocess.run(['cmake', '--build', str(build), '--config', 'Release', '--parallel', str(jobs)], check=True)
    subprocess.run(['ctest', '--test-dir', str(build), '-C', 'Release', '--output-on-failure'], check=True)
    host = build / ('Release/NeuroShell.exe' if os.name == 'nt' else 'neuroshell')
    if not host.is_file():
        raise FileNotFoundError(f'Native build did not produce a host: {host}')
    return host


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='New complete runtime bundle directory')
    parser.add_argument('--model-dir', type=Path)
    parser.add_argument('--wheelhouse', type=Path)
    parser.add_argument('--jobs', type=int, default=2)
    args = parser.parse_args(argv)
    try:
        if args.output.exists():
            raise FileExistsError('Output already exists; use a new bundle directory')
        validate_supported_runtime()
        with tempfile.TemporaryDirectory(prefix='neuroshell-native-build-') as temporary:
            host = build_host(Path(temporary) / 'native', args.jobs)
            bundle = assemble_bundle(host, args.output, model_dir=args.model_dir, wheelhouse=args.wheelhouse)
        print(f'Built and verified runtime bundle: {bundle}')
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f'Release build failed: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
