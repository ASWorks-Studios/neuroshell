# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""
NeuroShell WASM Plugin Runtime (Phase 9, v5.17).

Runs third-party plugins as WebAssembly/WASI modules inside a
capability-scoped sandbox embedded in the daemon:

    • NO ambient authority — a plugin sees only the directories its
      manifest declares (WASI preopens), only the environment variables
      it lists, and has no network access at all (nothing is linked).
    • Deterministic resource ceilings — a fuel budget bounds CPU
      (runaway loops trap, they cannot hang the host), a memory limit
      bounds RAM, and stdout/stderr are size-capped.
    • Supply-chain pinning — the module's SHA-256 is recorded at install
      time and re-verified before every run; a swapped .wasm file
      refuses to load.
    • Informed consent — the permission surface (paths, env, limits) is
      shown at install time; install requires an explicit approval flag.

Manifest (plugin.json, shipped next to plugin.wasm):

    {
      "schema": 1,
      "name": "wordcount",
      "version": "1.0.0",
      "description": "Counts words on stdin",
      "entry": "_start",
      "permissions": {
        "fs_read":  ["./data"],
        "fs_write": [],
        "env":      ["LANG"]
      },
      "limits": {
        "fuel": 50000000,
        "memory_bytes": 67108864
      }
    }

The wasmtime embedding is an optional dependency: without it, install/
run fail with a clear message while the rest of NeuroShell is untouched.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import time
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path

__all__ = [
    "PluginManifest",
    "PluginRunResult",
    "PluginError",
    "PluginRuntime",
    "wasmtime_available",
]

MANIFEST_SCHEMA = 1
PLUGIN_DIR = Path.home() / ".neuroshell" / "plugins"

# Host-enforced ceilings — a manifest may ask for less, never more.
MAX_FUEL = 500_000_000            # ~ a few CPU-seconds of wasm execution
DEFAULT_FUEL = 50_000_000
MAX_MEMORY_BYTES = 256 * 1024 * 1024
DEFAULT_MEMORY_BYTES = 64 * 1024 * 1024
MAX_OUTPUT_BYTES = 1_000_000      # stdout/stderr capture cap
MAX_STDIN_BYTES = 10 * 1024 * 1024  # 10 MiB stdin temp-file cap
MAX_MANIFEST_BYTES = 1 * 1024 * 1024  # 1 MiB manifest cap
MAX_WASM_SIZE = 64 * 1024 * 1024  # refuse absurd module files
MAX_PREOPENS = 8
MAX_ENV_VARS = 16

_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")
_ENV_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")

_MANIFEST_TOP_KEYS = {
    "schema", "name", "version", "description", "entry",
    "permissions", "limits", "sha256", "fs_base",
}
_MANIFEST_PERM_KEYS = {"fs_read", "fs_write", "env"}
_MANIFEST_LIMIT_KEYS = {"fuel", "memory_bytes"}

_PROTECTED_SEGMENTS = {
    ".ssh", ".aws", ".gnupg", ".kube", ".neuroshell", ".git", ".env",
}

_PROTECTED_POSIX_PREFIXES = (
    Path("/etc"),
    Path("/proc"),
    Path("/sys"),
    Path("/dev"),
    Path("/boot"),
    Path("/root"),
    Path("/private/etc"),
)

_SENSITIVE_ENV_EXACT = {
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
    "GITHUB_TOKEN",
    "GH_TOKEN",
    "GITLAB_TOKEN",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "AZURE_OPENAI_API_KEY",
    "HUGGING_FACE_HUB_TOKEN",
    "HF_TOKEN",
    "NPM_TOKEN",
    "PYPI_TOKEN",
    "DOCKER_PASSWORD",
    "SSH_AUTH_SOCK",
    "DATABASE_URL",
    "REDIS_URL",
}

_SENSITIVE_ENV_PREFIXES = (
    "AWS_",
    "OPENAI_",
    "ANTHROPIC_",
    "GEMINI_",
    "NEUROSHELL_",
    "AZURE_",
    "GCP_",
    "GOOGLE_APPLICATION_",
)

_SENSITIVE_ENV_SUFFIXES = (
    "_KEY",
    "_SECRET",
    "_TOKEN",
    "_PASSWORD",
    "_PASSWD",
    "_CREDENTIAL",
    "_CREDENTIALS",
    "_PRIVATE_KEY",
    "_API_KEY",
)


def _is_sensitive_env(name: str) -> bool:
    upper = name.upper()
    if upper in _SENSITIVE_ENV_EXACT:
        return True
    if any(upper.startswith(p) for p in _SENSITIVE_ENV_PREFIXES):
        return True
    if any(upper.endswith(s) for s in _SENSITIVE_ENV_SUFFIXES):
        return True
    return False


def _has_symlink_component(path: Path, *, stop_at: Path | None = None) -> bool:
    """Return True if path or any ancestor component is a symbolic link.

    If `stop_at` is given (an already-resolved anchor directory), checks every
    component below `stop_at` down to `path`. Otherwise checks all components,
    tolerating macOS's standard top-level /var, /tmp, /etc -> /private/* links
    when not directly targeted.
    """
    if stop_at is not None:
        anchor = stop_at.resolve()
        try:
            rel = path.relative_to(anchor)
        except ValueError:
            rel = None
        if rel is not None:
            cur = anchor
            for part in rel.parts:
                cur = cur / part
                try:
                    if cur.is_symlink():
                        return True
                except OSError:
                    return True
            return False

    cur = Path(path.anchor) if path.anchor else Path(".")
    for idx, part in enumerate(path.parts):
        if idx == 0 and path.anchor and part == path.anchor:
            continue
        cur = cur / part
        try:
            if cur.is_symlink():
                # Allow macOS top-level /var and /tmp symlinks when traversing into subdirs
                if os.name == "posix" and str(cur) in ("/var", "/tmp") and cur != path:
                    continue
                return True
        except OSError:
            return True
    return False


def _is_protected_host_path(resolved: Path) -> str | None:
    """Return a reason string if `resolved` targets a protected system or secret path."""
    # Never allow granting a filesystem root or drive root
    if resolved == resolved.parent:
        return f"cannot grant filesystem root: {resolved}"

    # Check protected directory segments anywhere in the path
    for part in resolved.parts:
        low = part.lower()
        if low in _PROTECTED_SEGMENTS or low.startswith(".env."):
            return f"cannot grant protected directory segment '{part}'"

    # Check home-anchored sensitive directories
    try:
        home = Path.home().resolve()
        for rel in (".ssh", ".aws", ".gnupg", ".kube", ".neuroshell"):
            target = (home / rel).resolve()
            if resolved == target or resolved.is_relative_to(target):
                return f"cannot grant sensitive directory {target}"
    except Exception:
        pass

    if os.name == "nt":
        win_roots = [
            os.environ.get("SystemRoot", r"C:\Windows"),
            os.environ.get("ProgramData", r"C:\ProgramData"),
            os.environ.get("ProgramFiles", r"C:\Program Files"),
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        ]
        for raw_root in win_roots:
            if not raw_root:
                continue
            try:
                p = Path(raw_root).resolve()
                if resolved == p or resolved.is_relative_to(p):
                    return f"cannot grant protected Windows system directory {p}"
            except Exception:
                continue
    else:
        for prefix in _PROTECTED_POSIX_PREFIXES:
            try:
                if resolved == prefix or resolved.is_relative_to(prefix):
                    return f"cannot grant protected system directory {prefix}"
            except Exception:
                continue

    return None


def _validate_grant_path(spec_path: str, base_dir: Path | None) -> Path:
    """Resolve and validate a manifest fs_read/fs_write path against symlinks & denylist."""
    raw_grant = Path(spec_path).expanduser()
    if not raw_grant.is_absolute():
        if base_dir is None:
            raise PluginError("relative filesystem grants need reinstall to bind their base directory")
        base_resolved = base_dir.resolve()
        candidate = base_resolved / raw_grant
        if _has_symlink_component(candidate, stop_at=base_resolved):
            raise PluginError(f"granted path must not traverse symbolic links: {spec_path}")
        resolved = candidate.resolve()
        if not resolved.is_relative_to(base_resolved):
            raise PluginError(f"relative filesystem grant escapes manifest directory: {spec_path}")
    else:
        if _has_symlink_component(raw_grant):
            raise PluginError(f"granted path must not traverse symbolic links: {spec_path}")
        resolved = raw_grant.resolve()

    protected_reason = _is_protected_host_path(resolved)
    if protected_reason:
        raise PluginError(f"filesystem grant denied ({protected_reason}): {spec_path}")
    return resolved


def wasmtime_available() -> bool:
    try:
        import wasmtime  # noqa: F401
        return True
    except ImportError:
        return False


class PluginError(Exception):
    """Raised for manifest, verification, and execution failures."""


# ═══════════════════════════════════════════════════════════
# Manifest
# ═══════════════════════════════════════════════════════════

@dataclass
class PluginManifest:
    name: str
    version: str
    description: str = ""
    entry: str = "_start"
    fs_read: list[str] = field(default_factory=list)
    fs_write: list[str] = field(default_factory=list)
    env: list[str] = field(default_factory=list)
    fuel: int = DEFAULT_FUEL
    memory_bytes: int = DEFAULT_MEMORY_BYTES
    sha256: str = ""          # filled at install time
    fs_base: str = ""         # manifest directory, bound at install time

    @classmethod
    def parse(cls, raw: dict) -> PluginManifest:
        if not isinstance(raw, dict):
            raise PluginError("manifest must be a JSON object")
        unknown_top = set(raw.keys()) - _MANIFEST_TOP_KEYS
        if unknown_top:
            raise PluginError(f"unknown manifest fields: {sorted(unknown_top)}")
        schema = raw.get("schema")
        if type(schema) is not int or schema != MANIFEST_SCHEMA:
            raise PluginError(
                f"unsupported manifest schema {schema!r} "
                f"(expected {MANIFEST_SCHEMA})")

        name = raw.get("name", "")
        if not isinstance(name, str) or not _NAME_RE.match(name):
            raise PluginError(
                "invalid plugin name (lowercase letters, digits, '-', '_'; "
                "2-64 chars; must start with a letter)")

        version = raw.get("version", "")
        if not isinstance(version, str) or not re.match(r"^\d+\.\d+\.\d+$", version):
            raise PluginError("version must be semver 'X.Y.Z'")

        description = raw.get("description", "")
        if not isinstance(description, str):
            raise PluginError("description must be a string")

        entry = raw.get("entry", "_start")
        if not isinstance(entry, str) or not re.match(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$", entry):
            raise PluginError("invalid entry export name")

        perms = raw.get("permissions")
        if perms is None:
            perms = {}
        if not isinstance(perms, dict):
            raise PluginError("permissions must be an object")
        unknown_perms = set(perms.keys()) - _MANIFEST_PERM_KEYS
        if unknown_perms:
            raise PluginError(f"unknown permissions fields: {sorted(unknown_perms)}")

        def _path_list(key: str) -> list[str]:
            vals = perms.get(key)
            if vals is None:
                vals = []
            if not isinstance(vals, list) or not all(isinstance(v, str) for v in vals):
                raise PluginError(f"permissions.{key} must be a list of strings")
            if len(vals) > MAX_PREOPENS:
                raise PluginError(f"permissions.{key}: at most {MAX_PREOPENS} paths")
            for v in vals:
                if "\x00" in v or v.strip() == "":
                    raise PluginError(f"permissions.{key}: invalid path {v!r}")
            return list(vals)

        env_vars = perms.get("env")
        if env_vars is None:
            env_vars = []
        if not isinstance(env_vars, list) or not all(
                isinstance(v, str) and _ENV_RE.match(v) for v in env_vars):
            raise PluginError("permissions.env must be a list of env var names")
        if len(env_vars) > MAX_ENV_VARS:
            raise PluginError(f"permissions.env: at most {MAX_ENV_VARS} vars")

        limits = raw.get("limits")
        if limits is None:
            limits = {}
        if not isinstance(limits, dict):
            raise PluginError("limits must be an object")
        unknown_limits = set(limits.keys()) - _MANIFEST_LIMIT_KEYS
        if unknown_limits:
            raise PluginError(f"unknown limits fields: {sorted(unknown_limits)}")
        fuel = limits.get("fuel", DEFAULT_FUEL)
        memory = limits.get("memory_bytes", DEFAULT_MEMORY_BYTES)
        if type(fuel) is not int or fuel <= 0:
            raise PluginError("limits.fuel must be a positive integer")
        if type(memory) is not int or memory <= 0:
            raise PluginError("limits.memory_bytes must be a positive integer")
        # Host ceilings win — a manifest may ask for less, never more.
        fuel = min(fuel, MAX_FUEL)
        memory = min(memory, MAX_MEMORY_BYTES)

        sha256_val = raw.get("sha256", "")
        if not isinstance(sha256_val, str) or (sha256_val and not _SHA256_RE.match(sha256_val)):
            raise PluginError("sha256 must be a 64-character hex digest")

        fs_base_val = raw.get("fs_base", "")
        if not isinstance(fs_base_val, str) or "\x00" in fs_base_val:
            raise PluginError("fs_base must be a valid path string")

        return cls(
            name=name,
            version=version,
            description=description[:500],
            entry=entry,
            fs_read=_path_list("fs_read"),
            fs_write=_path_list("fs_write"),
            env=list(env_vars),
            fuel=fuel,
            memory_bytes=memory,
            sha256=sha256_val.lower(),
            fs_base=fs_base_val,
        )

    def permission_summary(self) -> str:
        """Human-readable capability surface, shown at install time."""
        lines = [f"{self.name} v{self.version} — {self.description or 'no description'}"]
        if self.fs_read:
            lines.append(f"  read-only dirs:  {', '.join(self.fs_read)}")
        if self.fs_write:
            lines.append(f"  READ-WRITE dirs: {', '.join(self.fs_write)}")
        if not self.fs_read and not self.fs_write:
            lines.append("  filesystem:      none")
        lines.append(f"  env vars:        {', '.join(self.env) if self.env else 'none'}")
        lines.append("  network:         none (never available to plugins)")
        lines.append(f"  cpu budget:      {self.fuel:,} fuel")
        lines.append(f"  memory limit:    {self.memory_bytes // (1024*1024)} MiB")
        return "\n".join(lines)

    def to_dict(self) -> dict:
        return {
            "schema": MANIFEST_SCHEMA,
            "name": self.name,
            "version": self.version,
            "description": self.description,
            "entry": self.entry,
            "permissions": {
                "fs_read": self.fs_read,
                "fs_write": self.fs_write,
                "env": self.env,
            },
            "limits": {"fuel": self.fuel, "memory_bytes": self.memory_bytes},
            "sha256": self.sha256,
            "fs_base": self.fs_base,
        }


# ═══════════════════════════════════════════════════════════
# Run result
# ═══════════════════════════════════════════════════════════

@dataclass
class PluginRunResult:
    name: str
    success: bool
    stdout: str = ""
    stderr: str = ""
    error: str = ""
    fuel_used: int = 0
    duration_ms: float = 0.0
    trap: str = ""            # "fuel_exhausted", "trap", ""


# ═══════════════════════════════════════════════════════════
# Runtime
# ═══════════════════════════════════════════════════════════

class PluginRuntime:
    """Installs, verifies, lists, and runs WASM plugins.

    Layout on disk:
        <root>/<name>/plugin.wasm
        <root>/<name>/plugin.json     (normalized manifest + pinned sha256)
    """

    def __init__(self, root: Path | None = None, audit=None):
        self.root = root or PLUGIN_DIR
        self._audit = audit

    # ── audit (hash-chained, shared with MCP/remote) ───────

    @property
    def audit(self):
        if self._audit is None:
            from core.mcp_server import MCPAuditLog
            self._audit = MCPAuditLog(
                Path.home() / ".neuroshell" / "plugin_audit.jsonl")
        return self._audit

    def _record(self, event: dict) -> None:
        try:
            self.audit.record(event)
        except Exception:
            pass

    # ── install / uninstall / list ─────────────────────────

    def install(self, wasm_path: Path, manifest_path: Path,
                approved: bool = False) -> PluginManifest:
        """Validate, pin, and copy a plugin into the store.

        `approved=False` raises with the permission summary so the caller
        can show it and re-invoke with approved=True — informed consent
        is mandatory, there is no silent install path.
        """
        if not wasmtime_available():
            raise PluginError(
                "wasmtime is not installed — run: pip install wasmtime")

        wasm_path = Path(wasm_path)
        manifest_path = Path(manifest_path)
        if not wasm_path.is_file():
            raise PluginError(f"wasm module not found: {wasm_path}")
        if wasm_path.stat().st_size > MAX_WASM_SIZE:
            raise PluginError("wasm module exceeds 64 MiB limit")
        if not manifest_path.is_file():
            raise PluginError(f"manifest not found: {manifest_path}")
        if manifest_path.stat().st_size > MAX_MANIFEST_BYTES:
            raise PluginError("manifest exceeds 1 MiB limit")

        try:
            raw = json.loads(manifest_path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise PluginError(f"manifest is not valid JSON: {exc}") from exc
        manifest = PluginManifest.parse(raw)

        wasm_bytes = wasm_path.read_bytes()
        if not (wasm_bytes[:4] == b"\x00asm" or
                wasm_bytes.lstrip().startswith((b"(module", b";;", b"(;"))):
            raise PluginError("file is neither a wasm binary nor a wat module")

        # Validate the module actually compiles before accepting it.
        try:
            from wasmtime import Engine, Module
            Module(Engine(), wasm_bytes)
        except Exception as exc:
            raise PluginError(f"module failed validation: {exc}") from exc

        if not approved:
            raise PluginError(
                "installation requires explicit approval of this "
                "permission surface:\n" + manifest.permission_summary())

        # Relative grants belong to the supplied manifest, not a future shell cwd.
        base_dir = manifest_path.resolve().parent
        manifest.fs_base = str(base_dir)
        for spec_path in manifest.fs_read + manifest.fs_write:
            _validate_grant_path(spec_path, base_dir)

        manifest.sha256 = hashlib.sha256(wasm_bytes).hexdigest()

        dest = self.root / manifest.name
        if dest.is_symlink() or dest.resolve().parent != self.root.resolve():
            raise PluginError('plugin directory must remain inside the plugin store')
        for filename in ('plugin.wasm', 'plugin.json', '.plugin.wasm.tmp', '.plugin.json.tmp'):
            if (dest / filename).is_symlink():
                raise PluginError('plugin store files must not be symbolic links')
        dest.mkdir(parents=True, exist_ok=True)
        # tmp-write + rename: a crashed install never leaves a runnable
        # half-plugin behind (run() requires both files + matching hash).
        tmp_wasm = dest / ".plugin.wasm.tmp"
        tmp_wasm.write_bytes(wasm_bytes)
        tmp_wasm.replace(dest / "plugin.wasm")
        tmp_json = dest / ".plugin.json.tmp"
        manifest_text = json.dumps(manifest.to_dict(), indent=2)
        tmp_json.write_text(manifest_text, encoding="utf-8")
        tmp_json.replace(dest / "plugin.json")

        self._record({"event": "plugin_installed", "name": manifest.name,
                      "version": manifest.version, "sha256": manifest.sha256,
                      "fs_read": manifest.fs_read, "fs_write": manifest.fs_write})
        return manifest

    def uninstall(self, name: str) -> bool:
        if not _NAME_RE.match(name):
            raise PluginError(f"invalid plugin name {name!r}")
        dest = self.root / name
        if not dest.is_dir():
            return False
        shutil.rmtree(dest)
        self._record({"event": "plugin_uninstalled", "name": name})
        return True

    def list_plugins(self) -> list[PluginManifest]:
        out: list[PluginManifest] = []
        if not self.root.is_dir():
            return out
        for d in sorted(self.root.iterdir()):
            mf = d / "plugin.json"
            if not d.is_dir() or not mf.is_file():
                continue
            try:
                out.append(PluginManifest.parse(
                    json.loads(mf.read_text(encoding="utf-8"))))
            except (PluginError, ValueError):
                continue  # corrupt entries are invisible, never runnable
        return out

    def get_manifest(self, name: str) -> PluginManifest:
        if not _NAME_RE.match(name):
            raise PluginError(f"invalid plugin name {name!r}")
        plugin_dir = self.root / name
        mf = plugin_dir / "plugin.json"
        if plugin_dir.is_symlink() or mf.is_symlink():
            raise PluginError(f"plugin '{name}' manifest must not be a symbolic link")
        if not mf.is_file():
            raise PluginError(f"plugin '{name}' is not installed")
        if mf.stat().st_size > MAX_MANIFEST_BYTES:
            raise PluginError(f"plugin '{name}' manifest exceeds 1 MiB limit")
        try:
            manifest = PluginManifest.parse(json.loads(mf.read_text(encoding="utf-8")))
        except (OSError, ValueError) as exc:
            raise PluginError(f"cannot read plugin manifest: {exc}") from exc
        if manifest.name != name:
            raise PluginError(
                f"manifest name mismatch: directory '{name}' vs manifest '{manifest.name}'"
            )
        return manifest

    # ── run ────────────────────────────────────────────────

    def run(self, name: str, argv: list[str] | None = None,
            stdin_data: str = "") -> PluginRunResult:
        """Execute an installed plugin inside the WASI sandbox."""
        start = time.time()
        result = PluginRunResult(name=name, success=False)

        if not wasmtime_available():
            result.error = "wasmtime is not installed — run: pip install wasmtime"
            return result

        stdin_str = stdin_data or ""
        if not isinstance(stdin_str, str):
            result.error = "stdin_data must be a string"
            return result
        stdin_bytes = stdin_str.encode("utf-8")
        if len(stdin_bytes) > MAX_STDIN_BYTES:
            result.error = f"stdin_data exceeds {MAX_STDIN_BYTES // (1024 * 1024)} MiB limit"
            return result

        try:
            manifest = self.get_manifest(name)
        except PluginError as exc:
            result.error = str(exc)
            return result

        plugin_dir = self.root / name
        wasm_file = plugin_dir / "plugin.wasm"
        manifest_file = plugin_dir / "plugin.json"
        if plugin_dir.is_symlink() or wasm_file.is_symlink() or manifest_file.is_symlink():
            result.error = f"plugin '{name}' files must not be symbolic links"
            return result
        if not wasm_file.is_file():
            result.error = f"plugin '{name}' has no module file"
            return result
        if wasm_file.stat().st_size > MAX_WASM_SIZE:
            result.error = "wasm module exceeds 64 MiB limit"
            return result

        wasm_bytes = wasm_file.read_bytes()
        actual = hashlib.sha256(wasm_bytes).hexdigest()
        if not manifest.sha256 or actual != manifest.sha256:
            result.error = (
                "module hash mismatch — plugin.wasm changed since install "
                f"(expected {manifest.sha256[:16]}…, got {actual[:16]}…). "
                "Reinstall to re-approve.")
            self._record({"event": "plugin_hash_mismatch", "name": name,
                          "expected": manifest.sha256, "actual": actual})
            return result

        from wasmtime import Config, Engine, ExitTrap, Linker, Module, Store, WasiConfig

        stdout = bytearray()
        stderr = bytearray()
        output_exceeded = False

        def capture(target):
            def write(data):
                nonlocal output_exceeded
                remaining = max(0, MAX_OUTPUT_BYTES - len(target))
                target.extend(data[:remaining])
                if len(data) > remaining:
                    output_exceeded = True
                # Discard excess while keeping capture bounded. Fuel still limits
                # modules which ignore output errors and continue writing.
                return len(data)
            return write

        store = None
        try:
            with ExitStack() as resources:
                cfg = resources.enter_context(Config())
                cfg.consume_fuel = True
                engine = resources.enter_context(Engine(cfg))
                module = resources.enter_context(Module(engine, wasm_bytes))
                store = resources.enter_context(Store(engine))
                store.set_fuel(manifest.fuel)
                store.set_limits(
                    memory_size=manifest.memory_bytes,
                    table_elements=10_000,
                    instances=8,
                    tables=8,
                    memories=2,
                )

                # Store closes before the temporary directory (Windows keeps
                # the WASI stdin file open until the store releases it).
                tmpdir = tempfile.TemporaryDirectory(prefix="nsplugin_")
                try:
                    wasi = resources.enter_context(WasiConfig())
                    wasi.argv = [name] + [str(arg) for arg in (argv or [])]
                    wasi.env = [
                        (key, os.environ[key])
                        for key in manifest.env
                        if key in os.environ and not _is_sensitive_env(key)
                    ]
                    stdin_path = Path(tmpdir.name) / "stdin"
                    stdin_path.write_bytes(stdin_bytes)
                    wasi.stdin_file = str(stdin_path)
                    wasi.stdout_custom = capture(stdout)
                    wasi.stderr_custom = capture(stderr)

                    base_dir = Path(manifest.fs_base) if manifest.fs_base else None
                    for spec_path, mutable in (
                            [(p, False) for p in manifest.fs_read] +
                            [(p, True) for p in manifest.fs_write]):
                        host = _validate_grant_path(spec_path, base_dir)
                        if not host.is_dir():
                            raise PluginError(f"granted path does not exist or is not a directory: {spec_path}")
                        wasi.preopen_dir(str(host), spec_path, fs_mutable=mutable)

                    store.set_wasi(wasi)
                    linker = resources.enter_context(Linker(engine))
                    linker.define_wasi()
                    instance = linker.instantiate(store, module)
                    entry = instance.exports(store).get(manifest.entry)
                    if entry is None:
                        raise PluginError(f"module does not export '{manifest.entry}'")
                    try:
                        entry(store)
                        result.success = True
                    except ExitTrap as exc:
                        if exc.code != 0:
                            raise PluginError(f"plugin exited with status {exc.code}") from exc
                        result.success = True
                finally:
                    try:
                        result.fuel_used = max(0, manifest.fuel - store.get_fuel())
                    finally:
                        # Closing the stack also closes the consumed WASI config.
                        resources.close()
                        tmpdir.cleanup()
        except Exception as exc:
            msg = str(exc)
            if "fuel" in msg.lower():
                result.trap = "fuel_exhausted"
                result.fuel_used = manifest.fuel
                result.error = f"plugin exceeded its CPU budget ({manifest.fuel:,} fuel) and was stopped"
            elif isinstance(exc, PluginError):
                result.error = msg
            else:
                result.trap = "trap"
                result.error = f"plugin trapped: {msg.splitlines()[0][:200]}"
        if output_exceeded:
            result.success = False
            result.trap = "output_limit"
            result.error = f"plugin exceeded its output limit ({MAX_OUTPUT_BYTES:,} bytes per stream)"
        result.duration_ms = (time.time() - start) * 1000.0
        raw_out = stdout.decode("utf-8", errors="replace")
        raw_err = stderr.decode("utf-8", errors="replace")
        try:
            from intelligence.pii_scrubber import scrub
            result.stdout = scrub(raw_out)
            result.stderr = scrub(raw_err)
        except Exception:
            result.stdout = raw_out
            result.stderr = raw_err
        self._record({"event": "plugin_run", "name": name,
                      "success": result.success, "trap": result.trap,
                      "fuel_used": result.fuel_used,
                      "duration_ms": round(result.duration_ms, 1)})
        return result


# ═══════════════════════════════════════════════════════════
# CLI — `neuroshell-plugin install|list|info|run|uninstall`
# ═══════════════════════════════════════════════════════════

def cli_main(argv: list[str] | None = None) -> int:
    import argparse
    import sys as _sys

    parser = argparse.ArgumentParser(
        prog="neuroshell-plugin",
        description="NeuroShell WASM plugin manager — capability-scoped "
                    "WASI sandbox (no ambient filesystem, no network).")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_install = sub.add_parser("install", help="Install a plugin")
    p_install.add_argument("wasm", help="Path to plugin.wasm (or .wat)")
    p_install.add_argument("manifest", help="Path to plugin.json")
    p_install.add_argument("--yes", "-y", action="store_true",
                           help="Approve the permission surface")

    sub.add_parser("list", help="List installed plugins")

    p_info = sub.add_parser("info", help="Show a plugin's permissions")
    p_info.add_argument("name")

    p_run = sub.add_parser("run", help="Run a plugin")
    p_run.add_argument("name")
    p_run.add_argument("args", nargs=argparse.REMAINDER,
                       help="Arguments passed to the plugin")
    p_run.add_argument("--stdin", default="",
                       help="String piped to the plugin's stdin")

    p_rm = sub.add_parser("uninstall", help="Remove a plugin")
    p_rm.add_argument("name")

    args = parser.parse_args(argv)
    rt = PluginRuntime()

    try:
        if args.cmd == "install":
            if not args.yes:
                # Dry parse to show the surface, then ask.
                try:
                    rt.install(Path(args.wasm), Path(args.manifest))
                except PluginError as exc:
                    print(str(exc), file=_sys.stderr)
                    print("\nRe-run with --yes to approve.", file=_sys.stderr)
                    return 3
            m = rt.install(Path(args.wasm), Path(args.manifest), approved=True)
            print(f"✔ installed {m.name} v{m.version} "
                  f"(sha256 {m.sha256[:16]}…)")
            return 0

        if args.cmd == "list":
            plugins = rt.list_plugins()
            if not plugins:
                print("no plugins installed")
                return 0
            for m in plugins:
                caps = []
                if m.fs_read:
                    caps.append(f"ro:{len(m.fs_read)}")
                if m.fs_write:
                    caps.append(f"rw:{len(m.fs_write)}")
                if m.env:
                    caps.append(f"env:{len(m.env)}")
                print(f"{m.name:<20} v{m.version:<10} "
                      f"[{', '.join(caps) if caps else 'no capabilities'}]  "
                      f"{m.description[:50]}")
            return 0

        if args.cmd == "info":
            print(rt.get_manifest(args.name).permission_summary())
            return 0

        if args.cmd == "run":
            plugin_args = args.args
            if plugin_args and plugin_args[0] == "--":
                plugin_args = plugin_args[1:]
            r = rt.run(args.name, argv=plugin_args, stdin_data=args.stdin)
            if r.stdout:
                _sys.stdout.write(r.stdout)
            if r.stderr:
                _sys.stderr.write(r.stderr)
            if not r.success:
                print(f"✘ {r.error}", file=_sys.stderr)
                return 1
            return 0

        if args.cmd == "uninstall":
            if rt.uninstall(args.name):
                print(f"✔ removed {args.name}")
                return 0
            print(f"plugin '{args.name}' is not installed", file=_sys.stderr)
            return 1
    except PluginError as exc:
        print(f"✘ {exc}", file=_sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(cli_main())
