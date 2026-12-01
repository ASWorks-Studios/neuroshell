"""Assemble an unsigned, self-contained Windows x64 candidate (no system install).

The complete private CPython runtime, application/dependency wheels, and exact
verified model set are assembled in a new directory. Hashes detect corruption,
not publisher authenticity. Redistribution rights/signing are separate gates.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import uuid
import zipfile
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from __version__ import __version__
from intelligence.model_artifacts import validate_manifest
from scripts.install_runtime import (
    MODEL_FILES,
    clean_environment,
    is_link,
    read_json,
    sha256,
    validate_supported_runtime,
    verify_wheel_retirement,
)
from scripts.prepare_release import stage_model
from scripts.windows_pe_audit import (
    NUMPY_VENDORED_VC_RUNTIME,
    VC_RUNTIME_FILES,
    audit_pe_runtime_imports,
)

PYTHON_RELATIVE = 'runtime/python.exe'
MODEL_RELATIVE = 'runtime/share/neuroshell/models/native_ai'
PTH = 'Lib\nLib/site-packages\nDLLs\nimport site\n'
NATIVE_RUNTIME_PINS = {'numpy': '2.4.3', 'onnxruntime': '1.31.0', 'tokenizers': '0.22.2'}
CONSTRAINTS = ROOT / 'scripts/windows-runtime-constraints.txt'
HASH_NAME = 'bundle-files.json'
REQUIRED = {
    'NeuroShell.exe', 'bundle-info.json', 'runtime/python.exe',
    'runtime/python312.dll', 'runtime/python3.dll', 'runtime/python312._pth',
    'runtime/LICENSE.txt', 'runtime/Lib/encodings/__init__.py',
    'LICENSE', 'LICENSE.txt', 'THIRD_PARTY_NOTICES.md', 'docs/MODEL_PROVENANCE.md', 'docs/MODEL_PROVENANCE.artifacts.json',
    'runtime/Lib/sitecustomize.py', 'docs/PE_IMPORT_AUDIT.json',
    'licenses/visual-cpp-runtime-LICENSE.txt',
    'assets/icon.ico', 'assets/logo.png', 'assets/logo.svg',
    'licenses/tokenizers-0.22.2-LICENSE', 'licenses/README.md',
    'licenses/visual-cpp-2015-2022-runtime-LICENSE.rtf',
    'licenses/visual-cpp-2015-2022-runtime-PROVENANCE.json',
} | {f'{MODEL_RELATIVE}/{name}' for name in MODEL_FILES} | {
    prefix + name for prefix in ('', 'runtime/') for name in VC_RUNTIME_FILES}


@contextmanager
def staging_directory(parent: Path, prefix: str):
    """An owned same-filesystem stage; avoid Windows mode-0700 ACL regressions."""
    path = parent / (prefix + uuid.uuid4().hex)
    path.mkdir(mode=0o755)
    try:
        yield path
    finally:
        if path.exists() and not is_link(path):
            shutil.rmtree(path)


def require_pe_x64(path: Path) -> None:
    with path.open('rb') as stream:
        if stream.read(2) != b'MZ':
            raise ValueError(f'Not a Windows executable: {path.name}')
        stream.seek(0x3c)
        offset = struct.unpack('<I', stream.read(4))[0]
        stream.seek(offset)
        if stream.read(6) != b'PE\0\0\x64\x86':
            raise ValueError(f'Not an x64 Windows PE: {path.name}')


def files_under(root: Path) -> set[str]:
    if is_link(root) or not root.is_dir():
        raise ValueError('Bundle root must be a regular directory')
    found: set[str] = set()
    for parent, directories, files in os.walk(root, followlinks=False):
        base = Path(parent)
        for name in directories + files:
            if is_link(base / name):
                raise ValueError(f'Linked bundle path: {name}')
        for name in files:
            path = base / name
            if not path.is_file():
                raise ValueError('Non-regular bundle file')
            found.add(path.relative_to(root).as_posix())
    return found


def safe_relative(name: str) -> bool:
    path = PurePosixPath(name)
    return bool(name and not path.is_absolute() and str(path) == name
                and '..' not in path.parts and not any(c in name for c in '\\:\0')
                and not any(ord(c) < 32 for c in name)
                and all(not part.endswith((' ', '.')) and not re.fullmatch(
                    r'(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?', part, re.I)
                    for part in path.parts))


def verify_windows_bundle(root: Path) -> dict[str, str]:
    """Verify exact self-contained payload; no execution or authenticity claim."""
    if is_link(root):
        raise ValueError('Linked bundle root')
    root = root.resolve()
    if (root / '.venv').exists() or is_link(root / '.venv'):
        raise ValueError('Bundle files differ from inventory: bootstrap .venv forbidden')
    if is_link(root / HASH_NAME):
        raise ValueError('Linked inventory')
    inventory = read_json(root / HASH_NAME)
    if not isinstance(inventory, dict) or not inventory or not REQUIRED <= inventory.keys():
        raise ValueError('Incomplete self-contained bundle inventory')
    if HASH_NAME in inventory:
        raise ValueError('Inventory cannot hash itself')
    for name, digest in inventory.items():
        if (not isinstance(name, str) or not safe_relative(name)
                or not isinstance(digest, str) or len(digest) != 64
                or any(c not in '0123456789abcdef' for c in digest)):
            raise ValueError('Invalid inventory entry')
    if len(inventory) != len({name.casefold() for name in inventory}):
        raise ValueError('Case-colliding bundle paths')
    if files_under(root) != set(inventory) | {HASH_NAME}:
        raise ValueError('Bundle files differ from inventory')
    for name, digest in inventory.items():
        if sha256(root / name) != digest:
            raise ValueError(f'Bundle integrity failure: {name}')
    info = read_json(root / 'bundle-info.json')
    if (not isinstance(info, dict) or info.get('schema') != 2
            or info.get('self_contained') is not True or info.get('platform') != 'win32'
            or info.get('machine') != 'x86_64' or info.get('python') != '3.12'
            or info.get('python_relative') != PYTHON_RELATIVE
            or info.get('model_relative') != MODEL_RELATIVE
            or not isinstance(info.get('version'), str) or not info['version']):
        raise ValueError('Unsupported self-contained bundle contract')
    vc_hashes = {name: inventory[name] for name in VC_RUNTIME_FILES}
    if any(inventory['runtime/' + name] != digest for name, digest in vc_hashes.items()):
        raise ValueError('Inconsistent app-local Visual C++ runtime copies')
    if (info.get('vc_runtime_sha256') != vc_hashes
            or info.get('vc_runtime_license_sha256') != inventory['licenses/visual-cpp-runtime-LICENSE.txt']):
        raise ValueError('Visual C++ runtime metadata differs from inventory')
    if info.get('native_runtime_pins') != NATIVE_RUNTIME_PINS:
        raise ValueError('Native runtime metadata differs from version pins')
    if (root / 'runtime/python312._pth').read_text(encoding='utf-8') != PTH:
        raise ValueError('Private Python search path is not isolated/relative')
    for path in ('NeuroShell.exe', PYTHON_RELATIVE, 'runtime/python312.dll'):
        require_pe_x64(root / path)
    if {p.name for p in (root / MODEL_RELATIVE).iterdir()} != MODEL_FILES:
        raise ValueError('Model payload must contain exactly five runtime artifacts')
    validate_manifest(root / MODEL_RELATIVE)
    return inventory


def copy_vc_runtime(source: Path, license_file: Path, destination: Path) -> dict[str, str]:
    if is_link(source) or not source.is_dir():
        raise ValueError('Regular official x64 Visual C++ redistributable directory required')
    if is_link(license_file) or not license_file.is_file() or license_file.stat().st_size < 100:
        raise ValueError('Genuine Visual C++ redistributable license file required')
    hashes = {}
    for name in sorted(VC_RUNTIME_FILES):
        path = source / name
        if is_link(path) or not path.is_file():
            raise ValueError(f'Missing official Visual C++ runtime: {name}')
        require_pe_x64(path)
        hashes[name] = sha256(path)
    (destination / 'licenses').mkdir(exist_ok=True)
    shutil.copyfile(license_file, destination / 'licenses/visual-cpp-runtime-LICENSE.txt')
    for name in sorted(VC_RUNTIME_FILES):
        for parent in (destination, destination / 'runtime'):
            shutil.copyfile(source / name, parent / name)
            if sha256(parent / name) != hashes[name]:
                raise ValueError('Visual C++ runtime changed while copying')
    return hashes


def copy_private_python(source: Path, destination: Path) -> None:
    """Copy standard CPython only; never inherit developer site-packages/venv."""
    required = ('python.exe', 'pythonw.exe', 'python3.dll', 'python312.dll',
                'vcruntime140.dll', 'vcruntime140_1.dll', 'LICENSE.txt')
    if is_link(source) or (source / 'pyvenv.cfg').exists():
        raise ValueError('A real, unlinked CPython base installation is required')
    for name in required:
        path = source / name
        if is_link(path) or not path.is_file():
            raise ValueError(f'Missing or linked CPython file: {name}')
    require_pe_x64(source / 'python.exe')
    require_pe_x64(source / 'python312.dll')
    destination.mkdir()
    for name in required:
        shutil.copyfile(source / name, destination / name)
    for name in ('Lib', 'DLLs'):
        tree = source / name
        if is_link(tree) or not tree.is_dir():
            raise ValueError(f'Missing or linked CPython library tree: {name}')
        def ignore(directory, names, *, tree=tree, name=name):
            ignored = {'__pycache__', 'sitecustomize.py', 'usercustomize.py',
                       '_tkinter.pyd', 'tcl86t.dll', 'tk86t.dll'}
            ignored.update(item for item in names if item.endswith(('.pyc', '.pth')))
            if Path(directory) == tree and name == 'Lib':
                ignored |= {'site-packages', 'test', 'idlelib', 'ensurepip', 'tkinter'}
            for item in set(names) - ignored:
                if is_link(Path(directory) / item):
                    raise ValueError('Linked CPython library input')
            return set(names) & ignored
        shutil.copytree(tree, destination / name, ignore=ignore)
    (destination / 'Lib/site-packages').mkdir(exist_ok=True)
    (destination / 'python312._pth').write_text(PTH, encoding='utf-8', newline='\n')
    (destination / 'Lib/sitecustomize.py').write_text(
        '# Private immutable runtime: do not create bytecode beside bundled sources.\n'
        'import sys\nsys.dont_write_bytecode = True\n', encoding='utf-8')


def smoke_private_runtime(root: Path) -> None:
    env = clean_environment(root)
    env.pop('NEUROSHELL_MODEL_DIR', None)
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    code = (
        "import sys; from pathlib import Path; "
        "import config, onnxruntime, tokenizers; from cpp_engine import cpp_engine_core; "
        "import intelligence.native_engine as native; "
        "p=Path(sys.prefix).resolve(); assert sys.flags.isolated; "
        "assert all(Path(m.__file__).resolve().is_relative_to(p) for m in "
        "(config,onnxruntime,tokenizers,cpp_engine_core,native)); "
        "assert all(Path(s).resolve().is_relative_to(p) for s in sys.path); "
        "e=native.NativeEngine(); status=e.get_status(); "
        "assert e.models_dir.resolve()==p/'share/neuroshell/models/native_ai'; "
        "assert status['backend']=='onnx' and status['ready'] and status['artifacts_verified'],status; "
        "print('PRIVATE_RUNTIME_SMOKE_OK',sys.version.split()[0])")
    with staging_directory(root.parent, '.external-smoke-') as outside:
        # Absolute paths only; remove Python/path/source/model inherited overrides.
        env['PATH'] = str(Path(os.environ['SystemRoot']) / 'System32')
        subprocess.run([str(root / PYTHON_RELATIVE), '-I', '-B', '-c', code],
                       cwd=outside, env=env, check=True, timeout=180)


def build_pip(arguments: list[str], work: Path, *, timeout: int = 600) -> None:
    """Invoke only isolated build tools, never install into the developer Python."""
    scratch = work / 'pip-temp'
    scratch.mkdir(exist_ok=True)
    env = clean_environment(work)
    env.pop('NEUROSHELL_MODEL_DIR', None)
    subprocess.run([sys.executable, '-I', str(ROOT / 'scripts/windows_build_tools.py'),
                    str(scratch), *arguments], check=True, cwd=work, env=env, timeout=timeout)


def stage_clean_source(destination: Path) -> None:
    """Avoid stale build/lib browser assets and developer native extensions."""
    destination.mkdir()
    for name in ('setup.py', 'pyproject.toml', '__version__.py', 'config.py', 'main.py',
                 'neuroshell_cli.py', 'server.py', 'README.md', 'LICENSE', 'LICENSE.txt'):
        source = ROOT / name
        if is_link(source) or not source.is_file():
            raise ValueError(f'Required source missing/linked: {name}')
        shutil.copyfile(source, destination / name)
    for name in ('core', 'llm', 'nlp', 'intelligence', 'observability', 'learning',
                 'resilience', 'help', 'ui', 'extensions', 'operations', 'deploy',
                 'editions', 'scripts', 'cpp_engine'):
        def ignore(directory, names):
            ignored = {item for item in names if (
                item in {'__pycache__', '.pytest_cache', 'build', 'dist'}
                or item.endswith(('.pyc', '.pyd', '.so', '.egg-info')))}
            if Path(directory) == ROOT / 'ui':
                ignored.add('web')
            for item in set(names) - ignored:
                if is_link(Path(directory) / item):
                    raise ValueError('Linked build source')
            return set(names) & ignored
        source = ROOT / name
        if is_link(source) or not source.is_dir():
            raise ValueError(f'Required source directory missing/linked: {name}')
        shutil.copytree(source, destination / name, ignore=ignore)


def verify_native_wheel_pins(wheels: list[Path]) -> None:
    native = {}
    for wheel in wheels:
        parts = wheel.name.split('-')
        if len(parts) > 2 and parts[0] in NATIVE_RUNTIME_PINS:
            if parts[0] in native:
                raise ValueError('Duplicate native runtime wheel')
            native[parts[0]] = parts[1]
    if native != NATIVE_RUNTIME_PINS:
        raise ValueError('Native runtime wheels do not match reviewed version pins')


def stage_candidate_wheels(destination: Path, wheelhouse: Path | None) -> None:
    destination.mkdir()
    expected = {f'{name}=={version}' for name, version in NATIVE_RUNTIME_PINS.items()}
    observed = {line.strip() for line in CONSTRAINTS.read_text().splitlines()
                if line.strip() and not line.lstrip().startswith('#')}
    if observed != expected:
        raise ValueError('Native runtime constraints differ from reviewed version pins')
    work = destination.parent
    if wheelhouse is None:
        # PEP517 build isolation's child tempdirs hit the restricted-token 0700
        # issue. Stage build requirements privately, then turn only that off.
        import tomllib
        requirements = tomllib.loads((ROOT / 'pyproject.toml').read_text())['build-system']['requires']
        build_pip(['install', '--only-binary=:all:', '--no-compile', '--target',
                   str(work / 'pip-temp/buildtools'), *requirements], work)
        source = work / 'source'
        stage_clean_source(source)
        build_pip(['wheel', str(source), '--no-build-isolation', '--no-deps',
                   '--wheel-dir', str(destination)], work)
    else:
        if is_link(wheelhouse):
            raise ValueError('Linked wheelhouse is unsupported')
        for wheel in wheelhouse.iterdir():
            if is_link(wheel) or not wheel.is_file() or wheel.suffix != '.whl':
                raise ValueError('Wheelhouse must contain only regular wheel files')
            shutil.copyfile(wheel, destination / wheel.name)
    wheels = list(destination.glob('neuroshell-*.whl'))
    if len(wheels) != 1 or not wheels[0].name.startswith(f'neuroshell-{__version__}-'):
        raise ValueError('Unique matching application wheel required')
    verify_wheel_retirement(list(destination.glob('*.whl')))
    requirement = f'{wheels[0]}[native]'
    if wheelhouse is None:
        build_pip(['download', requirement, '--constraint', str(CONSTRAINTS), '--only-binary=:all:', '--dest', str(destination)], work)
    verify_wheel_retirement(list(destination.glob('*.whl')))
    verify_native_wheel_pins(list(destination.glob('*.whl')))
    build_pip(['install', '--dry-run', '--ignore-installed', '--no-index',
               '--find-links', str(destination), '--constraint', str(CONSTRAINTS), requirement], work)


def build_windows_bundle(host: Path, output: Path, *, model_dir: Path,
                         vc_redist_dir: Path, vc_redist_license: Path,
                         wheelhouse: Path | None = None) -> Path:
    validate_supported_runtime()
    if sys.platform != 'win32':
        raise ValueError('Build on Windows x64 with Python 3.12')
    if is_link(host) or not host.is_file():
        raise ValueError('Regular native Windows host required')
    require_pe_x64(host)
    host = host.resolve()
    output = output.absolute()
    if output.exists() or is_link(output):
        raise FileExistsError('Use a new output directory')
    output.parent.mkdir(parents=True, exist_ok=True)
    with staging_directory(output.parent, '.self-contained-') as temporary:
        work = Path(temporary)
        bundle = work / 'payload'
        bundle.mkdir()
        wheels = work / 'wheels'
        stage_candidate_wheels(wheels, wheelhouse)
        runtime = bundle / 'runtime'
        copy_private_python(Path(sys.base_prefix), runtime)
        vc_hashes = copy_vc_runtime(vc_redist_dir, vc_redist_license, bundle)
        wheel = next(wheels.glob('neuroshell-*.whl'))
        build_pip(['install', '--no-index', '--no-compile', '--find-links', str(wheels),
                   '--target', str(runtime / 'Lib/site-packages'), '--constraint', str(CONSTRAINTS), f'{wheel}[native]'], work)
        stage_model(bundle / MODEL_RELATIVE, model_dir)
        result = subprocess.run([str(host), '--version'], check=True, capture_output=True,
                                text=True, timeout=30, env=clean_environment(work), cwd=work)
        if __version__ not in result.stdout:
            raise ValueError('Native host version does not match application version')
        shutil.copyfile(host, bundle / 'NeuroShell.exe')
        for name in ('LICENSE', 'LICENSE.txt', 'THIRD_PARTY_NOTICES.md',
                     'docs/MODEL_PROVENANCE.md', 'docs/MODEL_PROVENANCE.artifacts.json', 'assets/icon.ico', 'assets/logo.png', 'assets/logo.svg',
                     'licenses/tokenizers-0.22.2-LICENSE', 'licenses/README.md',
                     'licenses/visual-cpp-2015-2022-runtime-LICENSE.rtf',
                     'licenses/visual-cpp-2015-2022-runtime-PROVENANCE.json'):
            source = ROOT / name
            if is_link(source) or not source.is_file():
                raise ValueError(f'Required license/brand resource unavailable: {name}')
            target = bundle / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        audit = audit_pe_runtime_imports(bundle)
        (bundle / 'docs/PE_IMPORT_AUDIT.json').write_text(
            json.dumps({'scope': 'x64 PE normal/delay imports; app-local Visual C++ closure only',
                        'not_fresh_machine_validation': True,
                        'numpy_private_vc_runtime': NUMPY_VENDORED_VC_RUNTIME,
                        'imports': audit}, indent=2) + '\n',
            encoding='utf-8')
        info = {
            'schema': 2, 'self_contained': True, 'platform': 'win32', 'machine': 'x86_64',
            'python': '3.12', 'python_build': sys.version.split()[0], 'version': __version__,
            'python_relative': PYTHON_RELATIVE, 'model_relative': MODEL_RELATIVE,
            'candidate_status': 'unsigned-local-candidate-not-release-certified',
            'redistribution_review': 'See THIRD_PARTY_NOTICES.md and docs/MODEL_PROVENANCE.md',
            'native_runtime_pins': NATIVE_RUNTIME_PINS,
            'vc_runtime_sha256': vc_hashes,
            'vc_runtime_license_sha256': sha256(bundle / 'licenses/visual-cpp-runtime-LICENSE.txt'),
            'wheel_sha256': {p.name: sha256(p) for p in sorted(wheels.glob('*.whl'))},
        }
        (bundle / 'bundle-info.json').write_text(json.dumps(info, indent=2) + '\n', encoding='utf-8')
        smoke_private_runtime(bundle)
        inventory = {name: sha256(bundle / name) for name in sorted(files_under(bundle))}
        (bundle / HASH_NAME).write_text(json.dumps(inventory, indent=2) + '\n', encoding='utf-8')
        verify_windows_bundle(bundle)
        if output.exists() or is_link(output):
            raise FileExistsError('Output appeared while building')
        bundle.rename(output)  # Windows rename fails rather than overwrites.
    return output


def archive_windows_bundle(root: Path, output: Path) -> Path:
    inventory = verify_windows_bundle(root)
    output = output.absolute()
    if output.exists() or is_link(output) or output.is_relative_to(root.resolve()):
        raise FileExistsError('Use a new archive path outside the bundle')
    output.parent.mkdir(parents=True, exist_ok=True)
    with staging_directory(output.parent, '.windows-archive-') as temporary:
        candidate = Path(temporary) / 'candidate.zip'
        with zipfile.ZipFile(candidate, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for name, expected in inventory.items():
                digest = hashlib.sha256()
                with (root / name).open('rb') as source, archive.open(name, 'w', force_zip64=True) as target:
                    for block in iter(lambda: source.read(1024 * 1024), b''):
                        digest.update(block)
                        target.write(block)
                if digest.hexdigest() != expected:
                    raise ValueError(f'File changed during archiving: {name}')
            archive.writestr(HASH_NAME, json.dumps(inventory, indent=2) + '\n')
        os.link(candidate, output)
    return output


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', required=True, type=Path)
    parser.add_argument('--model-dir', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--wheelhouse', type=Path)
    parser.add_argument('--vc-redist-dir', required=True, type=Path)
    parser.add_argument('--vc-redist-license', required=True, type=Path)
    parser.add_argument('--zip', type=Path, help='Optional archive path outside output directory')
    args = parser.parse_args(argv)
    try:
        bundle = build_windows_bundle(args.host, args.output, model_dir=args.model_dir,
                                      wheelhouse=args.wheelhouse, vc_redist_dir=args.vc_redist_dir,
                                      vc_redist_license=args.vc_redist_license)
        print(bundle)
        if args.zip:
            print(archive_windows_bundle(bundle, args.zip))
    except (OSError, ValueError, subprocess.SubprocessError, zipfile.BadZipFile, struct.error) as exc:
        print(f'Windows candidate build failed: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
