"""MSI sources contain only inventoried runtime files and escape XML paths."""
import hashlib
import json
import os
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import Mock

import pytest

from __version__ import __version__ as CURRENT_VERSION
from scripts import build_windows_msi as msi
from scripts.install_runtime import verify_bundle
from tests.test_release_integrity import bundle as bundle


def test_render_wxs_contains_exact_inventory_and_escaped_paths(bundle, tmp_path):
    host = bundle / ('NeuroShell.exe' if os.name == 'nt' else 'neuroshell-host')
    wxs = msi.render_wxs(host, tmp_path / 'installer.wxs', CURRENT_VERSION)
    xml = ET.parse(wxs)
    package = xml.find('{*}Package')
    assert package.attrib['Version'] == CURRENT_VERSION
    sources = {Path(node.attrib['Source']) for node in xml.findall('.//{*}File')}
    expected = {bundle / name for name in verify_bundle(bundle)} | {bundle / 'bundle-files.json'}
    assert sources == expected
    assert '**' not in wxs.read_text()


@pytest.mark.parametrize('version', ['4.0.0', '1.2', '256.1.0', '1.2.65536', '1.2.3"<bad>'])
def test_msi_rejects_invalid_or_mismatched_version(bundle, tmp_path, version):
    host = bundle / ('NeuroShell.exe' if os.name == 'nt' else 'neuroshell-host')
    with pytest.raises(ValueError):
        msi.render_wxs(host, tmp_path / 'out.wxs', version)


def test_msi_never_harvests_its_output_directory(bundle):
    host = bundle / ('NeuroShell.exe' if os.name == 'nt' else 'neuroshell-host')
    with pytest.raises(ValueError, match='outside'):
        msi.render_wxs(host, bundle / 'out.wxs', CURRENT_VERSION)


def test_rtf_unicode_and_control_characters_are_encoded():
    result = msi._text_to_rtf('a{b}\\c\né😀')
    assert '\\{b\\}' in result and '\\\\c' in result
    assert '\\par' in result and '\\u233?' in result and '\\u-10179?' in result
    result.encode('ascii')


@pytest.mark.parametrize('failure', ['nonzero', 'no-output'])
def test_failed_wix_cannot_report_old_artifact_as_success(bundle, tmp_path, monkeypatch, failure):
    monkeypatch.setattr(msi.platform, 'system', lambda: 'Windows')
    monkeypatch.setattr(msi.shutil, 'which', lambda _: 'wix')
    run = Mock(side_effect=subprocess.CalledProcessError(8, 'wix')) if failure == 'nonzero' else Mock()
    monkeypatch.setattr(msi.subprocess, 'run', run)
    host = bundle / ('NeuroShell.exe' if os.name == 'nt' else 'neuroshell-host')
    out = tmp_path / 'msi'
    with pytest.raises((subprocess.CalledProcessError, FileNotFoundError)):
        msi.build_msi_with_scope(host, out)
    assert not list(out.glob('*.msi')) and not list(out.glob('.msi-*'))


def test_existing_msi_is_preserved(bundle, tmp_path, monkeypatch):
    monkeypatch.setattr(msi.platform, 'system', lambda: 'Windows')
    monkeypatch.setattr(msi.shutil, 'which', lambda _: 'wix')
    out = tmp_path / 'msi'
    out.mkdir()
    previous = out / f'NeuroShell-windows-x64-{CURRENT_VERSION}.msi'
    previous.write_bytes(b'previous')
    run = Mock()
    monkeypatch.setattr(msi.subprocess, 'run', run)
    host = bundle / ('NeuroShell.exe' if os.name == 'nt' else 'neuroshell-host')
    with pytest.raises(FileExistsError):
        msi.build_msi(host, out)
    assert previous.read_bytes() == b'previous'
    run.assert_not_called()


@pytest.mark.parametrize('mutation', ['same-size-host', 'remove-license', 'reseal-model'])
def test_wix_input_mutation_prevents_publication(bundle, tmp_path, monkeypatch, mutation):
    monkeypatch.setattr(msi.platform, 'system', lambda: 'Windows')
    monkeypatch.setattr(msi.shutil, 'which', lambda _: 'wix')
    host = bundle / ('NeuroShell.exe' if os.name == 'nt' else 'neuroshell-host')
    out = tmp_path / 'msi'

    def compile_then_mutate(command, **kwargs):
        candidate = Path(command[command.index('-o') + 1])
        candidate.write_bytes(b'new mocked MSI candidate')
        if mutation == 'same-size-host':
            before = host.read_bytes()
            host.write_bytes(bytes([before[0] ^ 1]) + before[1:])
        elif mutation == 'remove-license':
            (bundle / 'LICENSE.txt').unlink()
        else:
            model = bundle / 'models/native_ai/bge_small_int8.onnx'
            model.write_bytes(b'changed model artifact')
            inventory_file = bundle / 'bundle-files.json'
            inventory = json.loads(inventory_file.read_text(encoding='utf-8'))
            inventory['models/native_ai/bge_small_int8.onnx'] = hashlib.sha256(model.read_bytes()).hexdigest()
            inventory_file.write_text(json.dumps(inventory), encoding='utf-8')
        return subprocess.CompletedProcess(command, 0)

    run = Mock(side_effect=compile_then_mutate)
    monkeypatch.setattr(msi.subprocess, 'run', run)
    with pytest.raises((ValueError, FileNotFoundError)):
        msi.build_msi_with_scope(host, out)
    run.assert_called_once()
    assert not list(out.glob('*.msi'))
    assert not list(out.glob('.msi-*'))


def test_wix_concurrent_publication_is_not_overwritten(bundle, tmp_path, monkeypatch):
    monkeypatch.setattr(msi.platform, 'system', lambda: 'Windows')
    monkeypatch.setattr(msi.shutil, 'which', lambda _: 'wix')
    host = bundle / ('NeuroShell.exe' if os.name == 'nt' else 'neuroshell-host')
    out = tmp_path / 'msi'
    winner = out / f'NeuroShell-windows-x64-{CURRENT_VERSION}.msi'

    def compile_and_publish_other(command, **kwargs):
        Path(command[command.index('-o') + 1]).write_bytes(b'losing candidate')
        winner.write_bytes(b'concurrent publication')
        return subprocess.CompletedProcess(command, 0)

    run = Mock(side_effect=compile_and_publish_other)
    monkeypatch.setattr(msi.subprocess, 'run', run)
    with pytest.raises(FileExistsError):
        msi.build_msi_with_scope(host, out)
    run.assert_called_once()
    assert winner.read_bytes() == b'concurrent publication'
    assert not list(out.glob('.msi-*'))
