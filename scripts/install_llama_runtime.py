# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Provision official standalone ggml-org/llama.cpp server runtime into neuroshell/bin/llama/.

Downloads the official Windows x64 Vulkan+CPU binary release zip from GitHub, verifies its
SHA-256 digest (via GitHub release asset digest, SHA256SUMS, or --sha256) fail-closed before
extraction, validates every archive member against Zip-Slip/symlink traversal, extracts
llama-server.exe and its companion GGML/Vulkan DLLs, verifies ``llama-server.exe --version``,
and records SHA-256 checksums in ``runtime_manifest.json``.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DEST = ROOT / "bin" / "llama"
GITHUB_RELEASES_API = "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=15"
ALLOWED_DOWNLOAD_HOSTS = {
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
}
ALLOWED_ASSET_SUFFIXES = (
    "-bin-win-cpu-x64.zip",
    "-bin-win-avx2-x64.zip",
    "-bin-win-vulkan-x64.zip",
)
SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
MAX_ARCHIVE_BYTES = 512 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 1024 * 1024 * 1024
MAX_CHECKSUM_BYTES = 2 * 1024 * 1024
WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _normalize_sha256(raw: str | None) -> str | None:
    if not raw:
        return None
    val = raw.strip()
    if val.lower().startswith("sha256:"):
        val = val[7:].strip()
    if not SHA256_RE.match(val):
        raise ValueError(f"Invalid SHA-256 digest: {raw!r}")
    return val.lower()


def _validate_https_host(url: str) -> None:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or (parsed.hostname or "").lower() not in ALLOWED_DOWNLOAD_HOSTS:
        raise ValueError(f"Refused untrusted download URL: {url}")


def _parse_sha256sums(content: str, asset_name: str) -> str | None:
    found: str | None = None
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        digest_raw, name_raw = parts[0].strip(), parts[1].strip()
        if not SHA256_RE.match(digest_raw):
            continue
        name = name_raw.lstrip("*").removeprefix("./")
        if name == asset_name:
            normalized = digest_raw.lower()
            if found is not None and found != normalized:
                raise ValueError(f"Conflicting SHA-256 checksums for {asset_name}")
            found = normalized
    return found


def _download_text(url: str) -> str:
    _validate_https_host(url)
    req = urllib.request.Request(url, headers={"User-Agent": "NeuroShell-Installer/5.20.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        _validate_https_host(resp.geturl())
        data = resp.read(MAX_CHECKSUM_BYTES + 1)
        if len(data) > MAX_CHECKSUM_BYTES:
            raise ValueError("Checksum manifest exceeds 2 MiB safety cap")
        return data.decode("utf-8")


def _select_release_asset(
    releases: list[dict],
    *,
    prefer_vulkan: bool,
) -> tuple[str, str, str, str | None, str | None]:
    """Return (tag, asset_name, asset_url, asset_digest, checksums_url)."""
    suffixes = (
        ("-bin-win-vulkan-x64.zip", "-bin-win-cpu-x64.zip", "-bin-win-avx2-x64.zip")
        if prefer_vulkan
        else ("-bin-win-cpu-x64.zip", "-bin-win-avx2-x64.zip")
    )
    for release_json in releases:
        tag = str(release_json.get("tag_name") or "unknown")
        assets = release_json.get("assets") or []
        sums_url: str | None = None
        for asset in assets:
            aname = str(asset.get("name") or "")
            aurl = str(asset.get("browser_download_url") or "")
            if aname.lower() in {"sha256sums.txt", "sha256sums", "checksums.txt"} and aurl.startswith("https://github.com/"):
                sums_url = aurl
                break
        for suffix in suffixes:
            for asset in assets:
                name = str(asset.get("name") or "")
                url = str(asset.get("browser_download_url") or "")
                if name.endswith(suffix) and url.startswith("https://github.com/"):
                    raw_digest = asset.get("digest")
                    digest = _normalize_sha256(str(raw_digest)) if raw_digest else None
                    return tag, name, url, digest, sums_url
    raise RuntimeError("No official Windows x64 llama.cpp binary release asset found")


def _validate_archive_member_path(member_name: str, dest_root: Path) -> Path:
    if not member_name or any(ord(ch) < 32 or ord(ch) == 127 for ch in member_name):
        raise ValueError(f"Archive member has invalid control characters: {member_name!r}")
    if member_name.startswith(("/", "\\")) or ":" in member_name:
        raise ValueError(f"Archive member uses unsafe absolute/drive path: {member_name!r}")

    normalized = member_name.replace("\\", "/")
    pure = PurePosixPath(normalized)
    if pure.is_absolute() or not pure.parts:
        raise ValueError(f"Archive member resolves to unsafe path: {member_name!r}")
    for part in pure.parts:
        if part in {"", ".", ".."}:
            raise ValueError(f"Archive member contains path traversal segment: {member_name!r}")
        stem = part.split(".", 1)[0].upper()
        if stem in WINDOWS_RESERVED_NAMES:
            raise ValueError(f"Archive member uses reserved Windows device name: {member_name!r}")

    resolved_root = dest_root.resolve()
    resolved_target = (resolved_root.joinpath(*pure.parts)).resolve()
    if not resolved_target.is_relative_to(resolved_root):
        raise ValueError(f"Archive member escapes extraction directory: {member_name!r}")
    return resolved_target


def _safe_extract_runtime_archive(archive_path: Path, extract_dir: Path) -> None:
    extract_dir.mkdir(parents=True, exist_ok=True)
    resolved_root = extract_dir.resolve()

    if zipfile.is_zipfile(archive_path):
        with zipfile.ZipFile(archive_path) as zf:
            infos = zf.infolist()
            total_uncompressed = 0
            for info in infos:
                total_uncompressed += info.file_size
                if total_uncompressed > MAX_UNCOMPRESSED_BYTES:
                    raise ValueError("Uncompressed archive exceeds 1 GiB cap")
                unix_mode = (info.external_attr >> 16) & 0o170000
                if stat.S_ISLNK(unix_mode) or (unix_mode and unix_mode not in (stat.S_IFREG, stat.S_IFDIR)):
                    raise ValueError(f"Archive contains disallowed symlink/special entry: {info.filename!r}")
                if info.external_attr & 0x0400:  # Windows FILE_ATTRIBUTE_REPARSE_POINT
                    raise ValueError(f"Archive contains Windows reparse point: {info.filename!r}")
                _validate_archive_member_path(info.filename, resolved_root)

            for info in infos:
                if info.is_dir():
                    continue
                name = PurePosixPath(info.filename.replace("\\", "/")).name
                if not name or not name.lower().endswith((".exe", ".dll")):
                    continue
                # Keep only llama-server.exe and runtime DLLs (skip unneeded CLI tools)
                if name.lower().endswith(".exe") and name.lower() != "llama-server.exe":
                    continue
                target = _validate_archive_member_path(name, resolved_root)
                with zf.open(info) as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
    elif tarfile.is_tarfile(archive_path):
        with tarfile.open(archive_path, "r:*") as tf:
            members = tf.getmembers()
            total_uncompressed = 0
            for member in members:
                if member.issym() or member.islnk() or member.isdev() or member.isfifo():
                    raise ValueError(f"Archive contains disallowed link/device entry: {member.name!r}")
                total_uncompressed += max(0, member.size)
                if total_uncompressed > MAX_UNCOMPRESSED_BYTES:
                    raise ValueError("Uncompressed archive exceeds 1 GiB cap")
                _validate_archive_member_path(member.name, resolved_root)

            for member in members:
                if not member.isfile():
                    continue
                name = PurePosixPath(member.name.replace("\\", "/")).name
                if not name or not name.lower().endswith((".exe", ".dll")):
                    continue
                if name.lower().endswith(".exe") and name.lower() != "llama-server.exe":
                    continue
                target = _validate_archive_member_path(name, resolved_root)
                src = tf.extractfile(member)
                if src is None:
                    continue
                with src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
    else:
        raise ValueError(f"Unsupported runtime archive format: {archive_path.name}")


def install_llama_runtime(
    dest: Path = DEFAULT_DEST,
    *,
    prefer_vulkan: bool = False,
    expected_sha256: str | None = None,
    allow_unverified: bool = False,
) -> dict:
    if sys.platform != "win32":
        raise RuntimeError("Automatic installer currently targets Windows x86_64 binaries")

    pinned_sha = _normalize_sha256(expected_sha256 or os.environ.get("NEUROSHELL_LLAMA_ARCHIVE_SHA256"))

    req = urllib.request.Request(
        GITHUB_RELEASES_API,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "NeuroShell-Installer/5.20.0"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        releases = json.loads(resp.read().decode("utf-8"))

    tag, asset_name, url, release_digest, sums_url = _select_release_asset(
        releases, prefer_vulkan=prefer_vulkan
    )
    resolved_sha = pinned_sha or release_digest
    if resolved_sha is None and sums_url:
        try:
            sums_text = _download_text(sums_url)
            resolved_sha = _parse_sha256sums(sums_text, asset_name)
        except Exception as exc:
            if not allow_unverified:
                raise RuntimeError(
                    f"Failed fetching/parsing release SHA256SUMS for {asset_name}: {exc}"
                ) from exc

    if resolved_sha is None and not allow_unverified:
        raise RuntimeError(
            f"Refusing to install unverified runtime archive {asset_name}: no SHA-256 digest "
            "was found in GitHub release metadata or SHA256SUMS. Pass --sha256 <hex> to pin "
            "a verified digest or --allow-unverified to explicitly bypass verification."
        )

    print(f"[*] Downloading official llama.cpp {tag}: {asset_name}")

    with tempfile.TemporaryDirectory(prefix="neuroshell_llama_") as tmp:
        tmp_dir = Path(tmp)
        archive_path = tmp_dir / asset_name
        _validate_https_host(url)
        dl_req = urllib.request.Request(url, headers={"User-Agent": "NeuroShell-Installer/5.20.0"})
        with urllib.request.urlopen(dl_req, timeout=300) as resp:
            _validate_https_host(resp.geturl())
            size = 0
            with archive_path.open("wb") as out:
                while chunk := resp.read(1024 * 1024):
                    size += len(chunk)
                    if size > MAX_ARCHIVE_BYTES:
                        raise ValueError("llama.cpp archive exceeds 512 MiB safety cap")
                    out.write(chunk)

        actual_sha = _sha256(archive_path)
        if resolved_sha is not None:
            if not hmac.compare_digest(actual_sha.lower(), resolved_sha.lower()):
                raise RuntimeError(
                    f"SHA-256 verification failed for {asset_name}: "
                    f"expected {resolved_sha}, got {actual_sha}"
                )
            print(f"[+] Verified SHA-256 for {asset_name}: {actual_sha}")
        else:
            print(f"[!] WARNING: --allow-unverified set; proceeding with unverified archive ({actual_sha})")

        extract_dir = tmp_dir / "extracted"
        _safe_extract_runtime_archive(archive_path, extract_dir)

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
            if f.is_file() and not f.is_symlink():
                target = staging_dest / f.name
                shutil.copy2(f, target)
                files_manifest[f.name] = _sha256(target)

        manifest = {
            "source": "https://github.com/ggml-org/llama.cpp",
            "tag": tag,
            "asset": asset_name,
            "archive_sha256": actual_sha,
            "verified": resolved_sha is not None,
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
    parser.add_argument(
        "--sha256",
        type=str,
        default=None,
        help="Expected 64-char SHA-256 hex digest of the downloaded release archive",
    )
    parser.add_argument(
        "--allow-unverified",
        action="store_true",
        help="Explicitly bypass mandatory SHA-256 verification (NOT recommended)",
    )
    args = parser.parse_args()
    install_llama_runtime(
        args.dest,
        prefer_vulkan=bool(args.vulkan and not args.cpu_only),
        expected_sha256=args.sha256,
        allow_unverified=bool(args.allow_unverified),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
