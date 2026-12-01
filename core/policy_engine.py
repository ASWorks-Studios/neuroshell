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

    @staticmethod
    def _normalize_command(command: str) -> str:
        """Strip obfuscation quotes/escapes around tokens before policy matching."""
        norm = re.sub(r"['\"]{2,}", "", command.strip())
        norm = re.sub(r"(?:(?<=^)|(?<=[\s;&|]))['\"]([^'\"\s]+)['\"](?=$|[\s;&|])", r"\1", norm)
        norm = re.sub(r"(?<=\w)['\"](?=\w)", "", norm)
        # Strip inline shell escape obfuscation: \terraform, t\erraform, t`erraform, t^erraform
        norm = re.sub(r"(?:(?<=^)|(?<=[\s;&|]))\\(?=[A-Za-z])", "", norm)
        norm = re.sub(r"(?<=[A-Za-z])[\\`^](?=[A-Za-z])", "", norm)
        return norm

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

        norm_command = self._normalize_command(command)
        candidates = (command,) if norm_command == command else (command, norm_command)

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
