# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""
NeuroShell Environment Variable Manager
View, set, unset, and search environment variables from the REPL.
"""

import os
import re
from dataclasses import dataclass


@dataclass
class EnvVar:
    """An environment variable entry."""
    name: str
    value: str
    source: str = "system"  # system, session, user


class EnvManager:
    """
    Environment variable manager for the REPL.

    Features:
    - View all or filtered environment variables
    - Set/unset variables within the session
    - Search variables by name or value
    - Track session-modified variables
    - Format output for display
    """

    _SENSITIVE_NAME_RE = re.compile(
        r"(?:SECRET|TOKEN|PASSWORD|PASSWD|PWD|API[_-]?KEY|APIKEY|PRIVATE[_-]?KEY|CREDENTIAL|AUTH)",
        re.IGNORECASE,
    )
    _VALID_ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
    _PROTECTED_ENV_VARS = frozenset({
        "PATH", "PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "NODE_OPTIONS",
        "LD_PRELOAD", "LD_AUDIT", "LD_LIBRARY_PATH",
        "DYLD_INSERT_LIBRARIES", "DYLD_LIBRARY_PATH",
        "BASH_ENV", "ENV",
        "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
        "GIT_SSH_COMMAND", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_GLOBAL",
        "COMSPEC", "PATHEXT",
        "NEUROSHELL_PYTHON", "NEUROSHELL_SAFETY", "NEUROSHELL_POLICY_PROFILE",
        "NEUROSHELL_USER_ROLE", "NEUROSHELL_AIRGAP",
    })
    _PROTECTED_LOADER_VARS = _PROTECTED_ENV_VARS
    _PROTECTED_ENV_PREFIXES = ("NEUROSHELL_MCP_",)

    def __init__(self):
        self._session_vars: dict[str, str] = {}  # Vars set during this session
        self._unset_vars: set[str] = set()  # Vars unset during this session

    @classmethod
    def is_protected_var(cls, name: str) -> bool:
        upper = name.strip().upper()
        return (
            upper in cls._PROTECTED_ENV_VARS
            or any(upper.startswith(prefix) for prefix in cls._PROTECTED_ENV_PREFIXES)
        )

    @staticmethod
    def _normalize_key(name: str) -> str:
        cleaned = name.strip()
        return cleaned.upper() if os.name == "nt" else cleaned

    @classmethod
    def _mask_display_value(cls, name: str, value: str) -> str:
        if cls._SENSITIVE_NAME_RE.search(name):
            return "[REDACTED]"
        try:
            from intelligence.pii_scrubber import scrub
            return scrub(value)
        except Exception:
            return value

    @classmethod
    def mask_value(cls, name: str, value: str) -> str:
        """Public wrapper to mask secret/PII values for safe display."""
        return cls._mask_display_value(name, value)

    def get(self, name: str) -> str | None:
        """Get an environment variable value."""
        key = self._normalize_key(name)
        if key in self._unset_vars:
            return None
        if key in self._session_vars:
            return self._session_vars[key]
        val = os.environ.get(key)
        if val is None and os.name != "nt":
            upper = key.upper()
            if upper not in self._unset_vars:
                val = self._session_vars.get(upper) or os.environ.get(upper)
        return val

    def set_var(self, name: str, value: str) -> bool:
        """Set an environment variable for the current session."""
        key = self._normalize_key(name)
        if (
            not key
            or not self._VALID_ENV_NAME_RE.fullmatch(key)
            or self.is_protected_var(key)
            or "\x00" in value
        ):
            return False

        os.environ[key] = value
        self._session_vars[key] = value
        self._unset_vars.discard(key)
        return True

    def unset_var(self, name: str) -> bool:
        """Unset an environment variable (rejecting protected runtime/security vars)."""
        key = self._normalize_key(name)
        if (
            not key
            or not self._VALID_ENV_NAME_RE.fullmatch(key)
            or self.is_protected_var(key)
        ):
            return False
        if key in os.environ:
            del os.environ[key]
            self._unset_vars.add(key)
            self._session_vars.pop(key, None)
            return True
        return False

    def search(self, query: str) -> list[EnvVar]:
        """Search environment variables by name or non-redacted value (case-insensitive)."""
        query_lower = query.lower()
        results = []

        for name, value in sorted(os.environ.items()):
            if name in self._unset_vars:
                continue
            is_sensitive = bool(self._SENSITIVE_NAME_RE.search(name))
            masked_value = self._mask_display_value(name, value)
            # Never search raw secret values (prevents secret substring extraction oracle)
            value_match = False if is_sensitive else (query_lower in masked_value.lower())
            if query_lower in name.lower() or value_match:
                source = "session" if name in self._session_vars else "system"
                results.append(EnvVar(name=name, value=masked_value if is_sensitive else value, source=source))

        return results

    def list_all(self, filter_pattern: str = "") -> list[EnvVar]:
        """List all environment variables, optionally filtered by name pattern."""
        env_vars = []

        for name, value in sorted(os.environ.items()):
            if name in self._unset_vars:
                continue
            if filter_pattern and filter_pattern.lower() not in name.lower():
                continue
            source = "session" if name in self._session_vars else "system"
            env_vars.append(EnvVar(name=name, value=value, source=source))

        return env_vars

    def get_session_changes(self) -> dict:
        """Get all variables changed in this session."""
        return {
            "set": dict(self._session_vars),
            "unset": list(self._unset_vars),
        }

    def get_formatted_list(self, filter_pattern: str = "", max_value_len: int = 80) -> str:
        """Get a formatted display of environment variables."""
        env_vars = self.list_all(filter_pattern)

        if not env_vars:
            if filter_pattern:
                return f"No environment variables matching '{filter_pattern}'"
            return "No environment variables found."

        lines = [f"\n🔧 Environment Variables ({len(env_vars)} total):\n"]

        for var in env_vars:
            value_display = self._mask_display_value(var.name, var.value)
            if len(value_display) > max_value_len:
                value_display = value_display[:max_value_len] + "..."
            marker = " 🔸" if var.source == "session" else ""
            lines.append(f"  {var.name}={value_display}{marker}")

        session_count = sum(1 for v in env_vars if v.source == "session")
        if session_count:
            lines.append(f"\n  🔸 = modified this session ({session_count} changes)")

        return "\n".join(lines)

    def get_formatted_var(self, name: str) -> str:
        """Get formatted display of a single variable."""
        value = self.get(name)
        if value is None:
            return f"❌ '{name}' is not set"

        key = self._normalize_key(name)
        source = "session" if key in self._session_vars else "system"
        masked = self._mask_display_value(name, value)
        lines = [
            f"\n🔧 {name}",
            f"   Value:  {masked}",
            f"   Source: {source}",
        ]

        # Special formatting for PATH-like variables
        if name.upper() in ("PATH", "PYTHONPATH", "NODE_PATH", "CLASSPATH"):
            sep = ";" if os.name == "nt" else ":"
            paths = value.split(sep)
            lines.append(f"   Entries ({len(paths)}):")
            for i, p in enumerate(paths[:20], 1):
                lines.append(f"     {i:2}. {p}")
            if len(paths) > 20:
                lines.append(f"     ... and {len(paths) - 20} more")

        return "\n".join(lines)

    def parse_set_command(self, input_str: str) -> tuple[str, str] | None:
        """Parse 'KEY=VALUE' or 'KEY VALUE' format."""
        # Try KEY=VALUE format
        match = re.match(r'^(\w+)=(.*)$', input_str.strip())
        if match:
            return match.group(1), match.group(2)

        # Try KEY VALUE format
        parts = input_str.strip().split(None, 1)
        if len(parts) == 2:
            return parts[0], parts[1]

        return None

    @property
    def session_change_count(self) -> int:
        return len(self._session_vars) + len(self._unset_vars)
