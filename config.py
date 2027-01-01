# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""
NeuroShell Configuration System — Production Grade
TOML config with environment variable overrides, encrypted secrets,
hot-reload, validation, and profile support.
"""

try:
    from __version__ import __version__, __version_info__
except ImportError:
    __version__ = "5.20.0"
    __version_info__ = (5, 20, 0)

import base64
import hashlib
import hmac
import json
import logging
import math
import os
import platform
import struct
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Optional strong encryption via cryptography.fernet (lazy-loaded to save ~200 ms cold import)
try:
    import importlib.util as _importlib_util
    HAS_FERNET = _importlib_util.find_spec("cryptography") is not None
except Exception:
    HAS_FERNET = False

_config_log = logging.getLogger("neuroshell.config")

try:
    import toml
except ImportError:
    toml = None

_tomllib: Any
try:
    import tomllib as _tomllib
except ImportError:
    _tomllib = None


# ═══════════════════════════════════════════════════════════
# Paths
# ═══════════════════════════════════════════════════════════

NEUROSHELL_DIR = Path(os.environ.get("NEUROSHELL_DATA_DIR", str(Path.home() / ".neuroshell"))).expanduser()
CONFIG_FILE = NEUROSHELL_DIR / "config.toml"
DB_FILE = NEUROSHELL_DIR / "history.db"
LOG_DIR = NEUROSHELL_DIR / "logs"
PLUGINS_DIR = NEUROSHELL_DIR / "plugins"
NLP_MODELS_DIR = NEUROSHELL_DIR / "models"
SESSIONS_DIR = NEUROSHELL_DIR / "sessions"
SECRETS_FILE = NEUROSHELL_DIR / ".secrets.json"
PROFILES_DIR = NEUROSHELL_DIR / "profiles"


# ═══════════════════════════════════════════════════════════
# Environment Variable Mapping
# ═══════════════════════════════════════════════════════════

# Maps NEUROSHELL_* env vars to config paths
ENV_OVERRIDES = {
    "NEUROSHELL_MODEL": "llm.model",
    "NEUROSHELL_LLM_URL": "llm.base_url",
    "NEUROSHELL_LLM_TIMEOUT": ("llm.timeout", int),
    "NEUROSHELL_LLM_TOKENS": ("llm.max_tokens", int),
    "NEUROSHELL_LLM_TEMP": ("llm.temperature", float),
    "NEUROSHELL_SHELL": "default_shell",
    "NEUROSHELL_LOG_LEVEL": "log_level",
    "NEUROSHELL_THEME": "ui.theme",
    "NEUROSHELL_HISTORY_MAX": ("max_history", int),
    "NEUROSHELL_PROFILE": "_active_profile",
}


# ═══════════════════════════════════════════════════════════
# Config Dataclasses
# ═══════════════════════════════════════════════════════════

@dataclass
class LLMConfig:
    """LLM settings for the local-first Dual-Engine SLM + ONNX runtime."""
    provider: str = "native"  # native (default on-device BGE-Small INT8 + Qwen2.5-Coder-0.5B Q4_K_M)
    model: str = "neuroshell-coder-0.5b"
    base_url: str = ""
    timeout: int = 30
    max_tokens: int = 512
    temperature: float = 0.3
    retry_count: int = 3
    cache_enabled: bool = True
    cache_ttl: int = 3600
    streaming: bool = True
    airgap_mode: bool = False
    allow_cloud_fallback: bool = False
    slm_enabled: bool = True
    slm_backend: str = "cpu"  # "cpu" (<500 MB RAM default), "vulkan", or "auto"
    slm_ctx_size: int = 1024
    slm_idle_timeout_s: int = 180


@dataclass
class SafetyConfig:
    """Safety checker settings."""
    enabled: bool = True
    confirm_destructive: bool = True
    blocked_patterns: list = field(default_factory=lambda: [
        r"rm\s+-rf\s+/\s*$",
        r"format\s+[a-zA-Z]:",
        r"del\s+/[sS]\s+/[qQ]\s+[cC]:\\",
        r"mkfs\.",
        r"dd\s+if=.+of=/dev/",
        r":\(\)\{.*:\|:.*\}",
    ])
    danger_keywords: list = field(default_factory=lambda: [
        "rm -rf", "format c:", "del /s", "rmdir /s",
        "drop database", "truncate", "shutdown",
    ])
    audit_log_enabled: bool = True
    whitelist: list = field(default_factory=list)


@dataclass
class NLPConfig:
    """NLP fast layer settings."""
    intent_classifier_enabled: bool = True
    entity_extractor_enabled: bool = True
    semantic_search_enabled: bool = True
    sentiment_enabled: bool = True
    spacy_model: str = "en_core_web_sm"
    embedding_model: str = "all-MiniLM-L6-v2"
    intent_confidence_threshold: float = 0.7


@dataclass
class UIConfig:
    """Terminal UI settings."""
    theme: str = "cyberpunk"
    ghost_text: bool = True
    show_confidence: bool = True
    show_provenance: bool = True
    dashboard_default: bool = False
    vi_mode: bool = False
    syntax_highlighting: bool = True
    show_resource_usage: bool = False
    spinner_style: str = "dots"
    max_output_lines: int = 500


@dataclass
class ExecutorConfig:
    """Command executor settings."""
    default_timeout: int = 300
    max_background_jobs: int = 10
    max_snapshot_size_mb: int = 50
    max_snapshot_count: int = 20
    max_output_buffer_mb: int = 10
    enable_resource_monitoring: bool = True


@dataclass
class HistoryConfig:
    """History store settings."""
    retention_days: int = 90
    fts_enabled: bool = True
    auto_cleanup: bool = True
    export_format: str = "json"


@dataclass
class ResilienceConfig:
    """Resilience and rate limiting settings."""
    llm_rate_limit: int = 60
    llm_rate_period: int = 60
    llm_hard_timeout: int = 60
    circuit_failure_threshold: int = 5
    circuit_recovery_timeout: int = 60
    cache_max_entries: int = 200
    audit_max_entries: int = 1000


# ═══════════════════════════════════════════════════════════
# Master Config
# ═══════════════════════════════════════════════════════════

@dataclass
class Config:
    """Master configuration with env overrides and hot-reload."""
    llm: LLMConfig = field(default_factory=LLMConfig)
    safety: SafetyConfig = field(default_factory=SafetyConfig)
    nlp: NLPConfig = field(default_factory=NLPConfig)
    ui: UIConfig = field(default_factory=UIConfig)
    executor: ExecutorConfig = field(default_factory=ExecutorConfig)
    history: HistoryConfig = field(default_factory=HistoryConfig)
    resilience: ResilienceConfig = field(default_factory=ResilienceConfig)

    # General
    default_shell: str = "powershell" if platform.system() == "Windows" else "bash"
    raw_shell_mode: bool = False  # Privacy first: Disables LLM, telemetry, and RAG
    log_level: str = "INFO"
    max_history: int = 10000
    undo_snapshots: int = 10
    session_recording: bool = True
    hints_enabled: bool = True

    # Internal
    _active_profile: str = ""
    _config_file_mtime: float = 0
    _secrets: dict = field(default_factory=dict)
    _secrets_locked: bool = False
    _secrets_lock_reason: str = ""

    @classmethod
    def load(cls, profile: str = "") -> "Config":
        """Load config from TOML file, env vars, secrets, with profile support."""
        config = cls()

        # Ensure directories exist
        for d in [NEUROSHELL_DIR, LOG_DIR, PLUGINS_DIR, NLP_MODELS_DIR, SESSIONS_DIR, PROFILES_DIR]:
            d.mkdir(parents=True, exist_ok=True)

        # 1. Load base TOML config
        config._load_toml(CONFIG_FILE)

        # 2. Load profile override if specified
        active_profile = profile or os.environ.get("NEUROSHELL_PROFILE", "")
        if active_profile:
            profile_file = _profile_path(active_profile)
            if profile_file.exists():
                config._load_toml(profile_file)
                config._active_profile = active_profile

        # 3. Apply environment variable overrides
        config._apply_env_overrides()

        # 4. Load secrets
        config._load_secrets()

        # 5. Validate
        config._validate()

        # Track file modification time for hot-reload
        if CONFIG_FILE.exists():
            config._config_file_mtime = CONFIG_FILE.stat().st_mtime

        return config

    def _load_toml(self, path: Path):
        """Load and apply a TOML config file (supports third-party toml and stdlib tomllib)."""
        if not path.exists():
            return
        try:
            if toml is not None:
                data = toml.load(path)
            elif _tomllib is not None:
                with open(path, "rb") as f:
                    data = _tomllib.load(f)
            else:
                return
            if isinstance(data, dict):
                _apply_dict(self, data)
        except Exception as exc:
            _config_log.warning("Failed to load TOML config %s: %s", path, exc)

    def _apply_env_overrides(self):
        """Apply NEUROSHELL_* environment variables."""
        for env_key, config_path in ENV_OVERRIDES.items():
            value = os.environ.get(env_key)
            if value is None:
                continue

            if isinstance(config_path, tuple):
                path_str, converter = config_path
            else:
                path_str = config_path
                converter = str

            try:
                converted = converter(value)
                _set_nested(self, path_str, converted)
            except (ValueError, TypeError) as exc:
                _config_log.warning("Invalid env override %s=%s: %s", env_key, value, exc)

    def _load_secrets(self):
        """Load secrets — supports Fernet (v2), stdlib AEAD (v3), XOR (v1 migration), and plaintext."""
        self._secrets_locked = False
        self._secrets_lock_reason = ""
        if not SECRETS_FILE.exists():
            return
        try:
            raw = SECRETS_FILE.read_text(encoding="utf-8")
            envelope = json.loads(raw)

            if not isinstance(envelope, dict):
                self._secrets = {}
                self._secrets_locked = True
                self._secrets_lock_reason = "malformed secrets envelope"
                _config_log.error(
                    "Secrets file is not a valid JSON object; locking secrets store to prevent overwrite."
                )
                return

            enc_version = envelope.get("_enc_version", 0)

            if enc_version == 2:
                if not HAS_FERNET:
                    # Never fall through and overwrite Fernet-encrypted secrets when cryptography is absent.
                    _config_log.error(
                        "Cannot decrypt Fernet (v2) secrets without the 'cryptography' package; "
                        "preserving existing secrets file intact."
                    )
                    self._secrets = {}
                    self._secrets_locked = True
                    self._secrets_lock_reason = "cryptography package unavailable for v2 secrets"
                    return
                if not isinstance(envelope.get("data"), str):
                    self._secrets = {}
                    self._secrets_locked = True
                    self._secrets_lock_reason = "corrupt v2 secrets payload"
                    return
                # Current format: Fernet AES-128
                token = base64.b64decode(envelope["data"])
                try:
                    loaded = json.loads(_fernet_decrypt(token).decode("utf-8"))
                    if not isinstance(loaded, dict):
                        raise ValueError("Decrypted v2 secrets payload is not a JSON object")
                    self._secrets = loaded
                except Exception:
                    # Fallback to legacy deterministic derivation if master key was rotated
                    try:
                        from cryptography.fernet import Fernet as _Fernet
                        legacy_f = _Fernet(base64.urlsafe_b64encode(hashlib.sha256(_get_machine_identity().encode("utf-8")).digest()))
                        loaded = json.loads(legacy_f.decrypt(token).decode("utf-8"))
                        if not isinstance(loaded, dict):
                            raise ValueError("Decrypted legacy v2 secrets payload is not a JSON object")
                        self._secrets = loaded
                        self._persist_secrets()
                    except Exception as exc:
                        _config_log.error(
                            "Failed to decrypt Fernet (v2) secrets; locking store to prevent clobbering: %s",
                            exc,
                        )
                        self._secrets = {}
                        self._secrets_locked = True
                        self._secrets_lock_reason = "v2 secrets decryption failed"

            elif enc_version == 3:
                if not isinstance(envelope.get("data"), str):
                    self._secrets = {}
                    self._secrets_locked = True
                    self._secrets_lock_reason = "corrupt v3 secrets payload"
                    return
                token = base64.b64decode(envelope["data"])
                loaded = json.loads(_stdlib_decrypt(token).decode("utf-8"))
                if not isinstance(loaded, dict):
                    raise ValueError("Decrypted v3 secrets payload is not a JSON object")
                self._secrets = loaded
                if HAS_FERNET:
                    try:
                        _config_log.info("Upgrading secrets from stdlib AEAD (v3) -> Fernet (v2)")
                        self._persist_secrets()
                    except Exception as exc:
                        _config_log.warning("Could not upgrade v3 secrets to v2: %s", exc)

            elif enc_version:
                # Unknown future encryption format — fail closed without corrupting on disk.
                _config_log.error("Unsupported secrets encryption version: %r", enc_version)
                self._secrets = {}
                self._secrets_locked = True
                self._secrets_lock_reason = f"unsupported secrets encryption version {enc_version!r}"
                return

            elif envelope.get("_encrypted"):
                # Legacy v1 format: XOR — read and re-encrypt with Fernet (v2) or stdlib AEAD (v3)
                if not isinstance(envelope.get("data"), str):
                    self._secrets = {}
                    self._secrets_locked = True
                    self._secrets_lock_reason = "corrupt v1 secrets payload"
                    return
                payload = base64.b64decode(envelope["data"])
                legacy_key = _derive_machine_key()
                loaded = json.loads(_xor_crypt(payload, legacy_key).decode("utf-8"))
                if not isinstance(loaded, dict):
                    raise ValueError("Decrypted v1 secrets payload is not a JSON object")
                self._secrets = loaded
                target_fmt = "Fernet (v2)" if HAS_FERNET else "stdlib AEAD (v3)"
                _config_log.info("Migrating secrets from XOR (v1) -> %s", target_fmt)
                self._persist_secrets()

            else:
                # Plaintext legacy — load and auto-upgrade
                self._secrets = envelope
                target_fmt = "Fernet (v2)" if HAS_FERNET else "stdlib AEAD (v3)"
                _config_log.info("Upgrading plaintext secrets -> %s", target_fmt)
                self._persist_secrets()

        except Exception as exc:
            _config_log.error("Failed to load secrets; locking store to prevent clobbering: %s", exc)
            self._secrets = {}
            self._secrets_locked = True
            self._secrets_lock_reason = f"secrets load failed: {exc}"

    def _validate(self):
        """Validate config values."""
        if self.llm.provider != 'native':
            _config_log.warning('Retired AI provider ignored; using the installed local model')
            self.llm.model = LLMConfig().model
        self.llm.provider = 'native'
        self.llm.allow_cloud_fallback = False
        self.llm.base_url = ''
        if isinstance(self.llm.model, str) and "gemma" in self.llm.model.lower():
            self.llm.model = LLMConfig().model
        if isinstance(self.nlp.spacy_model, str) and "gemma" in self.nlp.spacy_model.lower():
            self.nlp.spacy_model = NLPConfig().spacy_model
        if isinstance(self.nlp.embedding_model, str) and "gemma" in self.nlp.embedding_model.lower():
            self.nlp.embedding_model = "bge-small-en-v1.5"
        # Clamp temperature, max_tokens, timeout safely against malformed config types and NaN/Inf
        defaults = LLMConfig()
        try:
            if isinstance(self.llm.temperature, bool):
                temp = defaults.temperature
            else:
                temp = float(self.llm.temperature)
                if not math.isfinite(temp):
                    temp = defaults.temperature
        except (TypeError, ValueError):
            temp = defaults.temperature
        self.llm.temperature = max(0.0, min(2.0, temp))

        try:
            if isinstance(self.llm.max_tokens, bool):
                max_tok = defaults.max_tokens
            else:
                max_tok = int(self.llm.max_tokens)
        except (TypeError, ValueError, OverflowError):
            max_tok = defaults.max_tokens
        self.llm.max_tokens = max(64, min(32768, max_tok))

        try:
            if isinstance(self.llm.timeout, bool):
                timeout = defaults.timeout
            else:
                timeout = int(self.llm.timeout)
        except (TypeError, ValueError, OverflowError):
            timeout = defaults.timeout
        self.llm.timeout = max(5, min(300, timeout))

        # Ensure log level is valid
        valid_levels = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        if not isinstance(self.log_level, str) or self.log_level.upper() not in valid_levels:
            self.log_level = "INFO"

    def save(self, *, allow_fallback: bool = False):
        """Save current config to TOML file."""
        if toml is None and not allow_fallback:
            raise RuntimeError('TOML support is required to save configuration')
        # Preserve extension sections unknown to this version of the application,
        # while recovering cleanly if the existing file is corrupted TOML.
        data: dict[str, Any] = {}
        if CONFIG_FILE.exists():
            try:
                raw_text = CONFIG_FILE.read_text(encoding='utf-8')
                if toml is not None:
                    parsed = toml.loads(raw_text)
                elif _tomllib is not None:
                    parsed = _tomllib.loads(raw_text)
                else:
                    parsed = {}
                if isinstance(parsed, dict):
                    data = parsed
            except Exception as exc:
                _config_log.warning(
                    "Existing config %s is corrupt (%s); backing up and rewriting cleanly.",
                    CONFIG_FILE,
                    exc,
                )
                try:
                    backup = CONFIG_FILE.with_suffix('.toml.corrupt.bak')
                    _atomic_write(backup, CONFIG_FILE.read_bytes())
                except Exception:
                    pass
                data = {}
        for name, value in self.to_dict().items():
            if isinstance(value, dict) and isinstance(data.get(name), dict):
                data[name].update(value)
            else:
                data[name] = value
        serialized = toml.dumps(data) if toml is not None else _dumps_toml(data)
        _atomic_write(CONFIG_FILE, serialized.encode('utf-8'))

    def save_profile(self, profile_name: str, *, allow_fallback: bool = False):
        """Save current config as a named profile."""
        path = _profile_path(profile_name)
        if toml is None and not allow_fallback:
            raise RuntimeError('TOML support is required to save configuration')
        serialized = toml.dumps(self.to_dict()) if toml is not None else _dumps_toml(self.to_dict())
        _atomic_write(path, serialized.encode('utf-8'))

    def hot_reload(self) -> bool:
        """Reload config if file changed. Returns True if reloaded."""
        if not CONFIG_FILE.exists():
            return False
        current_mtime = CONFIG_FILE.stat().st_mtime
        if current_mtime > self._config_file_mtime:
            self._load_toml(CONFIG_FILE)
            self._apply_env_overrides()
            self._validate()
            self._config_file_mtime = current_mtime
            return True
        return False

    def get_secret(self, key: str, default: str = "") -> str:
        """Get a secret value."""
        return self._secrets.get(key, os.environ.get(key, default))

    def set_secret(self, key: str, value: str):
        """Set and persist a secret with authenticated encryption."""
        if self._secrets_locked:
            raise RuntimeError(
                f"Secrets store is locked ({self._secrets_lock_reason}); "
                "refusing to overwrite existing secrets file."
            )
        previous = self._secrets
        self._secrets = {**previous, key: value}
        try:
            self._persist_secrets()
        except Exception:
            self._secrets = previous
            raise

    def save_secret(self, key: str, value: str):
        """Set and persist a secret (alias for set_secret)."""
        return self.set_secret(key, value)

    def _persist_secrets(self):
        """Write secrets to disk using the strongest available authenticated encryption."""
        if self._secrets_locked:
            raise RuntimeError(
                f"Secrets store is locked ({self._secrets_lock_reason}); "
                "refusing to overwrite existing secrets file."
            )
        try:
            plaintext = json.dumps(self._secrets).encode("utf-8")
            if HAS_FERNET:
                encrypted = _fernet_encrypt(plaintext)
                envelope = {
                    "_enc_version": 2,
                    "data": base64.b64encode(encrypted).decode("ascii"),
                }
            else:
                # Authenticated stdlib fallback: PBKDF2-HMAC-SHA256 + HMAC-SHA256-CTR + Encrypt-then-MAC
                _config_log.warning(
                    "cryptography package not installed — using authenticated stdlib (v3) encryption. "
                    "Install 'cryptography' for Fernet (v2) compatibility."
                )
                encrypted = _stdlib_encrypt(plaintext)
                envelope = {
                    "_enc_version": 3,
                    "data": base64.b64encode(encrypted).decode("ascii"),
                }

            NEUROSHELL_DIR.mkdir(parents=True, exist_ok=True)
            if SECRETS_FILE.exists():
                try:
                    backup_path = SECRETS_FILE.with_suffix(".json.bak")
                    _atomic_write(backup_path, SECRETS_FILE.read_bytes(), restricted=True)
                except Exception:
                    pass

            data_bytes = json.dumps(envelope, indent=2).encode("utf-8")
            _atomic_write(SECRETS_FILE, data_bytes, restricted=True)
        except Exception as exc:
            _config_log.error("Failed to save secrets: %s", exc)
            raise

    def list_profiles(self) -> list[str]:
        """List available config profiles."""
        if not PROFILES_DIR.exists():
            return []
        return [p.stem for p in PROFILES_DIR.glob("*.toml")]

    def to_dict(self) -> dict:
        """Export config as dictionary."""
        d = _to_dict(self)
        d.pop("_active_profile", None)
        d.pop("_config_file_mtime", None)
        d.pop("_secrets", None)
        d.pop("_secrets_locked", None)
        d.pop("_secrets_lock_reason", None)
        return d

    @property
    def summary(self) -> str:
        """One-line config summary."""
        parts = [
            f"model={self.llm.model}",
            f"shell={self.default_shell}",
            f"theme={self.ui.theme}",
            f"safety={'on' if self.safety.enabled else 'off'}",
        ]
        if self._active_profile:
            parts.insert(0, f"profile={self._active_profile}")
        return " | ".join(parts)


# ═══════════════════════════════════════════════════════════
# Encryption Helpers (zero-dependency)
# ═══════════════════════════════════════════════════════════

def _get_machine_identity() -> str:
    """Get a stable machine identity string. Safe in Docker/WSL/CI/macOS environments."""
    # Check for persistent OS machine UUID before node/hostname
    machine_id = ""
    sys_name = platform.system()
    if sys_name == "Linux":
        for path in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
            if os.path.exists(path):
                try:
                    with open(path) as f:
                        machine_id = f.read().strip()
                        if machine_id:
                            break
                except Exception:
                    pass
    elif sys_name == "Darwin":
        try:
            import subprocess
            out = subprocess.check_output(
                ["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
                text=True, timeout=2,
                stderr=subprocess.DEVNULL
            )
            for line in out.splitlines():
                if "IOPlatformUUID" in line:
                    machine_id = line.split("=")[-1].strip().strip('"')
                    break
        except Exception:
            pass

    try:
        username = os.getlogin()
    except (OSError, AttributeError):
        username = (
            os.environ.get("USERNAME")
            or os.environ.get("USER")
            or os.environ.get("LOGNAME")
            or "user"
        )
    base_node = machine_id or platform.node()
    return f"{base_node}:{username}:{sys_name}"


def _derive_machine_key() -> bytes:
    """Derive a 32-byte machine-specific key from system identity (legacy XOR use)."""
    identity = _get_machine_identity()
    return hashlib.sha256(identity.encode("utf-8")).digest()


def _get_master_seed() -> bytes:
    """Retrieve or generate a cryptographically secure random master key seed."""
    key_file = NEUROSHELL_DIR / ".master.key"
    try:
        raw_seed = key_file.read_bytes().strip()
    except FileNotFoundError:
        raw_seed = base64.urlsafe_b64encode(os.urandom(32))
        try:
            # Publish a complete key with owner-only permissions before link/rename.
            _atomic_write(key_file, raw_seed, overwrite=False, restricted=True)
        except FileExistsError:
            raw_seed = key_file.read_bytes().strip()
    try:
        decoded = base64.b64decode(raw_seed, altchars=b'-_', validate=True)
    except ValueError as exc:
        raise ValueError('Invalid stored master key; restore the original key before saving secrets') from exc
    if len(decoded) != 32:
        raise ValueError('Invalid stored master key; expected 32 bytes')
    return raw_seed


def _derive_stdlib_keys(salt: bytes) -> tuple[bytes, bytes]:
    """Derive separate 32-byte encryption and MAC keys via PBKDF2-HMAC-SHA256."""
    master_seed = _get_master_seed()
    identity = _get_machine_identity().encode("utf-8")
    material = hashlib.pbkdf2_hmac(
        "sha256",
        master_seed + b":" + identity,
        b"neuroshell-salt-v3:" + salt,
        390_000,
        dklen=64,
    )
    return material[:32], material[32:]


def _hmac_ctr_xor(key: bytes, nonce: bytes, data: bytes) -> bytes:
    """Deterministic HMAC-SHA256 counter-mode keystream XOR."""
    out = bytearray(len(data))
    for block_idx, offset in enumerate(range(0, len(data), 32)):
        block = hmac.new(key, nonce + struct.pack(">Q", block_idx), hashlib.sha256).digest()
        chunk = data[offset:offset + 32]
        for i, b in enumerate(chunk):
            out[offset + i] = b ^ block[i]
    return bytes(out)


def _stdlib_encrypt(plaintext: bytes) -> bytes:
    """Authenticated Encrypt-then-MAC cipher using only Python stdlib primitives."""
    salt = os.urandom(16)
    nonce = os.urandom(16)
    enc_key, mac_key = _derive_stdlib_keys(salt)
    ciphertext = _hmac_ctr_xor(enc_key, nonce, plaintext)
    tag = hmac.new(
        mac_key,
        b"neuroshell-enc-v3:" + salt + nonce + ciphertext,
        hashlib.sha256,
    ).digest()
    return b"NSV3" + salt + nonce + tag + ciphertext


def _stdlib_decrypt(token: bytes) -> bytes:
    """Verify MAC and decrypt a stdlib v3 authenticated ciphertext."""
    if len(token) < 68 or token[:4] != b"NSV3":
        raise ValueError("Invalid v3 secrets envelope header")
    salt = token[4:20]
    nonce = token[20:36]
    tag = token[36:68]
    ciphertext = token[68:]
    enc_key, mac_key = _derive_stdlib_keys(salt)
    expected = hmac.new(
        mac_key,
        b"neuroshell-enc-v3:" + salt + nonce + ciphertext,
        hashlib.sha256,
    ).digest()
    if not hmac.compare_digest(tag, expected):
        raise ValueError("Secrets authentication tag mismatch")
    return _hmac_ctr_xor(enc_key, nonce, ciphertext)


def _derive_fernet_key() -> bytes:
    """Derive a URL-safe base64 Fernet key using PBKDF2HMAC-SHA256.

    Binds the random master key to the local machine identity so secrets are
    both non-portable and cryptographically strong.
    """
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

    master_seed = _get_master_seed()
    identity = _get_machine_identity().encode("utf-8")
    salt = hashlib.sha256(b"neuroshell-salt-v2:" + identity + b":" + master_seed).digest()
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=390_000,
    )
    raw_key = kdf.derive(master_seed + identity)
    return base64.urlsafe_b64encode(raw_key)


def _fernet_encrypt(data: bytes) -> bytes:
    """Encrypt data with Fernet (AES-128-CBC + HMAC-SHA256)."""
    from cryptography.fernet import Fernet

    f = Fernet(_derive_fernet_key())
    return f.encrypt(data)


def _fernet_decrypt(token: bytes) -> bytes:
    """Decrypt a Fernet token."""
    from cryptography.fernet import Fernet

    f = Fernet(_derive_fernet_key())
    return f.decrypt(token)


def _xor_crypt(data: bytes, key: bytes) -> bytes:
    """XOR encrypt/decrypt — kept for legacy migration reads only."""
    key_len = len(key)
    return bytes(b ^ key[i % key_len] for i, b in enumerate(data))


# ═══════════════════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════════════════

def _current_windows_sid() -> str:
    """Return the current process owner SID string (e.g. 'S-1-5-21-...')."""
    try:
        from core.windows_pipe import current_user_sid_string
        sid = current_user_sid_string()
        if sid and sid.startswith("S-1-"):
            return sid
    except Exception:
        pass

    import ctypes
    from ctypes import wintypes

    class _SID_AND_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD)]

    class _TOKEN_USER(ctypes.Structure):
        _fields_ = [("User", _SID_AND_ATTRIBUTES)]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi32.OpenProcessToken.restype = wintypes.BOOL
    advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.GetTokenInformation.restype = wintypes.BOOL
    advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL

    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        needed = wintypes.DWORD(0)
        advapi32.GetTokenInformation(token, 1, None, 0, ctypes.byref(needed))
        if needed.value == 0:
            raise ctypes.WinError(ctypes.get_last_error())
        buf = ctypes.create_string_buffer(needed.value)
        if not advapi32.GetTokenInformation(token, 1, buf, needed.value, ctypes.byref(needed)):
            raise ctypes.WinError(ctypes.get_last_error())
        user = ctypes.cast(buf, ctypes.POINTER(_TOKEN_USER)).contents
        sid_ptr = wintypes.LPWSTR()
        if not advapi32.ConvertSidToStringSidW(user.User.Sid, ctypes.byref(sid_ptr)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return sid_ptr.value
        finally:
            kernel32.LocalFree(sid_ptr)
    finally:
        kernel32.CloseHandle(token)


def _restrict_file_to_owner(path: Path) -> None:
    """Restrict a file's permissions to the current user before publishing."""
    if platform.system() != "Windows":
        os.chmod(path, 0o600)
        return

    sid = _current_windows_sid()
    # Apply protected owner-only DACL directly via Win32 SetNamedSecurityInfoW.
    # Full Access (FA / (F)) grants DELETE required by atomic os.replace/unlink.
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p,
        ]
        advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
        advapi32.GetSecurityDescriptorDacl.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL),
            ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.BOOL),
        ]
        advapi32.GetSecurityDescriptorDacl.restype = wintypes.BOOL
        advapi32.SetNamedSecurityInfoW.argtypes = [
            wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD,
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
        ]
        advapi32.SetNamedSecurityInfoW.restype = wintypes.DWORD

        sd = ctypes.c_void_p()
        sddl = f"D:P(A;;FA;;;{sid})"
        if not advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(sd), None):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            dacl_present = wintypes.BOOL()
            dacl = ctypes.c_void_p()
            dacl_defaulted = wintypes.BOOL()
            if not advapi32.GetSecurityDescriptorDacl(
                sd, ctypes.byref(dacl_present), ctypes.byref(dacl), ctypes.byref(dacl_defaulted)
            ) or not dacl_present.value:
                raise ctypes.WinError(ctypes.get_last_error())
            SE_FILE_OBJECT = 1
            DACL_SECURITY_INFORMATION = 0x00000004
            PROTECTED_DACL_SECURITY_INFORMATION = 0x80000000
            err = advapi32.SetNamedSecurityInfoW(
                str(path),
                SE_FILE_OBJECT,
                DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION,
                None,
                None,
                dacl,
                None,
            )
            if err != 0:
                raise ctypes.WinError(err)
            return
        finally:
            kernel32.LocalFree(sd)
    except Exception as exc:
        _config_log.debug("SetNamedSecurityInfoW failed (%s); falling back to icacls with SID", exc)

    import subprocess
    res = subprocess.run(
        ["icacls", str(path), "/inheritance:r", "/grant:r", f"*{sid}:(F)"],
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0,
    )
    if res.returncode != 0:
        raise OSError(f"Failed to apply owner-only ACL to {path}: {res.stderr.decode('utf-8', 'replace').strip()}")


def _toml_format_key(key: str) -> str:
    if key and all(c.isalnum() or c in "_-" for c in key):
        return key
    return json.dumps(key)


def _toml_format_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"Non-finite float cannot be serialized to TOML: {value!r}")
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_toml_format_value(v) for v in value) + "]"
    if isinstance(value, dict):
        items = ", ".join(f"{_toml_format_key(str(k))} = {_toml_format_value(v)}" for k, v in value.items())
        return "{ " + items + " }"
    raise TypeError(f"Unsupported TOML value type: {type(value).__name__}")


def _dumps_toml(data: dict) -> str:
    """Minimal dependency-free TOML serializer for stdlib fallback."""
    lines: list[str] = []

    def emit(table: dict, prefix: list[str]) -> None:
        scalars = []
        subtables = []
        for k, v in table.items():
            if isinstance(v, dict):
                subtables.append((k, v))
            elif v is not None:
                scalars.append((k, v))
        if prefix:
            header = ".".join(_toml_format_key(part) for part in prefix)
            lines.append(f"[{header}]")
        for k, v in scalars:
            lines.append(f"{_toml_format_key(str(k))} = {_toml_format_value(v)}")
        if prefix or scalars:
            lines.append("")
        for k, v in subtables:
            emit(v, prefix + [str(k)])

    emit(data, [])
    return "\n".join(lines).rstrip() + "\n"


def _atomic_write(path: Path, payload: bytes, *, overwrite: bool = True, restricted: bool = False) -> None:
    """Publish a complete file only after serialization, ACL restriction, and writing succeed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f'.{path.name}.', suffix='.tmp', dir=path.parent)
    try:
        if restricted:
            try:
                _restrict_file_to_owner(Path(temporary))
            except Exception:
                try:
                    os.close(fd)
                except OSError:
                    pass
                raise
        with os.fdopen(fd, 'wb') as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        if overwrite:
            os.replace(temporary, path)
        else:
            os.link(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _profile_path(name: str) -> Path:
    """Keep profile names portable and confined to the profiles directory."""
    if (not isinstance(name, str) or not name or name in {'.', '..'}
            or name != name.strip() or name.endswith('.')
            or any(char in name for char in '<>:"/\\|?*\x00')
            or any(ord(char) < 32 for char in name)
            or name.split('.')[0].upper() in {'CON', 'PRN', 'AUX', 'NUL',
                                            *(f'COM{i}' for i in range(1, 10)),
                                            *(f'LPT{i}' for i in range(1, 10))}):
        raise ValueError('Profile name must be a single portable filename')
    return PROFILES_DIR / f'{name}.toml'


def _apply_dict(obj, data: dict):
    """Recursively apply dict values to declared dataclass fields with type validation."""
    fields = getattr(obj, "__dataclass_fields__", None)
    if not isinstance(fields, dict):
        return
    for key, value in data.items():
        if not isinstance(key, str) or key.startswith("_") or key not in fields:
            continue
        attr = getattr(obj, key)
        if hasattr(attr, "__dataclass_fields__"):
            if isinstance(value, dict):
                _apply_dict(attr, value)
            continue
        # Validate scalar/container type compatibility against the field's default value.
        if isinstance(attr, bool):
            if type(value) is bool:
                setattr(obj, key, value)
        elif isinstance(attr, int):
            if type(value) is int:
                setattr(obj, key, value)
        elif isinstance(attr, float):
            if type(value) in (int, float):
                setattr(obj, key, float(value))
        elif isinstance(attr, str):
            if isinstance(value, str):
                setattr(obj, key, value)
        elif isinstance(attr, list):
            if isinstance(value, list):
                setattr(obj, key, value)
        elif isinstance(attr, dict):
            if isinstance(value, dict):
                setattr(obj, key, value)
        else:
            setattr(obj, key, value)


def _set_nested(obj, path: str, value):
    """Set a nested attribute given a dot-separated path."""
    parts = path.split(".")
    for part in parts[:-1]:
        obj = getattr(obj, part, None)
        if obj is None:
            return
    setattr(obj, parts[-1], value)


def _to_dict(obj) -> dict:
    """Convert dataclass to dict recursively."""
    result = {}
    for key, _val in obj.__dataclass_fields__.items():
        v = getattr(obj, key)
        if hasattr(v, "__dataclass_fields__"):
            result[key] = _to_dict(v)
        else:
            result[key] = v
    return result


def load_config(profile: str = "") -> Config:
    """Load configuration. Convenience alias for Config.load()."""
    return Config.load(profile)
