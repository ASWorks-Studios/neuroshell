# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Update channel and signed manifest utilities for desktop release delivery."""

from __future__ import annotations

import hashlib
import json
import subprocess
import time
from pathlib import Path


class UpdateManager:
    """Build and verify update manifests for stable/beta/canary channels."""

    CHANNELS = ("stable", "beta", "canary")

    def __init__(self, release_dir: Path | str):
        self.release_dir = Path(release_dir)
        self.release_dir.mkdir(parents=True, exist_ok=True)

    def build_manifest(
        self,
        version: str,
        channel: str,
        artifacts: list[Path | str],
        notes: str = "",
        min_supported_version: str = "",
    ) -> dict:
        channel_norm = channel.strip().lower()
        if channel_norm not in self.CHANNELS:
            raise ValueError(f"invalid channel: {channel}")

        rows = []
        for art in artifacts:
            path = Path(art)
            if not path.exists():
                raise FileNotFoundError(f"artifact not found: {path}")
            rows.append(
                {
                    "name": path.name,
                    "path": str(path),
                    "size_bytes": path.stat().st_size,
                    "sha256": self.sha256_file(path),
                }
            )

        return {
            "manifest_version": 1,
            "created_at": time.time(),
            "version": version,
            "channel": channel_norm,
            "min_supported_version": min_supported_version,
            "release_notes": notes,
            "artifacts": rows,
        }

    def write_manifest(self, manifest: dict, output_path: Path | str) -> Path:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return out

    def validate_manifest_integrity(self, manifest: dict) -> dict:
        artifacts = manifest.get("artifacts", [])
        if not isinstance(artifacts, list) or not artifacts:
            return {"ok": False, "reason": "no_artifacts", "checked": 0}
        release_root = self.release_dir.resolve()
        checked = 0
        for row in artifacts:
            if not isinstance(row, dict):
                return {"ok": False, "reason": "invalid_artifact_entry", "checked": checked}
            raw_path = row.get("path", "")
            if not raw_path:
                return {"ok": False, "reason": "artifact_missing", "checked": checked}
            path = Path(raw_path)
            if not path.is_absolute():
                path = self.release_dir / path
            try:
                resolved = path.resolve()
            except OSError:
                return {"ok": False, "reason": "artifact_invalid_path", "checked": checked}
            if not resolved.is_relative_to(release_root):
                return {"ok": False, "reason": "artifact_outside_release_dir", "checked": checked}
            expected = row.get("sha256", "")
            if not resolved.exists() or not resolved.is_file():
                return {"ok": False, "reason": "artifact_missing", "checked": checked}
            if "size_bytes" in row:
                try:
                    expected_size = int(row["size_bytes"])
                except (TypeError, ValueError):
                    return {"ok": False, "reason": "artifact_size_mismatch", "checked": checked}
                if resolved.stat().st_size != expected_size:
                    return {"ok": False, "reason": "artifact_size_mismatch", "checked": checked}
            observed = self.sha256_file(resolved)
            if observed != expected:
                return {"ok": False, "reason": "artifact_hash_mismatch", "checked": checked}
            checked += 1
        return {"ok": True, "reason": "ok", "checked": checked}

    def sign_manifest(self, manifest_path: Path | str, private_key_path: Path | str) -> Path:
        target = Path(manifest_path)
        key = Path(private_key_path)
        if not target.exists():
            raise FileNotFoundError(f"manifest not found: {target}")
        if not key.exists():
            raise FileNotFoundError(f"private key not found: {key}")

        sig = target.with_suffix(target.suffix + ".sig")
        cmd = [
            "openssl",
            "dgst",
            "-sha256",
            "-sign",
            str(key),
            "-out",
            str(sig),
            str(target),
        ]
        try:
            subprocess.run(cmd, check=True, capture_output=True, text=True)
        except FileNotFoundError as exc:
            raise RuntimeError("openssl binary not found on PATH; cannot sign manifest") from exc
        return sig

    def verify_manifest_signature(
        self,
        manifest_path: Path | str,
        signature_path: Path | str,
        public_key_path: Path | str,
    ) -> bool:
        target = Path(manifest_path)
        sig = Path(signature_path)
        pub = Path(public_key_path)
        if not target.exists() or not sig.exists() or not pub.exists():
            return False

        cmd = [
            "openssl",
            "dgst",
            "-sha256",
            "-verify",
            str(pub),
            "-signature",
            str(sig),
            str(target),
        ]
        try:
            result = subprocess.run(cmd, capture_output=True, text=True)
        except FileNotFoundError:
            return False
        return result.returncode == 0

    @staticmethod
    def select_channel(preferred: str) -> str:
        p = (preferred or "stable").strip().lower()
        if p in UpdateManager.CHANNELS:
            return p
        return "stable"

    @staticmethod
    def sha256_file(path: Path | str) -> str:
        p = Path(path)
        h = hashlib.sha256()
        with p.open("rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                h.update(chunk)
        return h.hexdigest()
