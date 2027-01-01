"""Shared execution restrictions for clients of one daemon.

The legacy wire label `cyber` remains a restricted scope profile, not a feature
edition. Keeping it prevents existing clients from silently losing restrictions.
"""
from __future__ import annotations

import os
import posixpath
import re
from pathlib import Path

from core.scope_guard import ScopeGuard


class RemoteSessionState:
    """A console attached to an existing authority, with no local target grants."""
    def __init__(self, shell, endpoint):
        self.shell = shell
        self.endpoint = endpoint

    def _apply(self, state):
        self.shell.edition = state['edition']
        planner = getattr(self.shell, 'plan_mode', None)
        if planner is not None:
            if state['planning'] and not planner.is_active:
                planner.enter_plan_mode()
            elif not state['planning'] and planner.is_active:
                planner.exit_plan_mode()
        return state

    def snapshot(self):
        from core.scope_client import session_request
        return self._apply(session_request(endpoint=self.endpoint))

    def update(self, values):
        from core.scope_client import session_request
        return self._apply(session_request(values, endpoint=self.endpoint))

    def validate(self, kind, value):
        from core.scope_client import check_scope
        return self._apply(check_scope(kind, value, endpoint=self.endpoint))

    def check(self, command):
        return self.validate('command', command)


class SessionState:
    def __init__(self, shell):
        self.shell = shell
        self._revision = 0

    def snapshot(self):
        with ScopeGuard.lock:
            scope = ScopeGuard.snapshot()
            revision = self._revision + scope.pop('revision')
            return {'protocol': 1, 'revision': revision, 'edition': self.shell.edition, 'scope': scope,
                    'planning': getattr(getattr(self.shell, 'plan_mode', None), 'is_active', False) is True}

    def update(self, values):
        if not isinstance(values, dict) or not values or set(values) - {'edition', 'action', 'targets', 'revision', 'planning'}:
            raise ValueError('Unknown or empty session-state fields')
        with ScopeGuard.lock:
            if 'revision' in values and (type(values['revision']) is not int or values['revision'] != self.snapshot()['revision']):
                raise ValueError('Session state changed; refresh before updating')
            if 'planning' in values:
                if set(values) - {'planning', 'revision'} or type(values['planning']) is not bool:
                    raise ValueError('Select planning as a boolean without other changes')
                from intelligence.modes.plan_mode import PlanModeController
                planner = getattr(self.shell, 'plan_mode', None)
                if planner is None:
                    planner = self.shell.plan_mode = PlanModeController()
                if planner.is_active != values['planning']:
                    (planner.enter_plan_mode if values['planning'] else planner.exit_plan_mode)()
                    self._revision += 1
            elif 'edition' in values:
                if 'action' in values or 'targets' in values or values['edition'] not in ('standard', 'cyber'):
                    raise ValueError('Select standard or cyber without a scope action')
                if self.shell.edition != values['edition']:
                    self.shell.edition = values['edition']
                    self._revision += 1
            elif 'action' in values:
                ScopeGuard.update_targets(values['action'], values.get('targets', []))
            elif set(values) != {'revision'}:
                raise ValueError('A scope action or edition is required')
            return self.snapshot()

    def check(self, command, cyber=False):
        with ScopeGuard.lock:
            if type(cyber) is not bool or not isinstance(command, str) or not command.strip() or len(command) > 10000 or '\x00' in command:
                raise ValueError('A valid command is required')
            if self.snapshot()['planning']:
                return {**self.snapshot(), 'allowed': False, 'reason': 'Plan mode is active; execution is disabled'}
            allowed, reason = (ScopeGuard.validate_command(command) if cyber or self.shell.edition == 'cyber'
                               else (True, 'Engagement scope applies in cyber edition'))
            return {**self.snapshot(), 'allowed': allowed, 'reason': reason}

    _SENSITIVE_DIR_PARTS = frozenset({
        ".ssh", ".aws", ".gnupg", ".neuroshell", ".kube", ".docker",
    })
    _SENSITIVE_POSIX_PREFIXES = (
        "/etc/shadow", "/etc/gshadow", "/etc/passwd", "/etc/sudoers",
        "/etc/ssh", "/proc/", "/sys/", "/boot/",
    )
    _SENSITIVE_WIN_RE = re.compile(
        r"^[a-z]:/windows/(?:system32|syswow64|ntds)(?:/|$)",
        re.IGNORECASE,
    )

    def _validate_path_target(self, value: str, *, active_scope: bool) -> tuple[bool, str]:
        """Validate file / local_write targets against sensitive paths and workspace traversal."""
        raw = value.strip()
        if any(ord(c) < 32 for c in raw):
            return False, "Blocked file target containing control characters"

        has_path_syntax = (
            "/" in raw or "\\" in raw or raw.startswith("~")
            or ".." in raw or bool(re.match(r"^[A-Za-z]:", raw))
        )
        expanded = os.path.expanduser(raw) if raw.startswith("~") else raw
        posix_raw = expanded.replace("\\", "/")
        drive_prefix = ""
        rest = posix_raw
        m_drive = re.match(r"^([A-Za-z]:)(/.*)?$", posix_raw)
        if m_drive:
            drive_prefix = m_drive.group(1)
            rest = m_drive.group(2) or "/"
        norm_rest = posixpath.normpath(rest)
        posix_norm = f"{drive_prefix}{norm_rest}" if drive_prefix else norm_rest
        posix_lower = posix_norm.lower()

        raw_parts = [p.lower() for p in re.split(r"[\\/]+", expanded) if p]
        norm_parts = [p.lower() for p in posix_norm.split("/") if p]
        for part in set(raw_parts) | set(norm_parts):
            if part in self._SENSITIVE_DIR_PARTS:
                return False, f"Blocked access to sensitive directory '{part}'"

        for prefix in self._SENSITIVE_POSIX_PREFIXES:
            bare = prefix.rstrip("/")
            if posix_lower == bare or posix_lower.startswith(bare + "/"):
                return False, f"Blocked access to sensitive system path '{posix_norm}'"

        if self._SENSITIVE_WIN_RE.match(posix_lower):
            return False, f"Blocked access to sensitive Windows system directory '{posix_norm}'"

        if not has_path_syntax:
            return True, "Engagement scope applies in cyber edition"

        workspace_root = getattr(self.shell, "workspace_root", None)
        exec_cwd = getattr(getattr(self.shell, "executor", None), "cwd", None)
        allowed_root_raw = workspace_root or (exec_cwd if active_scope else None)

        if not drive_prefix and not posix_raw.startswith("/") and (
            posix_norm == ".." or posix_norm.startswith("../")
        ):
            return False, f"Blocked path traversal escaping workspace root: '{value}'"

        has_dotdot = ".." in raw_parts
        if allowed_root_raw is not None:
            try:
                root_path = Path(allowed_root_raw).resolve(strict=False)
                cand_path = Path(expanded)
                if not cand_path.is_absolute():
                    cand_path = root_path / cand_path
                resolved = cand_path.resolve(strict=False)
                try:
                    resolved.relative_to(root_path)
                except ValueError:
                    return False, f"Blocked path outside authorized workspace root '{root_path}'"
            except (OSError, ValueError):
                return False, "Blocked malformed or unresolvable file path"
        elif has_dotdot:
            try:
                base_dir = Path(exec_cwd or os.getcwd()).resolve(strict=False)
                cand_path = Path(expanded)
                if not cand_path.is_absolute():
                    cand_path = base_dir / cand_path
                resolved = cand_path.resolve(strict=False)
                try:
                    resolved.relative_to(base_dir)
                except ValueError:
                    return False, f"Blocked path traversal escaping current directory '{base_dir}'"
            except (OSError, ValueError):
                return False, "Blocked malformed or unresolvable file path"

        return True, "File path authorized"

    def validate(self, kind, value):
        """Structured targets avoid interpreting URL paths as shell syntax."""
        from urllib.parse import urlsplit
        if kind == 'command':
            return self.check(value)
        if kind not in ('url', 'unconfined', 'local_write', 'file') or not isinstance(value, str) or not value.strip() or len(value) > 10000 or '\x00' in value:
            raise ValueError('A valid scope operation is required')
        with ScopeGuard.lock:
            if self.snapshot()['planning']:
                return {**self.snapshot(), 'allowed': False, 'reason': 'Plan mode is active; execution is disabled'}
            active = self.shell.edition == 'cyber' and ScopeGuard.snapshot()['enabled']
            allowed, reason = True, 'Engagement scope applies in cyber edition'
            if kind == 'url':
                parsed = urlsplit(value)
                if (any(ord(char) < 32 for char in value) or value != value.strip()
                        or parsed.scheme not in ('http', 'https', 'ftp') or not parsed.hostname
                        or parsed.username is not None or parsed.password is not None):
                    raise ValueError('A valid network URL without credentials is required')
                _ = parsed.port  # reject malformed/out-of-range ports
                target = ScopeGuard.normalize_target(parsed.hostname)
                if active:
                    allowed = parsed.scheme in ('http', 'https') and ScopeGuard.is_in_scope(target)
                    reason = ('Target is authorized in scope' if allowed else
                              f'Scope blocked network target: {target}')
            elif kind == 'unconfined' and active:
                allowed, reason = False, f'Scope cannot verify network activity inside {value}; use an explicit scoped operation'
            elif kind in ('local_write', 'file'):
                allowed, reason = self._validate_path_target(value, active_scope=active)
            return {**self.snapshot(), 'allowed': allowed, 'reason': reason}
