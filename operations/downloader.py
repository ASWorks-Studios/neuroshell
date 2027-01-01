# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""
Universal Terminal Downloader Engine for NeuroShell.
Downloads anything from the terminal:
- Applications & tools via system package managers (winget, brew, apt)
- Git repositories and releases via git clone and gh release download
- Files, PDFs, documents, media, and archives via streaming HTTP/HTTPS
  with auto-resume (Range requests), live progress bar, speed indicator,
  and SHA-256 integrity verification.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from email.message import Message
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.parse import quote, unquote, urlparse
from urllib.request import Request

# Ensure neuroshell root is on sys.path regardless of execution CWD
_NEUROSHELL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _NEUROSHELL_ROOT not in sys.path:
    sys.path.insert(0, _NEUROSHELL_ROOT)

from core.scope_client import require_scope
from core.scoped_network import urlopen
from ui.table_formatter import AdaptiveTableFormatter

# ANSI Colors
C_RESET = "\033[0m"
C_BOLD = "\033[1m"
C_DIM = "\033[2m"
C_CYAN = "\033[36m"
C_GREEN = "\033[32m"
C_YELLOW = "\033[33m"
C_RED = "\033[31m"
C_MAGENTA = "\033[35m"
C_WHITE = "\033[37m"
C_MUTED = "\033[90m"


@dataclass
class DownloadResult:
    """Result of a download operation."""
    success: bool
    target: str
    target_type: str  # "file", "app", "repo"
    destination: Path | None = None
    bytes_downloaded: int = 0
    total_bytes: int = 0
    elapsed_seconds: float = 0.0
    sha256: str = ""
    error_message: str = ""
    resumed: bool = False

    def summary(self) -> str:
        if not self.success:
            return f"❌ Download failed: {self.error_message}"
        if self.target_type == "app":
            return f"✔ Application successfully installed via package manager: {self.target}"
        if self.target_type == "repo":
            return f"✔ Repository cloned to: {self.destination}"

        size_mb = self.bytes_downloaded / (1024 * 1024)
        speed = (size_mb / self.elapsed_seconds) if self.elapsed_seconds > 0 else 0
        resumed_str = " (Resumed)" if self.resumed else ""
        return (
            f"✔ Download completed{resumed_str}!\n"
            f"  • File: {self.destination}\n"
            f"  • Size: {size_mb:.2f} MB\n"
            f"  • Time: {self.elapsed_seconds:.1f}s ({speed:.2f} MB/s)\n"
            f"  • SHA-256: {self.sha256[:16]}..."
        )


class UniversalDownloader:
    """
    Production-grade universal downloader.
    Dynamically identifies URLs, apps, or git repositories.
    """

    USER_AGENT = "NeuroShell/5.0 (+https://github.com/ASWorks-Studios/neuroshell; UniversalDownloader)"
    CHUNK_SIZE = 64 * 1024  # 64 KB chunks
    MAX_DOWNLOAD_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB safety ceiling when Content-Length is absent or huge

    # Common apps mapping to known winget/brew package IDs when shorthand is used
    APP_ALIASES: dict[str, dict[str, str]] = {
        "chrome": {"win": "Google.Chrome", "mac": "google-chrome", "linux": "google-chrome-stable"},
        "google chrome": {"win": "Google.Chrome", "mac": "google-chrome", "linux": "google-chrome-stable"},
        "vscode": {"win": "Microsoft.VisualStudioCode", "mac": "visual-studio-code", "linux": "code"},
        "code": {"win": "Microsoft.VisualStudioCode", "mac": "visual-studio-code", "linux": "code"},
        "git": {"win": "Git.Git", "mac": "git", "linux": "git"},
        "gh": {"win": "GitHub.cli", "mac": "gh", "linux": "gh"},
        "github cli": {"win": "GitHub.cli", "mac": "gh", "linux": "gh"},
        "vlc": {"win": "VideoLAN.VLC", "mac": "vlc", "linux": "vlc"},
        "docker": {"win": "Docker.DockerDesktop", "mac": "docker", "linux": "docker.io"},
        "docker desktop": {"win": "Docker.DockerDesktop", "mac": "docker", "linux": "docker.io"},
        "spotify": {"win": "Spotify.Spotify", "mac": "spotify", "linux": "spotify-client"},
        "discord": {"win": "Discord.Discord", "mac": "discord", "linux": "discord"},
        "node": {"win": "OpenJS.NodeJS", "mac": "node", "linux": "nodejs"},
        "nodejs": {"win": "OpenJS.NodeJS", "mac": "node", "linux": "nodejs"},
        "python": {"win": "Python.Python.3.12", "mac": "python@3.12", "linux": "python3"},
        "7zip": {"win": "7zip.7zip", "mac": "sevenzip", "linux": "p7zip-full"},
        "neovim": {"win": "Neovim.Neovim", "mac": "neovim", "linux": "neovim"},
        "nvim": {"win": "Neovim.Neovim", "mac": "neovim", "linux": "neovim"},
        "ffmpeg": {"win": "Gyan.FFmpeg", "mac": "ffmpeg", "linux": "ffmpeg"},
        "postman": {"win": "Postman.Postman", "mac": "postman", "linux": "postman"},
    }

    def __init__(self, default_dir: Path | None = None):
        self.default_dir = Path(default_dir) if default_dir else (Path.home() / "Downloads")
        self.default_dir.mkdir(parents=True, exist_ok=True)

    def download(
        self,
        target: str,
        destination: str | Path | None = None,
        custom_filename: str | None = None,
        resume: bool = True,
        show_progress: bool = True,
        expected_sha256: str | None = None,
    ) -> DownloadResult:
        """
        Main entrypoint: download any URL, git repo, or application.
        """
        clean_target = target.strip().strip("'\"")
        if not clean_target:
            return DownloadResult(success=False, target="", target_type="", error_message="Target is empty")
        if expected_sha256 is not None and (
            not isinstance(expected_sha256, str)
            or not re.fullmatch(r"[a-fA-F0-9]{64}", expected_sha256)
            or not clean_target.startswith(("http://", "https://", "ftp://"))
            or self._is_git_target(clean_target)
        ):
            return DownloadResult(success=False, target=clean_target, target_type="file",
                error_message="Expected SHA-256 must be 64 hexadecimal characters for a direct file URL")

        # 0. Check if target is a batch URL file
        if clean_target.startswith(("-f ", "--file ")) or (os.path.isfile(clean_target) and clean_target.endswith((".txt", ".urls"))):
            if clean_target.startswith("-f "):
                batch_file = clean_target.removeprefix("-f ").strip()
            elif clean_target.startswith("--file "):
                batch_file = clean_target.removeprefix("--file ").strip()
            else:
                batch_file = clean_target
            return self._download_batch_from_file(batch_file, destination=destination)

        # 0.5. Check if target is an explicit academic paper or PDF query
        if clean_target.lower().startswith(("paper:", "arxiv:", "pdf:")):
            query = re.sub(r"^(?:paper|arxiv|pdf):\s*", "", clean_target, flags=re.IGNORECASE)
            return self._search_and_download_paper(query, destination=destination, show_progress=show_progress)

        # 0.6. Check if target is a repository search directive
        if clean_target.lower().startswith(("repo:", "github:")):
            query = re.sub(r"^(?:repo|github):\s*", "", clean_target, flags=re.IGNORECASE)
            return self._search_and_download_repo(query, destination=destination, show_progress=show_progress)

        # 1. Check if target is a Git repository
        if self._is_git_target(clean_target):
            return self._download_git_repo(clean_target, destination, show_progress=show_progress)

        # 2. Check if target is a direct Web URL (HTTP/HTTPS)
        if clean_target.startswith(("http://", "https://", "ftp://")):
            return self._download_file_url(
                clean_target,
                destination=destination,
                custom_filename=custom_filename,
                resume=resume,
                show_progress=show_progress,
                expected_sha256=expected_sha256,
            )

        # 3. Check if input has explicit 'paper' or 'pdf' prefix (e.g., "paper attention is all you need")
        lower_target = clean_target.lower()
        if lower_target.startswith("paper ") or lower_target.startswith("pdf "):
            query = clean_target.split(" ", 1)[1].strip()
            return self._search_and_download_paper(query, destination=destination, show_progress=show_progress)

        # 4. Check if input has explicit 'repo ' prefix (e.g. "repo huggingface transformers")
        if lower_target.startswith("repo "):
            query = clean_target.split(" ", 1)[1].strip()
            return self._search_and_download_repo(query, destination=destination, show_progress=show_progress)

        # 5. Otherwise, treat as an Application / Package download & install
        return self._download_application(clean_target)

    # ═══════════════════════════════════════════════════════
    # 1. Direct Web File Downloader
    # ═══════════════════════════════════════════════════════

    def _download_file_url(
        self,
        url: str,
        destination: str | Path | None = None,
        custom_filename: str | None = None,
        resume: bool = True,
        show_progress: bool = True,
        expected_sha256: str | None = None,
    ) -> DownloadResult:
        """Stage and validate a transfer before atomically publishing the file."""
        start_time = time.time()
        initial_response = None
        resource_url = url
        try:
            if custom_filename is not None:
                self._validate_filename(custom_filename)
            if expected_sha256 is not None and not re.fullmatch(r"[a-fA-F0-9]{64}", expected_sha256):
                raise ValueError("Expected SHA-256 must be 64 hexadecimal characters")
            request_headers = {"User-Agent": self.USER_AGENT, "Accept-Encoding": "identity"}
            headers: Any = {}
            # HEAD is optional; it must not consume a second GET or a file body.
            if urlparse(url).scheme in {"http", "https"}:
                try:
                    with urlopen(Request(url, headers=request_headers, method="HEAD"), timeout=15) as response:
                        headers = response.headers
                        resource_url = response.geturl()
                except HTTPError as error:
                    error.close()
                    if error.code not in {405, 501}:
                        raise
                    initial_response = urlopen(Request(url, headers=request_headers), timeout=30)
                    headers = initial_response.headers
                    resource_url = initial_response.geturl()
            filename = custom_filename or self._extract_filename(url, headers)
            if destination and not Path(destination).is_dir():
                target_file = Path(destination)
            else:
                dest_dir = Path(destination) if destination else self.default_dir
                target_file = dest_dir / filename
            self._validate_filename(target_file.name)
            target_file.parent.mkdir(parents=True, exist_ok=True)
            # Resolve only the parent: replacing a final symlink must never write
            # through it. The same destination shares a lock across URLs/processes.
            target_key = os.path.normcase(str(target_file.parent.resolve() / target_file.name))
            state_base = target_file.parent / (".neuroshell-download-" + hashlib.sha256(target_key.encode()).hexdigest()[:24])
            with self._transfer_lock(state_base.with_suffix(".lock")):
                if target_file.is_symlink():
                    raise ValueError("Download destination must not be a symbolic link")
                return self._transfer_file(url, target_file, state_base, headers, request_headers,
                    resume and initial_response is None, show_progress, expected_sha256, start_time,
                    resource_url, initial_response)

        except Exception as e:
            return DownloadResult(
                success=False,
                target=url,
                target_type="file",
                error_message=str(e),
                elapsed_seconds=time.time() - start_time,
            )
        finally:
            if initial_response is not None:
                initial_response.close()

    @staticmethod
    def _validate_filename(filename: str) -> None:
        """Accept one portable filename, never an alternate path or device."""
        if (not filename or filename in {".", ".."} or filename[-1:] in {".", " "}
            or any(ord(char) < 32 or ord(char) == 127 or char in '/\\:<>"|?*' for char in filename)
            or re.match(r"^(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)", filename, re.IGNORECASE)):
            raise ValueError("Download filename must be a single portable filename")

    @staticmethod
    def _open_state(path: Path):
        """Open a private regular sidecar without following links or truncating."""
        if path.is_symlink():
            raise ValueError("Download state must not be a symbolic link")
        fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0), 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError("Download state must be a private regular file")
            return os.fdopen(fd, "r+b")
        except BaseException:
            os.close(fd)
            raise

    @classmethod
    @contextmanager
    def _transfer_lock(cls, path: Path) -> Iterator[None]:
        # Advisory locks are released by the OS even after a crash. Keep the
        # inode in place so waiting/new processes cannot lock different files.
        with cls._open_state(path) as lock:
            if sys.platform == "win32":
                import msvcrt
                try:
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError as error:
                    raise OSError("Another download is using this destination") from error
            else:
                import fcntl
                try:
                    fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError as error:
                    raise OSError("Another download is using this destination") from error
            try:
                yield
            finally:
                if sys.platform == "win32":
                    msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

    @staticmethod
    def _content_length(headers: Any) -> int | None:
        value = headers.get("Content-Length")
        if value is None:
            return None
        if not re.fullmatch(r"[0-9]+", value):
            raise ValueError("Invalid Content-Length")
        return int(value)

    @staticmethod
    def _strong_etag(headers: Any) -> str:
        value = headers.get("ETag", "")
        return value if re.fullmatch(r'"[^"\r\n]*"', value) else ""

    def _transfer_file(self, url: str, target_file: Path, state_base: Path, headers: Any,
        request_headers: dict[str, str], resume: bool, show_progress: bool,
        expected_sha256: str | None, start_time: float, resource_url: str,
        initial_response: Any = None) -> DownloadResult:
        partial = state_base.with_suffix(".part")
        metadata_path = state_base.with_suffix(".json")
        url_key = hashlib.sha256(url.encode()).hexdigest()
        resource_key = hashlib.sha256(resource_url.encode()).hexdigest()
        hasher = hashlib.sha256()
        downloaded = 0
        total_bytes = self._content_length(headers)
        etag = self._strong_etag(headers)
        try:
            with self._open_state(metadata_path) as metadata_file:
                metadata = json.loads(metadata_file.read(8192))
            if not isinstance(metadata, dict):
                metadata = {}
        except (ValueError, UnicodeError):
            metadata = {}
        with self._open_state(partial) as out_f:
            if (resume and etag and total_bytes is not None
                and metadata.get("url") == url_key and metadata.get("etag") == etag
                and metadata.get("resource") == resource_key
                and metadata.get("total") == total_bytes):
                for chunk in iter(lambda: out_f.read(self.CHUNK_SIZE), b""):
                    hasher.update(chunk)
                size = out_f.tell()
                if (0 < size < total_bytes and size == metadata.get("size")
                    and hasher.hexdigest() == metadata.get("sha256")):
                    downloaded = size
            if downloaded:
                request_headers = {**request_headers, "Range": f"bytes={downloaded}-", "If-Range": etag}
            else:
                hasher = hashlib.sha256()
                out_f.seek(0)
                out_f.truncate()
            with (initial_response if initial_response is not None else
                  urlopen(Request(url, headers=request_headers), timeout=30)) as response:
                status = response.getcode()
                response_length = self._content_length(response.headers)
                response_etag = self._strong_etag(response.headers)
                response_key = hashlib.sha256(response.geturl().encode()).hexdigest()
                if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                    raise ValueError("Unsupported Content-Encoding for file download")
                is_resumed = status == 206
                if is_resumed:
                    content_range = response.headers.get("Content-Range", "")
                    match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", content_range)
                    if not downloaded or not match:
                        raise ValueError("Unexpected or invalid Content-Range")
                    begin, end, total = map(int, match.groups())
                    if (begin != downloaded or end != total - 1 or total != total_bytes
                        or end < begin or response_etag != etag or response_key != resource_key
                        or (response_length is not None and response_length != end - begin + 1)):
                        raise ValueError("Inconsistent range or validator in resumed response")
                elif status in {200, None}:  # FTP has no HTTP status or resume contract.
                    downloaded = 0
                    hasher = hashlib.sha256()
                    out_f.seek(0)
                    out_f.truncate()
                    total_bytes = response_length
                    etag = response_etag
                    resource_key = response_key
                else:
                    raise ValueError(f"Unexpected download response status: {status}")
                if show_progress:
                    print(f"\n  {C_BOLD}{C_CYAN}⬇ Downloading: {C_WHITE}{target_file.name}{C_RESET}")
                try:
                    last_update = time.time()
                    bytes_since_update = 0
                    while True:
                        chunk = response.read(self.CHUNK_SIZE)
                        if not chunk:
                            break
                        if downloaded + len(chunk) > self.MAX_DOWNLOAD_BYTES:
                            raise ValueError(
                                f"Download exceeds maximum allowed size ({self.MAX_DOWNLOAD_BYTES} bytes)"
                            )
                        out_f.write(chunk)
                        hasher.update(chunk)
                        downloaded += len(chunk)
                        bytes_since_update += len(chunk)
                        if total_bytes is not None and downloaded > total_bytes:
                            raise ValueError("Transfer exceeds declared Content-Length")
                        now = time.time()
                        if show_progress and now - last_update >= 0.15:
                            speed_mb = bytes_since_update / (1024 * 1024) / (now - last_update)
                            self._print_progress_bar(downloaded, total_bytes or 0, speed_mb)
                            last_update, bytes_since_update = now, 0
                    if total_bytes is not None and downloaded != total_bytes:
                        raise ValueError(f"Incomplete transfer: received {downloaded} of {total_bytes} bytes")
                    if expected_sha256 is not None and hasher.hexdigest() != expected_sha256.lower():
                        raise ValueError("Downloaded file does not match expected SHA-256")
                finally:
                    out_f.flush()
                    os.fsync(out_f.fileno())
                    metadata = {"url": url_key, "resource": resource_key, "etag": etag, "total": total_bytes,
                        "size": downloaded, "sha256": hasher.hexdigest()}
                    # A crash during this write can only disable resume; the
                    # final file remains intact and partial bytes are rehashed.
                    with self._open_state(metadata_path) as metadata_file:
                        metadata_file.truncate(0)
                        metadata_file.write(json.dumps(metadata).encode("utf-8"))
                        metadata_file.flush()
                        os.fsync(metadata_file.fileno())
        os.replace(partial, target_file)
        # Publication has already succeeded; housekeeping cannot undo success.
        try:
            metadata_path.unlink(missing_ok=True)
        except OSError:
            pass
        if show_progress:
            self._print_progress_bar(downloaded, downloaded, 0.0, finished=True)
            print()
        return DownloadResult(success=True, target=url, target_type="file", destination=target_file,
            bytes_downloaded=downloaded, total_bytes=downloaded, elapsed_seconds=time.time() - start_time,
            sha256=hasher.hexdigest(), resumed=is_resumed)

    def _extract_filename(self, url: str, headers: Any) -> str:
        """Extract clean filename from Content-Disposition header or URL path."""
        # Both header and URL names are untrusted suggestions, never paths.
        cd = headers.get("Content-Disposition", "")
        if cd:
            message = Message()
            message["Content-Disposition"] = cd
            candidate = message.get_filename()
            if candidate:
                name = candidate.replace("\\", "/").rsplit("/", 1)[-1]
                try:
                    self._validate_filename(name)
                    return name
                except ValueError:
                    pass
        name = unquote(urlparse(url).path).replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
        try:
            self._validate_filename(name)
            return name
        except ValueError:
            pass

        # Content-Type fallback
        ct = headers.get("Content-Type", "").lower()
        if "pdf" in ct:
            return f"document_{int(time.time())}.pdf"
        elif "zip" in ct or "compressed" in ct:
            return f"archive_{int(time.time())}.zip"
        elif "json" in ct:
            return f"data_{int(time.time())}.json"
        elif "csv" in ct:
            return f"data_{int(time.time())}.csv"
        elif "html" in ct:
            return f"page_{int(time.time())}.html"

        return f"download_{int(time.time())}.bin"

    def _print_progress_bar(self, downloaded: int, total: int, speed_mb: float, finished: bool = False) -> None:
        """Render modern animated progress bar with ETA and speed."""
        cols = shutil.get_terminal_size(fallback=(80, 24)).columns
        bar_len = min(30, max(12, cols - 50))

        down_mb = downloaded / (1024 * 1024)
        if total > 0:
            pct = min(100.0, (downloaded / total) * 100)
            filled = int(bar_len * (downloaded / total))
            bar = "█" * filled + "░" * (bar_len - filled)
            total_mb = total / (1024 * 1024)
            rem_bytes = max(0, total - downloaded)
            eta_sec = int(rem_bytes / (speed_mb * 1024 * 1024)) if speed_mb > 0 else 0
            eta_str = f"ETA: {eta_sec // 60:02d}:{eta_sec % 60:02d}"
            sys.stdout.write(
                f"\r  {C_CYAN}[{C_GREEN}{bar}{C_CYAN}]{C_RESET} "
                f"{C_BOLD}{pct:5.1f}%{C_RESET} • "
                f"{C_WHITE}{down_mb:.1f}/{total_mb:.1f} MB{C_RESET} • "
                f"{C_YELLOW}{speed_mb:.1f} MB/s{C_RESET} • "
                f"{C_MUTED}{eta_str}{C_RESET}  "
            )
        else:
            bar = "█" * (bar_len // 2) + "░" * (bar_len // 2)
            sys.stdout.write(
                f"\r  {C_CYAN}[{C_GREEN}{bar}{C_CYAN}]{C_RESET} "
                f"{C_BOLD}{down_mb:.2f} MB{C_RESET} • "
                f"{C_YELLOW}{speed_mb:.1f} MB/s{C_RESET}  "
            )
        sys.stdout.flush()

    # ═══════════════════════════════════════════════════════
    # 2. Git Repository Downloader
    # ═══════════════════════════════════════════════════════

    def _is_git_target(self, target: str) -> bool:
        """Detect if target represents a Git repository without accepting CLI flags."""
        if not target or target.startswith("-") or any(c.isspace() or ord(c) < 32 for c in target):
            return False
        if re.match(r"^(?:https?|ssh|git)://[^\s]+\.git$", target, re.IGNORECASE):
            return True
        if re.match(r"^git@[A-Za-z0-9._-]+:[A-Za-z0-9_./-]+(?:\.git)?$", target):
            return True
        if re.match(r"^https?://(?:www\.)?github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/?$", target):
            return True
        # Shorthand github repo: "owner/repo" (when not a file path)
        if re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", target) and not os.path.exists(target):
            return True
        return False

    def _download_git_repo(self, repo_target: str, destination: str | Path | None = None, show_progress: bool = True) -> DownloadResult:
        """Clone a git repository using git CLI with option-injection protection."""
        start_time = time.time()
        if not self._is_git_target(repo_target):
            return DownloadResult(
                success=False,
                target=repo_target,
                target_type="repo",
                error_message="Invalid git repository target",
                elapsed_seconds=time.time() - start_time,
            )
        clone_url = repo_target
        if re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", repo_target):
            clone_url = f"https://github.com/{repo_target}.git"
        elif not clone_url.endswith(".git") and "github.com" in clone_url:
            clone_url = f"{clone_url.rstrip('/')}.git"

        repo_name = clone_url.rstrip("/").split("/")[-1].removesuffix(".git")
        try:
            self._validate_filename(repo_name)
        except ValueError as exc:
            return DownloadResult(
                success=False,
                target=clone_url,
                target_type="repo",
                error_message=str(exc),
                elapsed_seconds=time.time() - start_time,
            )
        dest_path = Path(destination) if destination else (Path.cwd() / repo_name)

        if show_progress:
            print(f"\n  {C_BOLD}{C_CYAN}🐙 Cloning Repository: {C_WHITE}{clone_url}{C_RESET}")
            print(f"  {C_MUTED}Destination: {dest_path}{C_RESET}\n")

        cmd = ["git", "clone", "--", clone_url, str(dest_path)]
        try:
            require_scope('unconfined', 'git clone and its configured transports')
            res = subprocess.run(cmd, capture_output=False, text=True)
            if res.returncode == 0:
                return DownloadResult(
                    success=True,
                    target=clone_url,
                    target_type="repo",
                    destination=dest_path,
                    elapsed_seconds=time.time() - start_time,
                )
            else:
                return DownloadResult(
                    success=False,
                    target=clone_url,
                    target_type="repo",
                    error_message=f"git clone exited with code {res.returncode}",
                    elapsed_seconds=time.time() - start_time,
                )
        except Exception as e:
            return DownloadResult(
                success=False,
                target=clone_url,
                target_type="repo",
                error_message=str(e),
                elapsed_seconds=time.time() - start_time,
            )

    # ═══════════════════════════════════════════════════════
    # 3. Application & Package Downloader (Dynamic Zero-Hardcoding)
    # ═══════════════════════════════════════════════════════

    def _resolve_package_dynamically(self, app_name: str) -> str | None:
        """
        Dynamically query platform package repository for the exact package ID.
        Zero hardcoding — discovers packages live at runtime.
        """
        system = platform.system()
        clean = app_name.strip()
        candidates: set[str] = set()
        if not clean or clean.startswith("-"):
            return None
        try:
            if system == "Windows":
                cmd = ["winget", "search", clean, "--accept-source-agreements"]
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=12)
                if res.returncode == 0 and res.stdout:
                    lines = res.stdout.strip().splitlines()
                    header_idx = -1
                    for idx, line in enumerate(lines):
                        if "Name" in line and "Id" in line:
                            header_idx = idx
                            break
                    if header_idx != -1 and header_idx + 2 < len(lines):
                        for row in lines[header_idx + 2:]:
                            parts = re.split(r"\s{2,}", row.strip())
                            if len(parts) >= 2:
                                name_col = parts[0]
                                id_col = parts[1].split()[0]
                                if clean.casefold() in {name_col.casefold(), id_col.casefold()}:
                                    candidates.add(id_col)
            elif system == "Darwin":
                cmd = ["brew", "search", clean]
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
                if res.returncode == 0 and res.stdout:
                    for line in res.stdout.strip().splitlines():
                        if line.strip().startswith("==>"):
                            continue
                        for cand in line.split():
                            if cand.casefold() == clean.casefold():
                                candidates.add(cand)
            else:
                cmd = ["apt-cache", "search", clean]
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
                if res.returncode == 0 and res.stdout:
                    lines = res.stdout.strip().splitlines()
                    for line in lines:
                        parts = line.split()
                        if parts and parts[0].casefold() == clean.casefold():
                            candidates.add(parts[0])
        except Exception:
            pass
        return next(iter(candidates)) if len(candidates) == 1 else None

    def _download_application(self, app_name: str) -> DownloadResult:
        """Resolve application name dynamically and invoke platform package manager."""
        try:
            require_scope('unconfined', 'package discovery and installation')
        except PermissionError as exc:
            return DownloadResult(success=False, target=app_name, target_type='app', error_message=str(exc))
        start_time = time.time()
        system = platform.system()
        clean_app = app_name.lower().replace("download ", "").replace("install ", "").strip()

        # Check aliases cache first
        pkg_id = None
        if clean_app in self.APP_ALIASES:
            alias = self.APP_ALIASES[clean_app]
            if system == "Windows":
                pkg_id = alias.get("win")
            elif system == "Darwin":
                pkg_id = alias.get("mac")
            else:
                pkg_id = alias.get("linux")

        # Zero hardcoding fallback: dynamically discover package from package manager catalog
        if not pkg_id:
            print(f"  {C_MUTED}🔍 Dynamically searching package repository for '{clean_app}'...{C_RESET}")
            dyn_id = self._resolve_package_dynamically(clean_app)
            if dyn_id:
                pkg_id = dyn_id
                print(f"  {C_GREEN}✔ Discovered package: {C_BOLD}{pkg_id}{C_RESET}")
            else:
                pkg_id = clean_app  # Fallback to direct name

        print(f"\n  {C_BOLD}{C_CYAN}📦 Installing Application: {C_WHITE}{clean_app} ({pkg_id}){C_RESET}\n")

        try:
            from operations.package_commands import validate_package_id
            pkg_id = validate_package_id(pkg_id, system)
            if system == 'Windows':
                commands = [['winget', 'install', '--id', pkg_id, '--exact',
                             '--accept-source-agreements', '--accept-package-agreements']]
            elif system == 'Darwin':
                commands = [['brew', 'install', pkg_id]]
            else:
                commands = [['sudo', 'apt', 'update'], ['sudo', 'apt', 'install', '-y', pkg_id]]
            for args in commands:
                print(f"  {C_MUTED}Executing: {subprocess.list2cmdline(args)}{C_RESET}\n")
                require_scope('unconfined', 'package installation')
                res = subprocess.run(args, shell=False)
                if res.returncode != 0:
                    break
            if res.returncode == 0:
                return DownloadResult(
                    success=True,
                    target=clean_app,
                    target_type="app",
                    elapsed_seconds=time.time() - start_time,
                )
            else:
                return DownloadResult(
                    success=False,
                    target=clean_app,
                    target_type="app",
                    error_message=f"Package manager exited with code {res.returncode}",
                    elapsed_seconds=time.time() - start_time,
                )
        except Exception as e:
            return DownloadResult(
                success=False,
                target=clean_app,
                target_type="app",
                error_message=str(e),
                elapsed_seconds=time.time() - start_time,
            )

    # ═══════════════════════════════════════════════════════
    # 4. Academic Paper & PDF Search Downloader
    # ═══════════════════════════════════════════════════════

    def _search_and_download_paper(
        self,
        query: str,
        destination: str | Path | None = None,
        show_progress: bool = True,
    ) -> DownloadResult:
        """
        Dynamically search academic repositories (arXiv API) for papers and download the direct PDF.
        """
        clean_query = query.strip().strip("'\"")
        print(f"\n  {C_BOLD}{C_CYAN}📚 Searching Academic Repository for Paper: {C_WHITE}'{clean_query}'{C_RESET}\n")

        # Check if query is an explicit arXiv ID
        m_arxiv = re.match(r"^(\d{4}\.\d{4,5}(?:v\d+)?)$", clean_query)
        if m_arxiv:
            arxiv_id = m_arxiv.group(1)
            pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"
            custom_name = f"arxiv_{arxiv_id}.pdf"
            return self._download_file_url(pdf_url, destination=destination, custom_filename=custom_name, show_progress=show_progress)

        # Query arXiv API
        try:
            api_url = f"https://export.arxiv.org/api/query?search_query=ti:%22{quote(clean_query)}%22&max_results=1"
            req = Request(api_url, headers={"User-Agent": self.USER_AGENT})
            with urlopen(req, timeout=12) as resp:
                xml_data = resp.read(2 * 1024 * 1024)

            tree = ET.fromstring(xml_data)
            ns = {"atom": "http://www.w3.org/2005/Atom"}
            entry = tree.find("atom:entry", ns)

            if entry is None:
                api_url = f"https://export.arxiv.org/api/query?search_query=all:%22{quote(clean_query)}%22&max_results=1"
                req = Request(api_url, headers={"User-Agent": self.USER_AGENT})
                with urlopen(req, timeout=12) as resp:
                    xml_data = resp.read(2 * 1024 * 1024)
                tree = ET.fromstring(xml_data)
                entry = tree.find("atom:entry", ns)

            if entry is not None:
                title_elem = entry.find("atom:title", ns)
                id_elem = entry.find("atom:id", ns)
                paper_title = title_elem.text.strip().replace("\n", " ") if title_elem is not None and title_elem.text else clean_query
                paper_id_url = id_elem.text.strip() if id_elem is not None and id_elem.text else ""

                aid_match = re.search(r"(\d{4}\.\d{4,5}(?:v\d+)?)", paper_id_url)
                if aid_match:
                    arxiv_id = aid_match.group(1)
                    pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"
                    safe_title = re.sub(r"[^\w\-_.]", "_", paper_title)[:50]
                    custom_name = f"{safe_title}_{arxiv_id}.pdf"
                    print(f"  {C_GREEN}✔ Found Paper: {C_BOLD}{paper_title}{C_RESET}")
                    print(f"  {C_MUTED}Direct PDF: {pdf_url}{C_RESET}\n")
                    return self._download_file_url(pdf_url, destination=destination, custom_filename=custom_name, show_progress=show_progress)

            return DownloadResult(
                success=False,
                target=clean_query,
                target_type="file",
                error_message=f"No academic paper found matching '{clean_query}'",
            )
        except Exception as e:
            return DownloadResult(
                success=False,
                target=clean_query,
                target_type="file",
                error_message=f"Paper search error: {e}",
            )

    # ═══════════════════════════════════════════════════════
    # 5. Repository Search Downloader
    # ═══════════════════════════════════════════════════════

    def _search_and_download_repo(
        self,
        query: str,
        destination: str | Path | None = None,
        show_progress: bool = True,
    ) -> DownloadResult:
        """
        Dynamically search GitHub for matching repository and clone.
        """
        clean_query = query.strip().strip("'\"")
        print(f"\n  {C_BOLD}{C_CYAN}🐙 Searching GitHub for Repository: {C_WHITE}'{clean_query}'{C_RESET}\n")

        # 1. Try gh CLI search (guard against leading-dash flag injection)
        if clean_query and not clean_query.startswith("-"):
            try:
                cmd = ["gh", "search", "repos", "--limit", "1", "--json", "fullName,description", "--", clean_query]
                require_scope('unconfined', 'GitHub CLI and its configured transports')
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
                if res.returncode == 0 and res.stdout:
                    data = json.loads(res.stdout)
                    if data and isinstance(data, list) and len(data) > 0:
                        matched_repo = data[0].get("fullName")
                        desc = data[0].get("description", "")
                        if matched_repo:
                            print(f"  {C_GREEN}✔ Found Repository: {C_BOLD}{matched_repo}{C_RESET} ({desc[:60]}...)")
                            return self._download_git_repo(matched_repo, destination=destination, show_progress=show_progress)
            except Exception:
                pass

        # 2. Fallback to public GitHub Search API
        try:
            api_url = f"https://api.github.com/search/repositories?q={quote(clean_query)}&per_page=1"
            req = Request(api_url, headers={"User-Agent": self.USER_AGENT})
            with urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read(2 * 1024 * 1024))
            if data.get("items"):
                matched_repo = data["items"][0].get("full_name")
                if matched_repo:
                    print(f"  {C_GREEN}✔ Found Repository via API: {C_BOLD}{matched_repo}{C_RESET}")
                    return self._download_git_repo(matched_repo, destination=destination, show_progress=show_progress)
        except Exception:
            pass

        return DownloadResult(
            success=False,
            target=clean_query,
            target_type="repo",
            error_message=f"No repository found matching '{clean_query}'",
        )

    # ═══════════════════════════════════════════════════════
    # 6. Batch Downloads from File
    # ═══════════════════════════════════════════════════════

    def _download_batch_from_file(
        self,
        file_path: str | Path,
        destination: str | Path | None = None,
    ) -> DownloadResult:
        """Download multiple targets listed in a text file."""
        p = Path(file_path)
        if not p.is_file():
            return DownloadResult(success=False, target=str(file_path), target_type="file", error_message=f"File not found: {file_path}")

        with open(p, encoding="utf-8", errors="replace") as f:
            targets = [line.strip() for line in f if line.strip() and not line.startswith("#")]

        if not targets:
            return DownloadResult(success=False, target=str(file_path), target_type="file", error_message="No targets found in file")

        dest_dir = Path(destination) if destination else self.default_dir
        if dest_dir.exists() and not dest_dir.is_dir():
            return DownloadResult(
                success=False,
                target=str(file_path),
                target_type="batch",
                error_message=f"Batch download destination must be a directory, not an existing file: {dest_dir}",
            )
        dest_dir.mkdir(parents=True, exist_ok=True)

        print(f"\n  {C_BOLD}{C_CYAN}📋 Batch Downloading {len(targets)} Targets from: {C_WHITE}{p.name}{C_RESET}\n")
        results: list[DownloadResult] = []
        summary_rows = []

        for idx, t in enumerate(targets):
            print(f"  [{idx + 1}/{len(targets)}] Processing: {t}")
            entry = t.strip().strip("'\"")
            # Batch URL lists may only fetch direct file URLs or explicit git URLs —
            # never recurse into nested batch files or trigger OS package installs.
            if entry.startswith(("http://", "https://", "ftp://")) and not self._is_git_target(entry):
                res = self._download_file_url(entry, destination=dest_dir, show_progress=True)
            elif self._is_git_target(entry) and entry.startswith(("http://", "https://", "ssh://", "git://", "git@")):
                res = self._download_git_repo(entry, destination=dest_dir, show_progress=True)
            else:
                res = DownloadResult(
                    success=False,
                    target=entry,
                    target_type="file",
                    error_message="Batch URL files only allow direct HTTP/HTTPS/FTP or explicit git repository URLs",
                )
            results.append(res)
            status_str = "SUCCESS" if res.success else "FAILED"
            size_mb = f"{res.bytes_downloaded / (1024 * 1024):.2f}"
            summary_rows.append([str(idx + 1), res.destination.name if res.destination else t[:30], res.target_type.upper(), size_mb, status_str])

        formatter = AdaptiveTableFormatter()
        print("\n" + formatter.render_table(
            headers=["#", "TARGET", "TYPE", "SIZE (MB)", "STATUS"],
            rows=summary_rows,
            title=f"Batch Download Summary ({p.name})",
        ))

        success_count = sum(1 for r in results if r.success)
        failed_count = len(results) - success_count
        return DownloadResult(
            success=(success_count == len(results)),
            target=str(file_path),
            target_type="batch",
            destination=Path(destination) if destination else self.default_dir,
            bytes_downloaded=sum(r.bytes_downloaded for r in results),
            elapsed_seconds=sum(r.elapsed_seconds for r in results),
            error_message="" if failed_count == 0 else f"{failed_count} of {len(results)} batch downloads failed",
        )


def main(argv: list[str] | None = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Download files, repositories, or applications")
    parser.add_argument("targets", nargs="*", help="URL [destination], app, or paper/repo query")
    parser.add_argument("-f", "--file", dest="batch", help="File containing download URLs")
    parser.add_argument("--sha256", help="Expected SHA-256 for a direct file URL")
    parser.add_argument("--output", "-o", help="Destination file or existing directory")
    parser.add_argument("--filename", help="A single portable output filename")
    parser.add_argument("--no-resume", action="store_true")
    args = parser.parse_args(argv)
    if args.batch:
        if len(args.targets) > 1:
            parser.error("A URL list accepts at most one destination")
        target = f"-f {args.batch}"
        destination = args.output or (args.targets[0] if args.targets else None)
    else:
        if not args.targets:
            parser.error("A target is required")
        kind = args.targets[0].lower()
        if kind in {"paper", "pdf", "repo", "github"}:
            if len(args.targets) < 2:
                parser.error("A search query is required")
            target = kind + ":" + " ".join(args.targets[1:])
            destination = args.output
        else:
            joined = " ".join(args.targets).strip()
            if len(args.targets) >= 2 and joined.lower() in UniversalDownloader.APP_ALIASES:
                target = joined
                destination = args.output
            else:
                if len(args.targets) > 2:
                    parser.error("A direct target accepts at most one destination")
                target = args.targets[0]
                destination = args.output or (args.targets[1] if len(args.targets) == 2 else None)
    result = UniversalDownloader().download(target, destination=destination,
        custom_filename=args.filename, resume=not args.no_resume, expected_sha256=args.sha256)
    print(result.summary())
    return 0 if result.success else 1


if __name__ == "__main__":
    raise SystemExit(main())
