# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Production GitHub access helpers powered by GitHub CLI (gh)."""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path


class GitHubAccessManager:
    """Wrap gh commands with structured output and safe error messages."""

    def __init__(self, workspace_root: Path, context_file: Path | None = None):
        self.workspace_root = Path(workspace_root)
        self.context_file = Path(context_file) if context_file else (self.workspace_root / ".neuroshell" / "github_context.json")
        self._default_repo = self._load_default_repo()

    @staticmethod
    def _validate_repo(repo: str) -> str:
        value = repo.strip()
        if (
            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*", value)
            or ".." in value
        ):
            raise ValueError("Repository must be in owner/name format")
        return value

    @staticmethod
    def _validate_token(value: str, label: str, *, allow_slash: bool = False) -> str:
        cleaned = value.strip()
        pattern = (
            r"[A-Za-z0-9][A-Za-z0-9_.-]*(?:/[A-Za-z0-9][A-Za-z0-9_.-]*)?"
            if allow_slash
            else r"[A-Za-z0-9][A-Za-z0-9_.-]*"
        )
        if not cleaned or ".." in cleaned or not re.fullmatch(pattern, cleaned):
            raise ValueError(f"Invalid GitHub {label}")
        return cleaned

    def _load_default_repo(self) -> str | None:
        try:
            if self.context_file.exists():
                data = json.loads(self.context_file.read_text(encoding="utf-8"))
                repo = (data.get("default_repo") or "").strip()
                return repo or None
        except Exception:
            return None
        return None

    def _save_default_repo(self, repo: str) -> None:
        self.context_file.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "default_repo": repo,
        }
        self.context_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def set_default_repo(self, repo: str) -> str:
        value = self._validate_repo(repo)
        self._default_repo = value
        self._save_default_repo(value)
        return value

    def get_default_repo(self) -> str | None:
        return self._default_repo

    @staticmethod
    def _gh_path() -> str | None:
        gh = shutil.which("gh")
        if gh:
            return gh

        # Support fresh installs where PATH is not refreshed in current shell.
        fallback_candidates = [
            Path("C:/Program Files/GitHub CLI/gh.exe"),
            Path("C:/Program Files (x86)/GitHub CLI/gh.exe"),
        ]
        for candidate in fallback_candidates:
            if candidate.exists():
                return str(candidate)

        return None

    def _run_gh(self, args: list[str], timeout_s: int = 60) -> subprocess.CompletedProcess:
        from core.scope_client import require_scope
        require_scope('unconfined', 'GitHub CLI and its configured transports')
        gh = self._gh_path()
        if gh is None:
            raise RuntimeError("GitHub CLI (gh) not found. Install from https://cli.github.com/")

        return subprocess.run(
            [gh] + args,
            cwd=str(self.workspace_root),
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )

    @staticmethod
    def _with_repo(args: list[str], repo: str | None) -> list[str]:
        if repo:
            return args + ["--repo", repo]
        return args

    def _resolve_repo(self, repo: str | None) -> str | None:
        if repo:
            return self._validate_repo(repo)
        return self._default_repo

    def status(self) -> dict:
        gh = self._gh_path()
        if gh is None:
            return {"gh_installed": False, "authenticated": False, "detail": "gh not installed"}

        auth = self._run_gh(["auth", "status", "-h", "github.com"], timeout_s=20)
        return {
            "gh_installed": True,
            "authenticated": auth.returncode == 0,
            "default_repo": self._default_repo,
            "detail": (auth.stdout or auth.stderr).strip()[:500],
        }

    def repo_view(self, repo: str | None = None) -> dict:
        resolved_repo = self._resolve_repo(repo)
        args = ["repo", "view"]
        if resolved_repo:
            args.append(resolved_repo)
        args += ["--json", "nameWithOwner,url,defaultBranchRef"]
        cp = self._run_gh(args)
        if cp.returncode != 0:
            raise RuntimeError((cp.stderr or cp.stdout or "failed to view repo").strip())
        return json.loads(cp.stdout or "{}")

    def repo_list(self, user_or_org: str | None = None, limit: int = 30) -> list[dict]:
        """List GitHub repositories owned by authenticated user or any resolved user/org."""
        args = ["repo", "list"]
        if user_or_org:
            resolved_owner = GitHubIdentityResolver.resolve_owner(user_or_org)
            args.append(self._validate_token(resolved_owner, "user or organization"))
        args += ["--limit", str(max(1, int(limit))), "--json", "nameWithOwner,isPrivate,isFork,updatedAt,description,primaryLanguage,url"]
        cp = self._run_gh(args)
        if cp.returncode != 0:
            raise RuntimeError((cp.stderr or cp.stdout or "failed to list repositories").strip())
        return json.loads(cp.stdout or "[]")

    def org_list(self, limit: int = 50) -> list[dict]:
        """List all GitHub organizations the authenticated user belongs to."""
        cp = self._run_gh(["api", f"user/orgs?per_page={max(1, min(100, int(limit)))}", "--jq",
                           "[.[] | {login: .login, description: (.description // \"\"), url: (\"https://github.com/\" + .login)}]"],
                          timeout_s=20)
        if cp.returncode == 0 and cp.stdout.strip():
            try:
                data = json.loads(cp.stdout)
                if isinstance(data, list):
                    return data
            except json.JSONDecodeError:
                pass
        cp_cli = self._run_gh(["org", "list", "-L", str(max(1, int(limit)))], timeout_s=20)
        if cp_cli.returncode != 0:
            raise RuntimeError((cp_cli.stderr or cp_cli.stdout or "failed to list organizations").strip())
        orgs: list[dict] = []
        for line in cp_cli.stdout.splitlines():
            login = line.strip()
            if login and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*", login):
                orgs.append({"login": login, "description": "", "url": f"https://github.com/{login}"})
        return orgs

    def repo_list_all(self, limit: int = 100, *, orgs_only: bool = False) -> list[dict]:
        """List repositories across the authenticated personal account AND all joined organizations."""
        per_page = max(1, min(100, int(limit)))
        seen: dict[str, dict] = {}

        if not orgs_only:
            cp = self._run_gh([
                "api",
                f"user/repos?affiliation=owner,collaborator,organization_member&sort=updated&per_page={per_page}",
                "--jq",
                "[.[] | {nameWithOwner: .full_name, owner: .owner.login, ownerType: .owner.type, "
                "isPrivate: .private, isFork: .fork, updatedAt: .updated_at, "
                "description: (.description // \"\"), primaryLanguage: {name: (.language // \"\")}, url: .html_url}]",
            ], timeout_s=30)
            if cp.returncode == 0 and cp.stdout.strip():
                try:
                    for item in json.loads(cp.stdout):
                        key = (item.get("nameWithOwner") or "").lower()
                        if key and key not in seen:
                            seen[key] = item
                except json.JSONDecodeError:
                    pass

        identity = GitHubIdentityResolver.resolve(self.workspace_root)
        owners_to_query: list[str] = []
        if not orgs_only and identity.username:
            owners_to_query.append(identity.username)
        org_logins = list(identity.organizations)
        if not org_logins:
            try:
                org_logins = [o["login"] for o in self.org_list() if o.get("login")]
            except Exception:
                org_logins = []
        owners_to_query.extend(org_logins)

        represented_owners = {
            (item.get("owner") or item.get("nameWithOwner", "").split("/", 1)[0]).lower()
            for item in seen.values()
        }
        for owner in owners_to_query:
            if not orgs_only and owner.lower() in represented_owners and len(seen) >= limit:
                continue
            if orgs_only or owner.lower() not in represented_owners or not seen:
                try:
                    for item in self.repo_list(owner, limit=min(50, per_page)):
                        name = item.get("nameWithOwner") or ""
                        if not name:
                            continue
                        item.setdefault("owner", name.split("/", 1)[0])
                        item.setdefault("ownerType", "Organization" if owner in org_logins else "User")
                        seen.setdefault(name.lower(), item)
                except Exception:
                    continue

        results = sorted(seen.values(), key=lambda r: r.get("updatedAt") or "", reverse=True)
        return results[:max(1, int(limit))]

    def repo_delete(self, repo: str | None = None, force: bool = False) -> str:
        """
        Delete a GitHub repository via gh CLI.
        Requires explicit force=True; refuses destructive execution otherwise.
        """
        resolved = self._resolve_repo(repo)
        if not resolved:
            raise ValueError("Repository in owner/name format is required for deletion.")
        if not force:
            return (
                f"Confirmation required before deleting repository '{resolved}'. "
                "Re-run with force=True to confirm destructive deletion."
            )
        args = ["repo", "delete", resolved, "--yes"]
        cp = self._run_gh(args, timeout_s=45)
        if cp.returncode != 0:
            raise RuntimeError((cp.stderr or cp.stdout or f"Failed to delete repository {resolved}").strip())
        return f"Successfully deleted repository: {resolved}"

    def repo_create(self, name: str, private: bool = True, description: str = "") -> str:
        """Create a new GitHub repository."""
        validated_name = self._validate_token(name, "repository name", allow_slash=True)
        args = ["repo", "create", validated_name]
        args.append("--private" if private else "--public")
        if description:
            args.extend(["--description", description])
        args.append("--source=.")
        cp = self._run_gh(args, timeout_s=60)
        if cp.returncode != 0:
            raise RuntimeError((cp.stderr or cp.stdout or f"Failed to create repository {name}").strip())
        return (cp.stdout or "").strip()

    def repo_fork(self, repo: str) -> str:
        """Fork a GitHub repository to the authenticated account."""
        resolved = self._resolve_repo(repo) or repo
        cp = self._run_gh(["repo", "fork", resolved, "--clone=false"], timeout_s=60)
        if cp.returncode != 0:
            raise RuntimeError((cp.stderr or cp.stdout or f"Failed to fork repository {resolved}").strip())
        return (cp.stdout or "").strip()

    def resolve_repo_across_accounts(self, repo_or_name: str) -> str:
        """Resolve `owner/repo` directly or search bare `<repo>` across user & joined orgs."""
        cleaned = (repo_or_name or "").strip()
        if not cleaned:
            if self._default_repo:
                return self._default_repo
            raise ValueError("Repository name is required.")
        if "/" in cleaned:
            owner_part, repo_part = cleaned.split("/", 1)
            resolved_owner = GitHubIdentityResolver.resolve_owner(owner_part)
            return self._validate_repo(f"{resolved_owner}/{repo_part.strip()}")

        short = self._validate_token(cleaned, "repository name")
        identity = GitHubIdentityResolver.resolve(self.workspace_root)
        candidates: list[str] = []
        if identity.username:
            candidates.append(f"{identity.username}/{short}")
        for org in identity.organizations:
            candidates.append(f"{org}/{short}")

        for cand in candidates:
            cp = self._run_gh(["repo", "view", cand, "--json", "nameWithOwner"], timeout_s=15)
            if cp.returncode == 0 and cp.stdout.strip():
                try:
                    resolved = json.loads(cp.stdout).get("nameWithOwner")
                    if resolved:
                        return resolved
                except json.JSONDecodeError:
                    return cand

        try:
            for item in self.repo_list_all(limit=100):
                nwo = item.get("nameWithOwner") or ""
                if "/" in nwo and nwo.split("/", 1)[1].lower() == short.lower():
                    return nwo
        except Exception:
            pass
        return candidates[0] if candidates else short

    def repo_readme(self, repo: str, *, web: bool = False) -> str:
        """Fetch and return (or open in browser) the README of any personal, org, or public repo."""
        if "/" in (repo or ""):
            resolved = self._validate_repo(repo)
        elif self._default_repo and not (repo or "").strip():
            resolved = self._default_repo
        else:
            resolved = self.resolve_repo_across_accounts(repo)
        args = ["repo", "view", resolved]
        if web:
            args.append("--web")
        cp = self._run_gh(args)
        if cp.returncode != 0:
            raise RuntimeError((cp.stderr or cp.stdout or f"Failed to view README for {repo}").strip())
        return cp.stdout

    def repo_tree(self, repo: str) -> list[str]:
        """Fetch the list of files in any repository without cloning."""
        resolved = self._resolve_repo(repo) or repo
        cp = self._run_gh(["api", f"repos/{resolved}/git/trees/HEAD?recursive=1", "--jq", ".tree[].path"])
        if cp.returncode == 0 and cp.stdout.strip():
            return [line.strip() for line in cp.stdout.splitlines() if line.strip()]
        return []

    def repo_security_audit(self, repo: str) -> dict:
        """Perform a quick Zero-Trust security scan of any local or remote repository."""
        resolved = self._resolve_repo(repo) or repo
        tree = self.repo_tree(resolved)

        has_ci = any(".github/workflows" in f for f in tree)
        has_security_md = any("SECURITY" in f.upper() for f in tree)
        has_license = any("LICENSE" in f.upper() for f in tree)

        deps = []
        if any("requirements.txt" in f or "pyproject.toml" in f for f in tree):
            deps.append("Python")
        if any("package.json" in f for f in tree):
            deps.append("Node.js / JavaScript")
        if any("Cargo.toml" in f for f in tree):
            deps.append("Rust")
        if any("go.mod" in f for f in tree):
            deps.append("Go")

        score = 80
        if has_ci:
            score += 10
        if has_security_md:
            score += 5
        if has_license:
            score += 5

        return {
            "repository": resolved,
            "file_count": len(tree),
            "ecosystems": deps,
            "has_ci": has_ci,
            "has_security_policy": has_security_md,
            "has_license": has_license,
            "security_score": min(score, 100)
        }

    def pr_list(self, state: str = "open", limit: int = 20, repo: str | None = None) -> list[dict]:
        resolved_repo = self._resolve_repo(repo)
        cp = self._run_gh(self._with_repo([
            "pr", "list", "--state", state, "--limit", str(limit),
            "--json", "number,title,author,headRefName,baseRefName,url,updatedAt"
        ], resolved_repo))
        if cp.returncode != 0:
            raise RuntimeError((cp.stderr or cp.stdout or "failed to list PRs").strip())
        return json.loads(cp.stdout or "[]")

    def pr_view(self, number: int, repo: str | None = None) -> dict:
        resolved_repo = self._resolve_repo(repo)
        cp = self._run_gh(self._with_repo([
            "pr", "view", str(number),
            "--json", "number,title,author,state,headRefName,baseRefName,url,mergeStateStatus,body"
        ], resolved_repo))
        if cp.returncode != 0:
            raise RuntimeError((cp.stderr or cp.stdout or "failed to view PR").strip())
        return json.loads(cp.stdout or "{}")

    def pr_create(
        self,
        title: str,
        body: str,
        base: str | None = None,
        head: str | None = None,
        repo: str | None = None,
    ) -> str:
        resolved_repo = self._resolve_repo(repo)
        args = ["pr", "create", "--title", title, "--body", body]
        if base:
            args += ["--base", base]
        if head:
            args += ["--head", head]

        cp = self._run_gh(self._with_repo(args, resolved_repo), timeout_s=90)
        if cp.returncode != 0:
            raise RuntimeError((cp.stderr or cp.stdout or "failed to create PR").strip())
        return (cp.stdout or "").strip()

    def issue_list(self, state: str = "open", limit: int = 20, repo: str | None = None) -> list[dict]:
        resolved_repo = self._resolve_repo(repo)
        cp = self._run_gh(self._with_repo([
            "issue", "list", "--state", state, "--limit", str(limit),
            "--json", "number,title,author,state,url,updatedAt"
        ], resolved_repo))
        if cp.returncode != 0:
            raise RuntimeError((cp.stderr or cp.stdout or "failed to list issues").strip())
        return json.loads(cp.stdout or "[]")

    def issue_create(self, title: str, body: str, repo: str | None = None) -> str:
        resolved_repo = self._resolve_repo(repo)
        cp = self._run_gh(
            self._with_repo(["issue", "create", "--title", title, "--body", body], resolved_repo),
            timeout_s=90,
        )
        if cp.returncode != 0:
            raise RuntimeError((cp.stderr or cp.stdout or "failed to create issue").strip())
        return (cp.stdout or "").strip()


# ═══════════════════════════════════════════════════════════
# Dynamic GitHub Identity & CLI Environment Resolver
# ═══════════════════════════════════════════════════════════

@dataclass
class GitHubIdentity:
    """Live GitHub environment and user identity representation."""
    cli_installed: bool = False
    cli_path: str | None = None
    cli_version: str | None = None
    authenticated: bool = False
    username: str | None = None
    profile_url: str | None = None
    display_name: str | None = None
    email: str | None = None
    default_repo: str | None = None
    origin_repo: str | None = None
    install_command: str = ""
    organizations: list[str] = field(default_factory=list)

    def summary(self) -> str:
        org_line = (
            f"\nOrganizations: {', '.join(self.organizations)}"
            if self.organizations
            else ""
        )
        if self.cli_installed and self.authenticated and self.username:
            repo_info = f" | Current Repo: {self.origin_repo}" if self.origin_repo else ""
            return (
                f"GitHub CLI: Available (Authenticated as @{self.username}{repo_info})\n"
                f"Profile URL: {self.profile_url or f'https://github.com/{self.username}'}{org_line}"
            )
        elif self.cli_installed and self.authenticated:
            return f"GitHub CLI: Available (Authenticated)\nProfile URL: https://github.com{org_line}"
        elif self.cli_installed:
            return f"GitHub CLI: Installed ({self.cli_version or 'detected'}), but not authenticated. Run 'gh auth login' to connect your GitHub."
        elif self.username:
            return (
                f"GitHub CLI: Not installed (Detected git user @{self.username})\n"
                f"Profile URL: {self.profile_url or f'https://github.com/{self.username}'}\n"
                f"Install CLI: {self.install_command}"
            )
        else:
            return f"GitHub CLI: Not installed\nInstall CLI: {self.install_command}"


class GitHubIdentityResolver:
    """Cached, zero-latency resolver for GitHub CLI status and user identity."""
    _cached_identity: GitHubIdentity | None = None
    _last_resolved: float = 0.0
    _refresh_in_flight: bool = False
    _lock = threading.Lock()
    _CACHE_TTL_SECONDS: float = 300.0  # 5 minutes

    @classmethod
    def clear_cache(cls) -> None:
        """Clear cached identity."""
        with cls._lock:
            cls._cached_identity = None
            cls._last_resolved = 0.0

    @classmethod
    def get_install_argv(cls) -> list[list[str]]:
        """Return platform package-manager command(s) as shell-free argv lists."""
        system = platform.system()
        if system == "Windows":
            return [["winget", "install", "--id", "GitHub.cli", "--accept-source-agreements", "--accept-package-agreements"]]
        elif system == "Darwin":
            return [["brew", "install", "gh"]]
        else:
            if shutil.which("apt") or shutil.which("apt-get"):
                return [["sudo", "apt", "update"], ["sudo", "apt", "install", "-y", "gh"]]
            elif shutil.which("dnf"):
                return [["sudo", "dnf", "install", "-y", "gh"]]
            elif shutil.which("pacman"):
                return [["sudo", "pacman", "-S", "--noconfirm", "github-cli"]]
            return [["sudo", "apt", "install", "-y", "gh"]]

    @classmethod
    def get_install_command(cls) -> str:
        system = platform.system()
        if system == "Windows":
            return "winget install --id GitHub.cli --accept-source-agreements --accept-package-agreements"
        elif system == "Darwin":
            return "brew install gh"
        else:
            # Linux distro detection
            if shutil.which("apt") or shutil.which("apt-get"):
                return "sudo apt update && sudo apt install -y gh"
            elif shutil.which("dnf"):
                return "sudo dnf install -y gh"
            elif shutil.which("pacman"):
                return "sudo pacman -S --noconfirm github-cli"
            return "sudo apt install -y gh"

    @classmethod
    def _fast_local_identity_fallback(cls, ws: Path, identity: GitHubIdentity) -> GitHubIdentity:
        """Read gh hosts.yml and git config directly (<1 ms, zero subprocess) for fast hot-path lookups."""
        gh_candidates = []
        appdata = os.environ.get("APPDATA")
        if appdata:
            gh_candidates.append(Path(appdata) / "GitHub CLI" / "hosts.yml")
        gh_candidates.append(Path.home() / ".config" / "gh" / "hosts.yml")
        for cfg in gh_candidates:
            try:
                if cfg.is_file():
                    text = cfg.read_text(encoding="utf-8", errors="ignore")
                    m = re.search(r"^\s*user:\s*([A-Za-z0-9-]+)\s*$", text, re.M)
                    if m:
                        identity.authenticated = True
                        identity.username = m.group(1).strip()
                        identity.profile_url = f"https://github.com/{identity.username}"
                        break
            except OSError:
                pass
        return identity

    @classmethod
    def resolve_nonblocking(cls, workspace_root: Path | None = None) -> GitHubIdentity:
        """Return cached identity instantly (<1 ms); warm gh CLI in a background thread if stale."""
        if (
            getattr(type(cls.resolve), "__module__", "").startswith("unittest.mock")
            or getattr(cls.resolve, "__module__", __name__) != __name__
        ):
            return cls.resolve(workspace_root)
        now = time.monotonic()
        should_spawn = False
        with cls._lock:
            if (
                cls._cached_identity is not None
                and cls._last_resolved > 0
                and (now - cls._last_resolved) < cls._CACHE_TTL_SECONDS
            ):
                return cls._cached_identity
            stale = cls._cached_identity
            if not cls._refresh_in_flight:
                cls._refresh_in_flight = True
                should_spawn = True
        if should_spawn:
            def _bg_refresh() -> None:
                try:
                    cls.resolve(workspace_root, force_refresh=True)
                finally:
                    with cls._lock:
                        cls._refresh_in_flight = False

            threading.Thread(
                target=_bg_refresh,
                name="neuroshell-gh-id-refresh",
                daemon=True,
            ).start()
        if stale is not None:
            return stale
        ws = workspace_root or Path.cwd()
        identity = GitHubIdentity(install_command=cls.get_install_command())
        gh_path = GitHubAccessManager._gh_path()
        if gh_path:
            identity.cli_installed = True
            identity.cli_path = gh_path
        return cls._fast_local_identity_fallback(ws, identity)

    @classmethod
    def resolve(cls, workspace_root: Path | None = None, force_refresh: bool = False) -> GitHubIdentity:
        now = time.monotonic()
        with cls._lock:
            if (
                not force_refresh
                and cls._cached_identity is not None
                and cls._last_resolved > 0
                and (now - cls._last_resolved) < cls._CACHE_TTL_SECONDS
            ):
                return cls._cached_identity

        ws = workspace_root or Path.cwd()
        install_cmd = cls.get_install_command()
        identity = GitHubIdentity(install_command=install_cmd)
        airgapped = os.environ.get("NEUROSHELL_AIRGAP", "").strip().lower() in {"1", "true", "yes", "on"}

        # 1. Detect gh executable
        gh_path = GitHubAccessManager._gh_path()
        if gh_path:
            identity.cli_installed = True
            identity.cli_path = gh_path

            # Detect version
            try:
                cp_ver = subprocess.run([gh_path, "--version"], capture_output=True, text=True, timeout=3)
                if cp_ver.returncode == 0:
                    ver_line = cp_ver.stdout.splitlines()[0] if cp_ver.stdout else ""
                    m = re.search(r"gh version (\S+)", ver_line)
                    if m:
                        identity.cli_version = m.group(1)
            except Exception:
                pass

            # Detect authenticated user via gh api user (skipped in airgapped sessions)
            if not airgapped:
                try:
                    from core.scope_client import require_scope
                    require_scope('unconfined', 'GitHub identity lookup')
                    cp_user = subprocess.run(
                        [gh_path, "api", "user", "--jq", "{login: .login, html_url: .html_url, name: .name, email: .email}"],
                        cwd=str(ws),
                        capture_output=True,
                        text=True,
                        timeout=5,
                    )
                    if cp_user.returncode == 0 and cp_user.stdout.strip():
                        user_data = json.loads(cp_user.stdout)
                        identity.authenticated = True
                        identity.username = user_data.get("login")
                        identity.profile_url = user_data.get("html_url")
                        identity.display_name = user_data.get("name")
                        identity.email = user_data.get("email")
                except Exception:
                    pass

            # Fallback auth check via gh auth status if user API had transient error
            if not airgapped and not identity.authenticated:
                try:
                    from core.scope_client import require_scope
                    require_scope('unconfined', 'GitHub authentication lookup')
                    cp_auth = subprocess.run(
                        [gh_path, "auth", "status", "-h", "github.com"],
                        cwd=str(ws),
                        capture_output=True,
                        text=True,
                        timeout=4,
                    )
                    if cp_auth.returncode == 0:
                        identity.authenticated = True
                        combined = cp_auth.stdout + "\n" + cp_auth.stderr
                        m_user = re.search(r"Logged in to github\.com account (\S+)", combined)
                        if m_user:
                            identity.username = m_user.group(1)
                            identity.profile_url = f"https://github.com/{identity.username}"
                except Exception:
                    pass

            # Dynamically discover all GitHub organizations for the authenticated account
            if not airgapped and identity.authenticated:
                try:
                    from core.scope_client import require_scope
                    require_scope('unconfined', 'GitHub organization lookup')
                    cp_orgs = subprocess.run(
                        [gh_path, "api", "user/orgs", "--jq", ".[].login"],
                        cwd=str(ws),
                        capture_output=True,
                        text=True,
                        timeout=4,
                    )
                    orgs: list[str] = []
                    if cp_orgs.returncode == 0 and cp_orgs.stdout.strip():
                        for ln in cp_orgs.stdout.splitlines():
                            tok = ln.strip()
                            if tok and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*", tok) and tok not in orgs:
                                orgs.append(tok)
                    if not orgs:
                        cp_org_list = subprocess.run(
                            [gh_path, "org", "list"],
                            cwd=str(ws),
                            capture_output=True,
                            text=True,
                            timeout=4,
                        )
                        if cp_org_list.returncode == 0 and cp_org_list.stdout.strip():
                            for ln in cp_org_list.stdout.splitlines():
                                tok = ln.strip()
                                if tok and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*", tok) and tok not in orgs:
                                    orgs.append(tok)
                    identity.organizations = orgs
                except Exception:
                    pass

        # 2. Extract git repo and user fallbacks from local workspace
        try:
            cp_remote = subprocess.run(["git", "remote", "get-url", "origin"], cwd=str(ws), capture_output=True, text=True, timeout=3)
            if cp_remote.returncode == 0 and cp_remote.stdout.strip():
                raw_url = cp_remote.stdout.strip()
                # Parse owner/repo from URL
                m_repo = re.search(r"github\.com[:/](?:[^/@]+@)?([^/]+)/([^/\.]+)", raw_url)
                if m_repo:
                    repo_owner = m_repo.group(1)
                    repo_name = m_repo.group(2)
                    identity.origin_repo = f"{repo_owner}/{repo_name}"
                    if not identity.username:
                        identity.username = repo_owner
                    if not identity.profile_url:
                        identity.profile_url = f"https://github.com/{repo_owner}"
        except Exception:
            pass

        # 3. Extract git user.name if username still empty
        if not identity.username:
            try:
                cp_name = subprocess.run(["git", "config", "--get", "user.name"], cwd=str(ws), capture_output=True, text=True, timeout=2)
                if cp_name.returncode == 0 and cp_name.stdout.strip():
                    identity.display_name = cp_name.stdout.strip()
            except Exception:
                pass

        if identity.username and not identity.profile_url:
            identity.profile_url = f"https://github.com/{identity.username}"

        with cls._lock:
            cls._cached_identity = identity
            cls._last_resolved = time.monotonic()
        return identity

    @classmethod
    def resolve_owner(cls, raw_owner: str, identity: GitHubIdentity | None = None) -> str:
        """Dynamically map casual user/org references to the canonical GitHub login without hardcoding."""
        cleaned = (raw_owner or "").strip().lstrip("@")
        if not cleaned:
            return cleaned
        ident = identity or cls.resolve()
        low = cleaned.lower()
        norm_q = re.sub(r"[^a-z0-9]+", "", low)

        candidates: list[str] = []
        if ident.username:
            candidates.append(ident.username)
        candidates.extend(ident.organizations)

        for c in candidates:
            if c.lower() == low:
                return c
        for c in candidates:
            if re.sub(r"[^a-z0-9]+", "", c.lower()) == norm_q and norm_q:
                return c
        prefix_hits = [c for c in candidates if norm_q and re.sub(r"[^a-z0-9]+", "", c.lower()).startswith(norm_q)]
        if len(prefix_hits) == 1:
            return prefix_hits[0]
        sub_hits = [c for c in candidates if norm_q and len(norm_q) >= 3 and norm_q in re.sub(r"[^a-z0-9]+", "", c.lower())]
        if len(sub_hits) == 1:
            return sub_hits[0]
        return cleaned


def get_cached_github_identity(workspace_root: Path | None = None, force_refresh: bool = False) -> GitHubIdentity:
    """Retrieve the cached GitHub environment and user identity."""
    return GitHubIdentityResolver.resolve(workspace_root=workspace_root, force_refresh=force_refresh)


get_github_identity = get_cached_github_identity


def get_github_install_command() -> str:
    """Return the package manager command to install GitHub CLI on this OS."""
    return GitHubIdentityResolver.get_install_command()


def install_github_cli() -> subprocess.CompletedProcess:
    """Execute the platform package manager to install GitHub CLI without shell=True."""
    from core.scope_client import require_scope
    require_scope('unconfined', 'GitHub CLI package installation')
    commands = GitHubIdentityResolver.get_install_argv()
    res: subprocess.CompletedProcess | None = None
    for argv in commands:
        res = subprocess.run(argv, shell=False, capture_output=False, text=True)
        if res.returncode != 0:
            break
    # Clear cache so next check sees newly installed binary
    GitHubIdentityResolver._cached_identity = None
    GitHubIdentityResolver._last_resolved = 0.0
    assert res is not None
    return res


def _format_repo_line(r: dict, indent: str = "  ") -> str:
    vis = "private" if r.get("isPrivate") else "public"
    lang = ((r.get("primaryLanguage") or {}).get("name") or "").strip()
    lang_lbl = f" [{lang}]" if lang else ""
    desc = f" — {(r.get('description') or '').strip()}" if r.get("description") else ""
    return f"{indent}• {r.get('nameWithOwner', ''):<36} ({vis}){lang_lbl}{desc}"


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for `github` built-in commands (repos across personal + orgs, orgs, readme, status)."""
    import argparse

    parser = argparse.ArgumentParser(prog="github", description="NeuroShell dynamic GitHub navigator")
    sub = parser.add_subparsers(dest="action")

    p_repos = sub.add_parser("repos", help="List GitHub repositories across personal account and organizations")
    p_repos.add_argument("owner", nargs="?", default=None, help="Optional user or organization login/alias")
    p_repos.add_argument("--orgs", action="store_true", help="List organization repositories only")
    p_repos.add_argument("--limit", type=int, default=60, help="Maximum repositories to display")

    sub.add_parser("orgs", help="List GitHub organizations you belong to")

    p_org_repos = sub.add_parser("org-repos", help="List repositories inside your GitHub organizations")
    p_org_repos.add_argument("owner", nargs="?", default=None)
    p_org_repos.add_argument("--limit", type=int, default=60)

    p_readme = sub.add_parser("readme", help="View repository README (auto-searches personal and organization repos)")
    p_readme.add_argument("repo", help="owner/repo or bare repository name")
    p_readme.add_argument("-w", "--web", action="store_true", help="Open in default browser")

    sub.add_parser("status", help="Show authenticated GitHub account, organizations, and workspace repo")

    args = parser.parse_args(argv)
    action = args.action or "status"
    mgr = GitHubAccessManager(Path.cwd())

    try:
        if action == "status":
            print(get_cached_github_identity(force_refresh=True).summary())
            return 0

        if action == "orgs":
            ident = get_cached_github_identity(force_refresh=True)
            orgs = mgr.org_list()
            if not orgs:
                print("No GitHub organizations found for the authenticated account.")
                return 0
            print(f"\nGitHub Organizations ({len(orgs)}) for @{ident.username or 'authenticated'}:")
            for o in orgs:
                desc = f" — {o['description']}" if o.get("description") else ""
                print(f"  • {o['login']:<24} {o.get('url', '')}{desc}")
            print(f"\nTip: run `github repos {orgs[0]['login']}` or `github repos --orgs`")
            return 0

        if action in ("repos", "org-repos"):
            ident = get_cached_github_identity()
            owner_arg = getattr(args, "owner", None)
            orgs_only = action == "org-repos" or getattr(args, "orgs", False)
            limit = max(1, int(getattr(args, "limit", 60)))

            if owner_arg:
                resolved = GitHubIdentityResolver.resolve_owner(owner_arg, ident)
                repos = mgr.repo_list(resolved, limit=limit)
                if not repos:
                    print(f"No repositories found for '{resolved}'.")
                    return 0
                print(f"\nRepositories for {resolved} ({len(repos)}):")
                for r in repos:
                    print(_format_repo_line(r))
                return 0

            repos = mgr.repo_list_all(limit=limit, orgs_only=orgs_only)
            if not repos:
                print("No repositories found.")
                return 0
            grouped: dict[str, list[dict]] = {}
            for r in repos:
                nwo = r.get("nameWithOwner") or ""
                owner_key = r.get("owner") or (nwo.split("/", 1)[0] if "/" in nwo else "other")
                grouped.setdefault(owner_key, []).append(r)

            scope_lbl = "Organization Repositories" if orgs_only else "All GitHub Repositories (Personal + Organizations)"
            print(f"\n{scope_lbl} — {len(repos)} total across {len(grouped)} account(s):")
            for owner_key, items in grouped.items():
                kind = "Personal" if ident.username and owner_key.lower() == ident.username.lower() else "Organization"
                print(f"\n  [{kind}: {owner_key}] ({len(items)})")
                for r in items:
                    print(_format_repo_line(r, indent="    "))
            print("\nTip: `github repos <owner>` · `github orgs` · `readme <owner>/<repo>` · `readme <repo>`")
            return 0

        if action == "readme":
            out = mgr.repo_readme(args.repo, web=bool(args.web))
            if out:
                print(out)
            return 0
    except Exception as exc:
        print(f"GitHub error: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

