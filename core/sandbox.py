# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""
NeuroShell Git Worktree Rollback Workspace
Provides ephemeral git worktrees for filesystem rollback and diff review
without mutating the primary checkout. NOTE: This is a git worktree rollback
mechanism, NOT an OS/kernel security boundary — commands run with the caller's
OS privileges and therefore remain gated by PolicyEngine, SafetyChecker, and
ScopeGuard.
"""

import logging
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

from core.events import neuro_events

_log = logging.getLogger("neuroshell.sandbox")

_GIT_SAFE_PREFIX = ["git", "-c", f"core.hooksPath={os.devnull}"]
_MAX_SANDBOX_OUTPUT_CHARS = 200_000


class GitSandbox:
    """Manages ephemeral git worktrees for reviewable rollback (not an OS sandbox)."""

    def __init__(self, primary_workspace: str):
        self.primary = Path(primary_workspace).resolve()
        self.sandbox_dir: Path | None = None
        self.sandbox_branch: str | None = None

    def is_git_repo(self) -> bool:
        """Check if the primary workspace is a git repository (dir or worktree/submodule .git file)."""
        return (self.primary / ".git").exists()

    def create(self) -> str:
        """Create a new ephemeral git worktree rollback workspace."""
        if not self.is_git_repo():
            raise RuntimeError("Cannot create sandbox: Workspace is not a git repository.")

        uid = str(uuid.uuid4())[:8]
        self.sandbox_branch = f"ns-sandbox-{uid}"

        # Place the sandbox as a sibling to the primary workspace to avoid recursive indexing
        self.sandbox_dir = self.primary.parent / f"{self.primary.name}-sandbox-{uid}"

        _log.info(f"Creating Git Sandbox: {self.sandbox_dir}")
        neuro_events.emit("swarm_update", f"  ↳ [Sandbox Internal] git worktree add {self.sandbox_branch}")
        try:
            subprocess.run(
                [*_GIT_SAFE_PREFIX, "worktree", "add", "-b", self.sandbox_branch, "--", str(self.sandbox_dir)],
                cwd=str(self.primary),
                check=True,
                capture_output=True,
                text=True,
                stdin=subprocess.DEVNULL,
                timeout=60,
            )
            return str(self.sandbox_dir)
        except subprocess.CalledProcessError as e:
            _log.error(f"Sandbox creation failed: {e.stderr}")
            raise RuntimeError(f"Sandbox creation failed: {e.stderr}") from e

    def execute(
        self,
        command: str,
        *,
        confirmed: bool = False,
        timeout: int = 120,
    ) -> subprocess.CompletedProcess:
        """Execute a vetted shell command inside the rollback worktree."""
        if not self.sandbox_dir or not self.sandbox_dir.exists():
            raise RuntimeError("Sandbox environment is not active.")
        if not isinstance(command, str) or not command.strip():
            raise ValueError("Command must be a non-empty string.")

        from config import load_config
        from core.command_policy import CommandPlan, assess_execution
        from core.policy_engine import PolicyEngine, UserRole
        from intelligence.safety import SafetyChecker

        cfg = load_config()
        safety = SafetyChecker(cfg)
        policy = PolicyEngine(UserRole.DEVELOPER)
        shell_name = "cmd" if sys.platform == "win32" else "sh"
        plan = CommandPlan(command.strip(), str(self.sandbox_dir), shell_name, source="sandbox")
        decision = assess_execution(plan, safety, policy)
        if not decision.allowed:
            raise PermissionError(f"Sandbox execution refused ({decision.risk_level}): {decision.reason}")
        if decision.needs_confirmation and not confirmed:
            raise PermissionError(f"Confirmation required before executing in sandbox ({decision.risk_level}): {decision.reason}")

        _log.info("Executing in Sandbox: %s", command)
        cmd_args = ["cmd.exe", "/c", command] if sys.platform == "win32" else ["sh", "-c", command]
        proc = subprocess.run(
            cmd_args,
            cwd=str(self.sandbox_dir),
            shell=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=max(1, min(int(timeout), 600)),
        )
        if proc.stdout and len(proc.stdout) > _MAX_SANDBOX_OUTPUT_CHARS:
            proc.stdout = proc.stdout[:_MAX_SANDBOX_OUTPUT_CHARS]
        if proc.stderr and len(proc.stderr) > _MAX_SANDBOX_OUTPUT_CHARS:
            proc.stderr = proc.stderr[:_MAX_SANDBOX_OUTPUT_CHARS]
        return proc

    def diff(self) -> str:
        """View the diff of what the command changed in the sandbox."""
        if not self.sandbox_dir or not self.sandbox_dir.exists():
            return ""

        try:
            res = subprocess.run(
                [*_GIT_SAFE_PREFIX, "diff"],
                cwd=str(self.sandbox_dir),
                check=True,
                capture_output=True,
                text=True,
                stdin=subprocess.DEVNULL,
                timeout=30,
            )
            return res.stdout
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            return ""

    def apply_to_primary(self) -> bool:
        """Apply sandbox changes back to the primary workspace.

        Returns True only when changes were actually committed and merged
        cleanly. Returns False on commit failure, merge conflict, or any
        git error. "Nothing to commit" is reported as True (no-op success).
        """
        if not self.sandbox_dir or not self.sandbox_branch:
            return False

        _log.info("Committing sandbox changes and merging to primary.")
        neuro_events.emit("swarm_update", "  ↳ [Sandbox Internal] git add . && git commit")
        try:
            # Stage all changes
            subprocess.run(
                [*_GIT_SAFE_PREFIX, "add", "."],
                cwd=str(self.sandbox_dir),
                check=True,
                capture_output=True,
                text=True,
                stdin=subprocess.DEVNULL,
                timeout=60,
            )

            # Commit — do NOT use check=True; "nothing to commit" returns nonzero
            # and is a legitimate no-op we want to detect explicitly.
            res = subprocess.run(
                [*_GIT_SAFE_PREFIX, "commit", "--no-verify", "-m", "NeuroShell: Sandbox applied"],
                cwd=str(self.sandbox_dir),
                capture_output=True,
                text=True,
                stdin=subprocess.DEVNULL,
                timeout=60,
            )

            if res.returncode != 0:
                combined = (res.stdout or "") + (res.stderr or "")
                if "nothing to commit" in combined.lower():
                    _log.info("No changes to apply.")
                    return True
                # Real failure (e.g., signing failure, identity missing)
                _log.error("Sandbox commit failed: %s", combined.strip())
                return False

            # Merge sandbox branch into primary; --no-ff keeps the boundary explicit
            # and forces a real merge commit so failures are visible.
            merge_res = subprocess.run(
                [*_GIT_SAFE_PREFIX, "merge", "--no-ff", "--no-edit", "--", self.sandbox_branch],
                cwd=str(self.primary),
                capture_output=True,
                text=True,
                stdin=subprocess.DEVNULL,
                timeout=60,
            )
            if merge_res.returncode != 0:
                combined = (merge_res.stdout or "") + (merge_res.stderr or "")
                _log.error("Sandbox merge failed: %s", combined.strip())
                # Abort the half-finished merge so the primary checkout is left clean
                subprocess.run(
                    [*_GIT_SAFE_PREFIX, "merge", "--abort"],
                    cwd=str(self.primary),
                    capture_output=True,
                    stdin=subprocess.DEVNULL,
                    timeout=30,
                )
                return False
            return True
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
            _log.error(f"Failed to apply sandbox changes: {getattr(e, 'stderr', None) or e}")
            return False

    def cleanup(self):
        """Destroy the ephemeral git worktree and branch."""
        if not self.sandbox_dir or not self.sandbox_branch:
            return

        _log.info(f"Cleaning up Git Sandbox: {self.sandbox_dir}")
        neuro_events.emit("swarm_update", "  ↳ [Sandbox Internal] Terminating ephemeral worktree...")
        try:
            # Force remove the worktree
            subprocess.run(
                [*_GIT_SAFE_PREFIX, "worktree", "remove", "--force", "--", str(self.sandbox_dir)],
                cwd=str(self.primary),
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=30,
            )
            # Delete the temporary branch
            subprocess.run(
                [*_GIT_SAFE_PREFIX, "branch", "-D", "--", self.sandbox_branch],
                cwd=str(self.primary),
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=30,
            )

            # Failsafe cleanup map
            if self.sandbox_dir.exists():
                shutil.rmtree(self.sandbox_dir, ignore_errors=True)

        except Exception as e:
            _log.error(f"Sandbox cleanup failed: {e}")
        finally:
            self.sandbox_dir = None
            self.sandbox_branch = None
