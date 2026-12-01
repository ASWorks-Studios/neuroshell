"""Focused integrity/relocation tests for the self-contained Windows candidate."""
import json
import struct
from pathlib import Path

import pytest

from scripts import build_windows_bundle as builder


def pe(path: Path):
    data = bytearray(144)
    data[:2] = b'MZ'
    struct.pack_into('<I', data, 0x3c, 128)
    data[128:134] = b'PE\0\0\x64\x86'
    path.write_bytes(data)


@pytest.fixture
def payload(tmp_path, monkeypatch):
    root = tmp_path / 'payload'
    root.mkdir()
    for name in builder.REQUIRED:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('fixture', encoding='utf-8')
    for name in ('NeuroShell.exe', builder.PYTHON_RELATIVE, 'runtime/python312.dll'):
        pe(root / name)
    (root / 'runtime/python312._pth').write_text(builder.PTH, encoding='utf-8')
    info = {
        'schema': 2, 'self_contained': True, 'platform': 'win32', 'machine': 'x86_64',
        'python': '3.12', 'version': builder.__version__,
        'python_relative': builder.PYTHON_RELATIVE, 'model_relative': builder.MODEL_RELATIVE,
        'native_runtime_pins': builder.NATIVE_RUNTIME_PINS,
        'vc_runtime_sha256': {name: builder.sha256(root / name) for name in builder.VC_RUNTIME_FILES},
        'vc_runtime_license_sha256': builder.sha256(root / 'licenses/visual-cpp-runtime-LICENSE.txt'),
    }
    (root / 'bundle-info.json').write_text(json.dumps(info), encoding='utf-8')
    monkeypatch.setattr(builder, 'validate_manifest', lambda path: None)
    seal(root)
    return root


def seal(root):
    inventory = {n: builder.sha256(root / n) for n in builder.files_under(root) if n != builder.HASH_NAME}
    (root / builder.HASH_NAME).write_text(json.dumps(inventory), encoding='utf-8')
    return inventory


def test_complete_payload_verified_without_execution(payload):
    assert builder.verify_windows_bundle(payload) == seal(payload)


def test_modified_executable_rejected(payload):
    with (payload / 'NeuroShell.exe').open('ab') as stream:
        stream.write(b'tamper')
    with pytest.raises(ValueError, match='integrity failure'):
        builder.verify_windows_bundle(payload)


def test_extra_payload_rejected(payload):
    (payload / 'secret.txt').write_text('unlisted')
    with pytest.raises(ValueError, match='differ from inventory'):
        builder.verify_windows_bundle(payload)


def test_no_bootstrap_venv_allowed(payload):
    (payload / '.venv').mkdir()
    with pytest.raises(ValueError, match=r'bootstrap \.venv forbidden'):
        builder.verify_windows_bundle(payload)


def test_model_not_bloated_with_training_files(payload):
    (payload / builder.MODEL_RELATIVE / 'train.log').write_text('not runtime')
    seal(payload)
    with pytest.raises(ValueError, match='exactly five'):
        builder.verify_windows_bundle(payload)


def test_python_search_path_must_be_relative(payload):
    (payload / 'runtime/python312._pth').write_text('C:\\developer\\Lib\nimport site\n')
    seal(payload)
    with pytest.raises(ValueError, match='isolated/relative'):
        builder.verify_windows_bundle(payload)


@pytest.mark.parametrize('name', ['../evil', '/abs', 'C:/Windows/a', r'a\b', 'a//b', 'a/./b', 'a:b', 'a./b', 'a\x00b'])
def test_unsafe_inventory_name_rejected(payload, name):
    inventory = seal(payload)
    inventory[name] = 'a' * 64
    (payload / builder.HASH_NAME).write_text(json.dumps(inventory))
    with pytest.raises(ValueError, match='Invalid inventory'):
        builder.verify_windows_bundle(payload)


def test_wrong_architecture_rejected(tmp_path):
    path = tmp_path / 'wrong.exe'
    pe(path)
    with path.open('r+b') as stream:
        stream.seek(132)
        stream.write(b'\x4c\x01')
    with pytest.raises(ValueError, match='x64'):
        builder.require_pe_x64(path)


def test_archive_roundtrip(payload, tmp_path):
    import zipfile
    archive = builder.archive_windows_bundle(payload, tmp_path / 'candidate.zip')
    extracted = tmp_path / 'extracted'
    with zipfile.ZipFile(archive) as package:
        package.extractall(extracted)
    assert builder.verify_windows_bundle(extracted) == builder.verify_windows_bundle(payload)
    with pytest.raises(FileExistsError):
        builder.archive_windows_bundle(payload, archive)


def test_staging_cleanup_is_owned(tmp_path):
    with builder.staging_directory(tmp_path, '.candidate-') as stage:
        (stage / 'file').write_text('ok')
        assert stage.parent == tmp_path
    assert not stage.exists()


def test_private_python_excludes_developer_packages(tmp_path):
    source = tmp_path / 'python'
    source.mkdir()
    for name in ('python.exe', 'pythonw.exe', 'python3.dll', 'python312.dll',
                 'vcruntime140.dll', 'vcruntime140_1.dll'):
        pe(source / name)
    (source / 'LICENSE.txt').write_text('license')
    for tree in ('Lib', 'DLLs', 'tcl'):
        (source / tree).mkdir()
    (source / 'Lib/site-packages').mkdir()
    (source / 'Lib/site-packages/untrusted.py').write_text('bad')
    (source / 'Lib/sitecustomize.py').write_text('bad')
    (source / 'Lib/stdlib.py').write_text('ok')
    destination = tmp_path / 'runtime'
    builder.copy_private_python(source, destination)
    assert not (destination / 'Lib/site-packages/untrusted.py').exists()
    assert 'dont_write_bytecode = True' in (destination / 'Lib/sitecustomize.py').read_text()
    assert (destination / 'Lib/stdlib.py').read_text() == 'ok'
    assert (destination / 'python312._pth').read_text() == builder.PTH


def test_smoke_removes_legacy_model_override(payload, monkeypatch):
    calls = []
    monkeypatch.setenv('SystemRoot', str(payload))
    monkeypatch.setenv('NEUROSHELL_PYTHON', 'untrusted')
    monkeypatch.setattr(builder.subprocess, 'run', lambda *a, **kw: calls.append((a, kw)))
    builder.smoke_private_runtime(payload)
    assert len(calls) == 1
    args, kwargs = calls[0]
    assert 'NEUROSHELL_MODEL_DIR' not in kwargs['env']
    assert 'NEUROSHELL_PYTHON' not in kwargs['env']
    assert args[0][0] == str(payload / builder.PYTHON_RELATIVE)
    assert '-I' in args[0] and '-B' in args[0]
    assert kwargs['cwd'] != payload


def test_clean_source_omits_stale_browser_builds_and_extensions(tmp_path):
    destination = tmp_path / 'source'
    builder.stage_clean_source(destination)
    assert (destination / 'setup.py').is_file()
    assert (destination / 'cpp_engine/engine.cpp').is_file()
    assert not (destination / 'ui/web').exists()
    assert not (destination / 'build').exists()
    assert not list(destination.rglob('*.pyd'))
    assert not list(destination.rglob('*.pyc'))


def test_build_pip_is_scoped_to_work_directory(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(builder.subprocess, 'run', lambda *a, **kw: calls.append((a, kw)))
    builder.build_pip(['install', '--target', str(tmp_path / 'output'), 'example'], tmp_path)
    args, kwargs = calls[0]
    assert args[0][1] == '-I'
    assert args[0][2].endswith('windows_build_tools.py')
    assert args[0][3] == str(tmp_path / 'pip-temp')
    assert kwargs['cwd'] == tmp_path
    assert kwargs['check'] is True
    assert (tmp_path / 'pip-temp').is_dir()


def test_reviewed_native_pins_are_exact():
    pins = builder.NATIVE_RUNTIME_PINS
    wheels = [Path(f'{name}-{version}-cp312-cp312-win_amd64.whl') for name, version in pins.items()]
    builder.verify_native_wheel_pins(wheels)
    with pytest.raises(ValueError, match='version pins'):
        builder.verify_native_wheel_pins(wheels[:-1])
    with pytest.raises(ValueError, match='version pins'):
        builder.verify_native_wheel_pins([Path(str(w).replace('0.22.2', '0.23.3')) for w in wheels])
    with pytest.raises(ValueError, match='Duplicate'):
        builder.verify_native_wheel_pins(wheels + wheels[:1])



def test_copy_visual_cpp_runtime_is_app_local(tmp_path):
    source = tmp_path / 'official-redist'
    source.mkdir()
    destination = tmp_path / 'payload'
    (destination / 'runtime').mkdir(parents=True)
    license_file = tmp_path / 'license.txt'
    license_file.write_text('fixture-license-does-not-attest-redistribution-rights\n' * 10)
    for name in builder.VC_RUNTIME_FILES:
        pe(source / name)
    hashes = builder.copy_vc_runtime(source, license_file, destination)
    assert set(hashes) == builder.VC_RUNTIME_FILES
    for name, digest in hashes.items():
        assert builder.sha256(destination / name) == digest
        assert builder.sha256(destination / 'runtime' / name) == digest
    assert (destination / 'licenses/visual-cpp-runtime-LICENSE.txt').read_bytes() == license_file.read_bytes()


def test_copy_visual_cpp_runtime_requires_complete_redist_and_license(tmp_path):
    source = tmp_path / 'redist'
    source.mkdir()
    destination = tmp_path / 'payload'
    destination.mkdir()
    with pytest.raises(ValueError, match='license'):
        builder.copy_vc_runtime(source, tmp_path / 'missing', destination)
    license_file = tmp_path / 'license.txt'
    license_file.write_text('fixture ' * 100)
    with pytest.raises(ValueError, match=r'Missing official Visual C\+\+ runtime'):
        builder.copy_vc_runtime(source, license_file, destination)


def test_pe_audit_rejects_missing_app_local_vc_runtime(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace

    from scripts import windows_pe_audit
    (tmp_path / 'NeuroShell.exe').write_bytes(b'fixture')
    class FakePE:
        FILE_HEADER = SimpleNamespace(Machine=0x8664)
        DIRECTORY_ENTRY_IMPORT = [SimpleNamespace(dll=b'MSVCP140.dll')]
        def parse_data_directories(self, **kwargs):
            pass
        def close(self):
            pass
    fake = SimpleNamespace(PE=lambda *a, **kw: FakePE(), PEFormatError=RuntimeError,
                           DIRECTORY_ENTRY={'IMAGE_DIRECTORY_ENTRY_IMPORT': 1,
                                            'IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT': 13})
    monkeypatch.setitem(sys.modules, 'pefile', fake)
    with pytest.raises(ValueError, match='Missing app-local'):
        windows_pe_audit.audit_pe_runtime_imports(tmp_path)
    (tmp_path / 'msvcp140.dll').write_bytes(b'fixture')
    assert windows_pe_audit.audit_pe_runtime_imports(tmp_path)['NeuroShell.exe'] == ['msvcp140.dll']



def test_resealed_visual_cpp_runtime_copy_mismatch_rejected(payload):
    (payload / 'runtime/msvcp140.dll').write_bytes(b'changed runtime copy')
    seal(payload)
    with pytest.raises(ValueError, match='Inconsistent app-local'):
        builder.verify_windows_bundle(payload)


def test_resealed_visual_cpp_metadata_mismatch_rejected(payload):
    info_path = payload / 'bundle-info.json'
    info = json.loads(info_path.read_text())
    info['vc_runtime_sha256']['msvcp140.dll'] = '0' * 64
    info_path.write_text(json.dumps(info))
    seal(payload)
    with pytest.raises(ValueError, match='metadata differs'):
        builder.verify_windows_bundle(payload)



@pytest.fixture
def numpy_private_runtime(tmp_path, monkeypatch):
    from scripts import windows_pe_audit
    name = next(iter(windows_pe_audit.NUMPY_VENDORED_VC_RUNTIME))
    target = tmp_path / windows_pe_audit.NUMPY_SITE / 'numpy.libs' / name
    target.parent.mkdir(parents=True)
    target.write_bytes(b'pinned-vendored-fixture')
    importer = tmp_path / windows_pe_audit.NUMPY_SITE / 'numpy/_core/test.pyd'
    importer.parent.mkdir(parents=True)
    importer.write_bytes(b'fixture-pe')
    monkeypatch.setattr(windows_pe_audit, 'NUMPY_VENDORED_VC_RUNTIME',
                        {name: builder.sha256(target)})
    return tmp_path, importer, target, name


def test_numpy_private_runtime_exact_pinned_path(numpy_private_runtime):
    from scripts import windows_pe_audit
    root, importer, target, name = numpy_private_runtime
    assert windows_pe_audit.resolve_numpy_vendored_runtime(root, importer, name) == target


@pytest.mark.parametrize('mutation', ['missing', 'wrong-package', 'wrong-hash', 'duplicate', 'linked', 'unknown'])
def test_numpy_private_runtime_fail_closed(numpy_private_runtime, monkeypatch, mutation):
    from scripts import windows_pe_audit
    root, importer, target, name = numpy_private_runtime
    if mutation == 'missing':
        target.unlink()
    elif mutation == 'wrong-package':
        importer = root / 'runtime/Lib/site-packages/untrusted/extension.pyd'
    elif mutation == 'wrong-hash':
        target.write_bytes(b'changed')
    elif mutation == 'duplicate':
        (root / name).write_bytes(target.read_bytes())
    elif mutation == 'linked':
        real_is_link = windows_pe_audit.is_link
        monkeypatch.setattr(windows_pe_audit, 'is_link',
                            lambda path: path == target.parent or real_is_link(path))
    elif mutation == 'unknown':
        name = 'msvcp140-unknown.dll'
    with pytest.raises(ValueError, match='wheel-private'):
        windows_pe_audit.resolve_numpy_vendored_runtime(root, importer, name)

