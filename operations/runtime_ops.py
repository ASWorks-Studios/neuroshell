# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Runtime monitoring, SLO evaluation, and alerting primitives."""

from __future__ import annotations

import statistics
import time
from dataclasses import dataclass


@dataclass
class SLOTarget:
    name: str
    objective: float
    window_minutes: int


class RuntimeSLOMonitor:
    """Track SLI samples and evaluate SLO conformance for alerting."""

    def __init__(self):
        self._samples: dict[str, list[tuple[float, float]]] = {}
        self._errors: list[float] = []

    def record_latency_ms(self, operation: str, latency_ms: float, at: float | None = None):
        ts = at if at is not None else time.time()
        self._samples.setdefault(operation, []).append((ts, float(latency_ms)))

    def record_error(self, at: float | None = None):
        ts = at if at is not None else time.time()
        self._errors.append(ts)

    def summarize_latency(self, operation: str, window_minutes: int = 60) -> dict:
        window_start = time.time() - (window_minutes * 60)
        samples = [v for t, v in self._samples.get(operation, []) if t >= window_start]
        if not samples:
            return {"count": 0, "p50_ms": 0.0, "p95_ms": 0.0, "avg_ms": 0.0}

        sorted_samples = sorted(samples)
        idx_95 = max(0, min(len(sorted_samples) - 1, int(len(sorted_samples) * 0.95) - 1))
        return {
            "count": len(samples),
            "p50_ms": float(statistics.median(sorted_samples)),
            "p95_ms": float(sorted_samples[idx_95]),
            "avg_ms": float(statistics.fmean(samples)),
        }

    def error_budget_burn(self, target_availability: float, window_minutes: int = 60) -> dict:
        window_start = time.time() - (window_minutes * 60)
        total_events = 0
        for samples in self._samples.values():
            total_events += sum(1 for t, _ in samples if t >= window_start)

        errors = sum(1 for t in self._errors if t >= window_start)
        availability = 1.0 if total_events == 0 else max(0.0, 1.0 - (errors / total_events))
        budget = 1.0 - target_availability
        consumed = 0.0 if budget <= 0 else max(0.0, (target_availability - availability) / budget)

        return {
            "target": target_availability,
            "availability": availability,
            "errors": errors,
            "events": total_events,
            "budget_consumed_ratio": consumed,
        }

    def evaluate_alerts(self) -> list[dict]:
        alerts = []
        translate = self.summarize_latency("translate", window_minutes=15)
        execute = self.summarize_latency("execute", window_minutes=15)
        burn = self.error_budget_burn(target_availability=0.99, window_minutes=60)

        if translate["count"] >= 20 and translate["p95_ms"] > 1500:
            alerts.append({"severity": "warning", "code": "SLO_LATENCY_TRANSLATE", "message": "Translate p95 above 1500ms"})

        if execute["count"] >= 20 and execute["p95_ms"] > 3000:
            alerts.append({"severity": "warning", "code": "SLO_LATENCY_EXECUTE", "message": "Execute p95 above 3000ms"})

        if burn["budget_consumed_ratio"] > 1.0:
            alerts.append({"severity": "critical", "code": "SLO_BUDGET_EXHAUSTED", "message": "Availability error budget exhausted"})

        return alerts


_SHELL_META_CHARS = frozenset(";&|`$<>()\r\n\x00")


def run_local_command(cmd: str, timeout_s: int = 30) -> str:
    """Execute a validated single local command without a shell and return output."""
    import shlex
    import subprocess
    import sys

    cleaned = (cmd or "").strip()
    if not cleaned:
        return "Refused to execute empty command."
    if any(ch in _SHELL_META_CHARS for ch in cleaned):
        return f"Refused to execute command with shell metacharacters: '{cleaned}'"

    # Cross-platform normalization for tree command
    if cleaned.lower() == "tree /f" and sys.platform != "win32":
        cleaned = "tree"

    try:
        argv = shlex.split(cleaned, posix=(sys.platform != "win32"))
    except ValueError as e:
        return f"Failed to parse command '{cleaned}': {e}"

    if not argv:
        return "Refused to execute empty command."

    try:
        from core.scope_client import require_scope
        require_scope("unconfined", "runtime_ops.run_local_command")
    except Exception as e:
        return f"Refused to execute command '{cleaned}': {e}"

    try:
        res = subprocess.run(
            argv,
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            encoding="utf-8",
            errors="replace",
        )
        return res.stdout if res.returncode == 0 else (res.stderr or f"Exit code {res.returncode}")
    except Exception as e:
        return f"Failed to execute command '{cleaned}': {e}"

