# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""
NeuroShell MCP Server Mode (Phase 6, v5.14).

Exposes NeuroShell as a Model Context Protocol (MCP) tool provider over
stdio, so MCP clients — Claude Desktop, Cursor, agent frameworks — execute
shell commands THROUGH NeuroShell's safety stack instead of raw shell:

    client → MCP stdio → [PolicyEngine RBAC] → [4-layer SafetyChecker]
           → [two-phase confirmation] → ShellExecutor
           → [PII/DLP scrubbing] → [hash-chained audit log] → client

Tools exposed:
    neuroshell_execute       run a command through the full safety pipeline
    neuroshell_translate     natural language → shell command (+ risk grade)
    neuroshell_explain       explain what a command does before running it
    neuroshell_safety_check  grade a command without executing anything

Design notes:
  • Zero new dependencies: MCP's stdio transport is newline-delimited
    JSON-RPC 2.0, which this module implements directly (the repo already
    ships a JSON-RPC 2.0 dispatcher for the native host IPC).
  • Two-phase confirmation: DANGER-level commands are refused with a
    structured ticket; the client must re-call with confirm=true and that ticket. BLOCKED
    commands can never be confirmed — there is no override parameter.
  • Per-client policy scope via environment (set in the MCP client's
    server config): NEUROSHELL_MCP_ROLE=guest|contractor|developer|
    devops|admin and NEUROSHELL_MCP_READONLY=1 (disables execute).
  • Every decision — allowed, refused, confirmed — lands in a
    hash-chained JSONL audit log (~/.neuroshell/mcp_audit.jsonl), so a
    tampered entry breaks the chain from that point forward.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sys
import threading
import time
from pathlib import Path

from core.command_policy import ApprovalStore, CommandPlan, assess_execution
from core.mcp_transport import MAX_FRAME_BYTES, InvalidFrame, decode_frame

_mcp_log = logging.getLogger("neuroshell.mcp")

PROTOCOL_VERSION = "2025-06-18"
SERVER_NAME = "neuroshell"
MAX_OUTPUT_CHARS = 100_000          # per-stream cap sent back to the client
DEFAULT_TIMEOUT_S = 60
MAX_TIMEOUT_S = 300

_VALID_ROLES = {"admin", "devops", "developer", "contractor", "guest"}


# ═══════════════════════════════════════════════════════════
# Lazy engine container — build only what a tool call needs
# ═══════════════════════════════════════════════════════════

class _Engine:
    """Lazily constructs NeuroShell subsystems on first use so `tools/list`
    responds in milliseconds and an LLM misconfiguration cannot prevent the
    safety-checked `execute` path from working."""

    def __init__(self):
        self._config = None
        self._executor = None
        self._safety = None
        self._context = None
        self._history = None
        self._llm = None
        self._translator = None
        self._explainer = None
        self._policy = None

    def close(self):
        """Release only initialized resources, never warm models during teardown."""
        for name, method in (("_executor", "cancel"), ("_history", "close"), ("_llm", "close")):
            resource = getattr(self, name)
            setattr(self, name, None)
            if resource is not None:
                try:
                    getattr(resource, method)()
                except Exception:
                    print("MCP resource cleanup failed", file=sys.stderr)
        self._translator = self._explainer = None

    @property
    def config(self):
        if self._config is None:
            from config import load_config
            self._config = load_config()
        return self._config

    @property
    def executor(self):
        if self._executor is None:
            from core.executor import ShellExecutor
            self._executor = ShellExecutor(self.config)
        return self._executor

    @property
    def safety(self):
        if self._safety is None:
            from intelligence.safety import SafetyChecker
            self._safety = SafetyChecker(self.config)  # no LLM: layers 1-3 are local
        return self._safety

    @property
    def context(self):
        if self._context is None:
            from core.context import ContextManager
            self._context = ContextManager(self.config)
        return self._context

    @property
    def history(self):
        if self._history is None:
            from core.history import HistoryStore
            self._history = HistoryStore()
        return self._history

    @property
    def llm(self):
        if self._llm is None:
            from llm.client import LLMClient
            self._llm = LLMClient(self.config)
        return self._llm

    @property
    def translator(self):
        if self._translator is None:
            from intelligence.translator import Translator
            self._translator = Translator(self.llm, self.context, self.history)
        return self._translator

    @property
    def explainer(self):
        if self._explainer is None:
            from intelligence.explainer import Explainer
            try:
                self._explainer = Explainer(self.llm, self.context)
            except Exception:
                self._explainer = Explainer(None, None)  # offline DB + man pages
        return self._explainer

    @property
    def policy(self):
        if self._policy is None:
            from core.policy_engine import PolicyEngine, UserRole
            role_name = os.environ.get("NEUROSHELL_MCP_ROLE", "developer").lower()
            if role_name not in _VALID_ROLES:
                role_name = "guest"  # unknown role → least privilege
            self._policy = PolicyEngine(UserRole(role_name))
        return self._policy


# ═══════════════════════════════════════════════════════════
# Hash-chained audit log
# ═══════════════════════════════════════════════════════════

class MCPAuditLog:
    """Append-only JSONL log where each entry embeds the SHA-256 of the
    previous entry — editing any line breaks verification of every line
    after it."""

    _LOCK_RETRIES = 25
    _LOCK_BACKOFF_S = 0.02

    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        self._prev_hash, self._last_size = self._load_tail_state()

    def _load_tail_state(self) -> tuple[str, int]:
        try:
            st = os.stat(self.path)
            size = st.st_size
            if size == 0:
                return "", 0
            with open(self.path, "rb") as f:
                last = b""
                for line in f:
                    if line.strip():
                        last = line
                if last:
                    return json.loads(last).get("entry_hash", ""), size
                return "", size
        except FileNotFoundError:
            return "", 0
        except (OSError, ValueError):
            return "", -1

    def _load_tail_hash(self) -> str:
        tail_hash, _ = self._load_tail_state()
        return tail_hash

    @classmethod
    def _lock_file(cls, fh) -> None:
        last_exc: OSError | None = None
        for attempt in range(cls._LOCK_RETRIES):
            try:
                if sys.platform == "win32":
                    import msvcrt
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                return
            except OSError as exc:
                last_exc = exc
                time.sleep(cls._LOCK_BACKOFF_S * min(attempt + 1, 5))
        raise OSError(f"Failed to acquire audit log file lock after {cls._LOCK_RETRIES} retries: {last_exc}") from last_exc

    @staticmethod
    def _unlock_file(fh) -> None:
        try:
            if sys.platform == "win32":
                import msvcrt
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass

    def record(self, event: dict) -> str:
        try:
            from intelligence.pii_scrubber import scrub_dict
            entry = scrub_dict(dict(event))
        except Exception:
            entry = dict(event)
        entry["ts"] = round(time.time(), 3)

        with self._lock:
            lock_path = self.path.with_suffix(self.path.suffix + ".lock")
            lock_fh = None
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                lock_fh = open(lock_path, "a+b")
                self._lock_file(lock_fh)

                # Refresh tail hash under cross-process lock; handle rotation/truncation/growth.
                tail_hash, size = self._load_tail_state()
                if size == 0:
                    self._prev_hash = ""
                    self._last_size = 0
                elif size < 0:
                    _mcp_log.error("Audit log %s is unreadable or corrupted; refusing to append.", self.path)
                    return self._prev_hash
                elif size != self._last_size or not self._prev_hash:
                    self._prev_hash = tail_hash
                    self._last_size = size

                entry["prev_hash"] = self._prev_hash
                digest = hashlib.sha256(
                    (self._prev_hash + json.dumps(entry, sort_keys=True)).encode("utf-8")
                ).hexdigest()
                entry["entry_hash"] = digest

                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(entry, sort_keys=True) + "\n")
                    f.flush()
                    try:
                        self._last_size = os.fstat(f.fileno()).st_size
                    except OSError:
                        self._last_size = -1
                # Advance chain state ONLY after the record is durably written.
                self._prev_hash = digest
                return digest
            except OSError as exc:
                _mcp_log.error("Audit log write failed for %s: %s", self.path, exc)
                return self._prev_hash
            finally:
                if lock_fh is not None:
                    self._unlock_file(lock_fh)
                    try:
                        lock_fh.close()
                    except OSError:
                        pass

    def verify(self) -> tuple[bool, int]:
        """Return (chain_intact, entries_checked)."""
        prev = ""
        count = 0
        try:
            with open(self.path, encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    entry = json.loads(line)
                    claimed = entry.pop("entry_hash", "")
                    if entry.get("prev_hash", "") != prev:
                        return False, count
                    digest = hashlib.sha256(
                        (prev + json.dumps(entry, sort_keys=True)).encode("utf-8")
                    ).hexdigest()
                    if digest != claimed:
                        return False, count
                    prev = claimed
                    count += 1
        except FileNotFoundError:
            return True, 0
        except (OSError, ValueError):
            return False, count
        return True, count


# ═══════════════════════════════════════════════════════════
# Tool schemas (MCP tools/list payload)
# ═══════════════════════════════════════════════════════════

TOOL_DEFINITIONS: list[dict] = [
    {
        "name": "neuroshell_execute",
        "description": (
            "Execute a shell command through NeuroShell's full safety pipeline: "
            "role-based policy, 4-layer safety analysis, DLP secret scrubbing of "
            "output, and a tamper-evident audit log. Commands graded DANGER are "
            "refused until re-called with confirm=true; BLOCKED commands are "
            "never executed."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Shell command to run."},
                "cwd": {"type": "string", "description": "Working directory (optional)."},
                "timeout": {
                    "type": "integer",
                    "description": f"Seconds before the command is killed (default {DEFAULT_TIMEOUT_S}, max {MAX_TIMEOUT_S}).",
                },
                "confirm": {
                    "type": "boolean",
                    "description": "Set true with approval_ticket to approve the exact previewed command and cwd.",
                },
                "approval_ticket": {
                    "type": "string",
                    "description": "One-use ticket returned by the confirmation preview; expires after 120 seconds.",
                },
            },
            "required": ["command"],
        },
    },
    {
        "name": "neuroshell_translate",
        "description": (
            "Translate a natural-language request into a shell command with a "
            "safety grade. Nothing is executed — pass the result to "
            "neuroshell_execute to run it."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Natural-language request."},
                "cwd": {"type": "string", "description": "Working directory context (optional)."},
            },
            "required": ["query"],
        },
    },
    {
        "name": "neuroshell_explain",
        "description": (
            "Explain what a shell command does (summary, flag breakdown, risks) "
            "using offline knowledge, man pages, and the configured LLM. Nothing "
            "is executed."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Command to explain."},
            },
            "required": ["command"],
        },
    },
    {
        "name": "neuroshell_safety_check",
        "description": (
            "Grade a command's risk (SAFE / CAUTION / DANGER / BLOCKED) with "
            "reasons and estimated blast scope, without executing anything."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Command to grade."},
            },
            "required": ["command"],
        },
    },
]


# ═══════════════════════════════════════════════════════════
# MCP server
# ═══════════════════════════════════════════════════════════

class MCPServer:
    """Model Context Protocol server over newline-delimited JSON-RPC 2.0."""

    def __init__(self, engine: _Engine | None = None,
                 audit_path: Path | None = None,
                 read_only: bool | None = None):
        self._owns_engine = engine is None
        self.engine = engine if engine is not None else _Engine()
        self.audit = MCPAuditLog(
            audit_path or Path.home() / ".neuroshell" / "mcp_audit.jsonl"
        )
        if read_only is None:
            read_only = os.environ.get("NEUROSHELL_MCP_READONLY", "") not in ("", "0")
        self.read_only = read_only
        self._initialized = False
        self._initialize_seen = False
        self._in_stdio_session = False
        self._require_initialized = False
        self.approvals = ApprovalStore()

    # ── transport ──────────────────────────────────────────

    def serve_stdio(self) -> None:
        """Bound memory per frame; oversized input ends this transport session."""
        original_stdout = sys.stdout
        self._proto_out = original_stdout
        sys.stdout = sys.stderr
        self.approvals = ApprovalStore()
        self._initialized = False
        self._initialize_seen = False
        self._in_stdio_session = True
        try:
            stdin = sys.stdin.buffer
            while True:
                line = stdin.readline(MAX_FRAME_BYTES + 1)
                if not line:
                    break
                if len(line) > MAX_FRAME_BYTES:
                    self._send(self._rpc_error(-32600, "Request frame exceeds limit"))
                    break  # Do not drain attacker-controlled input indefinitely.
                if not line.endswith(b"\n"):
                    self._send(self._rpc_error(-32700, "Incomplete request frame"))
                    break
                if not line.strip():
                    continue
                try:
                    msg = decode_frame(line)
                except InvalidFrame:
                    self._send(self._rpc_error(-32700, "Invalid JSON request frame"))
                    continue
                reply = self.handle_message(msg)
                if reply is not None:
                    self._send(reply)
        except (OSError, KeyboardInterrupt):
            pass  # EOF, disconnect and Ctrl+C revoke this session's authority.
        finally:
            self.approvals = ApprovalStore()
            self._initialized = False
            self._initialize_seen = False
            self._in_stdio_session = False
            try:
                if self._owns_engine:
                    self.engine.close()
            finally:
                sys.stdout = original_stdout
                self._proto_out = None

    @staticmethod
    def _rpc_error(code: int, message: str) -> dict:
        return {"jsonrpc": "2.0", "id": None, "error": {"code": code, "message": message}}

    _proto_out = None

    def _send(self, obj: dict) -> None:
        payload = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
        target = self._proto_out if self._proto_out is not None else sys.stdout
        out_buf = getattr(target, "buffer", None)
        if out_buf is not None:
            out_buf.write(payload)
            out_buf.flush()
        else:
            target.write(json.dumps(obj, ensure_ascii=False) + "\n")
            target.flush()

    # ── JSON-RPC dispatch ──────────────────────────────────

    def handle_message(self, msg: object) -> dict | None:
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
            return {"jsonrpc": "2.0", "id": None,
                    "error": {"code": -32600, "message": "Invalid Request"}}

        method = msg.get("method")
        msg_id = msg.get("id")
        if msg_id is not None and type(msg_id) not in (str, int):
            return self._rpc_error(-32600, "Invalid request ID")
        # Notifications never invoke tools or create approval tickets.
        if "id" not in msg:
            if method == "notifications/initialized":
                if self._initialize_seen or not self._in_stdio_session:
                    self._initialized = True
            return None
        raw_params = msg.get("params")
        if raw_params is not None and not isinstance(raw_params, dict):
            return {"jsonrpc": "2.0", "id": msg_id,
                    "error": {"code": -32602, "message": "Invalid params: object expected"}}
        params = raw_params or {}

        if not isinstance(method, str):
            return {"jsonrpc": "2.0", "id": msg_id,
                    "error": {"code": -32600, "message": "Missing method"}}

        try:
            if method == "initialize":
                self._initialize_seen = True
                result = self._on_initialize(params)
            elif method.startswith("notifications/"):
                return None
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOL_DEFINITIONS}
            elif method == "tools/call":
                if (self._in_stdio_session or self._require_initialized) and not self._initialized:
                    return {
                        "jsonrpc": "2.0",
                        "id": msg_id,
                        "error": {
                            "code": -32002,
                            "message": "Server not initialized; send initialize and notifications/initialized before tools/call",
                        },
                    }
                result = self._on_tools_call(params)
            elif method == "prompts/list":
                result = {"prompts": []}
            elif method == "resources/list":
                result = {"resources": []}
            else:
                return {"jsonrpc": "2.0", "id": msg_id,
                        "error": {"code": -32601, "message": f"Method not found: {method}"}}
        except Exception as exc:  # noqa: BLE001 — protocol boundary
            return {"jsonrpc": "2.0", "id": msg_id,
                    "error": {"code": -32603, "message": f"Internal error: {exc}"}}

        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def _on_initialize(self, params: dict) -> dict:
        from __version__ import __version__
        return {
            "protocolVersion": params.get("protocolVersion") or PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": __version__},
            "instructions": (
                "NeuroShell executes commands through a 4-layer safety shield. "
                "Use neuroshell_translate for natural language, "
                "neuroshell_safety_check to pre-grade risk, and "
                "neuroshell_execute to run. DANGER commands need confirm=true and the preview's approval_ticket; "
                "BLOCKED commands cannot be run at all."
            ),
        }

    # ── tools/call ─────────────────────────────────────────

    def _on_tools_call(self, params: dict) -> dict:
        name = params.get("name", "")
        args = params.get("arguments", {})
        if not isinstance(args, dict):
            return self._tool_error("Tool arguments must be an object.")

        if name == "neuroshell_execute":
            return self._tool_execute(args)
        if name == "neuroshell_translate":
            return self._tool_translate(args)
        if name == "neuroshell_explain":
            return self._tool_explain(args)
        if name == "neuroshell_safety_check":
            return self._tool_safety_check(args)
        return self._tool_error(f"Unknown tool: {name}")

    @staticmethod
    def _tool_result(payload: dict, is_error: bool = False) -> dict:
        return {
            "content": [{"type": "text",
                         "text": json.dumps(payload, ensure_ascii=False, indent=2)}],
            "isError": is_error,
        }

    @classmethod
    def _tool_error(cls, message: str, **extra) -> dict:
        payload = {"error": message}
        payload.update(extra)
        return cls._tool_result(payload, is_error=True)

    @staticmethod
    def _validate_cwd_path(path: str, *, require_write: bool = True) -> tuple[bool, str]:
        """Validate a directory against protected segments and NEUROSHELL_MCP_WORKSPACE confinement."""
        if not isinstance(path, str) or not path or not os.path.isdir(path):
            return False, "'cwd' must name an existing directory."
        resolved = Path(path).resolve()
        from intelligence.mcp.policy_limits import PolicyLimits
        if PolicyLimits._contains_protected_segment(resolved):
            return False, "'cwd' targets a protected directory (.git/.env/.ssh/.aws)."
        extra_protected = {".gnupg", ".kube", ".neuroshell"}
        if any(part.lower() in extra_protected for part in resolved.parts):
            return False, "'cwd' targets a protected directory (.gnupg/.kube/.neuroshell)."
        ws_env = os.environ.get("NEUROSHELL_MCP_WORKSPACE", "").strip()
        if ws_env:
            ws_root = Path(ws_env).resolve()
            if not resolved.is_relative_to(ws_root):
                return False, f"'cwd' rejected by MCP workspace policy: outside workspace {ws_root}."
            ok_cwd, cwd_reason = PolicyLimits(str(ws_root)).validate_path(
                str(resolved), require_write_access=require_write
            )
            if not ok_cwd:
                return False, f"'cwd' rejected by MCP workspace policy: {cwd_reason}"
        return True, str(resolved)

    # ── neuroshell_execute ─────────────────────────────────

    def _tool_execute(self, args: dict) -> dict:
        command = args.get("command", "")
        if not isinstance(command, str) or not command.strip():
            return self._tool_error("'command' must be a non-empty string.")
        command = command.strip()
        if type(args.get("confirm", False)) is not bool:
            return self._tool_error("'confirm' must be a JSON boolean.")
        confirm = args.get("confirm", False)
        cwd = args.get("cwd")
        if cwd is not None:
            ok_cwd, cwd_info = self._validate_cwd_path(cwd, require_write=True)
            if not ok_cwd:
                return self._tool_error(cwd_info)
        timeout = args.get("timeout", DEFAULT_TIMEOUT_S)
        if type(timeout) is not int or timeout <= 0:
            timeout = DEFAULT_TIMEOUT_S
        timeout = min(timeout, MAX_TIMEOUT_S)

        if self.read_only:
            self.audit.record({"tool": "execute", "command": command,
                               "decision": "refused_readonly"})
            return self._tool_error(
                "This MCP server is running in read-only mode "
                "(NEUROSHELL_MCP_READONLY=1). Execution is disabled; "
                "translate/explain/safety_check remain available."
            )

        # Layer A: corporate policy (RBAC)
        decision = self.engine.policy.evaluate(command)
        if not decision.allowed:
            self.audit.record({"tool": "execute", "command": command,
                               "decision": "refused_policy",
                               "rule": decision.matched_rule})
            return self._tool_error(
                f"Refused by corporate policy: {decision.reason}",
                matched_rule=decision.matched_rule,
            )

        # Layer B: 4-layer safety shield (evaluate once and reuse in assess_execution to prevent duplicate audit rows)
        safety = self.engine.safety.check(command)
        risk = safety.risk_level.value
        if safety.should_block:
            self.audit.record({"tool": "execute", "command": command,
                               "decision": "refused_blocked", "risk": risk,
                               "reason": safety.reason})
            return self._tool_error(
                f"BLOCKED by NeuroShell safety shield: {safety.reason} "
                "This command cannot be executed through this server and "
                "there is no override.",
                risk_level=risk,
            )

        # Enforce confinement on the effective working directory (explicit or persistent executor.cwd).
        effective_cwd = os.path.abspath(cwd) if cwd else self.engine.executor.cwd
        if cwd is None:
            ok_effective, effective_info = self._validate_cwd_path(effective_cwd, require_write=True)
            if not ok_effective:
                ws_env = os.environ.get("NEUROSHELL_MCP_WORKSPACE", "").strip()
                if ws_env and os.path.isdir(ws_env):
                    safe_ws = str(Path(ws_env).resolve())
                    ok_ws, _ = self._validate_cwd_path(safe_ws, require_write=True)
                    if ok_ws:
                        self.engine.executor._cwd = safe_ws
                        effective_cwd = safe_ws
                    else:
                        return self._tool_error(effective_info)
                else:
                    return self._tool_error(effective_info)

        needs_confirm = (safety.needs_confirmation
                         or risk in ("DANGER",)
                         or decision.requires_confirmation)
        plan = CommandPlan(command, effective_cwd,
                           self.engine.config.default_shell, source='mcp')

        class _CachedSafety:
            @staticmethod
            def check(_cmd: str):
                return safety

        class _CachedPolicy:
            @staticmethod
            def evaluate(_cmd: str):
                return decision

        execution = assess_execution(plan, _CachedSafety(), _CachedPolicy())
        if not execution.allowed:
            self.audit.record({'tool': 'execute', 'command': command, 'decision': 'refused_scope_or_safety',
                               'reason': execution.reason})
            return self._tool_error(execution.reason, risk_level=execution.risk_level)
        needs_confirm = needs_confirm or execution.needs_confirmation
        if confirm:
            ticket = args.get('approval_ticket')
            approved = self.approvals.consume(ticket, plan.cwd, plan.shell) if isinstance(ticket, str) else None
            if approved != plan:
                self.audit.record({'tool': 'execute', 'command': command, 'decision': 'refused_approval'})
                return self._tool_error('Missing, expired, reused, or mismatched approval_ticket; request a new preview.')
        if needs_confirm and not confirm:
            self.audit.record({"tool": "execute", "command": command,
                               "decision": "confirmation_required", "risk": risk,
                               "reason": safety.reason})
            return self._tool_error(
                "Confirmation required before executing this command. "
                "Review the risk details, then re-call neuroshell_execute "
                "with the same command, cwd, confirm=true and approval_ticket if the user approves.",
                approval_ticket=self.approvals.issue(plan),
                expires_in=self.approvals.ttl,
                risk_level=risk,
                reason=safety.reason,
                affected_scope=safety.affected.summary,
                reversible=safety.is_reversible,
            )

        # Execute through the shared executor (injection guard, timeout,
        # background detection all live there).
        executor = self.engine.executor
        prev_cwd = executor.cwd
        if cwd is not None and (not isinstance(cwd, str) or not cwd):
            return self._tool_error("'cwd' must be a non-empty directory path.")
        if isinstance(cwd, str) and cwd:
            if os.path.isdir(cwd):
                from core.executor import ShellExecutor
                executor = ShellExecutor(self.engine.config)
                executor._cwd = os.path.abspath(cwd)
            else:
                return self._tool_error(f"cwd does not exist: {cwd}")

        try:
            result = executor.execute(command, timeout=timeout, allow_background=False, stdin_data="")
        finally:
            if executor is not self.engine.executor:
                executor.shutdown()

        # Re-verify persistent executor.cwd after execution so `cd` cannot escape confinement.
        if executor is self.engine.executor:
            post_cwd = executor.cwd
            ok_post, post_reason = self._validate_cwd_path(post_cwd, require_write=True)
            if not ok_post:
                executor._cwd = prev_cwd
                self.audit.record({
                    "tool": "execute",
                    "command": command,
                    "decision": "reverted_cwd_escape",
                    "risk": risk,
                    "attempted_cwd": post_cwd,
                })
                return self._tool_error(
                    f"Working directory change rejected and reverted: {post_reason}",
                    cwd=prev_cwd,
                )

        # Layer C: DLP — bound output before regex scanning, then scrub secrets.
        from intelligence.pii_scrubber import scrub
        stdout = scrub((result.stdout or "")[:MAX_OUTPUT_CHARS])[:MAX_OUTPUT_CHARS]
        stderr = scrub((result.stderr or "")[:MAX_OUTPUT_CHARS])[:MAX_OUTPUT_CHARS]

        # History (best-effort) + audit
        try:
            from core.history import CommandRecord
            self.engine.history.add_command(CommandRecord(
                command=command,
                exit_code=result.exit_code,
                stdout_preview=stdout[:500],
                stderr_preview=stderr[:500],
                cwd=result.cwd,
                shell=result.shell,
                duration_ms=result.duration_ms,
                timestamp=time.time(),
                source="mcp",
            ))
        except Exception:
            pass
        self.audit.record({"tool": "execute", "command": command,
                           "decision": "executed" + ("_confirmed" if confirm else ""),
                           "risk": risk, "exit_code": result.exit_code})

        return self._tool_result({
            "command": command,
            "exit_code": result.exit_code,
            "stdout": stdout,
            "stderr": stderr,
            "duration_ms": round(result.duration_ms, 1),
            "cwd": result.cwd,
            "risk_level": risk,
        }, is_error=False)

    # ── neuroshell_translate ───────────────────────────────

    def _tool_translate(self, args: dict) -> dict:
        query = args.get("query", "")
        if not isinstance(query, str) or not query.strip():
            return self._tool_error("'query' must be a non-empty string.")
        try:
            translator = self.engine.translator
            cwd = args.get("cwd")
            if cwd is not None:
                ok_cwd, cwd_info = self._validate_cwd_path(cwd, require_write=False)
                if not ok_cwd:
                    return self._tool_error(cwd_info)
                translator = translator.for_directory(cwd_info)
            translation = translator.translate(query.strip())
        except Exception as exc:  # noqa: BLE001 — LLM/provider failures
            return self._tool_error(f"Translation failed: {exc}")
        if not translation or not translation.command or translation.needs_disambiguation:
            return self._tool_error(
                "Could not translate this request into a shell command.")

        safety = self.engine.safety.check(translation.command)
        self.audit.record({"tool": "translate", "query": query.strip(),
                           "command": translation.command,
                           "risk": safety.risk_level.value})
        return self._tool_result({
            "command": translation.command,
            "explanation": translation.explanation,
            "confidence": translation.confidence,
            "risk_level": safety.risk_level.value,
            "risk_reason": safety.reason,
            "next_step": "Pass 'command' to neuroshell_execute to run it.",
        })

    # ── neuroshell_explain ─────────────────────────────────

    def _tool_explain(self, args: dict) -> dict:
        command = args.get("command", "")
        if not isinstance(command, str) or not command.strip():
            return self._tool_error("'command' must be a non-empty string.")
        try:
            explained = self.engine.explainer.explain(command.strip())
        except Exception as exc:  # noqa: BLE001
            return self._tool_error(f"Explanation failed: {exc}")
        self.audit.record({"tool": "explain", "command": command.strip()})
        return self._tool_result({
            "command": command.strip(),
            "summary": getattr(explained, "summary", ""),
            "breakdown": getattr(explained, "breakdown", []),
            "risks": getattr(explained, "risks", []),
            "source": getattr(explained, "source", ""),
        })

    # ── neuroshell_safety_check ────────────────────────────

    def _tool_safety_check(self, args: dict) -> dict:
        command = args.get("command", "")
        if not isinstance(command, str) or not command.strip():
            return self._tool_error("'command' must be a non-empty string.")
        safety = self.engine.safety.check(command.strip())
        self.audit.record({"tool": "safety_check", "command": command.strip(),
                           "risk": safety.risk_level.value})
        return self._tool_result({
            "command": command.strip(),
            "risk_level": safety.risk_level.value,
            "reason": safety.reason,
            "needs_confirmation": safety.needs_confirmation,
            "blocked": safety.should_block,
            "reversible": safety.is_reversible,
            "affected_scope": safety.affected.summary,
            "suggestions": safety.suggestions,
        })


def main() -> None:
    """Entry point: `neuroshell-mcp` / `python -m core.mcp_server`."""
    # stdout is the protocol channel — anything the engine prints would
    # corrupt framing, so demote accidental prints to stderr.
    server = MCPServer()
    server.serve_stdio()


if __name__ == "__main__":
    main()
