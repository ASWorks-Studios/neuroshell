# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Data governance utilities for retention, rotation, and backup/restore drills."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import stat
import time
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath


@dataclass
class CleanupReport:
    deleted_files: int
    reclaimed_bytes: int


class DataGovernanceManager:
    """Enforce retention and perform backup/restore drills for ops artifacts."""

    def __init__(self, logs_dir: Path | str, audit_dir: Path | str):
        self.logs_dir = Path(logs_dir)
        self.audit_dir = Path(audit_dir)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.audit_dir.mkdir(parents=True, exist_ok=True)

    def enforce_retention_days(self, days: int) -> CleanupReport:
        cutoff = time.time() - (days * 24 * 3600)
        deleted = 0
        reclaimed = 0

        for root in (self.logs_dir, self.audit_dir):
            for path in root.glob("**/*"):
                if not path.is_file():
                    continue
                stat = path.stat()
                if stat.st_mtime < cutoff:
                    reclaimed += stat.st_size
                    path.unlink(missing_ok=True)
                    deleted += 1

        return CleanupReport(deleted_files=deleted, reclaimed_bytes=reclaimed)

    def create_backup(self, output_zip: Path | str) -> dict:
        target = Path(output_zip)
        target.parent.mkdir(parents=True, exist_ok=True)
        base = target.with_suffix("")

        archive_path = shutil.make_archive(str(base), "zip", root_dir=self.logs_dir.parent)
        archive = Path(archive_path)
        digest = self._sha256_file(archive)

        meta = {
            "created_at": time.time(),
            "archive": str(archive),
            "sha256": digest,
            "logs_dir": str(self.logs_dir),
            "audit_dir": str(self.audit_dir),
        }
        meta_path = archive.with_suffix(".zip.meta.json")
        meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        return meta

    MAX_RESTORE_BYTES: int = 512 * 1024 * 1024  # 512 MiB uncompressed ceiling
    MAX_RESTORE_FILES: int = 10_000

    def restore_backup(self, archive_zip: Path | str, restore_dir: Path | str) -> Path:
        import zipfile
        archive = Path(archive_zip)
        restore = Path(restore_dir).resolve()
        restore.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(archive, "r") as zf:
            members = zf.infolist()
            if len(members) > self.MAX_RESTORE_FILES:
                raise ValueError(
                    f"Backup archive exceeds maximum file count limit ({len(members)} > {self.MAX_RESTORE_FILES})"
                )

            validated: list[tuple[zipfile.ZipInfo, Path]] = []
            declared_total = 0
            for member in members:
                raw_name = member.filename
                if "\x00" in raw_name:
                    raise PermissionError(f"Zip slip path traversal detected: {raw_name!r}")

                # Reject symlinks encoded in POSIX external_attr
                unix_mode = member.external_attr >> 16
                if stat.S_ISLNK(unix_mode):
                    raise PermissionError(f"Refusing to extract symbolic link from archive: {raw_name}")

                norm = raw_name.replace("\\", "/")
                if (
                    norm.startswith("/")
                    or re.match(r"^[A-Za-z]:", norm)
                    or PurePosixPath(norm).is_absolute()
                    or PureWindowsPath(raw_name).is_absolute()
                ):
                    raise PermissionError(f"Zip slip absolute path detected: {raw_name}")

                parts = PurePosixPath(norm).parts
                if any(part == ".." for part in parts):
                    raise PermissionError(f"Zip slip path traversal detected: {raw_name}")

                rel_path = PurePosixPath(*[p for p in parts if p not in ("", ".")])
                target_path = (restore / rel_path).resolve()
                if not target_path.is_relative_to(restore):
                    raise PermissionError(f"Zip slip path traversal detected: {raw_name}")

                if member.file_size < 0:
                    raise ValueError(f"Invalid negative file size in archive member: {raw_name}")
                declared_total += member.file_size
                if declared_total > self.MAX_RESTORE_BYTES:
                    raise ValueError(
                        f"Backup archive exceeds maximum uncompressed size limit ({self.MAX_RESTORE_BYTES} bytes)"
                    )

                validated.append((member, target_path))

            extracted_bytes = 0
            chunk_size = 65536
            for member, target_path in validated:
                if member.is_dir() or member.filename.endswith(("/", "\\")):
                    target_path.mkdir(parents=True, exist_ok=True)
                    continue
                if target_path == restore:
                    continue
                target_path.parent.mkdir(parents=True, exist_ok=True)
                if target_path.is_symlink() or not target_path.parent.resolve().is_relative_to(restore):
                    raise PermissionError(f"Refusing to extract through symbolic link: {member.filename}")
                try:
                    with zf.open(member, "r") as src, open(target_path, "wb") as dst:
                        while True:
                            chunk = src.read(chunk_size)
                            if not chunk:
                                break
                            extracted_bytes += len(chunk)
                            if extracted_bytes > self.MAX_RESTORE_BYTES:
                                raise ValueError(
                                    f"Backup archive exceeds maximum uncompressed size limit ({self.MAX_RESTORE_BYTES} bytes)"
                                )
                            dst.write(chunk)
                except ValueError:
                    target_path.unlink(missing_ok=True)
                    raise
        return restore

    def validate_backup(self, archive_zip: Path | str, expected_sha256: str) -> bool:
        return self._sha256_file(Path(archive_zip)) == expected_sha256

    @staticmethod
    def _sha256_file(path: Path) -> str:
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                h.update(chunk)
        return h.hexdigest()
