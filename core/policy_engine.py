# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# Licensed under the Apache License, Version 2.0 (the "License").
"""
NeuroShell Zero-Trust Corporate Policy & RBAC Engine.
Enforces role-based command allowlisting/denylisting, confirmation guardrails,
and SOC2 compliance rules across enterprise deployments.
"""

from __future__ import annotations

import functools
import re
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any


@functools.lru_cache(maxsize=512)
def _compile_policy_regex(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.IGNORECASE)


class UserRole(str, Enum):
    ADMIN = "admin"
    DEVOPS = "devops"
    DEVELOPER = "developer"
    CONTRACTOR = "contractor"
    GUEST = "guest"


@dataclass
class PolicyDecision:
    allowed: bool
    requires_confirmation: bool = False
    reason: str = ""
    matched_rule: str = ""


class PolicyEngine:
    """Zero-Trust Policy Evaluator for Enterprise Command Guardrails."""

    def __init__(self, role: UserRole = UserRole.DEVELOPER, policy_config: dict[str, Any] | None = None):
        self.role = role
        self.policy_config = policy_config or self._default_policy()

    @classmethod
    def from_config_file(cls, path: str | Path) -> PolicyEngine:
        """Load policy from TOML or JSON file. Fails closed on parse/IO errors."""
        p = Path(path)
        if not p.exists():
            return cls()

        if p.suffix.lower() == ".json":
            import json
            data = json.loads(p.read_text(encoding="utf-8"))
        else:
            try:
                import tomllib
                with p.open("rb") as fh:
                    data = tomllib.load(fh)
            except ImportError:
                import toml
                data = toml.load(str(p))

        if not isinstance(data, dict):
            raise ValueError(f"Policy configuration in {p} must be a mapping")
        enterprise = data.get("enterprise", {})
        if isinstance(enterprise, dict) and "user_role" in enterprise:
            role_str = enterprise.get("user_role")
        elif "role" in data:
            role_str = data.get("role")
        else:
            role_str = "guest"
        role = UserRole(role_str) if isinstance(role_str, str) and role_str in UserRole._value2member_map_ else UserRole.GUEST
        return cls(role=role, policy_config=data)

    @classmethod
    def load_active(
        cls,
        config_dir: str | Path | None = None,
        *,
        role_env_var: str = "NEUROSHELL_ROLE",
        default_role: UserRole = UserRole.DEVELOPER,
    ) -> PolicyEngine:
        """Load the active PolicyEngine from env/config file, failing closed to GUEST on errors."""
        import logging
        import os

        log = logging.getLogger("neuroshell.policy")
        env_policy = os.environ.get("NEUROSHELL_POLICY_FILE", "").strip()
        if env_policy:
            p = Path(env_policy)
            if not p.is_file():
                log.warning("NEUROSHELL_POLICY_FILE does not exist (%s); failing closed to guest role", env_policy)
                return cls(role=UserRole.GUEST)
            try:
                return cls.from_config_file(p)
            except Exception as exc:
                log.warning("Failed to load NEUROSHELL_POLICY_FILE (%s): %s; failing closed to guest role", env_policy, exc)
                return cls(role=UserRole.GUEST)

        base_dir = Path(config_dir) if config_dir is not None else (Path.home() / ".neuroshell")
        for candidate in (base_dir / "policy.toml", base_dir / "policy.json"):
            if candidate.is_file():
                try:
                    return cls.from_config_file(candidate)
                except Exception as exc:
                    log.warning("Failed to parse policy file %s: %s; failing closed to guest role", candidate, exc)
                    return cls(role=UserRole.GUEST)

        role_env = os.environ.get(role_env_var, "").strip().lower()
        if role_env:
            if role_env in UserRole._value2member_map_:
                return cls(role=UserRole(role_env))
            log.warning("Unknown %s=%r; failing closed to guest role", role_env_var, role_env)
            return cls(role=UserRole.GUEST)
        return cls(role=default_role)

    def _default_policy(self) -> dict[str, Any]:
        return {
            "enterprise": {
                "organization": "Default Organization",
                "enforce_rbac": True,
                "user_role": self.role.value
            },
            "guardrails": {
                "admin": {
                    "blocked_patterns": [r"^\s*format\s+[a-z]:", r"^\s*mkfs\."],
                    "require_confirmation": [r"rm\s+-rf\s+/", r"del\s+/f\s+/s\s+C:\\"]
                },
                "devops": {
                    "blocked_patterns": [r"^\s*format\s+[a-z]:", r"^\s*mkfs\."],
                    "require_confirmation": [r"kubectl\s+delete\s+namespace", r"terraform\s+destroy", r"git\s+push\s+.*--force"]
                },
                "developer": {
                    "blocked_patterns": [
                        r"terraform\s+destroy",
                        r"kubectl\s+delete\s+namespace",
                        r"drop\s+database",
                        r"^\s*format\s+[a-z]:"
                    ],
                    "require_confirmation": [
                        r"docker\s+system\s+prune",
                        r"git\s+push\s+.*--force",
                        r"npm\s+publish"
                    ]
                },
                "contractor": {
                    "blocked_patterns": [
                        r"terraform",
                        r"kubectl",
                        r"aws\s+s3\s+rm",
                        r"git\s+push\s+.*--force",
                        r"drop\s+database"
                    ],
                    "require_confirmation": [
                        r"git\s+push",
                        r"npm\s+install",
                        r"pip\s+install"
                    ]
                },
                "guest": {
                    "blocked_patterns": [
                        r"terraform",
                        r"kubectl",
                        r"aws\s+s3\s+rm",
                        r"drop\s+(?:database|table)",
                        r"truncate\s+table",
                        r"^\s*format\s+[a-z]:",
                        r"^\s*mkfs\.",
                        r"\brm\s+",
                        r"\bdel\s+",
                        r"\brd\s+",
                        r"\brmdir\s+",
                        r"\bRemove-Item\b",
                        r"docker\s+system\s+prune",
                        r"git\s+push",
                        r"npm\s+publish",
                        r"npm\s+install",
                        r"pip\s+install",
                        r"\bsudo\b",
                        r"\bchmod\b",
                        r"\bchown\b",
                        r"\bcurl\b",
                        r"\bwget\b",
                        r"\bInvoke-WebRequest\b",
                        r"\b(?:irm|iwr)\b",
                    ],
                    "require_confirmation": [
                        r".+",
                    ],
                },
            }
        }

    _EXEC_WRAPPERS = frozenset({"sudo", "env", "command", "nohup", "call", "&"})

    @staticmethod
    def _unquote_inline_token(match: re.Match[str]) -> str:
        tok = match.group(1)
        if "'" not in tok and '"' not in tok:
            return tok
        if tok.count('"') % 2 == 0 and tok.count("'") % 2 == 0:
            return tok.replace('"', "").replace("'", "")
        return tok

    @staticmethod
    def _strip_escape_obfuscation(match: re.Match[str]) -> str:
        tok = match.group(0)
        # Preserve Windows drive paths (C:\Windows) and UNC paths (\\server\share)
        if re.match(r'^["\']?[A-Za-z]:\\', tok) or tok.startswith("\\\\"):
            return tok
        # Strip leading/inline shell escape obfuscation: \rm, \r\m, ^r^m, r`m, `i`w`r
        cleaned = re.sub(r"^[\\`^]+(?=[A-Za-z0-9_.\-/])", "", tok)
        cleaned = re.sub(r"(?<=[A-Za-z0-9_.\-/])[\\`^]+(?=[A-Za-z0-9_.\-/])", "", cleaned)
        return cleaned

    @staticmethod
    def _normalize_binary_token(tok: str) -> str:
        """Normalize a path-qualified executable token (/bin/rm, C:\\Windows\\System32\\format.com -> rm, format)."""
        if "/" not in tok and "\\" not in tok:
            return tok
        # Leave URLs (http://...) and pure flag tokens untouched
        if "://" in tok or tok.startswith("-"):
            return tok
        base = tok.replace("\\", "/").rsplit("/", 1)[-1]
        if not base:
            return tok
        lower = base.lower()
        for ext in (".exe", ".com", ".bat", ".cmd"):
            if lower.endswith(ext) and len(base) > len(ext):
                base = base[:-len(ext)]
                break
        return base

    @classmethod
    def _normalize_segment_binary(cls, segment: str) -> str:
        """Normalize the leading binary token (and post-wrapper binary token) of a command segment
        while preserving argument paths for path-specific policy rules."""
        stripped = segment.strip()
        if not stripped:
            return stripped
        # Tokenize only the leading tokens preserving remainder verbatim
        pos = 0
        n = len(stripped)
        rebuilt: list[str] = []
        seen_binary = False
        while pos < n and not seen_binary:
            ws_start = pos
            while pos < n and stripped[pos].isspace():
                pos += 1
            ws = stripped[ws_start:pos]
            if pos >= n:
                rebuilt.append(ws)
                break
            tok_start = pos
            quote = ""
            while pos < n:
                ch = stripped[pos]
                if quote:
                    if ch == quote:
                        quote = ""
                    pos += 1
                elif ch in ("'", '"'):
                    quote = ch
                    pos += 1
                elif ch.isspace():
                    break
                else:
                    pos += 1
            tok = stripped[tok_start:pos]
            unq = tok.strip("\"'")
            # Env assignment before command (FOO=bar /bin/rm ...)
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", unq):
                rebuilt.append(ws + tok)
                continue
            norm_head = cls._normalize_binary_token(unq)
            if norm_head.lower() in cls._EXEC_WRAPPERS:
                rebuilt.append(ws + norm_head)
                continue
            rebuilt.append(ws + norm_head)
            seen_binary = True
        rebuilt.append(stripped[pos:])
        return "".join(rebuilt)

    @classmethod
    def _unwrap_segment(cls, segment: str) -> str | None:
        """If a segment starts with a wrapper like sudo/env/command/nohup, return the inner command."""
        tokens = segment.strip().split()
        if len(tokens) < 2:
            return None
        idx = 0
        changed = False
        while idx < len(tokens):
            tok = tokens[idx]
            lower = cls._normalize_binary_token(tok.strip("\"'")).lower()
            if tok == "&" or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", tok):
                idx += 1
                changed = True
                continue
            if lower in cls._EXEC_WRAPPERS:
                idx += 1
                changed = True
                while idx < len(tokens) and tokens[idx].startswith("-"):
                    flag = tokens[idx]
                    idx += 1
                    if lower == "sudo" and flag in {"-u", "-g", "-C", "-h", "-p"} and idx < len(tokens):
                        idx += 1
                continue
            break
        if changed and idx < len(tokens):
            return " ".join(tokens[idx:])
        return None

    @staticmethod
    def _split_chain_segments(command: str) -> list[str]:
        """Split chained commands on &&, ||, ;, |, \\n, \\r, and standalone & outside quotes."""
        segments: list[str] = []
        buf: list[str] = []
        in_sq = False
        in_dq = False
        i = 0
        n = len(command)
        while i < n:
            ch = command[i]
            if ch == "'" and not in_dq:
                in_sq = not in_sq
                buf.append(ch)
                i += 1
                continue
            if ch == '"' and not in_sq:
                in_dq = not in_dq
                buf.append(ch)
                i += 1
                continue
            if not in_sq and not in_dq:
                two = command[i:i + 2]
                if two in ("||", "&&"):
                    seg = "".join(buf).strip()
                    if seg:
                        segments.append(seg)
                    buf.clear()
                    i += 2
                    continue
                if ch in (";", "|", "\n", "\r"):
                    seg = "".join(buf).strip()
                    if seg:
                        segments.append(seg)
                    buf.clear()
                    i += 1
                    continue
                if ch == "&":
                    prev = command[i - 1] if i > 0 else ""
                    nxt = command[i + 1] if i + 1 < n else ""
                    if prev not in (">", "&") and nxt not in (">", "&"):
                        seg = "".join(buf).strip()
                        if seg:
                            segments.append(seg)
                        buf.clear()
                        i += 1
                        continue
            buf.append(ch)
            i += 1
        tail = "".join(buf).strip()
        if tail:
            segments.append(tail)
        return segments

    @classmethod
    def _normalize_command(cls, command: str) -> str:
        """Strip obfuscation quotes/escapes and normalize leading binary paths before policy matching."""
        if not command:
            return ""
        norm = re.sub(r"['\"]{2,}", "", command.strip())
        # Strip full and partial-token balanced quotes (e.g. "rm", r"m", r'm', t"e"rraform)
        norm = re.sub(
            r"(?:(?<=^)|(?<=[\s;&|]))([^\s;&|]+)(?=$|[\s;&|])",
            cls._unquote_inline_token,
            norm,
        )
        # Strip inline/leading shell escape obfuscation: \rm, \r\m, ^r^m, r`m, `i`w`r
        norm = re.sub(r"[^\s;&|]+", cls._strip_escape_obfuscation, norm)
        # Normalize leading binary paths (/bin/rm -> rm) while preserving argument paths
        norm = cls._normalize_segment_binary(norm)
        return norm

    def _build_candidates(self, command: str) -> list[str]:
        """Return deduplicated full-command and per-segment candidates (raw + normalized)."""
        seen: set[str] = set()
        candidates: list[str] = []

        def _add(item: str | None) -> None:
            if item and item not in seen:
                seen.add(item)
                candidates.append(item)

        _add(command)
        norm_full = self._normalize_command(command)
        _add(norm_full)

        for source in (command, norm_full):
            for seg in self._split_chain_segments(source):
                _add(seg)
                norm_seg = self._normalize_command(seg)
                _add(norm_seg)
                unwrapped = self._unwrap_segment(norm_seg)
                if unwrapped:
                    _add(unwrapped)
                    _add(self._normalize_command(unwrapped))

        return candidates

    def evaluate(self, command: str, user_role: UserRole | None = None) -> PolicyDecision:
        """Evaluate command against corporate guardrails (fail-closed on unknown/malformed rules)."""
        role = user_role or self.role
        guardrails = self.policy_config.get("guardrails", {})
        if not isinstance(guardrails, dict) or role.value not in guardrails:
            return PolicyDecision(
                allowed=False,
                requires_confirmation=False,
                reason=f"Command is BLOCKED: no corporate security policy defined for role '{role.value}' (fail-closed).",
                matched_rule="missing_role_guardrails",
            )
        role_rules = guardrails[role.value]
        if not isinstance(role_rules, dict):
            return PolicyDecision(
                allowed=False,
                requires_confirmation=False,
                reason=f"Command is BLOCKED: malformed corporate security policy for role '{role.value}'.",
                matched_rule="malformed_role_guardrails",
            )

        blocked = role_rules.get("blocked_patterns", [])
        confirm = role_rules.get("require_confirmation", [])
        if not isinstance(blocked, list) or not isinstance(confirm, list):
            return PolicyDecision(
                allowed=False,
                requires_confirmation=False,
                reason=f"Command is BLOCKED: malformed rule list for role '{role.value}' (fail-closed).",
                matched_rule="malformed_rule_list",
            )

        candidates = self._build_candidates(command)

        for pat in blocked:
            if not isinstance(pat, str):
                return PolicyDecision(
                    allowed=False,
                    requires_confirmation=False,
                    reason=f"Command is BLOCKED: non-string blocked pattern for role '{role.value}' (fail-closed).",
                    matched_rule="malformed_blocked_pattern",
                )
            try:
                compiled = _compile_policy_regex(pat)
            except re.error:
                return PolicyDecision(
                    allowed=False,
                    requires_confirmation=False,
                    reason=f"Command is BLOCKED: invalid regex in blocked_patterns for role '{role.value}' (fail-closed).",
                    matched_rule=pat,
                )
            if any(compiled.search(cand) for cand in candidates):
                return PolicyDecision(
                    allowed=False,
                    requires_confirmation=False,
                    reason=f"Command is BLOCKED for role '{role.value}' by corporate security policy.",
                    matched_rule=pat
                )

        for pat in confirm:
            if not isinstance(pat, str):
                return PolicyDecision(
                    allowed=False,
                    requires_confirmation=False,
                    reason=f"Command is BLOCKED: non-string confirmation pattern for role '{role.value}' (fail-closed).",
                    matched_rule="malformed_confirm_pattern",
                )
            try:
                compiled = _compile_policy_regex(pat)
            except re.error:
                return PolicyDecision(
                    allowed=False,
                    requires_confirmation=False,
                    reason=f"Command is BLOCKED: invalid regex in require_confirmation for role '{role.value}' (fail-closed).",
                    matched_rule=pat,
                )
            if any(compiled.search(cand) for cand in candidates):
                return PolicyDecision(
                    allowed=True,
                    requires_confirmation=True,
                    reason=f"Operation requires explicit confirmation under role '{role.value}'.",
                    matched_rule=pat
                )

        return PolicyDecision(allowed=True, requires_confirmation=False, reason="Compliant with Zero-Trust policy.")
