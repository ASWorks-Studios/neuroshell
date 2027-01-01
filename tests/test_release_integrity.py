"""Build/install failures must preserve existing artifacts and operator runtimes."""
import importlib
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from __version__ import __version__ as CURRENT_VERSION
from scripts import build_release, prepare_release
from scripts import install_runtime as runtime


def refresh_inventory(root):
    inventory = {name: runtime.sha256(root / name) for name in runtime.bundle_files(root)}
    (root / 'bundle-files.json').write_text(json.dumps(inventory))
    return inventory


@pytest.fixture
def bundle(tmp_path):
    root = tmp_path / 'bundle & fixture'
    root.mkdir()
    host = 'NeuroShell.exe' if os.name == 'nt' else 'neuroshell-host'
    wheel_name = f'wheels/neuroshell-{CURRENT_VERSION}-py3-none-any.whl'
    names = {'README.md', 'LICENSE.txt', 'install_runtime.py', host,
             wheel_name, 'wheels/dependency-1-py3-none-any.whl'}
    names |= {'models/native_ai/' + name for name in runtime.MODEL_FILES}
    if os.name != 'nt': names.add('neuroshell')
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'fixture')
    with zipfile.ZipFile(root / wheel_name, 'w') as wheel:
        wheel.writestr('server.py', (Path(__file__).resolve().parents[1] / 'server.py').read_bytes())
        wheel.writestr('extensions/plugin_system.py', (Path(__file__).resolve().parents[1] / 'extensions/plugin_system.py').read_bytes())
        wheel.writestr(f'neuroshell-{CURRENT_VERSION}.dist-info/METADATA',
                       f'Metadata-Version: 2.1\nName: neuroshell\nVersion: {CURRENT_VERSION}\n')
    with zipfile.ZipFile(root / 'wheels/dependency-1-py3-none-any.whl', 'w') as wheel:
        wheel.writestr('dependency-1.dist-info/METADATA', 'Metadata-Version: 2.1\nName: dependency\nVersion: 1\n')
    (root / 'bundle-info.json').write_text(json.dumps({'schema': 1, 'version': CURRENT_VERSION, 'python': '3.12',
        'platform': sys.platform, 'machine': runtime.machine_name()}))
    refresh_inventory(root)
    return root


def test_complete_inventory_is_verified(bundle):
    assert set(runtime.verify_bundle(bundle)) == runtime.bundle_files(bundle)


@pytest.mark.parametrize('mutation', ['extra-wheel', 'missing-file', 'changed-file', 'empty', 'list', 'duplicate'])
def test_invalid_bundles_cannot_start_installation(bundle, monkeypatch, mutation):
    if mutation == 'extra-wheel': (bundle / 'wheels/extra-1-py3-none-any.whl').write_bytes(b'bad')
    elif mutation == 'missing-file': (bundle / 'README.md').unlink()
    elif mutation == 'changed-file': (bundle / 'README.md').write_text('changed')
    else:
        (bundle / 'bundle-files.json').write_text({'empty': '{}', 'list': '[]', 'duplicate': '{"x":"a","x":"b"}'}[mutation])
    run = Mock()
    monkeypatch.setattr(runtime.sys, 'version_info', (3, 12))
    monkeypatch.setattr(runtime.subprocess, 'run', run)
    with pytest.raises((ValueError, OSError)): runtime.install(bundle)
    run.assert_not_called()
    assert not (bundle / '.venv').exists() and not (bundle / '.install.lock').exists()


@pytest.mark.parametrize('name', ['../escape', '/absolute', 'C:/outside', 'wheels/../file',
                                'wheels\\escape.whl', './README.md', '.venv/anything', 'bad\nname'])
def test_noncanonical_manifest_paths_are_rejected(bundle, name):
    inventory = runtime.read_json(bundle / 'bundle-files.json')
    inventory[name] = '0' * 64
    (bundle / 'bundle-files.json').write_text(json.dumps(inventory))
    with pytest.raises(ValueError): runtime.verify_bundle(bundle)


def test_incorrect_platform_is_rejected(bundle):
    info = runtime.read_json(bundle / 'bundle-info.json')
    info['machine'] = 'unsupported'
    (bundle / 'bundle-info.json').write_text(json.dumps(info))
    refresh_inventory(bundle)
    with pytest.raises(ValueError, match='architecture'): runtime.verify_bundle(bundle)


def test_symlink_bundle_entry_is_rejected(bundle, tmp_path):
    external = tmp_path / 'outside.txt'
    external.write_text('outside')
    target = bundle / 'README.md'
    target.unlink()
    try: target.symlink_to(external)
    except OSError: pytest.skip('symlink creation unavailable')
    with pytest.raises(ValueError, match='Linked'): runtime.verify_bundle(bundle)


def test_existing_runtime_is_never_overwritten(bundle, monkeypatch):
    monkeypatch.setattr(runtime.sys, 'version_info', (3, 12))
    target = bundle / '.venv'
    target.mkdir()
    sentinel = target / 'operator.txt'
    sentinel.write_text('preserve')
    run = Mock()
    monkeypatch.setattr(runtime.subprocess, 'run', run)
    with pytest.raises(FileExistsError): runtime.install(bundle)
    assert sentinel.read_text() == 'preserve'
    run.assert_not_called()


def test_concurrent_installer_does_not_remove_another_lock(bundle, monkeypatch):
    monkeypatch.setattr(runtime.sys, 'version_info', (3, 12))
    (bundle / '.install.lock').write_text('other-process')
    with pytest.raises(FileExistsError): runtime.install(bundle)
    assert (bundle / '.install.lock').read_text() == 'other-process'


@pytest.mark.parametrize('step', [0, 1, 2])
def test_failed_install_removes_only_its_new_runtime(bundle, monkeypatch, step):
    monkeypatch.setattr(runtime.sys, 'version_info', (3, 12))
    calls = [SimpleNamespace(returncode=0)] * 3
    calls[step] = subprocess.CalledProcessError(7, 'fixture')
    monkeypatch.setattr(runtime.subprocess, 'run', Mock(side_effect=calls))
    with pytest.raises(subprocess.CalledProcessError): runtime.install(bundle)
    assert not (bundle / '.venv').exists() and not (bundle / '.install.lock').exists()
    assert (bundle / 'README.md').read_bytes() == b'fixture'


def test_successful_install_is_offline_isolated_and_idempotent(bundle, monkeypatch):
    monkeypatch.setattr(runtime.sys, 'version_info', (3, 12))
    monkeypatch.setenv('PIP_TARGET', 'outside')
    monkeypatch.setenv('PYTHONPATH', 'outside')
    monkeypatch.setenv('NEUROSHELL_MODEL_DIR', 'outside')
    run = Mock(return_value=SimpleNamespace(returncode=0))
    monkeypatch.setattr(runtime.subprocess, 'run', run)
    python = runtime.install(bundle)
    assert python.is_relative_to(bundle / '.venv')
    pip = run.call_args_list[1]
    assert '--no-index' in pip.args[0] and '-I' in pip.args[0]
    assert 'PIP_TARGET' not in pip.kwargs['env'] and 'PYTHONPATH' not in pip.kwargs['env']
    assert pip.kwargs['env']['PIP_CONFIG_FILE'] == os.devnull
    assert (bundle / '.venv/share/neuroshell/models/native_ai/bge_small_int8.onnx').read_bytes() == b'fixture'
    assert runtime.install(bundle) == python
    assert run.call_count == 4  # second invocation verifies without another pip install


@pytest.fixture
def assembly(tmp_path, monkeypatch):
    monkeypatch.setattr(prepare_release.sys, 'version_info', (3, 12))
    host = tmp_path / 'host'
    host.write_bytes(b'host')
    run = Mock(return_value=SimpleNamespace(stdout=f'NeuroShell v{CURRENT_VERSION} (fixture)', returncode=0))
    monkeypatch.setattr(prepare_release.subprocess, 'run', run)
    return host, tmp_path / 'output', run


def test_wrong_host_version_fails_before_output_creation(assembly):
    host, output, run = assembly
    run.return_value.stdout = 'NeuroShell v4.0.0'
    with pytest.raises(ValueError, match='version'): prepare_release.assemble_bundle(host, output)
    assert not output.exists()


@pytest.mark.parametrize('stage', ['stage_model', 'stage_wheels'])
def test_failed_assembly_publishes_nothing_and_cleans_staging(assembly, monkeypatch, stage):
    host, output, _ = assembly
    monkeypatch.setattr(prepare_release, 'stage_model', lambda destination, _: destination.mkdir(parents=True))
    monkeypatch.setattr(prepare_release, stage, Mock(side_effect=ValueError('fixture failure')))
    with pytest.raises(ValueError, match='fixture failure'): prepare_release.assemble_bundle(host, output)
    assert not output.exists()
    assert sorted(p.name for p in output.parent.iterdir()) == ['host']


def test_existing_bundle_is_not_overwritten(assembly):
    host, output, run = assembly
    output.mkdir()
    (output / 'operator.txt').write_text('preserve')
    with pytest.raises(FileExistsError): prepare_release.assemble_bundle(host, output)
    assert (output / 'operator.txt').read_text() == 'preserve'
    run.assert_not_called()


def test_build_failure_never_packages_a_stale_host(tmp_path, monkeypatch):
    run = Mock(side_effect=[SimpleNamespace(returncode=0), subprocess.CalledProcessError(8, 'cmake')])
    monkeypatch.setattr(build_release.subprocess, 'run', run)
    with pytest.raises(subprocess.CalledProcessError): build_release.build_host(tmp_path / 'build')
    assert run.call_count == 2


def test_native_test_failure_prevents_returning_host(tmp_path, monkeypatch):
    run = Mock(side_effect=[None, None, subprocess.CalledProcessError(8, 'ctest')])
    monkeypatch.setattr(build_release.subprocess, 'run', run)
    with pytest.raises(subprocess.CalledProcessError): build_release.build_host(tmp_path / 'build')
    assert run.call_args.args[0][0] == 'ctest'


@pytest.mark.parametrize('module', ['build_all_graphical_installers', 'build_cli_release',
                                  'build_full_native_package', 'build_native_host'])
def test_legacy_build_entry_points_have_no_import_side_effects(monkeypatch, module):
    run = Mock(side_effect=AssertionError('import must not execute build tools'))
    monkeypatch.setattr(subprocess, 'run', run)
    imported = importlib.import_module('scripts.' + module)
    assert imported.main is build_release.main
    run.assert_not_called()


def test_successful_assembly_copies_verified_model_and_exact_wheels(assembly, bundle, monkeypatch):
    from intelligence.model_artifacts import write_manifest
    host, output, run = assembly
    models = bundle / 'models/native_ai'
    write_manifest(models, provenance='test fixture')
    result = prepare_release.assemble_bundle(host, output, model_dir=models, wheelhouse=bundle / 'wheels')
    assert result == output
    assert runtime.verify_bundle(output)
    assert (output / 'models/native_ai/bge_small_int8.onnx').read_bytes() == b'fixture'
    assert '--dry-run' in run.call_args.args[0] and '--no-index' in run.call_args.args[0]
    assert not list(output.parent.glob('.output-*'))


def test_missing_dependency_prevents_bundle_publication(assembly, bundle):
    from intelligence.model_artifacts import write_manifest
    host, output, run = assembly
    models = bundle / 'models/native_ai'
    write_manifest(models, provenance='test fixture')
    run.side_effect = [SimpleNamespace(stdout=f'NeuroShell v{CURRENT_VERSION} (fixture)'), subprocess.CalledProcessError(1, 'pip')]
    with pytest.raises(subprocess.CalledProcessError):
        prepare_release.assemble_bundle(host, output, model_dir=models, wheelhouse=bundle / 'wheels')
    assert not output.exists()


def test_corrupt_source_model_is_not_published(assembly, bundle):
    host, output, _ = assembly
    with pytest.raises(ValueError):
        prepare_release.assemble_bundle(host, output, model_dir=bundle / 'models/native_ai')
    assert not output.exists()


def test_archive_excludes_installed_environment_and_preserves_exact_files(bundle, tmp_path):
    import zipfile

    from scripts.archive_release import archive_bundle
    (bundle / '.venv').mkdir()
    (bundle / '.venv/operator.txt').write_text('private runtime')
    output = archive_bundle(bundle, tmp_path / 'release.zip')
    with zipfile.ZipFile(output) as archive:
        assert set(archive.namelist()) == set(runtime.verify_bundle(bundle)) | {'bundle-files.json'}
        assert all('.venv' not in name for name in archive.namelist())


def test_archive_does_not_replace_previous_artifact(bundle, tmp_path):
    from scripts.archive_release import archive_bundle
    output = tmp_path / 'release.zip'
    output.write_bytes(b'previous')
    with pytest.raises(FileExistsError): archive_bundle(bundle, output)
    assert output.read_bytes() == b'previous'


def test_archive_detects_file_changes_during_capture(bundle, tmp_path, monkeypatch):
    from scripts import archive_release
    original = archive_release.verify_bundle
    def change_after_validation(root):
        inventory = original(root)
        (root / 'README.md').write_text('changed after validation')
        return inventory
    monkeypatch.setattr(archive_release, 'verify_bundle', change_after_validation)
    output = tmp_path / 'release.zip'
    with pytest.raises(ValueError, match='changed'): archive_release.archive_bundle(bundle, output)
    assert not output.exists() and not list(tmp_path.glob('.archive-*'))


def test_installer_bootstrap_waits_propagates_failure_and_excludes_bundle_modules(tmp_path):
    import shutil
    installer = tmp_path / 'install runtime.py'
    shutil.copyfile(Path(runtime.__file__), installer)
    marker = tmp_path / 'hijacked'
    for module in ('subprocess', 'hashlib'):
        (tmp_path / f'{module}.py').write_text(f'from pathlib import Path; Path({str(marker)!r}).touch()\n')
    result = subprocess.run([sys.executable, str(installer)], capture_output=True, text=True, timeout=20)
    assert result.returncode == 1
    assert 'Runtime installation failed' in result.stderr
    assert not marker.exists()


@pytest.mark.parametrize('mutation', ['web-assets', 'old-server', 'missing-server', 'metadata-web', 'extra-web-wheel', 'duplicate', 'bad-zip'])
def test_bundle_cannot_resurrect_retired_browser(bundle, mutation):
    wheel = bundle / f'wheels/neuroshell-{CURRENT_VERSION}-py3-none-any.whl'
    if mutation == 'bad-zip':
        wheel.write_bytes(b'not a wheel')
    elif mutation == 'extra-web-wheel':
        (bundle / 'wheels/uvicorn-0.1-py3-none-any.whl').write_bytes(b'fixture')
    else:
        server = (Path(__file__).resolve().parents[1] / 'server.py').read_bytes()
        with zipfile.ZipFile(wheel, 'w') as archive:
            if mutation != 'missing-server':
                archive.writestr('server.py', b'import uvicorn' if mutation == 'old-server' else server)
            metadata = f'Metadata-Version: 2.1\nName: neuroshell\nVersion: {CURRENT_VERSION}\n'
            if mutation == 'metadata-web': metadata += 'Requires-Dist: FastAPI>=0.1; extra == "server"\n'
            archive.writestr(f'neuroshell-{CURRENT_VERSION}.dist-info/METADATA', metadata)
            if mutation == 'web-assets': archive.writestr('ui/web/assets/terminal.js', 'old dashboard')
            if mutation == 'duplicate': archive.writestr('server.py', server)
    refresh_inventory(bundle)
    with pytest.raises(ValueError): runtime.verify_bundle(bundle)


def test_supplied_stale_wheel_is_rejected_before_pip(bundle, tmp_path, monkeypatch):
    wheel = bundle / f'wheels/neuroshell-{CURRENT_VERSION}-py3-none-any.whl'
    with zipfile.ZipFile(wheel, 'a') as archive:
        archive.writestr('ui/web/index.html', 'old dashboard')
    run = Mock()
    monkeypatch.setattr(prepare_release.subprocess, 'run', run)
    with pytest.raises(ValueError, match='browser assets'):
        prepare_release.stage_wheels(tmp_path / 'staged', bundle / 'wheels')
    run.assert_not_called()


def test_retired_endpoint_allows_windows_checkout_line_endings(tmp_path):
    wheel = tmp_path / f'neuroshell-{CURRENT_VERSION}-py3-none-any.whl'
    source = (Path(__file__).resolve().parents[1] / 'server.py').read_bytes().replace(b'\r\n', b'\n')
    with zipfile.ZipFile(wheel, 'w') as archive:
        archive.writestr('server.py', source.replace(b'\n', b'\r\n'))
        archive.writestr('extensions/plugin_system.py', (Path(__file__).resolve().parents[1] / 'extensions/plugin_system.py').read_bytes())
        archive.writestr(f'neuroshell-{CURRENT_VERSION}.dist-info/METADATA', f'Name: neuroshell\nVersion: {CURRENT_VERSION}\n')
    runtime.verify_wheel_retirement([wheel])


def test_stale_python_plugin_loader_rejects_even_rehashed_bundle(bundle):
    wheel = bundle / f'wheels/neuroshell-{CURRENT_VERSION}-py3-none-any.whl'
    with zipfile.ZipFile(wheel, 'w') as archive:
        archive.writestr('server.py', (Path(__file__).resolve().parents[1] / 'server.py').read_bytes())
        archive.writestr('extensions/plugin_system.py', 'import importlib; print("stale loader")')
        archive.writestr(f'neuroshell-{CURRENT_VERSION}.dist-info/METADATA', f'Name: neuroshell\nVersion: {CURRENT_VERSION}\n')
    refresh_inventory(bundle)
    with pytest.raises(ValueError, match='Python plugin loader'):
        runtime.verify_bundle(bundle)


def test_bundle_version_mismatch_stops_before_pip(bundle, monkeypatch):
    info = json.loads((bundle / 'bundle-info.json').read_text())
    info['version'] = '999.0'
    (bundle / 'bundle-info.json').write_text(json.dumps(info))
    refresh_inventory(bundle)
    run = Mock()
    monkeypatch.setattr(runtime.subprocess, 'run', run)
    monkeypatch.setattr(runtime.sys, 'version_info', (3, 12))
    with pytest.raises(ValueError, match='version'):
        runtime.install(bundle)
    run.assert_not_called()


def test_transitive_direct_url_stops_before_pip(bundle, monkeypatch):
    dependency = bundle / 'wheels/dependency-1-py3-none-any.whl'
    with zipfile.ZipFile(dependency, 'w') as wheel:
        wheel.writestr('dependency-1.dist-info/METADATA',
                      'Name: dependency\nVersion: 1\nRequires-Dist: payload @ https://example.invalid/payload.whl\n')
    refresh_inventory(bundle)
    run = Mock()
    monkeypatch.setattr(runtime.subprocess, 'run', run)
    monkeypatch.setattr(runtime.sys, 'version_info', (3, 12))
    with pytest.raises(ValueError, match='Direct dependency'):
        runtime.install(bundle)
    run.assert_not_called()


def test_archive_concurrent_publication_preserves_winner(bundle, tmp_path, monkeypatch):
    from scripts import archive_release
    output = tmp_path / 'protected.zip'
    link = os.link

    def competing_link(source, destination):
        Path(destination).write_bytes(b'operator concurrent archive')
        return link(source, destination)

    monkeypatch.setattr(archive_release.os, 'link', competing_link)
    with pytest.raises(FileExistsError):
        archive_release.archive_bundle(bundle, output)
    assert output.read_bytes() == b'operator concurrent archive'


def test_archive_broken_symlink_is_not_overwritten(bundle, tmp_path):
    from scripts.archive_release import archive_bundle
    output = tmp_path / 'protected.zip'
    try:
        output.symlink_to(tmp_path / 'absent.zip')
    except OSError:
        pytest.skip('symlink creation unavailable')
    with pytest.raises(FileExistsError):
        archive_bundle(bundle, output)
    assert output.is_symlink()
