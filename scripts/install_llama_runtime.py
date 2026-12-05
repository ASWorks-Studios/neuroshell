# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Provision official standalone ggml-org/llama.cpp server runtime into neuroshell/bin/llama/.

Downloads the official Windows x64 Vulkan+CPU binary release zip from GitHub, extracts
llama-server.exe and its companion GGML/Vulkan DLLs, verifies ``llama-server.exe --version``,
and records SHA-256 checksums in ``runtime_manifest.json``.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DEST = ROOT / "bin" / "llama"
GITHUB_RELEASES_API = "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=15"
ALLOWED_ASSET_SUFFIXES = (
    "-bin-win-cpu-x64.zip",
    "-bin-win-avx2-x64.zip",
    "-bin-win-vulkan-x64.zip",
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _select_release_asset(releases: list[dict], *, prefer_vulkan: bool) -> tuple[str, str, str]:
    suffixes = (
        ("-bin-win-vulkan-x64.zip", "-bin-win-cpu-x64.zip", "-bin-win-avx2-x64.zip")
        if prefer_vulkan
        else ("-bin-win-cpu-x64.zip", "-bin-win-avx2-x64.zip")
    )
    for release_json in releases:
        tag = str(release_json.get("tag_name") or "unknown")
        assets = release_json.get("assets") or []
        for suffix in suffixes:
            for asset in assets:
                name = str(asset.get("name") or "")
                url = str(asset.get("browser_download_url") or "")
                if name.endswith(suffix) and url.startswith("https://github.com/"):
                    return tag, name, url
    raise RuntimeError("No official Windows x64 llama.cpp binary release asset found")


def install_llama_runtime(dest: Path = DEFAULT_DEST, *, prefer_vulkan: bool = False) -> dict:
    if sys.platform != "win32":
        raise RuntimeError("Automatic installer currently targets Windows x86_64 binaries")

    req = urllib.request.Request(
        GITHUB_RELEASES_API,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "NeuroShell-Installer/5.20.0"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        releases = json.loads(resp.read().decode("utf-8"))

    tag, asset_name, url = _select_release_asset(releases, prefer_vulkan=prefer_vulkan)
    print(f"[*] Downloading official llama.cpp {tag}: {asset_name}")

    with tempfile.TemporaryDirectory(prefix="neuroshell_llama_") as tmp:
        tmp_dir = Path(tmp)
        archive_path = tmp_dir / asset_name
        dl_req = urllib.request.Request(url, headers={"User-Agent": "NeuroShell-Installer/5.20.0"})
        with urllib.request.urlopen(dl_req, timeout=300) as resp:
            if not resp.geturl().startswith("https://"):
                raise ValueError("Download redirected away from HTTPS")
            size = 0
            with archive_path.open("wb") as out:
                while chunk := resp.read(1024 * 1024):
                    size += len(chunk)
                    if size > 512 * 1024 * 1024:
                        raise ValueError("llama.cpp archive exceeds 512 MiB safety cap")
                    out.write(chunk)

        extract_dir = tmp_dir / "extracted"
        extract_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(archive_path) as zf:
            total_uncompressed = sum(i.file_size for i in zf.infolist())
            if total_uncompressed > 1024 * 1024 * 1024:
                raise ValueError("Uncompressed archive exceeds 1 GiB cap")
            for info in zf.infolist():
                if info.is_dir() or stat.S_ISLNK(info.external_attr >> 16):
                    continue
                name = Path(info.filename).name
                if not name or not name.lower().endswith((".exe", ".dll")):
                    continue
                # Keep only llama-server.exe and runtime DLLs (skip unneeded CLI tools)
                if name.lower().endswith(".exe") and name.lower() != "llama-server.exe":
                    continue
                target = extract_dir / name
                with zf.open(info) as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)

        server_bin = extract_dir / "llama-server.exe"
        if not server_bin.is_file():
            raise FileNotFoundError("llama-server.exe missing from extracted archive")

        # Verify binary runs cleanly before replacing destination
        cp = subprocess.run([str(server_bin), "--version"], capture_output=True, text=True, timeout=15)
        if cp.returncode != 0:
            raise RuntimeError(f"llama-server.exe --version failed: {cp.stderr}")

        staging_dest = dest.with_name(f"{dest.name}.staging")
        shutil.rmtree(staging_dest, ignore_errors=True)
        staging_dest.mkdir(parents=True, exist_ok=True)
        files_manifest: dict[str, str] = {}
        for f in sorted(extract_dir.iterdir()):
            if f.is_file():
                target = staging_dest / f.name
                shutil.copy2(f, target)
                files_manifest[f.name] = _sha256(target)

        manifest = {
            "source": "https://github.com/ggml-org/llama.cpp",
            "tag": tag,
            "asset": asset_name,
            "files": files_manifest,
        }
        (staging_dest / "runtime_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

        if dest.exists():
            shutil.rmtree(dest)
        staging_dest.replace(dest)
        print(f"[+] Installed llama.cpp {tag} runtime to {dest} ({len(files_manifest)} files)")
        return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", type=Path, default=DEFAULT_DEST)
    parser.add_argument("--cpu-only", action="store_true")
    parser.add_argument("--vulkan", action="store_true")
    args = parser.parse_args()
    install_llama_runtime(args.dest, prefer_vulkan=bool(args.vulkan and not args.cpu_only))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
