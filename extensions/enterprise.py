# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""
Local audit helpers and explicit security-tool suggestions.
The legacy natural-language scheduler is an inert compatibility type.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import platform
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from core.retired_scheduler import reject as _reject_schedule

logger = logging.getLogger("neuroshell.enterprise")

# ═══════════════════════════════════════════════════════════
# Natural Language Workflow Engine
# ═══════════════════════════════════════════════════════════

@dataclass
class WorkflowTask:
    """A scheduled workflow task."""
    name: str
    schedule_type: str  # interval_min, daily, weekly, once
    schedule_value: str
    commands: list[str]
    cron_expression: str = ""
    schtasks_command: str = ""
    created_at: float = field(default_factory=time.time)


class WorkflowEngine:
    """Compatibility tombstone for the retired schedule generator."""
    __init__ = _reject_schedule
    parse = _reject_schedule
    _build_task = _reject_schedule
    get_install_command = _reject_schedule
    _parse_time = _reject_schedule


# ═══════════════════════════════════════════════════════════
# Vulnerability Scanner
# ═══════════════════════════════════════════════════════════

@dataclass
class ScanResult:
    tool: str
    status: str  # ok, warning, critical, error
    findings: list[str]
    command_used: str


class VulnerabilityScanner:
    """Scan project for security vulnerabilities using available tools."""

    def __init__(self):
        self.is_windows = platform.system() == "Windows"

    def get_scan_commands(self, cwd: str = ".") -> list[tuple[str, str]]:
        """Return list of (description, command) to run for scanning."""
        cwd_path = Path(cwd)
        scans = []

        # Python dependencies (never auto-install tools via `|| pip install`)
        if (cwd_path / "requirements.txt").exists():
            scans.append(("Python dependency audit", "pip-audit -r requirements.txt"))
            scans.append(("Python safety check", "safety check --file requirements.txt"))

        # Node dependencies
        if (cwd_path / "package.json").exists():
            scans.append(("NPM security audit", "npm audit --json"))
            scans.append(("NPM outdated packages", "npm outdated"))

        # Docker
        if (cwd_path / "Dockerfile").exists():
            scans.append(("Dockerfile security scan", "docker scout cves"))

        # Git secrets
        if (cwd_path / ".git").is_dir():
            if not self.is_windows:
                scans.append(("Git secrets detection", "git log --all --diff-filter=A --name-only --format='' | grep -iE '(password|secret|key|token|api_key|credentials)' | head -20"))
            else:
                scans.append(("Git secrets detection", 'git log --all --diff-filter=A --name-only --format="" | findstr /i "password secret key token api_key credentials"'))

        # General file permission check
        if not self.is_windows:
            scans.append(("World-writable files", "find . -type f -perm -o+w 2>/dev/null | head -20"))
            scans.append(("Files with secrets", "grep -rl --include='*.py' --include='*.js' --include='*.env' -iE '(password|secret|api_key|token)\\s*=' . 2>/dev/null | head -20"))
        else:
            scans.append(("Files with secrets", 'findstr /s /i /m "password= secret= api_key= token=" *.py *.js *.env 2>nul'))

        # .env file exposure
        if (cwd_path / ".env").exists():
            git_ignore = cwd_path / ".gitignore"
            if git_ignore.exists():
                content = git_ignore.read_text(encoding="utf-8", errors="replace")
                if ".env" not in content:
                    scans.append(("⚠️ .env not in .gitignore", "echo .env >> .gitignore"))
            else:
                if self.is_windows:
                    scans.append(("⚠️ No .gitignore found", 'powershell -NoProfile -Command "Set-Content -Path .gitignore -Value @(\'.env\',\'node_modules/\',\'__pycache__/\')"'))
                else:
                    scans.append(("⚠️ No .gitignore found", "printf '.env\\nnode_modules/\\n__pycache__/\\n' > .gitignore"))

        return scans


# ═══════════════════════════════════════════════════════════
# Audit Trail & Compliance + RBAC
# ═══════════════════════════════════════════════════════════

class UserRole:
    ADMIN = "admin"
    DEVELOPER = "developer"
    VIEWER = "viewer"

ROLE_PERMISSIONS = {
    UserRole.ADMIN: {"execute", "delete", "install", "shutdown", "sudo", "config"},
    UserRole.DEVELOPER: {"execute", "install", "config"},
    UserRole.VIEWER: {"execute"},  # read-only commands only
}

DESTRUCTIVE_ACTIONS = {"delete", "shutdown", "sudo"}


@dataclass
class AuditEntry:
    timestamp: str
    user: str
    role: str
    command: str
    risk_score: int
    action: str  # executed, blocked, warned
    cwd: str
    duration_ms: float = 0
    exit_code: int = 0
    prev_hash: str = ""
    entry_hash: str = ""


class AuditTrail:
    """SOC2/ISO-compliant audit logging with RBAC enforcement and SHA-256 hash-chaining."""

    _VIEWER_READONLY_TOOLS = frozenset({
        "ls", "dir", "pwd", "whoami", "hostname", "uname", "uptime", "date",
        "cat", "head", "tail", "wc", "grep", "rg", "findstr", "which", "where",
        "df", "du", "free", "ps", "top", "env", "id", "stat", "file",
        "git", "docker", "kubectl",
    })
    _VIEWER_SUBCOMMAND_ALLOWLIST = {
        "git": frozenset({"status", "log", "diff", "branch", "tag", "show", "rev-parse", "remote"}),
        "docker": frozenset({"ps", "images", "logs", "inspect", "stats", "info", "version"}),
        "kubectl": frozenset({"get", "describe", "logs", "version", "cluster-info"}),
    }

    def __init__(self, log_dir: Path | None = None):
        self.log_dir = log_dir or Path.home() / ".neuroshell" / "audit"
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self._current_role = UserRole.ADMIN
        self._user = os.environ.get("USER", os.environ.get("USERNAME", "unknown"))
        self._lock = threading.Lock()
        self._last_hash = self._get_last_hash()

    @staticmethod
    def _canonical_payload(
        prev_hash: str,
        timestamp: str,
        user: str,
        role: str,
        command: str,
        risk_score: int,
        action: str,
        cwd: str,
        duration_ms: float,
        exit_code: int,
    ) -> bytes:
        return json.dumps(
            {
                "prev_hash": prev_hash,
                "timestamp": timestamp,
                "user": user,
                "role": role,
                "command": command,
                "risk_score": risk_score,
                "action": action,
                "cwd": cwd,
                "duration_ms": duration_ms,
                "exit_code": exit_code,
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")

    def _get_last_hash(self) -> str:
        """Retrieve the latest hash from existing logs to maintain chain continuity."""
        log_files = sorted(self.log_dir.glob("audit_*.jsonl"))
        if not log_files:
            return "0" * 64
        try:
            lines = log_files[-1].read_text(encoding="utf-8").strip().splitlines()
            if lines:
                last_entry = json.loads(lines[-1])
                return last_entry.get("entry_hash", "0" * 64)
        except Exception:
            pass
        return "0" * 64

    def set_role(self, role: str):
        if role in (UserRole.ADMIN, UserRole.DEVELOPER, UserRole.VIEWER):
            self._current_role = role

    def check_permission(self, command: str, risk_score: int = 0) -> tuple[bool, str]:
        """Check if current role can execute this command (fail-closed for viewer)."""
        from core.shell_syntax import has_shell_operators

        perms = ROLE_PERMISSIONS.get(self._current_role, set())
        cmd_stripped = (command or "").strip()
        cmd_lower = cmd_stripped.lower()

        if self._current_role == UserRole.VIEWER:
            if not cmd_stripped or has_shell_operators(cmd_stripped):
                return False, "Role 'viewer' cannot execute shell operators or redirections"
            tokens = cmd_stripped.split()
            base = os.path.basename(tokens[0]).lower().removesuffix(".exe")
            if base not in self._VIEWER_READONLY_TOOLS:
                return False, f"Role 'viewer' is restricted to read-only commands ('{base}' not allowed)"
            if base in self._VIEWER_SUBCOMMAND_ALLOWLIST:
                sub = tokens[1].lower() if len(tokens) > 1 else ""
                if sub not in self._VIEWER_SUBCOMMAND_ALLOWLIST[base]:
                    return False, f"Role 'viewer' cannot run '{base} {sub}'"
            if risk_score >= 4:
                return False, f"Role 'viewer' cannot run elevated-risk commands (score {risk_score}/10)"
            return True, "OK"

        if risk_score >= 8 and "sudo" not in perms:
            return False, f"Role '{self._current_role}' cannot run critical-risk commands (score {risk_score}/10)"
        if (
            re.search(r"\b(?:rm\s+-[a-z]*[rf]|del\s+/[sqf]|rmdir\s+/s|format\s+[a-z]:|mkfs\.|drop\s+(?:database|table))\b", cmd_lower)
            and "delete" not in perms
        ):
            return False, f"Role '{self._current_role}' cannot run destructive commands"
        if re.search(r"\b(?:sudo|doas|runas)\b", cmd_lower) and "sudo" not in perms:
            return False, f"Role '{self._current_role}' cannot use elevated privileges"
        if re.search(r"\b(?:shutdown|reboot|poweroff|halt)\b", cmd_lower) and "shutdown" not in perms:
            return False, f"Role '{self._current_role}' cannot shutdown/reboot"
        return True, "OK"

    def log(self, command: str, risk_score: int, action: str, cwd: str = ".",
            duration_ms: float = 0, exit_code: int = 0, hmac_key: bytes | None = None) -> AuditEntry:
        """Log command execution with thread-safe, tamper-evident cryptographic hash chaining."""
        try:
            from intelligence.pii_scrubber import scrub
            safe_command = scrub(command)
        except Exception:
            safe_command = command

        with self._lock:
            ts = datetime.now().isoformat()
            prev = self._last_hash
            payload = self._canonical_payload(
                prev, ts, self._user, self._current_role,
                safe_command, risk_score, action, cwd, duration_ms, exit_code,
            )

            if hmac_key:
                curr_hash = hmac.new(hmac_key, payload, hashlib.sha256).hexdigest()
            else:
                curr_hash = hashlib.sha256(payload).hexdigest()

            entry = AuditEntry(
                timestamp=ts,
                user=self._user, role=self._current_role,
                command=safe_command, risk_score=risk_score,
                action=action, cwd=cwd,
                duration_ms=duration_ms, exit_code=exit_code,
                prev_hash=prev, entry_hash=curr_hash,
            )

            # Append to daily log file before advancing in-memory _last_hash
            log_file = self.log_dir / f"audit_{datetime.now().strftime('%Y-%m-%d')}.jsonl"
            try:
                fd = os.open(
                    str(log_file),
                    os.O_WRONLY | os.O_CREAT | os.O_APPEND,
                    0o600,
                )
                with os.fdopen(fd, "a", encoding="utf-8") as f:
                    f.write(json.dumps(asdict(entry)) + "\n")
                    f.flush()
                self._last_hash = curr_hash
            except Exception as e:
                logger.warning("Audit log write failed: %s", e)
            return entry

    def verify_chain(self, hmac_key: bytes | None = None) -> tuple[bool, int, str]:
        """Verify cryptographic integrity of all chained audit records (including genesis prev_hash)."""
        log_files = sorted(self.log_dir.glob("audit_*.jsonl"))
        if not log_files:
            return True, 0, "No audit logs to verify."

        expected_prev = "0" * 64
        total_count = 0

        for log_file in log_files:
            try:
                for line in log_file.read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        continue
                    item = json.loads(line)
                    curr_prev = item.get("prev_hash", "")

                    if not hmac.compare_digest(str(curr_prev), str(expected_prev)):
                        return False, total_count, f"Hash chain broken at {item.get('timestamp')}: expected {expected_prev[:8]}.. got {curr_prev[:8]}.."

                    payload = self._canonical_payload(
                        curr_prev,
                        item.get("timestamp", ""),
                        item.get("user", ""),
                        item.get("role", ""),
                        item.get("command", ""),
                        item.get("risk_score", 0),
                        item.get("action", ""),
                        item.get("cwd", ""),
                        item.get("duration_ms", 0),
                        item.get("exit_code", 0),
                    )
                    if hmac_key:
                        recomputed = hmac.new(hmac_key, payload, hashlib.sha256).hexdigest()
                    else:
                        recomputed = hashlib.sha256(payload).hexdigest()

                    stored_hash = str(item.get("entry_hash") or "")
                    if not hmac.compare_digest(recomputed, stored_hash):
                        # Legacy pre-canonical format compatibility fallback for existing logs
                        legacy_payload = (
                            f"{curr_prev}:{item.get('timestamp')}:{item.get('user')}:{item.get('role')}:"
                            f"{item.get('command')}:{item.get('risk_score')}:{item.get('action')}:"
                            f"{item.get('cwd')}:{item.get('exit_code', 0)}"
                        ).encode()
                        legacy_hash = (
                            hmac.new(hmac_key, legacy_payload, hashlib.sha256).hexdigest()
                            if hmac_key
                            else hashlib.sha256(legacy_payload).hexdigest()
                        )
                        if not hmac.compare_digest(legacy_hash, stored_hash):
                            return False, total_count, f"Signature mismatch at {item.get('timestamp')}: data was altered."

                    expected_prev = stored_hash
                    total_count += 1
            except Exception as e:
                return False, total_count, f"Audit verification error: {e}"

        return True, total_count, f"Cryptographic integrity verified: {total_count} records valid."

    def export_report(self, days: int = 30) -> str:
        """Export audit report for compliance review."""
        entries = []
        for log_file in sorted(self.log_dir.glob("audit_*.jsonl"))[-days:]:
            try:
                for line in log_file.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        entries.append(json.loads(line))
            except Exception:
                continue

        total = len(entries)
        blocked = sum(1 for e in entries if e.get("action") == "blocked")
        critical = sum(1 for e in entries if e.get("risk_score", 0) >= 8)

        report = [
            "# NeuroShell Audit Report",
            f"Generated: {datetime.now().isoformat()}",
            f"Period: Last {days} days",
            "",
            "## Summary",
            f"- Total commands: {total}",
            f"- Blocked commands: {blocked}",
            f"- Critical risk commands: {critical}",
            f"- Unique users: {len({e.get('user', '') for e in entries})}",
            "",
            "## Recent Critical Actions",
        ]
        for e in entries[-20:]:
            if e.get("risk_score", 0) >= 5:
                report.append(f"  [{e['timestamp']}] {e['user']}({e['role']}) → {e['command'][:60]} [risk:{e['risk_score']}] [{e['action']}]")

        return "\n".join(report)

    def get_stats(self) -> dict:
        return {"role": self._current_role, "user": self._user, "log_dir": str(self.log_dir)}
