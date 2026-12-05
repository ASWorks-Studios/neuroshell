"""Verify and install a complete offline NeuroShell bundle using Python 3.12."""
from __future__ import annotations

import os
import sys

# Exclude the extracted directory before importing anything from disk.
if __name__ == '__main__' and not sys.flags.isolated:
    # Windows exec replacement does not provide a reliable wait/exit contract.
    # Import the launcher only from the interpreter's standard library.
    _stdlib = os.path.dirname(os.__file__)
    sys.path[:] = [_stdlib, os.path.join(_stdlib, 'lib-dynload'), os.path.join(sys.base_prefix, 'DLLs')]
    import subprocess as _bootstrap
    raise SystemExit(_bootstrap.call([sys.executable, '-I', __file__, *sys.argv[1:]]))

import email.policy
import hashlib
import json
import platform
import re
import shutil
import stat
import subprocess
import zipfile
from email.parser import BytesParser
from pathlib import Path, PurePosixPath

MODEL_FILES = {'bge_small_int8.onnx', 'vocab.txt', 'canonical_recipes.json', 'action_vectors.db', 'manifest.json'}

# Exact inert compatibility endpoint; stale build caches must not revive execution.
RETIRED_BROWSER_SERVER_SHA256 = "7ffb1358ded83d0418de44746da907e602fc8b350b7726e3aedf17cb2a973e15"
RETIRED_WEB_DISTRIBUTIONS = {'fastapi', 'uvicorn', 'starlette'}
RETIRED_PYTHON_PLUGIN_SHA256 = "d7c4539d1165c90ad4d288b4fa89fd5d23341f91358e9b2d2eaee51f672b9e1f"


def _distribution_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _verify_wheel_metadata(archive: zipfile.ZipFile, filename: str):
    """Validate every wheel before pip; --no-index alone permits direct URLs."""
    entries = archive.infolist()
    names = [entry.filename for entry in entries]
    if len(entries) > 100000 or sum(entry.file_size for entry in entries) > 4 * 1024**3:
        raise ValueError('Wheel exceeds supported size limits')
    if len(names) != len({name.casefold() for name in names}):
        raise ValueError('Duplicate or case-colliding wheel entries')
    for entry in entries:
        name = entry.filename[:-1] if entry.is_dir() else entry.filename
        parts = PurePosixPath(name)
        if (entry.orig_filename != entry.filename or not name or parts.is_absolute() or str(parts) != name or '..' in parts.parts
                or any(c in name for c in '\\:\x00') or any(ord(c) < 32 for c in name)
                or any(part.endswith((' ', '.')) or re.fullmatch(
                    r'(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?', part, re.I) for part in parts.parts)
                or stat.S_ISLNK(entry.external_attr >> 16)):
            raise ValueError('Unsafe wheel entry path or link')
    metadata = [name for name in names if re.fullmatch(r'[^/]+\.dist-info/METADATA', name)]
    if len(metadata) != 1 or archive.getinfo(metadata[0]).file_size > 1024 * 1024:
        raise ValueError('Wheel metadata missing, ambiguous or oversized')
    message = BytesParser(policy=email.policy.default).parsebytes(archive.read(metadata[0]))
    wheel_parts = filename.split('-')
    if (len(wheel_parts) < 5 or len(message.get_all('Name', [])) != 1
            or len(message.get_all('Version', [])) != 1
            or _distribution_name(str(message['Name'])) != _distribution_name(wheel_parts[0])
            or str(message['Version']) != wheel_parts[1]):
        raise ValueError('Wheel filename and metadata identity differ')
    expected_metadata = f'{wheel_parts[0]}-{wheel_parts[1]}.dist-info/METADATA'
    if metadata[0] != expected_metadata:
        raise ValueError('Wheel dist-info directory does not match its filename')
    for requirement in message.get_all('Requires-Dist', []):
        requirement = str(requirement)
        # PEP 508 direct references may access HTTPS, file URLs, or VCS despite
        # --no-index. Candidate bundles support wheelhouse resolution only.
        if '@' in requirement:
            raise ValueError('Direct dependency references are not offline-installable')
        dependency = re.match(r'^\s*([A-Za-z0-9_.-]+)', requirement)
        if not dependency:
            raise ValueError('Invalid or retired browser dependency in wheel metadata')
        if _distribution_name(dependency[1]) in RETIRED_WEB_DISTRIBUTIONS:
            # This verifier is a stdlib-only offline bootstrap. Only a whole,
            # simple extra-equality marker is proven inactive for our base/native
            # install; no compound/OS markers or arbitrary expressions are guessed.
            # Retired distribution wheels are ALWAYS rejected below. If a
            # transitive requested extra activates one, offline pip resolution
            # consequently fails rather than installing it.
            _, separator, marker = requirement.partition(';')
            inactive_extra = re.fullmatch(
                r"\s*extra\s*==\s*(['\"])([A-Za-z0-9][A-Za-z0-9_.-]*)\1\s*", marker)
            if (not separator or not inactive_extra
                    or _distribution_name(inactive_extra[2]) == 'native'):
                raise ValueError('Invalid or retired browser dependency in wheel metadata')
    return names


def verify_wheel_retirement(wheels: list[Path]) -> None:
    distributions = set()
    for wheel in wheels:
        distribution = _distribution_name(wheel.name.split('-')[0])
        if distribution in distributions:
            raise ValueError(f'Ambiguous duplicate wheel distribution: {distribution}')
        distributions.add(distribution)
        if distribution in RETIRED_WEB_DISTRIBUTIONS:
            raise ValueError(f'Retired browser dependency in bundle: {wheel.name}')
        try:
            with zipfile.ZipFile(wheel) as archive:
                names = _verify_wheel_metadata(archive, wheel.name)
                if any(name.lower().replace('\\', '/').startswith('ui/web/') for name in names):
                    raise ValueError('Retired browser assets in wheel')
                if distribution != 'neuroshell':
                    continue
                server = archive.getinfo('server.py')
                if server.file_size > 65536 or hashlib.sha256(archive.read(server).replace(b'\r\n', b'\n')).hexdigest() != RETIRED_BROWSER_SERVER_SHA256:
                    raise ValueError('Retired browser endpoint does not match inert release contract')
                plugin = archive.getinfo('extensions/plugin_system.py')
                if plugin.file_size > 65536 or hashlib.sha256(archive.read(plugin).replace(b'\r\n', b'\n')).hexdigest() != RETIRED_PYTHON_PLUGIN_SHA256:
                    raise ValueError('Retired Python plugin loader does not match inert release contract')
        except (zipfile.BadZipFile, KeyError, UnicodeError, RuntimeError, NotImplementedError) as exc:
            raise ValueError(f'Invalid runtime wheel: {wheel.name}') from exc


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        if hasattr(hashlib, 'file_digest'):
            return hashlib.file_digest(stream, 'sha256').hexdigest()
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'Duplicate manifest key: {key}')
        result[key] = value
    return result


def read_json(path: Path):
    if path.stat().st_size > 1024 * 1024:
        raise ValueError('Bundle metadata exceeds 1 MiB')
    return json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=_unique_object)


def machine_name() -> str:
    machine = platform.machine().lower()
    return {'amd64': 'x86_64', 'aarch64': 'arm64'}.get(machine, machine)


def validate_supported_runtime() -> None:
    if (sys.version_info[:2] != (3, 12) or sys.platform not in {'win32', 'linux'}
            or machine_name() != 'x86_64' or sys.maxsize <= 2**32):
        raise ValueError('Supported bundles require 64-bit Python 3.12 on Windows or Linux x64')


def is_link(path: Path) -> bool:
    return path.is_symlink() or getattr(path, 'is_junction', lambda: False)()


def bundle_files(root: Path) -> set[str]:
    found = set()
    for directory, folders, files in os.walk(root, followlinks=False):
        parent = Path(directory)
        for name in [*folders, *files]:
            if is_link(parent / name):
                raise ValueError(f'Linked bundle entry is unsupported: {parent / name}')
        if parent == root:
            folders[:] = [name for name in folders if name != '.venv']
        for name in files:
            relative = (parent / name).relative_to(root).as_posix()
            if relative not in {'bundle-files.json', '.install.lock'}:
                found.add(relative)
    return found


def verify_bundle(root: Path) -> dict[str, str]:
    root = root.resolve()
    manifest = root / 'bundle-files.json'
    if is_link(manifest):
        raise ValueError('Linked bundle manifest is unsupported')
    inventory = read_json(manifest)
    if not isinstance(inventory, dict) or not inventory:
        raise ValueError('Bundle inventory must be a non-empty object')
    host = 'NeuroShell.exe' if os.name == 'nt' else 'neuroshell-host'
    required = {'install_runtime.py', 'README.md', 'LICENSE.txt', 'bundle-info.json', host}
    required |= {'models/native_ai/' + name for name in MODEL_FILES}
    optional = {
        'THIRD_PARTY_NOTICES.md',
        'models/native_ai/neuroshell-coder-0.5b-q4_k_m.gguf',
        'models/native_ai/neuroshell-fixer-lora.gguf',
        'models/native_ai/neuroshell-explain-lora.gguf',
    }
    if os.name != 'nt':
        required.add('neuroshell')
    wheels = set()
    for name, expected in inventory.items():
        path = PurePosixPath(name)
        if (str(path) != name or path.is_absolute() or any(p in {'.', '..'} for p in path.parts)
                or any(c in name for c in '\\:\x00') or any(ord(c) < 32 for c in name)
                or not isinstance(expected, str) or not re.fullmatch('[0-9a-f]{64}', expected)):
            raise ValueError(f'Invalid bundle entry: {name}')
        if re.fullmatch(r'wheels/[A-Za-z0-9][A-Za-z0-9_.+-]*\.whl', name):
            wheels.add(name)
        elif name not in required and name not in optional:
            raise ValueError(f'Unexpected bundle entry: {name}')
    if not required <= inventory.keys() or len([w for w in wheels if w.startswith('wheels/neuroshell-')]) != 1:
        raise ValueError('Bundle is missing required runtime files or a unique NeuroShell wheel')
    if bundle_files(root) != set(inventory):
        raise ValueError('Bundle files do not exactly match the inventory')
    for name, expected in inventory.items():
        if sha256(root / name) != expected:
            raise ValueError(f'Bundle integrity failure: {name}')
    info = read_json(root / 'bundle-info.json')
    if (not isinstance(info, dict) or info.get('schema') != 1 or info.get('python') != '3.12'
            or info.get('platform') != sys.platform or info.get('machine') != machine_name()):
        raise ValueError('Bundle does not match this Python/platform/architecture')
    version = info.get('version')
    project_wheel = next(name for name in wheels if name.startswith('wheels/neuroshell-'))
    if not isinstance(version, str) or project_wheel.split('/')[-1].split('-')[1] != version:
        raise ValueError('Bundle version does not match the NeuroShell wheel')
    verify_wheel_retirement([root / name for name in wheels])
    return inventory


def clean_environment(root: Path) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items()
           if not key.upper().startswith(('PYTHON', 'PIP_', 'NEUROSHELL_'))}
    env.update(PIP_CONFIG_FILE=os.devnull, PIP_NO_INPUT='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
               NEUROSHELL_MODEL_DIR=str(root / 'models/native_ai'))
    return env


def _smoke(python: Path, root: Path, env: dict[str, str]) -> None:
    code = ("import sys; from pathlib import Path; import config; "
            "from cpp_engine import cpp_engine_core; import intelligence.native_engine as native; "
            "prefix=Path(sys.prefix).resolve(); "
            "assert sys.flags.isolated; "
            "assert all(Path(m.__file__).resolve().is_relative_to(prefix) "
            "for m in (config, cpp_engine_core, native)), 'Imports escaped installed runtime'; "
            "e=native.NativeEngine(); status=e.get_status(); "
            "assert e.models_dir.resolve() == prefix/'share/neuroshell/models/native_ai'; "
            "assert status['ready'] and status['artifacts_verified'], status")
    subprocess.run([str(python), '-I', '-c', code], check=True, cwd=root, env=env, timeout=120)


def install(root: Path) -> Path:
    validate_supported_runtime()
    root = root.resolve()
    lock = root / '.install.lock'
    with lock.open('x', encoding='utf-8') as stream:
        stream.write(str(os.getpid()))
    destination = root / '.venv'
    created = False
    try:
        inventory = verify_bundle(root)
        fingerprint = sha256(root / 'bundle-files.json')
        python = destination / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
        receipt = destination / '.neuroshell-install.json'
        env = clean_environment(root)
        model_target = destination / 'share/neuroshell/models/native_ai'
        env['NEUROSHELL_MODEL_DIR'] = str(model_target)
        if is_link(destination):
            raise ValueError('Symlinked runtime environment is unsupported')
        if destination.exists():
            previous = read_json(receipt) if receipt.is_file() and not is_link(receipt) else None
            if not isinstance(previous, dict) or previous.get('inventory_sha256') != fingerprint:
                raise FileExistsError('Existing runtime was preserved; extract the new bundle to a new directory')
            _smoke(python, root, env)
            return python
        destination.mkdir()
        created = True
        subprocess.run([sys.executable, '-I', '-m', 'venv', str(destination)], check=True, env=env, timeout=180)
        wheel = next(root / name for name in inventory if name.startswith('wheels/neuroshell-'))
        subprocess.run([str(python), '-I', '-m', 'pip', '--isolated', '--disable-pip-version-check',
                        'install', '--no-index', '--find-links', str(root / 'wheels'),
                        f'{wheel}[native]'], check=True, cwd=root, env=env, timeout=300)
        model_target.parent.mkdir(parents=True)
        shutil.copytree(root / 'models/native_ai', model_target)
        _smoke(python, root, env)
        if os.name != 'nt':
            for name in ('neuroshell', 'neuroshell-host'):
                (root / name).chmod(0o755)
        receipt.write_text(json.dumps({'inventory_sha256': fingerprint}) + '\n', encoding='utf-8')
        return python
    except BaseException:
        if created and not is_link(destination) and destination.resolve().parent == root:
            shutil.rmtree(destination)
        raise
    finally:
        lock.unlink()


def main() -> int:
    try:
        install(Path(__file__).resolve().parent)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f'Runtime installation failed: {exc}', file=sys.stderr)
        return 1
    print('Runtime verified and installed. Start NeuroShell.exe or ./neuroshell.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
