# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""
NeuroShell Remote Execution with Local Safety (Phase 7, v5.15).

`nsh user@host` runs commands on a remote machine over SSH — but every
intelligence and safety layer executes LOCALLY, before a single byte
leaves this machine:

    input → [local NL translation]* → [local PolicyEngine RBAC]
          → [local 4-layer SafetyChecker] → [local outbound DLP scan]
          → SSH (ControlMaster multiplexed) → remote command
          → [local inbound DLP scrubbing] → [hash-chained audit] → screen

    * translation only when the input doesn't look like a shell command

Why local-first matters:
  • The remote host never sees your natural-language prompts or your
    LLM API keys — only the final vetted command.
  • A compromised remote host cannot weaken safety: BLOCKED commands
    are refused before the SSH process is even spawned.
  • Secrets accidentally echoed by the remote (keys in configs, tokens
    in logs) are scrubbed locally before they reach your terminal or
    scrollback.

Transport: the system `ssh` binary with ControlMaster auto-multiplexing —
the first command pays the handshake, subsequent commands reuse the
connection (~10ms). No paramiko, no new dependencies, and your existing
~/.ssh/config, agents, ProxyJumps, and hardware keys all keep working.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

_remote_log = logging.getLogger("neuroshell.remote_executor")

__all__ = [
    "RemoteTarget",
    "RemoteResult",
    "RemoteExecutor",
    "GateDecision",
]

CONTROL_DIR = Path.home() / ".neuroshell" / "ssh"
CONTROL_PERSIST = "120"          # keep the master connection open (seconds)
CONNECT_TIMEOUT = "10"
DEFAULT_COMMAND_TIMEOUT = 120    # seconds a remote command may run
MAX_OUTPUT_CHARS = 200_000
MAX_OUTPUT_BYTES = MAX_OUTPUT_CHARS * 4  # hard memory ceiling for bounded pipe capture


# ═══════════════════════════════════════════════════════════
# Target parsing
# ═══════════════════════════════════════════════════════════

_TARGET_RE = re.compile(
    r"^(?:(?P<user>[A-Za-z0-9._][A-Za-z0-9._-]*)@)?"
    r"(?P<host>\[[0-9A-Fa-f:]+\]|[A-Za-z0-9._-]+)"
    r"(?::(?P<port>\d{1,5}))?$"
)


@dataclass(frozen=True)
class RemoteTarget:
    """A parsed `user@host:port` remote destination."""
    host: str
    user: str = ""
    port: int = 0

    def __post_init__(self):
        # Dataclass construction is public too: it must not bypass parse() and
        # turn a leading-dash destination into an SSH option (e.g. ProxyCommand).
        valid_host = (isinstance(self.host, str)
                      and (re.fullmatch(r"[A-Za-z0-9._][A-Za-z0-9._-]*", self.host)
                           or re.fullmatch(r"[0-9A-Fa-f]*:[0-9A-Fa-f:]+", self.host)))
        valid_user = isinstance(self.user, str) and (not self.user or re.fullmatch(
            r"[A-Za-z0-9._][A-Za-z0-9._-]*", self.user))
        if not valid_host or not valid_user or type(self.port) is not int or not 0 <= self.port <= 65535:
            raise ValueError("Invalid remote target")

    @classmethod
    def parse(cls, spec: str) -> RemoteTarget:
        spec = (spec or "").strip()
        m = _TARGET_RE.match(spec)
        if not m:
            raise ValueError(
                f"Invalid remote target '{spec}' — expected [user@]host[:port]")
        port = int(m.group("port") or 0)
        if port > 65535:
            raise ValueError(f"Invalid port {port}")
        host = m.group("host")
        if host.startswith("[") and host.endswith("]"):
            host = host[1:-1]  # bracketed IPv6
        return cls(host=host, user=m.group("user") or "", port=port)

    @property
    def label(self) -> str:
        base = f"{self.user}@{self.host}" if self.user else self.host
        return f"{base}:{self.port}" if self.port else base

    def ssh_destination(self) -> str:
        return f"{self.user}@{self.host}" if self.user else self.host


# ═══════════════════════════════════════════════════════════
# Results
# ═══════════════════════════════════════════════════════════

@dataclass
class GateDecision:
    """Outcome of the local pre-flight gate."""
    allowed: bool
    needs_confirmation: bool = False
    risk_level: str = "SAFE"
    reason: str = ""
    outbound_secret: bool = False   # command itself contains a secret


@dataclass
class RemoteResult:
    command: str
    exit_code: int = -1
    stdout: str = ""
    stderr: str = ""
    duration_ms: float = 0.0
    executed: bool = False
    gate: GateDecision = field(default_factory=lambda: GateDecision(allowed=True))
    error: str = ""


# ═══════════════════════════════════════════════════════════
# Remote executor
# ═══════════════════════════════════════════════════════════

class RemoteExecutor:
    """Runs commands on a RemoteTarget through the local safety stack.

    Dependency-injectable for tests and embedding:
      safety   — object with .check(command) → SafetyResult (4-layer shield)
      policy   — object with .evaluate(command) → PolicyDecision (RBAC)
      audit    — object with .record(dict) (hash-chained log); optional
      transport_argv — override the ssh argv prefix (tests inject a local
                       shim like ["bash", "-c"])
    """

    def __init__(self, target: RemoteTarget,
                 safety=None, policy=None, audit=None,
                 transport_argv: list[str] | None = None,
                 command_timeout: int = DEFAULT_COMMAND_TIMEOUT,
                 standalone: bool = False):
        self.target = target
        self._safety = safety
        self._policy = policy
        self._audit = audit
        self._transport_argv = transport_argv
        self.command_timeout = command_timeout
        self.standalone = standalone

    # ── lazy engines (only built when actually used) ──────

    @property
    def safety(self):
        if self._safety is None:
            from config import load_config
            from intelligence.safety import SafetyChecker
            self._safety = SafetyChecker(load_config())
        return self._safety

    @property
    def policy(self):
        if self._policy is None:
            from core.policy_engine import PolicyEngine, UserRole
            role = os.environ.get("NEUROSHELL_REMOTE_ROLE", "developer").lower()
            valid = {r.value for r in UserRole}
            self._policy = PolicyEngine(
                UserRole(role) if role in valid else UserRole.GUEST)
        return self._policy

    @property
    def audit(self):
        if self._audit is None:
            from core.mcp_server import MCPAuditLog
            self._audit = MCPAuditLog(
                Path.home() / ".neuroshell" / "remote_audit.jsonl")
        return self._audit

    # ── local pre-flight gate ──────────────────────────────

    def gate(self, command: str) -> GateDecision:
        """All checks run locally; nothing has touched the network yet."""
        from core.command_policy import CommandPlan, assess_command
        from intelligence.pii_scrubber import contains_secrets

        try:
            decision = assess_command(CommandPlan(command, ".", "ssh", source="remote"),
                                      self.safety, self.policy)
            outbound_secret = contains_secrets(command) if decision.allowed else False
            needs_confirm = decision.needs_confirmation or outbound_secret
            reason = decision.reason
            if outbound_secret and not decision.needs_confirmation:
                reason = "Command appears to contain a secret that would be transmitted to the remote host"
            return GateDecision(
                allowed=decision.allowed,
                needs_confirmation=needs_confirm,
                risk_level=decision.risk_level,
                reason=reason,
                outbound_secret=outbound_secret,
            )
        except Exception:
            # Lazy assessor construction and outbound scanning must fail closed too.
            return GateDecision(allowed=False, risk_level="BLOCKED",
                                reason="Unable to assess remote command safety")

    # ── execution ──────────────────────────────────────────

    def execute(self, command: str, confirmed: bool = False) -> RemoteResult:
        """Gate locally, then run over SSH. `confirmed=True` approves a
        command previously reported as needs_confirmation."""
        if not isinstance(command, str) or type(confirmed) is not bool:
            return RemoteResult(command="", error="invalid command or confirmation")
        command = command.strip()
        res = RemoteResult(command=command)
        if not command:
            res.error = "empty command"
            return res

        gate = self.gate(command)
        res.gate = gate

        if not gate.allowed:
            res.error = f"refused locally ({gate.risk_level}): {gate.reason}"
            self._record({"event": "remote_refused", "target": self.target.label,
                          "command": command, "risk": gate.risk_level,
                          "reason": gate.reason})
            return res

        if (gate.needs_confirmation or gate.outbound_secret) and not confirmed:
            res.error = "confirmation required"
            self._record({"event": "remote_confirmation_required",
                          "target": self.target.label, "command": command,
                          "risk": gate.risk_level,
                          "outbound_secret": gate.outbound_secret})
            return res

        from core.scope_client import require_scope
        try:
            require_scope('unconfined', 'remote shell commands and SSH transports')
        except PermissionError as exc:
            if not self._allow_standalone_scope_fallback(exc):
                res.error = str(exc)
                self._record({'event': 'remote_refused_scope', 'target': self.target.label, 'command': command,
                              'reason': res.error})
                return res
            _remote_log.info(
                "Standalone nsh CLI running without active NeuroShell daemon; "
                "enforcing local PolicyEngine, SafetyChecker, DLP, and audit."
            )
        argv = self._build_argv(command)
        start = time.monotonic()
        try:
            exit_code, raw_out, raw_err, timed_out = self._run_bounded(argv, self.command_timeout)
            if timed_out:
                res.error = f"remote command timed out after {self.command_timeout}s"
            else:
                res.exit_code = exit_code
        except FileNotFoundError:
            res.error = "ssh binary not found on PATH"
            self._record({"event": "remote_error", "target": self.target.label,
                          "command": command, "error": res.error})
            return res
        res.duration_ms = (time.monotonic() - start) * 1000.0
        res.executed = res.error == ""

        # Inbound DLP: bound output before regex scanning, then scrub secrets locally.
        from intelligence.pii_scrubber import scrub
        res.stdout = scrub((raw_out or "")[:MAX_OUTPUT_CHARS])[:MAX_OUTPUT_CHARS]
        res.stderr = scrub((raw_err or "")[:MAX_OUTPUT_CHARS])[:MAX_OUTPUT_CHARS]

        self._record({"event": "remote_executed" + ("_confirmed" if confirmed else ""),
                      "target": self.target.label, "command": command,
                      "risk": gate.risk_level, "exit_code": res.exit_code,
                      "duration_ms": round(res.duration_ms, 1)})
        return res

    @staticmethod
    def _run_bounded(argv: list[str], timeout: int) -> tuple[int, str, str, bool]:
        """Run a subprocess with bounded stdout/stderr memory capture to prevent OOM."""
        proc = subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        out_buf = bytearray()
        err_buf = bytearray()

        def _drain(pipe, target: bytearray) -> None:
            if pipe is None:
                return
            try:
                while True:
                    chunk = pipe.read(65536)
                    if not chunk:
                        break
                    remaining = MAX_OUTPUT_BYTES - len(target)
                    if remaining > 0:
                        target.extend(chunk[:remaining])
            except OSError:
                pass
            finally:
                try:
                    pipe.close()
                except OSError:
                    pass

        t_out = threading.Thread(target=_drain, args=(proc.stdout, out_buf), daemon=True)
        t_err = threading.Thread(target=_drain, args=(proc.stderr, err_buf), daemon=True)
        t_out.start()
        t_err.start()

        timed_out = False
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                proc.kill()
            except OSError:
                pass
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
        finally:
            t_out.join(timeout=2.0)
            t_err.join(timeout=2.0)

        return (
            proc.returncode if proc.returncode is not None else -1,
            bytes(out_buf).decode("utf-8", "replace"),
            bytes(err_buf).decode("utf-8", "replace"),
            timed_out,
        )

    def _allow_standalone_scope_fallback(self, exc: PermissionError) -> bool:
        """Allow standalone `nsh` CLI execution only when no daemon/IPC endpoint or ScopeGuard is active."""
        if not self.standalone:
            return False
        # Never bypass an explicit IPC endpoint configuration.
        if os.environ.get("NEUROSHELL_IPC_ENDPOINT", "").strip():
            return False
        # Never bypass an active daemon authority that explicitly refused the scope check.
        cause = exc.__cause__
        if cause is None or not isinstance(cause, (OSError, TimeoutError, ConnectionError)):
            return False
        # Never bypass an active local ScopeGuard engagement.
        try:
            from core.scope_guard import ScopeGuard
            scope = ScopeGuard.get_scope()
            if getattr(scope, "enabled", False):
                return False
        except Exception:
            return False
        return True

    # ── connection health ──────────────────────────────────

    def check_connection(self) -> tuple[bool, str]:
        """Cheap reachability probe (also warms the ControlMaster)."""
        r = self.execute("true", confirmed=True)
        if r.executed and r.exit_code == 0:
            return True, f"connected to {self.target.label}"
        return False, r.error or r.stderr.strip() or f"exit {r.exit_code}"

    def close(self) -> None:
        """Tear down the multiplexed master connection, if any."""
        if self._transport_argv is not None:
            return
        cmd = [
            "ssh", "-O", "exit",
            "-o", f"ControlPath={self._control_path()}",
        ]
        if self.target.port:
            cmd += ["-p", str(self.target.port)]
        cmd += ["--", self.target.ssh_destination()]
        try:
            subprocess.run(
                cmd,
                stdin=subprocess.DEVNULL,
                capture_output=True, timeout=10,
            )
        except (subprocess.SubprocessError, FileNotFoundError, OSError):
            pass

    # ── internals ──────────────────────────────────────────

    def _control_path(self) -> str:
        CONTROL_DIR.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(CONTROL_DIR, 0o700)
        except OSError:
            pass
        # %C is a short SHA-1 hash of %l%h%p%r: avoids POSIX sun_path limits and Windows ':' restrictions.
        return str(CONTROL_DIR / "%C")

    def _build_argv(self, command: str) -> list[str]:
        if self._transport_argv is not None:
            # Test/embedding shim: run locally, no network.
            return [*self._transport_argv, command]

        argv = [
            "ssh",
            "-o", "ControlMaster=auto",
            "-o", f"ControlPath={self._control_path()}",
            "-o", f"ControlPersist={CONTROL_PERSIST}",
            "-o", f"ConnectTimeout={CONNECT_TIMEOUT}",
            "-o", "BatchMode=yes",       # never hang on a password prompt
            "-o", "StrictHostKeyChecking=accept-new",
            "-o", "ForwardAgent=no",
            "-o", "ClearAllForwardings=yes",
        ]
        if self.target.port:
            argv += ["-p", str(self.target.port)]
        argv.append("--")
        argv.append(self.target.ssh_destination())
        # Remote side gets ONE argument: the exact vetted command string.
        argv.append(command)
        return argv

    def _record(self, event: dict) -> None:
        try:
            from intelligence.pii_scrubber import scrub_dict
            self.audit.record(scrub_dict(event))
        except Exception:
            pass  # audit failure must never break execution


# ═══════════════════════════════════════════════════════════
# CLI — `nsh user@host [-- command…]`
# ═══════════════════════════════════════════════════════════

_ANSI = {
    "reset": "\033[0m", "bold": "\033[1m", "dim": "\033[2m",
    "red": "\033[31m", "green": "\033[32m", "yellow": "\033[33m",
    "cyan": "\033[36m",
}


def _c(color: str, text: str) -> str:
    if not os.isatty(1):
        return text
    return f"{_ANSI.get(color, '')}{text}{_ANSI['reset']}"


_SHELL_STARTERS = {
    "ls", "cd", "cat", "grep", "find", "ps", "top", "df", "du", "free",
    "systemctl", "journalctl", "docker", "kubectl", "git", "tail", "head",
    "echo", "pwd", "whoami", "uname", "uptime", "curl", "wget", "rm", "mv",
    "cp", "mkdir", "touch", "chmod", "chown", "kill", "pkill", "service",
    "apt", "apt-get", "yum", "dnf", "pip", "pip3", "python", "python3",
    "npm", "node", "cargo", "make", "sudo", "tar", "ssh", "scp", "rsync",
}


def _looks_like_shell(text: str) -> bool:
    first = text.split(None, 1)[0] if text.split() else ""
    if first in _SHELL_STARTERS:
        return True
    return bool(re.search(r"[|;&><$/\\]|^\w+=[^ ]", text))


_CACHED_TRANSLATOR = None


def _translate_local(text: str) -> str | None:
    """Local NL → command translation (lazily cached to avoid 2s ONNX reload per prompt)."""
    global _CACHED_TRANSLATOR
    try:
        if _CACHED_TRANSLATOR is None:
            from config import load_config
            from core.context import ContextManager
            from core.history import HistoryStore
            from intelligence.translator import Translator
            from llm.client import LLMClient
            cfg = load_config()
            _CACHED_TRANSLATOR = Translator(LLMClient(cfg), ContextManager(cfg), HistoryStore())
        result = _CACHED_TRANSLATOR.translate(text)
        if result and result.command and result.command.strip() != text.strip():
            return result.command.strip()
    except Exception:
        pass
    return None


def _parse_cli_args(argv: list[str]) -> tuple[str, list[str], bool, int]:
    """Deterministically parse nsh CLI flags without argparse.REMAINDER swallowing flags."""
    import argparse

    parser = argparse.ArgumentParser(
        prog="nsh",
        description="NeuroShell remote execution — safety checks run "
                    "locally, commands run over SSH.",
    )
    parser.add_argument("--yes", "-y", action="store_true",
                        help="Auto-confirm CAUTION/DANGER commands (not BLOCKED)")
    parser.add_argument("--timeout", type=int, default=DEFAULT_COMMAND_TIMEOUT,
                        help="Per-command timeout in seconds")
    parser.add_argument("target", help="[user@]host[:port]")
    parser.add_argument("command", nargs="*",
                        help="One-shot command (omit for interactive REPL).")

    # Parse nsh options before target, and also support nsh options placed immediately
    # after target (e.g. `nsh host --yes ls -la`) while preserving all remote command flags.
    nsh_flags: list[str] = []
    target_tok: str | None = None
    cmd_tokens: list[str] = []
    idx = 0
    n = len(argv)
    while idx < n:
        tok = argv[idx]
        if tok in ("-h", "--help"):
            parser.parse_args([tok])
        if target_tok is None:
            if tok == "--":
                idx += 1
                if idx < n:
                    target_tok = argv[idx]
                    cmd_tokens = list(argv[idx + 1:])
                break
            if tok in ("-y", "--yes"):
                nsh_flags.append(tok)
                idx += 1
                continue
            if tok == "--timeout":
                if idx + 1 >= n:
                    parser.error("argument --timeout: expected one argument")
                nsh_flags.extend([tok, argv[idx + 1]])
                idx += 2
                continue
            if tok.startswith("--timeout="):
                nsh_flags.append(tok)
                idx += 1
                continue
            if tok.startswith("-"):
                parser.error(f"unrecognized arguments: {tok}")
            target_tok = tok
            idx += 1
            # Consume optional nsh-only flags placed right after target, before remote command.
            while idx < n:
                nxt = argv[idx]
                if nxt == "--":
                    idx += 1
                    break
                if nxt in ("-y", "--yes"):
                    nsh_flags.append(nxt)
                    idx += 1
                    continue
                if nxt == "--timeout":
                    if idx + 1 >= n:
                        parser.error("argument --timeout: expected one argument")
                    nsh_flags.extend([nxt, argv[idx + 1]])
                    idx += 2
                    continue
                if nxt.startswith("--timeout="):
                    nsh_flags.append(nxt)
                    idx += 1
                    continue
                break
            cmd_tokens = list(argv[idx:])
            break

    if target_tok is None:
        parser.error("the following arguments are required: target")

    ns = parser.parse_args(nsh_flags + ["--", target_tok])
    if ns.timeout <= 0 or ns.timeout > 86400:
        parser.error("--timeout must be between 1 and 86400 seconds")
    return ns.target, cmd_tokens, ns.yes, ns.timeout


def cli_main(argv: list[str] | None = None) -> int:
    import sys as _sys

    raw_argv = list(_sys.argv[1:] if argv is None else argv)
    try:
        raw_target, cmd_tokens, auto_yes_flag, timeout_s = _parse_cli_args(raw_argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    try:
        target = RemoteTarget.parse(raw_target)
    except ValueError as exc:
        print(_c("red", f"✘ {exc}"), file=_sys.stderr)
        return 2

    ex = RemoteExecutor(target, command_timeout=timeout_s, standalone=True)

    def run_one(cmd: str, auto_yes: bool) -> int:
        r = ex.execute(cmd)
        if r.error == "confirmation required":
            print(_c("yellow", f"⚠ {r.gate.risk_level}: {r.gate.reason}"))
            if r.gate.outbound_secret:
                print(_c("red", "⚠ the command itself contains a secret "
                                "that would be sent to the remote host"))
            if auto_yes:
                ok = True
            else:
                try:
                    ok = input(f"Run on {target.label}? [y/N]: ").strip().lower() == "y"
                except (EOFError, KeyboardInterrupt):
                    ok = False
            if not ok:
                print(_c("dim", "aborted — nothing was sent"))
                return 130
            r = ex.execute(cmd, confirmed=True)
        if r.error and not r.executed:
            print(_c("red", f"✘ {r.error}"), file=_sys.stderr)
            return 1
        if r.stdout:
            _sys.stdout.write(r.stdout)
        if r.stderr:
            _sys.stderr.write(r.stderr)
        return r.exit_code if r.exit_code >= 0 else 1

    try:
        # One-shot mode
        if cmd_tokens:
            cmd = " ".join(cmd_tokens)
            return run_one(cmd, auto_yes_flag)

        # Interactive REPL
        ok, msg = ex.check_connection()
        if not ok:
            print(_c("red", f"✘ cannot reach {target.label}: {msg}"), file=_sys.stderr)
            return 1
        print(_c("green", f"⌬ NeuroShell remote → {target.label}"))
        print(_c("dim", "  safety, translation & DLP run locally · "
                        "'exit' to quit"))
        rc = 0
        while True:
            try:
                line = input(_c("cyan", f"{target.label} ❯ ")).strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not line:
                continue
            if line in ("exit", "quit", "q"):
                break
            if not _looks_like_shell(line):
                translated = _translate_local(line)
                if translated:
                    print(_c("dim", f"  ⌬ {line!r} → {translated}"))
                    line = translated
            rc = run_one(line, auto_yes_flag)
        return rc
    finally:
        ex.close()


if __name__ == "__main__":
    raise SystemExit(cli_main())
