"""In-memory installer contracts; no application policy or actual installs exercised."""
import io
import stat
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from scripts import install_runtime as runtime


def wheel_bytes(entries=(), metadata=None, filename='fixture-1.0.dist-info/METADATA'):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as archive:
        archive.writestr(filename, metadata or 'Metadata-Version: 2.1\nName: fixture\nVersion: 1.0\n')
        for name, data in entries:
            if isinstance(name, str):
                entry = zipfile.ZipInfo('entry')
                entry.filename = name  # Preserve malformed ZIP names on Windows, too.
            else:
                entry = name
            archive.writestr(entry, data)
    stream.seek(0)
    return stream


def verify(stream):
    with zipfile.ZipFile(stream) as archive:
        return runtime._verify_wheel_metadata(archive, 'fixture-1.0-py3-none-any.whl')


def test_regular_wheel_and_dependency_constraints_are_accepted():
    result = verify(wheel_bytes(metadata='Name: fixture\nVersion: 1.0\nRequires-Dist: numpy>=1; python_version >= "3.12"\n'))
    assert 'fixture-1.0.dist-info/METADATA' in result


@pytest.mark.parametrize('entry', [
    '../outside.py', '/root.py', 'drive:alternate', 'path\\file.py', 'a//file.py',
    './file.py', 'a/../file.py', 'trailing./file.py', 'trailing /file.py',
    'nul.txt', 'com1/config', 'a/\x01bad.py', 'a/\x00bad.py',
])
def test_noncanonical_or_platform_alias_paths_fail_closed(entry):
    with pytest.raises(ValueError, match='Unsafe'):
        verify(wheel_bytes([(entry, b'bad')]))


@pytest.mark.parametrize('entries', [
    [('file.py', b'a'), ('file.py', b'b')],
    [('FILE.py', b'a'), ('file.py', b'b')],
])
def test_duplicate_and_case_collisions_rejected(entries):
    with pytest.raises(ValueError, match='Duplicate'):
        verify(wheel_bytes(entries))


def test_symlink_rejected():
    link = zipfile.ZipInfo('link.py')
    link.create_system = 3
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    with pytest.raises(ValueError, match='Unsafe'):
        verify(wheel_bytes([(link, b'outside')]))


@pytest.mark.parametrize('dependency', [
    'fixture @ https://example.invalid/payload.whl',
    'fixture @ file:///untrusted/payload.whl',
    'fixture @ git+https://example.invalid/source',
    'fixture\n @ https://example.invalid/folded.whl',
])
def test_direct_url_dependencies_rejected_including_folded_headers(dependency):
    with pytest.raises(ValueError, match='Direct dependency'):
        verify(wheel_bytes(metadata=f'Name: fixture\nVersion: 1.0\nRequires-Dist: {dependency}\n'))


@pytest.mark.parametrize('metadata', [
    'Version: 1.0\n', 'Name: fixture\n', 'Name: other\nVersion: 1.0\n',
    'Name: fixture\nVersion: 2.0\n', 'Name: fixture\nName: fixture\nVersion: 1.0\n',
])
def test_identity_metadata_must_match_wheel_filename(metadata):
    with pytest.raises(ValueError, match='identity'):
        verify(wheel_bytes(metadata=metadata))


def test_metadata_directory_must_match_wheel_identity():
    with pytest.raises(ValueError, match='dist-info'):
        verify(wheel_bytes(filename='other-1.0.dist-info/METADATA'))


@pytest.mark.parametrize('dependency', ['FastAPI>=1', 'uvicorn; extra == "native"', 'starlette',
    'fastapi; extra != "server"', 'fastapi; extra == "server" or python_version >= "3.12"',
    'fastapi; extra == "server', 'uvicorn; extra == ""'])
def test_retired_browser_dependencies_rejected(dependency):
    with pytest.raises(ValueError, match='retired browser'):
        verify(wheel_bytes(metadata=f'Name: fixture\nVersion: 1.0\nRequires-Dist: {dependency}\n'))


def test_oversized_wheel_is_rejected_before_read():
    entry = SimpleNamespace(filename='x', file_size=4 * 1024**3 + 1)
    archive = Mock()
    archive.infolist.return_value = [entry]
    with pytest.raises(ValueError, match='size limits'):
        runtime._verify_wheel_metadata(archive, 'fixture-1.0-py3-none-any.whl')
    archive.read.assert_not_called()


def test_every_dependency_wheel_is_checked(monkeypatch):
    real_zip = zipfile.ZipFile
    malicious = wheel_bytes(metadata='Name: fixture\nVersion: 1.0\nRequires-Dist: dep @ https://example.invalid/dep.whl\n')
    monkeypatch.setattr(runtime.zipfile, 'ZipFile', lambda _: real_zip(malicious))
    with pytest.raises(ValueError, match='Direct dependency'):
        runtime.verify_wheel_retirement([Path('fixture-1.0-py3-none-any.whl')])


def test_installer_environment_ignores_python_and_pip_injection(monkeypatch):
    monkeypatch.setenv('PIP_INDEX_URL', 'https://example.invalid')
    monkeypatch.setenv('PYTHONPATH', 'untrusted')
    monkeypatch.setenv('NEUROSHELL_MODEL_DIR', 'untrusted')
    env = runtime.clean_environment(Path('bundle'))
    assert 'PIP_INDEX_URL' not in env and 'PYTHONPATH' not in env
    assert env['NEUROSHELL_MODEL_DIR'] == str(Path('bundle/models/native_ai'))


def test_smoke_uses_isolation_and_checks_all_install_origins(monkeypatch):
    run = Mock(return_value=SimpleNamespace(returncode=0))
    monkeypatch.setattr(runtime.subprocess, 'run', run)
    runtime._smoke(Path('runtime/python'), Path('bundle'), {})
    args = run.call_args.args[0]
    assert args[1:3] == ['-I', '-c']
    code = args[3]
    compile(code, '<smoke-contract>', 'exec')
    assert 'config, cpp_engine_core, native' in code
    assert 'artifacts_verified' in code and 'e.models_dir.resolve()' in code
    assert run.call_args.kwargs['check'] is True


@pytest.mark.parametrize('target', ['darwin', 'freebsd', 'win32-arm', 'linux-arm', 'linux-32', 'wrong-python'])
def test_unsupported_release_targets_fail_closed(monkeypatch, target):
    monkeypatch.setattr(runtime.sys, 'version_info', (3, 11) if target == 'wrong-python' else (3, 12))
    monkeypatch.setattr(runtime.sys, 'platform', target if target in {'darwin', 'freebsd'} else 'win32' if target.startswith('win') else 'linux')
    monkeypatch.setattr(runtime.sys, 'maxsize', 2**31-1 if target == 'linux-32' else 2**63-1)
    monkeypatch.setattr(runtime, 'machine_name', lambda: 'arm64' if target.endswith('arm') else 'x86_64')
    with pytest.raises(ValueError, match='Supported bundles'):
        runtime.validate_supported_runtime()


@pytest.mark.parametrize('target', ['win32', 'linux'])
def test_supported_release_targets_accepted(monkeypatch, target):
    monkeypatch.setattr(runtime.sys, 'version_info', (3, 12))
    monkeypatch.setattr(runtime.sys, 'platform', target)
    monkeypatch.setattr(runtime.sys, 'maxsize', 2**63-1)
    monkeypatch.setattr(runtime, 'machine_name', lambda: 'x86_64')
    runtime.validate_supported_runtime()


@pytest.mark.parametrize('extra', ['server', 'oauth', 'testing', 'dev', 'all'])
def test_inactive_optional_web_metadata_does_not_require_browser_runtime(extra):
    assert verify(wheel_bytes(metadata=(
        f'Name: fixture\nVersion: 1.0\nRequires-Dist: fastapi; extra == "{extra}"\n')))


def test_inactive_optional_direct_reference_still_rejected():
    with pytest.raises(ValueError, match='Direct dependency'):
        verify(wheel_bytes(metadata=(
            'Name: fixture\nVersion: 1.0\n'
            'Requires-Dist: fastapi @ https://example.invalid/wheel; extra == "dev"\n')))
