"""Build an MSI containing exactly the files of a verified Windows runtime bundle."""
from __future__ import annotations

import argparse
import os
import platform
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from __version__ import __version__
from scripts.build_windows_bundle import staging_directory
from scripts.install_runtime import read_json, verify_bundle

APP_NAME = 'NeuroShell'
MANUFACTURER = 'ASWorks'
UPGRADE_CODE = '{3AABDE41-223D-4DE2-96F2-5A2F1F8D43A1}'
WIX = 'http://wixtoolset.org/schemas/v4/wxs'
UI = WIX + '/ui'
ET.register_namespace('', WIX)
ET.register_namespace('ui', UI)


def verified_inventory(root: Path) -> dict[str, str]:
    info = read_json(root / 'bundle-info.json')
    if info.get('self_contained') is True:
        from scripts.build_windows_bundle import verify_windows_bundle
        return verify_windows_bundle(root)
    return verify_bundle(root)


def _text_to_rtf(text: str) -> str:
    parts = []
    for char in text.replace('\r\n', '\n').replace('\r', '\n'):
        if char in '\\{}':
            parts.append('\\' + char)
        elif char == '\n':
            parts.append('\\par\n')
        elif ord(char) < 128:
            parts.append(char)
        else:
            encoded = char.encode('utf-16-le')
            for index in range(0, len(encoded), 2):
                unit = int.from_bytes(encoded[index:index + 2], 'little', signed=True)
                parts.append(f'\\u{unit}?')
    return '{\\rtf1\\ansi\\deff0{\\fonttbl{\\f0 Calibri;}}\\f0\\fs22\n' + ''.join(parts) + '\n}'


def _prepare_license_rtf(license_text_path: Path, out_dir: Path) -> Path:
    path = out_dir / 'LICENSE.rtf'
    path.write_text(_text_to_rtf(license_text_path.read_text(encoding='utf-8')), encoding='ascii')
    return path


def render_wxs(exe_path: Path, wxs_path: Path, version: str, scope: str = 'perMachine',
               license_rtf_path: Path | None = None) -> Path:
    if scope not in {'perMachine', 'perUser'}:
        raise ValueError('Invalid installation scope')
    if not re.fullmatch(r'\d+\.\d+\.\d+', version) or any(int(n) > limit for n, limit in zip(version.split('.'), (255, 255, 65535), strict=True)):
        raise ValueError('Invalid MSI product version')
    root = exe_path.resolve().parent
    inventory = verified_inventory(root)
    if not exe_path.is_file() or read_json(root / 'bundle-info.json').get('version') != version:
        raise ValueError('MSI version and executable must match the bundle')
    if wxs_path.resolve().is_relative_to(root):
        raise ValueError('Installer output must be outside the input bundle')
    wix = ET.Element(f'{{{WIX}}}Wix')
    package = ET.SubElement(wix, f'{{{WIX}}}Package', Name=APP_NAME, Manufacturer=MANUFACTURER,
                            Version=version, UpgradeCode=UPGRADE_CODE, Scope=scope,
                            Language='1033', Compressed='yes')
    ET.SubElement(package, f'{{{WIX}}}MajorUpgrade', DowngradeErrorMessage='A newer NeuroShell version is already installed.')
    ET.SubElement(package, f'{{{WIX}}}MediaTemplate', EmbedCab='yes')
    if license_rtf_path:
        ET.SubElement(package, f'{{{WIX}}}WixVariable', Id='WixUILicenseRtf', Value=str(license_rtf_path.resolve()))
        ET.SubElement(package, f'{{{UI}}}WixUI', Id='WixUI_InstallDir', InstallDirectory='INSTALLFOLDER')
    standard = ET.SubElement(package, f'{{{WIX}}}StandardDirectory',
                             Id='LocalAppDataFolder' if scope == 'perUser' else 'ProgramFiles64Folder')
    install = ET.SubElement(standard, f'{{{WIX}}}Directory', Id='INSTALLFOLDER', Name=APP_NAME)
    directories = {'': install}
    group = ET.SubElement(package, f'{{{WIX}}}ComponentGroup', Id='AppFiles')
    for index, name in enumerate(sorted([*inventory, 'bundle-files.json'])):
        current = ''
        for part in Path(name).parts[:-1]:
            parent = current
            current = str(Path(current) / part)
            if current not in directories:
                directories[current] = ET.SubElement(directories[parent], f'{{{WIX}}}Directory',
                                                     Id=f'Dir_{len(directories)}', Name=part)
        component = ET.SubElement(group, f'{{{WIX}}}Component', Id=f'Component_{index}', Guid='*',
                                  Directory=directories[current].attrib['Id'])
        ET.SubElement(component, f'{{{WIX}}}File', Id=f'File_{index}',
                      Source=str(root / name), KeyPath='yes')
    feature = ET.SubElement(package, f'{{{WIX}}}Feature', Id='MainFeature', Title=APP_NAME, Level='1')
    ET.SubElement(feature, f'{{{WIX}}}ComponentGroupRef', Id='AppFiles')
    wxs_path.parent.mkdir(parents=True, exist_ok=True)
    ET.indent(wix)
    ET.ElementTree(wix).write(wxs_path, encoding='utf-8', xml_declaration=True)
    return wxs_path


def build_msi_with_scope(exe_path: Path, out_dir: Path, version: str = __version__, scope: str = 'perMachine') -> Path:
    if platform.system() != 'Windows':
        raise RuntimeError('MSI builds require Windows')
    wix = shutil.which('wix')
    if wix is None:
        wix = next((str(path) for version_number in (6, 5, 4)
                    if (path := Path(f'C:/Program Files/WiX Toolset v{version_number}.0/bin/wix.exe')).is_file()), None)
    if wix is None:
        raise RuntimeError('WiX Toolset v4+ is required')
    root = exe_path.resolve().parent
    original_inventory = verified_inventory(root)
    out_dir = out_dir.resolve()
    if out_dir.is_relative_to(root):
        raise ValueError('Installer output must be outside the input bundle')
    suffix = 'user' if scope == 'perUser' else 'x64'
    destination = out_dir / f'{APP_NAME}-windows-{suffix}-{version}.msi'
    if destination.exists():
        raise FileExistsError(f'Installer already exists: {destination}')
    out_dir.mkdir(parents=True, exist_ok=True)
    with staging_directory(out_dir, '.msi-') as temporary:
        stage = Path(temporary)
        license_rtf = _prepare_license_rtf(root / 'LICENSE.txt', stage)
        wxs = render_wxs(exe_path, stage / 'installer.wxs', version, scope, license_rtf)
        candidate = stage / 'NeuroShell.msi'
        subprocess.run([wix, 'build', str(wxs), '-arch', 'x64', '-ext', 'WixToolset.UI.wixext',
                        '-o', str(candidate)], check=True, timeout=600)
        if not candidate.is_file() or candidate.stat().st_size == 0:
            raise FileNotFoundError('WiX did not produce an installer')
        if verified_inventory(root) != original_inventory:
            raise ValueError('Bundle inputs changed while compiling installer')
        # Fail if another writer publishes first; do not overwrite on POSIX.
        os.link(candidate, destination)
        candidate.unlink()
    return destination


def build_msi(exe_path: Path, out_dir: Path, version: str = __version__) -> Path:
    return build_msi_with_scope(exe_path, out_dir, version)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exe', type=Path, required=True, help='Host inside a verified runtime bundle')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--version', default=__version__)
    parser.add_argument('--scope', choices=['perMachine', 'perUser'], default='perMachine')
    args = parser.parse_args(argv)
    try:
        print(build_msi_with_scope(args.exe, args.output, args.version, args.scope))
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f'MSI build failed: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
