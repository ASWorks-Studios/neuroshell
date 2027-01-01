# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Ultra-fast zero-subprocess workspace context snapshot for Tier-2 SLM."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

_STACK_MARKERS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("pyproject.toml", "requirements.txt", "setup.py"), "python"),
    (("package.json",), "node"),
    (("Cargo.toml",), "rust"),
    (("go.mod",), "go"),
    (("CMakeLists.txt",), "cpp"),
    (("Dockerfile", "docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"), "docker"),
)

_SKIP_NAMES = frozenset({".git", "node_modules", "__pycache__", ".venv", "venv", ".pytest_cache", ".mypy_cache"})
_SECRET_SUBSTRINGS = (".env", ".key", ".pem", ".pfx", ".p12", "secret", "token", "credential", ".master.key")
_OWNER_REPO_RE = re.compile(r"\b([A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100})\b")
_GH_USER_LINE_RE = re.compile(r"^\s*user:\s*([A-Za-z0-9-]+)\s*$", re.M)
_SSH_HOST_RE = re.compile(r"^\s*Host\s+(.+)$", re.I | re.M)
_GIT_REMOTE_REPO_RE = re.compile(r"github\.com[:/]([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?(?:\s|$)")


def extract_screen_entities(recent_output: str, max_items: int = 24) -> list[str]:
    """Extract deduplicated non-secret owner/repo slugs from terminal screen output."""
    if not recent_output:
        return []
    seen: set[str] = set()
    entities: list[str] = []
    for line in recent_output.splitlines():
        low = line.lower()
        if any(s in low for s in ("oauth_token", "ghp_", "github_pat_", "bearer ", "password=")):
            continue
        for match in _OWNER_REPO_RE.finditer(line):
            slug = match.group(1).rstrip(".,;:)'\"")
            owner, repo = slug.split("/", 1)
            # Filter out filesystem-looking paths and date/ratio fragments
            if owner.isdigit() or "/" in repo or repo.endswith((".py", ".ts", ".tsx", ".js", ".cpp", ".rs", ".exe")):
                continue
            if owner.lower() in {"http", "https", "c", "d", "usr", "bin", "etc", "var", "tmp", "src", "core", "tests"}:
                continue
            key = slug.lower()
            if key not in seen:
                seen.add(key)
                entities.append(slug)
                if len(entities) >= max_items:
                    return entities
    return entities


def read_local_identities(cwd: str | Path | None = None) -> dict[str, Any]:
    """Read local GitHub CLI username, git branches/remotes, and SSH host aliases (<1ms, zero subprocess)."""
    gh_user = ""
    gh_candidates: list[Path] = []
    if appdata := os.environ.get("APPDATA"):
        gh_candidates.append(Path(appdata) / "GitHub CLI" / "hosts.yml")
    gh_candidates.append(Path.home() / ".config" / "gh" / "hosts.yml")
    for cfg in gh_candidates:
        try:
            if cfg.is_file():
                text = cfg.read_text(encoding="utf-8", errors="ignore")
                m = _GH_USER_LINE_RE.search(text)
                if m:
                    gh_user = m.group(1).strip()
                    break
        except OSError:
            pass

    git_branches: list[str] = []
    git_remotes: list[str] = []
    if cwd:
        cur = Path(cwd)
        for root in (cur, *cur.parents):
            git_dir = root / ".git"
            if git_dir.is_dir():
                heads_dir = git_dir / "refs" / "heads"
                try:
                    if heads_dir.is_dir():
                        for p in sorted(heads_dir.rglob("*")):
                            if p.is_file():
                                rel = p.relative_to(heads_dir).as_posix()
                                git_branches.append(rel)
                                if len(git_branches) >= 30:
                                    break
                except OSError:
                    pass
                try:
                    cfg_file = git_dir / "config"
                    if cfg_file.is_file():
                        cfg_text = cfg_file.read_text(encoding="utf-8", errors="ignore")
                        for rm in _GIT_REMOTE_REPO_RE.finditer(cfg_text):
                            slug = rm.group(1)
                            if slug not in git_remotes:
                                git_remotes.append(slug)
                except OSError:
                    pass
                break

    ssh_hosts: list[str] = []
    ssh_cfg = Path.home() / ".ssh" / "config"
    try:
        if ssh_cfg.is_file():
            ssh_text = ssh_cfg.read_text(encoding="utf-8", errors="ignore")
            for hm in _SSH_HOST_RE.finditer(ssh_text):
                for tok in hm.group(1).split():
                    if tok and "*" not in tok and "?" not in tok and not tok.startswith("!") and tok not in ssh_hosts:
                        ssh_hosts.append(tok)
                        if len(ssh_hosts) >= 20:
                            break
                if len(ssh_hosts) >= 20:
                    break
    except OSError:
        pass

    return {
        "gh_user": gh_user,
        "git_branches": git_branches,
        "git_remotes": git_remotes,
        "ssh_hosts": ssh_hosts,
    }


def _clean_segment(text: str, limit: int = 48) -> str:
    cleaned = "".join(ch if 32 <= ord(ch) < 127 else " " for ch in str(text))
    cleaned = " ".join(cleaned.split())
    return cleaned[:limit]


def _resolve_git_dir(start: Path) -> Path | None:
    """Walk parent directories and resolve `.git` directories or worktree/submodule files."""
    for root in (start, *start.parents):
        dot_git = root / ".git"
        if dot_git.is_dir():
            return dot_git
        if dot_git.is_file():
            try:
                raw = dot_git.read_text(encoding="utf-8", errors="ignore").strip()
                if raw.lower().startswith("gitdir:"):
                    gd = raw.split(":", 1)[1].strip()
                    gd_path = Path(gd)
                    if not gd_path.is_absolute():
                        gd_path = (root / gd_path).resolve()
                    if gd_path.is_dir():
                        return gd_path
            except OSError:
                pass
    return None


def _read_git_branch(cwd_path: Path) -> str:
    git_dir = _resolve_git_dir(cwd_path)
    if git_dir is None:
        return ""
    head_path = git_dir / "HEAD"
    try:
        if head_path.is_file():
            raw = head_path.read_text(encoding="utf-8", errors="ignore").strip()
            if raw.startswith("ref: "):
                ref = raw[5:].strip()
                if ref.startswith("refs/heads/"):
                    ref = ref[len("refs/heads/"):]
                elif "/" in ref:
                    ref = ref.rsplit("/", 1)[-1]
                return _clean_segment(ref, 32)
            return _clean_segment(raw[:8], 8)
    except OSError:
        pass
    return ""


def build_workspace_context(
    cwd: str | Path | None,
    *,
    last_command: str = "",
    last_exit_code: int = 0,
    max_chars: int = 240,
) -> str:
    """Build a compact (<60-token) context summary for the current directory."""
    parts: list[str] = []
    if cwd:
        try:
            cwd_path = Path(cwd)
            if cwd_path.is_dir():
                names_lower: set[str] = set()
                visible: list[str] = []
                with os.scandir(cwd_path) as it:
                    for idx, entry in enumerate(it):
                        if idx >= 64:
                            break
                        name = entry.name
                        low = name.lower()
                        names_lower.add(low)
                        if low in _SKIP_NAMES or any(tok in low for tok in _SECRET_SUBSTRINGS):
                            continue
                        if len(visible) < 8:
                            clean_name = _clean_segment(name, 28)
                            if clean_name:
                                try:
                                    suffix = "/" if entry.is_dir(follow_symlinks=False) else ""
                                except OSError:
                                    suffix = ""
                                visible.append(clean_name + suffix)
                stacks: list[str] = []
                for markers, label in _STACK_MARKERS:
                    if any(m.lower() in names_lower for m in markers):
                        stacks.append(label)
                if stacks:
                    parts.append("stack=" + ",".join(stacks))
                branch = _read_git_branch(cwd_path)
                if branch:
                    parts.append("branch=" + branch)
                if visible:
                    parts.append("entries=" + ",".join(visible))
        except OSError:
            pass

    if last_command and last_exit_code != 0:
        clean_cmd = _clean_segment(last_command, 48)
        if clean_cmd:
            parts.append(f"last_fail={clean_cmd} (exit {int(last_exit_code)})")

    ids = read_local_identities(cwd)
    if ids.get("gh_user"):
        parts.append("gh_user=" + _clean_segment(ids["gh_user"], 28))
    if ids.get("git_branches"):
        parts.append("branches=" + ",".join(ids["git_branches"][:5]))

    summary = " ".join(parts)
    if len(summary) > max_chars:
        summary = summary[: max(0, max_chars - 3)].rstrip() + "..."
    return summary
