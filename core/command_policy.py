"""Shared, fail-closed execution decisions and one-use approval tickets.

Retrieval confidence is not authorization. Every execution surface must evaluate
the rendered command and retain the plan's declared side effects.
"""
from __future__ import annotations

import hashlib
import math
import secrets
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class CommandPlan:
    command: str
    cwd: str
    shell: str
    is_destructive: bool = False
    confidence: float = 1.0
    source: str = "explicit"

    @property
    def fingerprint(self) -> str:
        import json
        from dataclasses import asdict
        return hashlib.sha256(json.dumps(asdict(self), sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True)
class CommandDecision:
    allowed: bool
    risk_level: str
    reason: str
    needs_confirmation: bool


def assess_command(plan: CommandPlan, safety: Any, policy: Any = None) -> CommandDecision:
    """Assess the exact plan. Missing/invalid assessors fail closed."""
    if not isinstance(plan, CommandPlan):
        return CommandDecision(False, "BLOCKED", "Invalid command plan", False)
    if (type(plan.is_destructive) is not bool
            or any(not isinstance(value, str) or not value.strip() or "\x00" in value
                   for value in (plan.cwd, plan.shell, plan.source))):
        return CommandDecision(False, "BLOCKED", "Invalid command metadata", False)
    if not isinstance(plan.command, str) or not plan.command.strip() or "\x00" in plan.command:
        return CommandDecision(False, "BLOCKED", "Empty or invalid command", False)
    if type(plan.confidence) not in (int, float) or not 0 <= plan.confidence <= 1 or not math.isfinite(plan.confidence):
        return CommandDecision(False, "BLOCKED", "Invalid confidence", False)
    try:
        policy_result = policy.evaluate(plan.command) if policy is not None else None
        if policy is not None and (policy_result is None or type(policy_result.allowed) is not bool
                                  or type(policy_result.requires_confirmation) is not bool):
            raise ValueError('Invalid policy decision')
        if policy_result is not None and not policy_result.allowed:
            return CommandDecision(False, "BLOCKED", policy_result.reason, False)
        result = safety.check(plan.command, cwd=plan.cwd)
        if type(result.needs_confirmation) is not bool:
            raise ValueError('Invalid safety confirmation decision')
        risk = str(getattr(result.risk_level, "value", result.risk_level)).upper()
        if risk not in {"SAFE", "CAUTION", "DANGER", "BLOCKED"}:
            raise ValueError("Unknown risk classification")
        if risk == "BLOCKED":
            return CommandDecision(False, risk, str(result.reason), False)
        if plan.is_destructive and risk == "SAFE":
            risk = "CAUTION"
        confirm = (plan.is_destructive or bool(result.needs_confirmation) or risk == "DANGER"
                   or plan.confidence < .9
                   or bool(policy_result is not None and policy_result.requires_confirmation))
        return CommandDecision(True, risk, str(result.reason), confirm)
    except Exception:
        return CommandDecision(False, "BLOCKED", "Unable to assess command safety", False)


def assess_execution(plan: CommandPlan, safety: Any, policy: Any = None) -> CommandDecision:
    """Assess safety and the current daemon scope at an execution boundary."""
    decision = assess_command(plan, safety, policy)
    if decision.allowed:
        from core.scope_client import require_scope
        try:
            require_scope('command', plan.command)
        except PermissionError as exc:
            return CommandDecision(False, 'BLOCKED', str(exc), False)
    return decision


class ApprovalStore:
    """Thread-safe one-use approval ticket store binding immutable plans and resolved cwd."""

    def __init__(self, ttl: float = 120.0, capacity: int = 16):
        self.ttl = ttl
        self.capacity = capacity
        self._pending: dict[str, tuple[CommandPlan, str, float]] = {}
        self._lock = threading.Lock()

    def issue(self, plan: CommandPlan) -> str:
        resolved_cwd = str(Path(plan.cwd).resolve())
        with self._lock:
            self._purge_locked()
            if len(self._pending) >= self.capacity:
                raise ValueError("Too many pending approvals")
            ticket = secrets.token_urlsafe(32)
            self._pending[ticket] = (plan, resolved_cwd, time.monotonic() + self.ttl)
            return ticket

    def consume(self, ticket: str, cwd: str, shell: str) -> CommandPlan | None:
        resolved_cwd = str(Path(cwd).resolve())
        with self._lock:
            self._purge_locked()
            item = self._pending.pop(ticket, None)
        if item is None:
            return None
        plan, issued_cwd, _ = item
        if issued_cwd != resolved_cwd or plan.shell != shell:
            return None
        return plan

    def _purge(self) -> None:
        with self._lock:
            self._purge_locked()

    def _purge_locked(self) -> None:
        now = time.monotonic()
        self._pending = {key: value for key, value in self._pending.items() if value[2] > now}
