#!/usr/bin/env python3
# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Build NeuroShell Terminal v5.20.0 one-click Windows installer & model release assets.

Produces in ``dist/release_assets/``:
  1. ``NeuroShell-Terminal-Setup-5.20.0-x64.exe``  (self-contained Inno Setup installer)
  2. ``NeuroShellTerminal-5.20.0-win-x64-portable.zip``
  3. ``neuroshell-models-tier1-v5.20.0.zip``       (BGE-Small INT8 + index + recipes + vocab + manifest)
  4. ``neuroshell-models-tier2-v5.20.0.zip``       (Qwen2.5-Coder-0.5B Q4_K_M + Fixer/Explainer LoRAs + manifest)
  5. ``neuroshell-llama-runtime-win-x64.zip``      (llama-server.exe + GGML CPU backends)
  6. ``models-manifest.json``
  7. ``SHA256SUMS.txt``
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from __version__ import __version__
from intelligence.model_artifacts import REQUIRED, SLM_FILES, validate_manifest

ASSETS_DIR = ROOT / "dist" / "release_assets"
STAGE_DIR = ROOT / "build" / "desktop_installer_stage"
ISCC_DEFAULT = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe"

RUNTIME_PACKAGES = (
    "onnxruntime>=1.20,<2",
    "numpy>=1.24,<3",
    "rich>=13.0",
    "psutil>=5.9",
    "toml>=0.10",
    "cryptography>=50.0.2,<51",
    "colorama>=0.4",
)

SOURCE_PACKAGES = (
    "core",
    "intelligence",
    "operations",
    "llm",
    "nlp",
    "observability",
    "learning",
    "resilience",
    "help",
    "ui",
    "extensions",
    "deploy",
    "editions",
)

ROOT_FILES = (
    "__version__.py",
    "config.py",
    "main.py",
    "neuroshell_cli.py",
    "server.py",
    "LICENSE",
    "LICENSE.txt",
    "THIRD_PARTY_NOTICES.md",
    "PRIVACY.md",
    "README.md",
)

VC_DLLS = ("vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll", "concrt140.dll")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def build_model_and_runtime_zips(out_dir: Path) -> None:
    models_dir = ROOT / "models" / "native_ai"
    manifest = validate_manifest(models_dir, require_slm=True)

    # Exact sealed full manifest
    shutil.copyfile(models_dir / "manifest.json", out_dir / "models-manifest.json")

    # Tier-1 archive (~35.6 MiB raw -> compressed smaller)
    tier1_manifest = {
        "schema_version": manifest["schema_version"],
        "encoding": manifest["encoding"],
        "provenance": manifest["provenance"],
        "files": manifest["files"],
    }
    tier1_zip = out_dir / f"neuroshell-models-tier1-v{__version__}.zip"
    with zipfile.ZipFile(tier1_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for name in sorted(REQUIRED):
            zf.write(models_dir / name, arcname=name)
        zf.writestr("manifest.json", json.dumps(tier1_manifest, indent=2) + "\n")

    # Tier-2 archive (GGUF weights use ZIP_STORED so extraction takes < 1s)
    tier2_zip = out_dir / f"neuroshell-models-tier2-v{__version__}.zip"
    with zipfile.ZipFile(tier2_zip, "w", compression=zipfile.ZIP_STORED) as zf:
        for name in sorted(SLM_FILES):
            zf.write(models_dir / name, arcname=name)
        zf.write(models_dir / "manifest.json", arcname="manifest.json")

    # llama.cpp runtime archive
    llama_dir = ROOT / "bin" / "llama"
    if not (llama_dir / "llama-server.exe").is_file():
        raise FileNotFoundError(f"Missing llama-server.exe in {llama_dir}")
    llama_zip = out_dir / "neuroshell-llama-runtime-win-x64.zip"
    with zipfile.ZipFile(llama_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in sorted(llama_dir.iterdir()):
            if p.is_file() and not p.is_symlink():
                zf.write(p, arcname=p.name)

    print(f"[ok] Built {tier1_zip.name} ({tier1_zip.stat().st_size / (1024*1024):.1f} MB)")
    print(f"[ok] Built {tier2_zip.name} ({tier2_zip.stat().st_size / (1024*1024):.1f} MB)")
    print(f"[ok] Built {llama_zip.name} ({llama_zip.stat().st_size / (1024*1024):.1f} MB)")


def copy_clean_sources(stage: Path) -> None:
    for name in ROOT_FILES:
        src = ROOT / name
        if src.is_file():
            shutil.copyfile(src, stage / name)

    for pkg in SOURCE_PACKAGES:
        src_dir = ROOT / pkg

        def _ignore(directory: str, names: list[str]) -> set[str]:
            skip = {
                n
                for n in names
                if n in {"__pycache__", ".pytest_cache", "build", "dist", "node_modules"}
                or n.endswith((".pyc", ".pyo", ".pyd"))
            }
            if Path(directory) == ROOT / "ui":
                skip.add("web")
            return skip

        shutil.copytree(src_dir, stage / pkg, ignore=_ignore)

    # Minimal scripts/train resource needed by NativeEngine._get_fallback_catalog()
    train_dst = stage / "scripts" / "train"
    train_dst.mkdir(parents=True, exist_ok=True)
    (stage / "scripts" / "__init__.py").write_text("", encoding="utf-8")
    (train_dst / "__init__.py").write_text("", encoding="utf-8")
    shutil.copyfile(
        ROOT / "scripts" / "train" / "action_catalog.json",
        train_dst / "action_catalog.json",
    )

    if (ROOT / "assets").is_dir():
        shutil.copytree(ROOT / "assets", stage / "assets")
    if (ROOT / "licenses").is_dir():
        shutil.copytree(ROOT / "licenses", stage / "licenses")


def copy_private_python_runtime(stage: Path) -> Path:
    py_base = Path(sys.base_prefix).resolve()
    py_dst = stage / "python_runtime"
    py_dst.mkdir(parents=True, exist_ok=True)

    for fname in ("python.exe", "pythonw.exe", "python3.dll", "python312.dll", "LICENSE.txt"):
        src = py_base / fname
        if not src.is_file():
            raise FileNotFoundError(f"Missing CPython base file: {src}")
        shutil.copyfile(src, py_dst / fname)

    for sub in ("Lib", "DLLs"):
        src_tree = py_base / sub

        def _ignore(directory: str, names: list[str], *, sub: str = sub, root: Path = src_tree) -> set[str]:
            ignored = {
                "__pycache__",
                "sitecustomize.py",
                "usercustomize.py",
                "_tkinter.pyd",
                "tcl86t.dll",
                "tk86t.dll",
            }
            ignored.update(n for n in names if n.endswith((".pyc", ".pyo", ".pth")))
            if Path(directory) == root and sub == "Lib":
                ignored |= {"site-packages", "test", "idlelib", "ensurepip", "tkinter", "turtledemo"}
            return set(names) & ignored

        shutil.copytree(src_tree, py_dst / sub, ignore=_ignore)

    site_packages = py_dst / "Lib" / "site-packages"
    site_packages.mkdir(parents=True, exist_ok=True)

    # Install pure runtime wheels into private site-packages cleanly
    pip_cmd = [
        sys.executable,
        "-m",
        "pip",
        "install",
        "--prefer-binary",
        "--no-compile",
        "--upgrade",
        "--target",
        str(site_packages),
        *RUNTIME_PACKAGES,
    ]
    subprocess.run(pip_cmd, check=True)

    # Prune __pycache__ and bloated test dirs in site-packages
    for p in list(site_packages.rglob("*")):
        if not p.exists():
            continue
        if p.is_dir() and p.name in {"__pycache__", "tests", "test", "testing"}:
            shutil.rmtree(p, ignore_errors=True)
        elif p.is_file() and p.suffix.lower() in {".pyc", ".pyo", ".pdb", ".lib"}:
            p.unlink(missing_ok=True)

    # Copy VC++ runtime DLLs alongside python.exe and NeuroShellTerminal.exe
    sys32 = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    for dll in VC_DLLS:
        src = sys32 / dll
        if not src.is_file():
            src = py_base / dll
        if src.is_file():
            shutil.copyfile(src, py_dst / dll)
            shutil.copyfile(src, stage / dll)

    pth = py_dst / "python312._pth"
    pth.write_text("..\nLib\nLib/site-packages\nDLLs\nimport site\n", encoding="utf-8", newline="\n")
    return py_dst / "python.exe"


def smoke_staged_runtime(stage: Path, py_exe: Path) -> None:
    env = {
        "SystemRoot": os.environ.get("SystemRoot", r"C:\Windows"),
        "PATH": str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"),
        "USERPROFILE": str(stage),
        "TEMP": os.environ.get("TEMP", r"C:\Windows\Temp"),
        "TMP": os.environ.get("TMP", r"C:\Windows\Temp"),
        "NEUROSHELL_DISABLE_SLM": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    code = (
        "import sys, os; "
        "import onnxruntime, numpy, rich, psutil, toml, cryptography, colorama; "
        "import core.ipc_server, intelligence.native_engine, intelligence.local_slm; "
        "from main import NeuroShell; "
        "app = NeuroShell(start_ipc=False); "
        "print('ISOLATED_STAGE_PYTHON_OK', sys.version.split()[0])"
    )
    subprocess.run(
        [str(py_exe), "-X", "utf8", "-c", code],
        cwd=str(stage),
        env=env,
        check=True,
        timeout=60,
    )


def build_stage_directory() -> Path:
    if STAGE_DIR.exists():
        shutil.rmtree(STAGE_DIR)
    STAGE_DIR.mkdir(parents=True, exist_ok=True)

    tauri_exe = ROOT / "desktop" / "src-tauri" / "target" / "release" / "neuroshell-terminal.exe"
    gui_exe = tauri_exe if tauri_exe.is_file() else ROOT / "NeuroShellTerminal.exe"
    if not gui_exe.is_file():
        raise FileNotFoundError("Missing NeuroShellTerminal release binary")
    shutil.copyfile(gui_exe, STAGE_DIR / "NeuroShellTerminal.exe")

    cli_exe = ROOT / "NeuroShell.exe"
    if cli_exe.is_file():
        shutil.copyfile(cli_exe, STAGE_DIR / "NeuroShell.exe")

    copy_clean_sources(STAGE_DIR)
    py_exe = copy_private_python_runtime(STAGE_DIR)
    smoke_staged_runtime(STAGE_DIR, py_exe)
    print(f"[ok] Staged and verified clean isolated runtime in {STAGE_DIR}")
    return STAGE_DIR


def build_portable_zip(stage: Path, out_dir: Path) -> Path:
    out_zip = out_dir / f"NeuroShellTerminal-{__version__}-win-x64-portable.zip"
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in sorted(stage.rglob("*")):
            if p.is_file() and not p.is_symlink():
                zf.write(p, arcname=p.relative_to(stage).as_posix())
    print(f"[ok] Built {out_zip.name} ({out_zip.stat().st_size / (1024*1024):.1f} MB)")
    return out_zip


def build_inno_installer(stage: Path, out_dir: Path) -> Path:
    iscc = Path(os.environ.get("ISCC_EXE", str(ISCC_DEFAULT)))
    if not iscc.is_file():
        raise FileNotFoundError(f"Inno Setup ISCC.exe not found at {iscc}")

    iss_path = ROOT / "build" / "NeuroShellTerminal.iss"
    setup_base = f"NeuroShell-Terminal-Setup-{__version__}-x64"
    icon_path = ROOT / "assets" / "icon.ico"
    license_path = ROOT / "LICENSE"

    iss_content = f"""#define MyAppName "NeuroShell Terminal"
#define MyAppVersion "{__version__}"
#define MyAppPublisher "ASWorks Studios"
#define MyAppURL "https://github.com/ASWorks-Studios/neuroshell"
#define MyAppExeName "NeuroShellTerminal.exe"

[Setup]
AppId={{{{8F5E3B4A-9B3E-4C12-9F8B-2B1C7E915A18}}}}
AppName={{#MyAppName}}
AppVersion={{#MyAppVersion}}
AppVerName={{#MyAppName}} {{#MyAppVersion}}
AppPublisher={{#MyAppPublisher}}
AppPublisherURL={{#MyAppURL}}
AppSupportURL={{#MyAppURL}}/issues
VersionInfoVersion={__version__}.0
VersionInfoCompany={{#MyAppPublisher}}
VersionInfoDescription=NeuroShell Terminal Installer
DefaultDirName={{localappdata}}\\Programs\\NeuroShell Terminal
DefaultGroupName=NeuroShell Terminal
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
AllowNoIcons=yes
LicenseFile={license_path}
OutputDir={out_dir}
OutputBaseFilename={setup_base}
SetupIconFile={icon_path}
UninstallDisplayIcon={{app}}\\{{#MyAppExeName}}
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
CloseApplicationsFilter=*.exe
ChangesEnvironment=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &Desktop shortcut"; GroupDescription: "Additional shortcuts:"
Name: "addtopath"; Description: "Add NeuroShell Terminal to your User PATH"; GroupDescription: "System integration:"

[Files]
Source: "{stage}\\*"; DestDir: "{{app}}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{{group}}\\NeuroShell Terminal"; Filename: "{{app}}\\{{#MyAppExeName}}"; IconFilename: "{{app}}\\assets\\icon.ico"
Name: "{{group}}\\Uninstall NeuroShell Terminal"; Filename: "{{uninstallexe}}"
Name: "{{userdesktop}}\\NeuroShell Terminal"; Filename: "{{app}}\\{{#MyAppExeName}}"; IconFilename: "{{app}}\\assets\\icon.ico"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Environment"; ValueType: expandsz; ValueName: "Path"; ValueData: "{{olddata}};{{app}}"; Check: NeedsAddPath('{{app}}'); Tasks: addtopath

[Run]
Filename: "{{app}}\\{{#MyAppExeName}}"; Description: "Launch NeuroShell Terminal (automatically installs local AI models in background)"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{{app}}\\python_runtime\\__pycache__"
Type: files; Name: "{{app}}\\*.pyc"

[Code]
function NeedsAddPath(Param: string): boolean;
var
  OrigPath: string;
begin
  if not RegQueryStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', OrigPath) then
  begin
    Result := True;
    exit;
  end;
  Result := Pos(';' + Uppercase(Param) + ';', ';' + Uppercase(OrigPath) + ';') = 0;
end;
"""
    iss_path.write_text(iss_content, encoding="utf-8")
    subprocess.run([str(iscc), str(iss_path)], check=True)
    setup_exe = out_dir / f"{setup_base}.exe"
    if not setup_exe.is_file():
        raise FileNotFoundError(f"Expected installer missing: {setup_exe}")
    print(f"[ok] Built {setup_exe.name} ({setup_exe.stat().st_size / (1024*1024):.1f} MB)")
    return setup_exe


def write_checksums(out_dir: Path) -> None:
    sums_path = out_dir / "SHA256SUMS.txt"
    lines = []
    for p in sorted(out_dir.iterdir()):
        if p.is_file() and p.name != "SHA256SUMS.txt":
            lines.append(f"{sha256_file(p)}  {p.name}")
    sums_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"[ok] Wrote {sums_path.name} ({len(lines)} assets)")


def main() -> int:
    ap = argparse.ArgumentParser(description="Build NeuroShell Terminal installer & release assets")
    ap.add_argument("--skip-models", action="store_true", help="Skip building model/llama ZIP assets")
    args = ap.parse_args()

    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    if not args.skip_models:
        build_model_and_runtime_zips(ASSETS_DIR)
    stage = build_stage_directory()
    build_portable_zip(stage, ASSETS_DIR)
    build_inno_installer(stage, ASSETS_DIR)
    write_checksums(ASSETS_DIR)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
