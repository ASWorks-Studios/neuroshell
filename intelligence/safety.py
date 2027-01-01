# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""
NeuroShell Safety Checker — Production Grade
Four-layer safety: pattern matching → chain analysis → scope estimation → LLM audit.
Includes audit logging, whitelisting, dry-run simulation, and impact estimation.
"""

import csv
import hashlib
import json
import math
import os
import platform
import re
import shlex
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

# ═══════════════════════════════════════════════════════════
# Enums & Data Models
# ═══════════════════════════════════════════════════════════

class RiskLevel(Enum):
    SAFE = "SAFE"
    CAUTION = "CAUTION"
    DANGER = "DANGER"
    BLOCKED = "BLOCKED"


@dataclass
class AffectedScope:
    """Estimated scope of impact."""
    files: list[str] = field(default_factory=list)
    directories: list[str] = field(default_factory=list)
    services: list[str] = field(default_factory=list)
    estimated_file_count: int = 0
    recursive: bool = False
    system_wide: bool = False

    @property
    def summary(self) -> str:
        parts = []
        if self.files:
            parts.append(f"{len(self.files)} file(s)")
        if self.directories:
            parts.append(f"{len(self.directories)} dir(s)")
        if self.services:
            parts.append(f"{len(self.services)} service(s)")
        if self.recursive:
            parts.append("RECURSIVE")
        if self.system_wide:
            parts.append("SYSTEM-WIDE")
        return ", ".join(parts) if parts else "minimal"


@dataclass
class SafetyResult:
    """Comprehensive safety analysis result."""
    risk_level: RiskLevel
    reason: str
    affected: AffectedScope = field(default_factory=AffectedScope)
    is_reversible: bool = True
    needs_confirmation: bool = False
    badge: str = ""
    chain_risks: list[str] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)
    dry_run_available: bool = False
    dry_run_command: str = ""
    audit_id: str = ""

    _BADGE_MAP = {
        RiskLevel.SAFE: "✅ SAFE",
        RiskLevel.CAUTION: "⚠️ CAUTION",
        RiskLevel.DANGER: "⛔ DANGER",
        RiskLevel.BLOCKED: "🚫 BLOCKED",
    }

    def __post_init__(self):
        self.badge = self._BADGE_MAP.get(self.risk_level, "")

    def _refresh_badge(self):
        """Recompute badge after risk_level mutation (e.g. policy escalation)."""
        self.badge = self._BADGE_MAP.get(self.risk_level, "")

    @property
    def should_block(self) -> bool:
        return self.risk_level == RiskLevel.BLOCKED


@dataclass
class AuditEntry:
    """An entry in the audit log."""
    timestamp: float
    command: str
    risk_level: str
    reason: str
    user_action: str = ""  # approved, rejected, modified
    scope_summary: str = ""
    prev_hash: str = ""
    entry_hash: str = ""


# ═══════════════════════════════════════════════════════════
# Safety Checker — Production Engine
# ═══════════════════════════════════════════════════════════

class SafetyChecker:
    """
    Production-grade four-layer safety system.

    Features:
    - Layer 1: Instant pattern matching for known dangerous commands
    - Layer 2: Chain analysis for piped/sequential commands
    - Layer 3: Scope estimation (affected files, directories, services)
    - Layer 4: LLM analysis for ambiguous commands
    - Audit logging for all safety decisions
    - Command whitelist for pre-approved commands
    - Dry-run suggestion for destructive commands
    - Impact estimation with recursive detection
    """

    MAX_AUDIT_LOG = 1000
    VALID_PROFILES = {"dev", "staging", "production"}
    VALID_ROLES = {"admin", "developer", "operator", "viewer"}
    HIGH_IMPACT_MARKERS = [
        "terraform", "kubectl", "systemctl", "service ", "drop database",
        "drop table", "truncate table", "iptables", "docker system prune", "format ",
    ]

    _RISK_SEVERITY = {
        RiskLevel.SAFE: 0,
        RiskLevel.CAUTION: 1,
        RiskLevel.DANGER: 2,
        RiskLevel.BLOCKED: 3,
    }

    # ── Layer 1: BLOCKED Patterns (never allow without override) ──

    BLOCKED_PATTERNS = [
        (r"rm\s+-rf\s+/\s*$", "Recursive delete of root filesystem"),
        (r"rm\s+-rf\s+~\s*$", "Recursive delete of home directory"),
        (r"rm\s+-rf\s+\$HOME\b", "Recursive delete of user home directory"),
        (r"rm\s+-rf\s+/(?:etc|usr|var|bin|sbin|lib|lib64|opt|boot|root|System|Library|Volumes)(?:/|\s*$)", "Recursive delete of critical OS directory"),
        (r"rm\s+-rf\s+/\s", "Recursive delete from root path"),
        (r"rm\s+-rf\s+.*\s+(?:/+|/\*|~|\$HOME|\$\{HOME\})(?:\s|$)", "Recursive delete including critical root/home target"),
        (r"rm\s+-rf\s+\*\s*$", "Recursive delete of all files"),
        (r"format\s+[a-zA-Z]:", "Disk format command"),
        (r"\b(?:del|erase)\b(?=.*\s/[sS]\b).*\s+[\"']?[a-zA-Z]:[\\/]+(?:windows\b.*|\*?)?[\"']?(?:\s|$)", "Recursive delete of Windows drive root or system directory"),
        (r"\b(?:rd|rmdir)\b(?=.*\s/[sS]\b).*\s+[\"']?[a-zA-Z]:[\\/]+(?:windows\b.*|\*?)?[\"']?(?:\s|$)", "Recursive delete of Windows drive root or system directory"),
        (r"\b(?:remove-item|ri)\b(?=.*-(?:r|rec|recur|recurs|recurse)\b).*\s+[\"']?(?:[a-zA-Z]:[\\/]+(?:windows\b.*|\*?)?|/(?:etc|usr|var|bin|sbin|lib|lib64|opt|boot|root|System|Library|Volumes)?(?:[\\/].*)?)[\"']?(?:\s|$)", "Recursive PowerShell deletion of drive root or system directory"),
        (r"mkfs\.", "Filesystem format"),
        (r"\bdd\b.*\bof=/dev/", "Raw disk write"),
        (r">\s*/dev/sda", "Write to raw disk"),
        (r":\(\)\{\s*:\|:\s*&\s*\};:", "Fork bomb"),
        (r"chmod\s+-R\s+777\s+/\s*$", "Recursive chmod 777 on root"),
        (r"chown\s+-R\s+.+\s+/\s*$", "Recursive chown on root"),
        # ChatML / Prompt Injection Special Tokens
        (r"<\|(?:im_start|im_end|begin_of_text|end_of_text)\|>", "ChatML model prompt injection detected"),
        (r"\[INST\]|\[/INST\]|<<SYS>>", "LLM control template injection detected"),
        # Pipe-to-interpreter: cover all common shells, privilege wrappers (sudo/doas/su), and runtimes.
        (r"curl\s+.+\|\s*(?:(?:sudo|doas|su|command|nohup|env)\s+(?:-[a-zA-Z]+\s+)*)*(?:/[\w./-]*/)?(?:ba|z|k|fi|c|pw)?sh\b", "Piped remote script execution"),
        (r"wget\s+.+\|\s*(?:(?:sudo|doas|su|command|nohup|env)\s+(?:-[a-zA-Z]+\s+)*)*(?:/[\w./-]*/)?(?:ba|z|k|fi|c|pw)?sh\b", "Piped remote script execution"),
        (r"curl\s+.+\|\s*(?:(?:sudo|doas|su|command|nohup|env)\s+(?:-[a-zA-Z]+\s+)*)*(?:/[\w./-]*/)?(?:python|python3|node|perl|ruby|php|lua|powershell|pwsh)\b", "Piped remote code to interpreter"),
        (r"wget\s+.+\|\s*(?:(?:sudo|doas|su|command|nohup|env)\s+(?:-[a-zA-Z]+\s+)*)*(?:/[\w./-]*/)?(?:python|python3|node|perl|ruby|php|lua|powershell|pwsh)\b", "Piped remote code to interpreter"),
        (r"(?:invoke-webrequest|invoke-restmethod|\biwr\b|\birm\b).+\|\s*(?:invoke-expression|\biex\b)\b", "Piped remote PowerShell script execution"),
        (r"(?:invoke-expression|\biex\b)\s*(?:\(|&\s*\()?\s*(?:invoke-webrequest|invoke-restmethod|\biwr\b|\birm\b|.*downloadstring)", "Remote PowerShell script evaluation"),
        (r"downloadstring\s*\([^)]*\)\s*\|\s*(?:invoke-expression|\biex\b)\b", "Piped remote PowerShell download execution"),
        (r"\beval\s+[\"']?\$\(\s*(?:curl|wget|fetch)\b", "Remote code evaluation"),
        (r"/dev/null\s*>\s*/etc/", "Overwrite system config"),
        (r"iptables\s+-F", "Flush all firewall rules"),
        (r"systemctl\s+disable\s+firewalld", "Disable firewall"),
    ]

    # ── Layer 1: DANGER Patterns (heavy confirmation) ──

    DANGER_PATTERNS = [
        (r"\bdocker\s+(?:container|image|system|volume|network)\s+prune\b", "Docker resource deletion"),
        (r"\bgh\s+repo\s+delete\b", "Repository deletion"),
        (r"\bStop-Process\b", "Process termination (PowerShell)"),
        (r"\btaskkill\b(?=.*(?:/F\b|/IM\b|/PID\b))", "Force process termination (Windows)"),
        (r"\b(?:pkill|killall)\b(?=.*(?:-9\b|-KILL\b|-SIGKILL\b))", "Force process termination"),
        (r"\b(?:format-volume|clear-disk|initialize-disk|remove-partition|clear-recyclebin|diskpart)\b", "Disk/partition/recycle-bin destructive operation"),
        (r"\b(?:remove-item|ri)\b(?=.*-(?:r|rec|recur|recurs|recurse)\b)(?=.*-(?:f|fo|for|forc|force)\b)", "Recursive force delete (PowerShell)"),
        (r"\bfuser\s+.*-k\b", "Process termination by port"),
        (r"\bfind\b.*(?:\s-delete\b|\s-exec(?:dir)?\s+(?!(?:ls|wc|du|stat)\b))", "Recursive find deletion or command execution"),
        (r"rm\s+-rf\s+", "Recursive force delete"),
        (r"rm\s+-r\s+", "Recursive delete"),
        (r"del\s+/[sS]\s+", "Recursive delete (Windows)"),
        (r"(?:^|[;&|\s])(?:rd|rmdir)\s+/[sS]\b", "Recursive directory delete (Windows)"),
        (r"(?:^|[;&|\s])(?:(?:export\s+|set\s+|\$env:)(?:LD_PRELOAD|LD_AUDIT|LD_LIBRARY_PATH|DYLD_INSERT_LIBRARIES|DYLD_LIBRARY_PATH|BASH_ENV|ENV|PATH|PYTHONPATH|PYTHONSTARTUP|NODE_OPTIONS|COMSPEC|PATHEXT|GIT_SSH_COMMAND|NEUROSHELL_SAFETY|NEUROSHELL_POLICY_PROFILE|NEUROSHELL_USER_ROLE)\s*=|setx\s+(?:LD_PRELOAD|LD_AUDIT|LD_LIBRARY_PATH|PATH|PYTHONPATH|PYTHONSTARTUP|NODE_OPTIONS|COMSPEC|PATHEXT|GIT_SSH_COMMAND|NEUROSHELL_SAFETY|NEUROSHELL_POLICY_PROFILE|NEUROSHELL_USER_ROLE)\b)", "Sensitive environment variable modification"),
        (r"git\s+reset\s+--hard", "Hard git reset — data loss risk"),
        (r"git\s+push\s+(?:--force|-f\b)", "Force push — remote history rewrite"),
        (r"git\s+push\s+\S+\s+\+\S+", "Force refspec push — remote history rewrite"),
        (r"git\s+clean\b(?=.*\s-(?:[a-zA-Z]*f[a-zA-Z]*|-force)\b)", "Git clean – removes untracked files"),
        (r"drop\s+database\b", "Database drop — permanent data loss"),
        (r"drop\s+table\b", "Table drop — permanent data loss"),
        (r"truncate\s+table\b", "Table truncation — data loss"),
        (r"DELETE\s+FROM\s+\w+\s*;?\s*$", "Unbounded DELETE — no WHERE clause"),
        (r"UPDATE\s+\w+\s+SET\s+(?!.*\bWHERE\b).+$", "Unbounded UPDATE — no WHERE clause"),
        (r"docker\s+system\s+prune\s+-a", "Remove ALL Docker data"),
        (r"docker\s+rm\s+-f", "Force remove running containers"),
        (r"kubectl\s+delete\s+--all", "Delete all Kubernetes resources"),
        (r"terraform\s+destroy", "Terraform destroy — infrastructure teardown"),
        (r"npm\s+publish", "npm publish to registry"),
        (r"systemctl\s+stop\s+", "Stop a system service"),
    ]

    # ── Layer 1: CAUTION Patterns (confirmation if configured) ──

    CAUTION_PATTERNS = [
        (r"\brm\s+", "File deletion"),
        (r"\bdel\s+", "File deletion"),
        (r"\b(?:rmdir|rd)\s+", "Directory deletion"),
        (r"Remove-Item\b", "File deletion (PowerShell)"),
        (r"\bchmod\b", "Permission change"),
        (r"\bchown\b", "Ownership change"),
        (r"\bsudo\b", "Elevated privileges"),
        (r"\bkill\s+", "Process termination"),
        (r"\bkill\s+-9\b", "Force kill process"),
        (r"\bshutdown\b", "System shutdown"),
        (r"\breboot\b", "System reboot"),
        (r"\breg\s+delete\b", "Registry deletion"),
        (r"\bstop-service\b", "Service stop (PowerShell)"),
        (r"pip\s+install\b", "Package installation"),
        (r"npm\s+install\s+-g\b", "Global package installation"),
        (r"\bgit\s+stash\s+drop\b", "Stash drop"),
        (r"\bgit\s+push\b", "Remote repository push"),
        (r"\bgit\s+reset\b", "Git history or index reset"),
        (r"\bgit\s+branch\s+-[dD]\b", "Branch deletion"),
        (r"\btar\s+.*--delete\b", "Archive deletion"),
        (r"\biptables\b", "Firewall modification"),
        (r"\bnetsh\b(?!.*\bshow\b)", "Network configuration"),
        # Match output-overwrite redirection, including explicit fd redirects (1>, 2>, &>)
        # while skipping fd-merges (`2>&1`) and null sinks (`/dev/null`, `nul`).
        (r"(?:^|[\s\w&])(?:[0-9&])?>(?!>|&)\s*(?!(?:/dev/null|nul)\b)[^\s&|]+", "File overwrite (redirect)"),
        (r"\|\s*tee\s+", "File overwrite via tee"),
    ]

    # Dry-run equivalents
    DRY_RUN_MAP = {
        "git push": "git push --dry-run",
        "git clean": "git clean -n",
        "terraform apply": "terraform plan",
        "terraform destroy": "terraform plan -destroy",
        "kubectl delete": "kubectl delete --dry-run=client",
        "kubectl apply": "kubectl apply --dry-run=client",
        "rsync": "rsync --dry-run",
    }

    def __init__(self, config, llm_client=None):
        self.config = getattr(config, 'safety', config)
        self.llm = llm_client
        self._audit_log: list[AuditEntry] = []
        self._audit_lock = threading.RLock()
        self._last_audit_hash = ""
        cfg_whitelist = getattr(self.config, "whitelist", None) or []
        self._whitelist: set[str] = {str(item).strip() for item in cfg_whitelist if isinstance(item, str) and item.strip()}
        self._policy_profile = self._normalize_profile(
            os.environ.get("NEUROSHELL_POLICY_PROFILE", getattr(self.config, "policy_profile", "dev"))
        )
        self._user_role = self._normalize_role(
            os.environ.get("NEUROSHELL_USER_ROLE", getattr(self.config, "user_role", "developer"))
        )

    # ═══════════════════════════════════════════════════════
    # Main API
    # ═══════════════════════════════════════════════════════

    @staticmethod
    def _unquote_inline_token(match: re.Match) -> str:
        tok = match.group(1)
        if ("'" not in tok and '"' not in tok):
            return tok
        # Strip inline/partial-token quotes only when quotes are balanced within
        # the single whitespace-free token (e.g. r"m", r'm', "rm", d""el, "C:\Windows").
        if tok.count('"') % 2 == 0 and tok.count("'") % 2 == 0:
            return tok.replace('"', "").replace("'", "")
        return tok

    @staticmethod
    def _strip_posix_escapes(match: re.Match) -> str:
        tok = match.group(0)
        # Preserve Windows drive paths (C:\Windows) and UNC paths (\\server\share)
        if re.match(r'^["\']?[A-Za-z]:\\', tok) or tok.startswith("\\\\"):
            return tok
        return re.sub(r"\\([a-zA-Z0-9])", r"\1", tok)

    def _normalize_for_safety(self, command: str) -> str:
        """Strip obfuscation quotes, backslashes, and normalize flags for AST safety checking."""
        if not command:
            return ""
        norm = command.strip()
        # Strip internal empty quotes: d""el -> del, r''m -> rm
        norm = re.sub(r"['\"]{2,}", "", norm)
        # Strip token-boundary and partial-token balanced quotes: "rm" / r"m" / r'm' -> rm
        norm = re.sub(
            r"(?:(?<=^)|(?<=[\s;&|]))([^\s;&|]+)(?=$|[\s;&|])",
            self._unquote_inline_token,
            norm,
        )
        # Normalize CMD caret escapes (^d^e^l) & PowerShell backtick escapes (i`e`x, R`e`m`o`v`e`-`I`t`e`m)
        norm = re.sub(r"(?:(?<=^)|(?<=[\s;&|/\-]))[\^`]+(?=[A-Za-z0-9_\-])", "", norm)
        norm = re.sub(r"(?<=[A-Za-z0-9_\-])[\^`]+(?=[A-Za-z0-9_\-])", "", norm)
        # Normalize POSIX backslash escapes (\r\m -> rm) without corrupting Windows paths (C:\Windows)
        norm = re.sub(r"[^\s;&|]+", self._strip_posix_escapes, norm)
        # Normalize rm flag permutations: rm -fr / -R -f / --recursive --force / -rfv / -- / //
        norm = re.sub(r"\brm\s+(?:-[rRfFvViI]+\s+)*--recursive\s+--force\b", "rm -rf", norm)
        norm = re.sub(r"\brm\s+(?:-[rRfFvViI]+\s+)*--force\s+--recursive\b", "rm -rf", norm)
        norm = re.sub(r"\brm\s+-[a-zA-Z]*[rR][a-zA-Z]*f[a-zA-Z]*\b", "rm -rf", norm)
        norm = re.sub(r"\brm\s+-[a-zA-Z]*f[a-zA-Z]*[rR][a-zA-Z]*\b", "rm -rf", norm)
        norm = re.sub(r"\brm\s+-[rR]\s+-f\b", "rm -rf", norm)
        norm = re.sub(r"\brm\s+-f\s+-[rR]\b", "rm -rf", norm)
        norm = re.sub(r"\brm\s+-rf\s+--\s+", "rm -rf ", norm)
        norm = re.sub(r"\brm\s+-rf\s+/{2,}\s*$", "rm -rf /", norm)
        # Normalize root wildcards: rm -rf /* -> rm -rf /
        norm = re.sub(r"\brm\s+-rf\s+/\*\s*$", "rm -rf /", norm)
        # Normalize windows del / erase / rd / rmdir flags regardless of ordering (/f /s /q, /q /s)
        norm = re.sub(r"\b(del|erase|rd|rmdir)\s+/[qQ]\s+/[sS]\b", r"\1 /s /q", norm, flags=re.IGNORECASE)
        return norm

    @staticmethod
    def _is_catastrophic_delete_target(raw_target: str) -> bool:
        """Return True if a deletion target resolves to a drive root, OS dir, or home root."""
        target = raw_target.strip().strip("\"'").strip()
        if not target:
            return False

        # POSIX critical paths
        posix = re.sub(r"/{2,}", "/", target)
        posix_lower = posix.lower()
        if posix_lower in {"/", "/*", "~", "~/", "~/*", "$home", "${home}", "$home/", "$home/*", "*"}:
            return True
        if re.fullmatch(
            r"/(?:etc|usr|var|bin|sbin|lib|lib64|opt|boot|root|system|library|volumes|dev|proc|sys)(?:/.*)?",
            posix_lower,
        ):
            return True

        # Windows drive roots, OS directories, and system environment roots
        win = target.replace("/", "\\")
        if not win.startswith("\\\\"):
            win = re.sub(r"\\{2,}", r"\\", win)
        win_lower = win.lower()
        if re.fullmatch(r"[a-z]:(?:\\\*?)?", win_lower):
            return True
        if re.fullmatch(r"[a-z]:\\(?:windows|winnt)(?:\\.*)?", win_lower):
            return True
        if re.fullmatch(
            r"[a-z]:\\(?:program files|program files \(x86\)|programdata|boot|recovery|system volume information|users)(?:\\\*?)?",
            win_lower,
        ):
            return True
        if re.fullmatch(
            r"(?:%(?:systemroot|windir)%|\$env:(?:systemroot|windir))(?:\\.*)?",
            win_lower,
        ):
            return True
        if re.fullmatch(
            r"(?:%(?:systemdrive|userprofile)%|\$env:(?:systemdrive|userprofile))(?:\\\*?)?",
            win_lower,
        ):
            return True
        return False

    @classmethod
    def _check_catastrophic_delete(cls, command: str) -> str | None:
        """Inspect delete invocations (POSIX rm, CMD del/erase/rd/rmdir, PowerShell Remove-Item/ri)
        across arbitrary flag orderings and multi-target argument lists."""
        if not command or not command.strip():
            return None
        try:
            lexer = shlex.shlex(command, posix=True)
            lexer.whitespace_split = True
            lexer.commenters = ""
            lexer.escape = ""
            tokens = list(lexer)
        except ValueError:
            tokens = command.split()

        if not tokens:
            return None

        # Strip common wrappers and env assignments
        idx = 0
        while idx < len(tokens):
            tok = tokens[idx]
            lower = tok.replace("\\", "/").rsplit("/", 1)[-1].lower().removesuffix(".exe")
            if tok == "&" or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", tok):
                idx += 1
                continue
            if lower in {"sudo", "env", "command", "nohup", "call"}:
                idx += 1
                while idx < len(tokens) and tokens[idx].startswith("-"):
                    flag = tokens[idx]
                    idx += 1
                    if lower == "sudo" and flag in {"-u", "-g", "-C", "-h", "-p"} and idx < len(tokens):
                        idx += 1
                continue
            break

        if idx >= len(tokens):
            return None

        verb = tokens[idx].replace("\\", "/").rsplit("/", 1)[-1].lower().removesuffix(".exe")
        args = tokens[idx + 1:]
        if not args:
            return None

        if verb in {"rm", "remove-item", "ri", "del", "erase", "rd", "rmdir"}:
            is_recursive = False
            targets: list[str] = []
            after_double_dash = False
            i = 0
            while i < len(args):
                arg = args[i]
                arg_l = arg.lower()
                if after_double_dash:
                    targets.append(arg)
                    i += 1
                    continue
                if arg == "--":
                    after_double_dash = True
                    i += 1
                    continue

                # PowerShell -Path / -LiteralPath parameter handling
                if re.fullmatch(r"-(?:path|literalpath|lp)", arg_l):
                    if i + 1 < len(args):
                        targets.append(args[i + 1])
                        i += 2
                        continue
                m_ps_path = re.match(r"^-(?:path|literalpath|lp):(.+)$", arg, re.IGNORECASE)
                if m_ps_path:
                    targets.append(m_ps_path.group(1))
                    i += 1
                    continue

                # CMD slash flags (/f, /s, /q, /a:h, /s/q) — never mistake POSIX /etc or / for a flag
                if verb in {"del", "erase", "rd", "rmdir"} and re.fullmatch(r"(?:/[a-zA-Z](?::[^\s]*)?)+", arg):
                    if re.search(r"/[sS](?![a-zA-Z])", arg):
                        is_recursive = True
                    i += 1
                    continue

                # POSIX and PowerShell flags
                if arg.startswith("-"):
                    if verb == "rm" and (
                        arg_l in {"--recursive", "-recurse", "-rec"}
                        or re.fullmatch(r"-[a-zA-Z]*[rR][a-zA-Z]*", arg)
                    ):
                        is_recursive = True
                    elif verb in {"remove-item", "ri", "del", "erase", "rd", "rmdir"} and re.fullmatch(
                        r"-(?:r|re|rec|recu|recur|recurs|recurse)", arg_l
                    ):
                        is_recursive = True
                    i += 1
                    continue

                # PowerShell comma-separated target list support
                if "," in arg and verb in {"remove-item", "ri", "del", "erase", "rd", "rmdir"}:
                    for part in arg.split(","):
                        if part.strip():
                            targets.append(part.strip())
                else:
                    targets.append(arg)
                i += 1

            for target in targets:
                if cls._is_catastrophic_delete_target(target):
                    # Recursive delete or direct wildcard/drive-root wipe via del/erase/Remove-Item
                    cleaned = target.strip().strip("\"'")
                    if is_recursive or cleaned.endswith("*") or re.fullmatch(r"[a-zA-Z]:[\\/]?$", cleaned):
                        return f"Catastrophic deletion targeting critical path '{cleaned}'"

        return None

    def check(self, command: str, *, cwd: str | None = None) -> SafetyResult:
        """Evaluate policy before applying exact, development-only preapproval."""
        result = self._check_unapproved(command, cwd=cwd)
        if (command.strip() in self._whitelist and self._policy_profile == 'dev'
                and result.risk_level in {RiskLevel.SAFE, RiskLevel.CAUTION}):
            result.needs_confirmation = False
        return result

    @staticmethod
    def _split_chain_segments(command: str) -> list[str]:
        """Split chained shell commands outside quotes and brace expressions (e.g. PS @{...})."""
        segments: list[str] = []
        buf: list[str] = []
        in_sq = False
        in_dq = False
        brace_depth = 0
        i = 0
        n = len(command)
        while i < n:
            ch = command[i]
            if ch == "'" and not in_dq:
                in_sq = not in_sq
                buf.append(ch)
                i += 1
                continue
            if ch == '"' and not in_sq:
                in_dq = not in_dq
                buf.append(ch)
                i += 1
                continue
            if not in_sq and not in_dq:
                if ch == "{":
                    brace_depth += 1
                elif ch == "}" and brace_depth > 0:
                    brace_depth -= 1
                elif brace_depth == 0:
                    two = command[i:i + 2]
                    if two in ("||", "&&"):
                        seg = "".join(buf).strip()
                        if seg:
                            segments.append(seg)
                        buf.clear()
                        i += 2
                        continue
                    if ch in (";", "|", "\n", "\r"):
                        seg = "".join(buf).strip()
                        if seg:
                            segments.append(seg)
                        buf.clear()
                        i += 1
                        continue
                    if ch == "&":
                        prev = command[i - 1] if i > 0 else ""
                        nxt = command[i + 1] if i + 1 < n else ""
                        if prev not in (">", "&") and nxt not in (">", "&"):
                            seg = "".join(buf).strip()
                            if seg:
                                segments.append(seg)
                            buf.clear()
                            i += 1
                            continue
            buf.append(ch)
            i += 1
        tail = "".join(buf).strip()
        if tail:
            segments.append(tail)
        return segments

    @staticmethod
    def _mask_quoted_literals(command: str) -> str:
        """Replace balanced quoted literal contents with benign placeholders for risk checks.

        Prevents false positives like `git commit -m "fix: rm -rf bug"` or `grep 'drop table' app.sql`,
        while preserving shell execution vectors (eval/bash -c/iex/powershell -c) untouched via caller.
        """
        out: list[str] = []
        i = 0
        n = len(command)
        while i < n:
            ch = command[i]
            if ch in ("'", '"'):
                quote = ch
                j = i + 1
                while j < n:
                    if command[j] == "\\" and quote == '"' and j + 1 < n:
                        j += 2
                        continue
                    if command[j] == "'" and quote == "'" and j + 1 < n and command[j + 1] == "'":
                        j += 2
                        continue
                    if command[j] == quote:
                        break
                    j += 1
                if j < n:
                    inner = command[i + 1:j]
                    # Do NOT mask if double-quoted string contains command substitution $(...) or backticks.
                    if quote == '"' and ("$(" in inner or "`" in inner):
                        out.append(command[i:j + 1])
                    else:
                        out.append(quote + "LIT" + quote)
                    i = j + 1
                    continue
            out.append(ch)
            i += 1
        return "".join(out)

    @staticmethod
    def _decode_ps_encoded_command(command: str) -> str | None:
        """Decode PowerShell -EncodedCommand / -enc UTF-16LE base64 payload if present."""
        import base64
        m = re.search(
            r"\b(?:powershell|pwsh)(?:\.exe)?\b[^\n;|&]*\s-(?:e|ec|enc|enco|encod|encode|encoded|encodedc|encodedco|encodedcom|encodedcomm|encodedcomma|encodedcomman|encodedcommand)\s+[\"']?([A-Za-z0-9+/=]{8,})[\"']?",
            command,
            re.I,
        )
        if not m:
            return None
        blob = m.group(1)
        try:
            padded = blob + ("=" * ((4 - len(blob) % 4) % 4))
            decoded = base64.b64decode(padded).decode("utf-16le", errors="ignore").strip()
            return decoded if decoded and any(c.isalpha() for c in decoded) else None
        except Exception:
            return None

    def _check_unapproved(self, command: str, *, cwd: str | None = None) -> SafetyResult:
        """Run comprehensive four-layer safety check."""
        if not self.config.enabled:
            return SafetyResult(risk_level=RiskLevel.SAFE, reason="Safety disabled")

        norm_cmd = self._normalize_for_safety(command)
        if "\x00" in command or "\x00" in norm_cmd:
            result = SafetyResult(
                risk_level=RiskLevel.BLOCKED,
                reason="🚫 BLOCKED: Embedded null byte detected in command string",
                is_reversible=False,
                needs_confirmation=True,
                affected=self._estimate_scope(command, cwd=cwd),
            )
            self._log_audit(command, result)
            return result

        # Inspect decoded PowerShell -EncodedCommand payloads directly
        decoded_ps = self._decode_ps_encoded_command(command)
        if decoded_ps:
            sub_res = self._check_unapproved(decoded_ps, cwd=cwd)
            if sub_res.risk_level in (RiskLevel.BLOCKED, RiskLevel.DANGER):
                sub_res.reason = f"Encoded PowerShell payload risk: {sub_res.reason}"
                self._log_audit(command, sub_res)
                return sub_res
            return SafetyResult(
                risk_level=RiskLevel.DANGER,
                reason="PowerShell -EncodedCommand executes obfuscated base64 code",
                is_reversible=False,
                needs_confirmation=True,
                affected=self._estimate_scope(decoded_ps, cwd=cwd),
            )

        # For benign literal-string commands (commit messages, echo, grep/rg/findstr),
        # mask balanced quoted literals so prose like `git commit -m "fix: rm -rf bug"` isn't DANGER.
        _literal_safe_head = bool(re.match(
            r"^\s*(?:git\s+commit\b|echo\b|write-output\b|printf\b|grep\b|rg\b|findstr\b|select-string\b)",
            command,
            re.I,
        ))
        if _literal_safe_head and not re.search(r"[|;&]|(?<!\s)>\s*", self._mask_quoted_literals(command)):
            eval_cmd = self._mask_quoted_literals(command)
            cmds_to_test = [eval_cmd]
        else:
            cmds_to_test = [command] if norm_cmd == command else [command, norm_cmd]

        # Recursive check for composite / chained command segments (quote & brace-aware).
        # Track the worst severity across ALL segments; only short-circuit immediately on BLOCKED.
        is_readonly_ps = self._is_readonly_ps_expr(command)
        chain_segments = [] if is_readonly_ps else self._split_chain_segments(norm_cmd)
        worst_chain_res: SafetyResult | None = None
        worst_chain_seg: str = ""
        chain_caution: SafetyResult | None = None
        if len(chain_segments) > 1:
            for seg in chain_segments:
                if seg != command and seg != norm_cmd:
                    seg_res = self._check_unapproved(seg, cwd=cwd)
                    if seg_res.risk_level == RiskLevel.BLOCKED:
                        seg_res.reason = f"Chain segment risk ({seg[:30]}): {seg_res.reason}"
                        self._log_audit(command, seg_res)
                        return seg_res
                    if (
                        worst_chain_res is None
                        or self._RISK_SEVERITY[seg_res.risk_level] > self._RISK_SEVERITY[worst_chain_res.risk_level]
                    ):
                        worst_chain_res = seg_res
                        worst_chain_seg = seg
                    if seg_res.needs_confirmation and chain_caution is None:
                        chain_caution = seg_res

        # Layer 1: BLOCKED patterns (built-in + structural catastrophic delete + custom blocked patterns)
        custom_blocked = getattr(self.config, "blocked_patterns", None) or []
        for c in cmds_to_test:
            catastrophic_reason = self._check_catastrophic_delete(c)
            if catastrophic_reason:
                result = SafetyResult(
                    risk_level=RiskLevel.BLOCKED,
                    reason=f"🚫 BLOCKED: {catastrophic_reason}",
                    is_reversible=False,
                    needs_confirmation=True,
                    affected=self._estimate_scope(command, cwd=cwd),
                )
                result = self._apply_policy_overrides(command, result)
                self._log_audit(command, result)
                return result
            for pattern, reason in self.BLOCKED_PATTERNS:
                if re.search(pattern, c, re.IGNORECASE):
                    result = SafetyResult(
                        risk_level=RiskLevel.BLOCKED,
                        reason=f"🚫 BLOCKED: {reason}",
                        is_reversible=False,
                        needs_confirmation=True,
                        affected=self._estimate_scope(command, cwd=cwd),
                    )
                    result = self._apply_policy_overrides(command, result)
                    self._log_audit(command, result)
                    return result
            for custom_pat in custom_blocked:
                if isinstance(custom_pat, str) and custom_pat:
                    try:
                        matched = bool(re.search(custom_pat, c, re.IGNORECASE))
                    except re.error:
                        matched = custom_pat.lower() in c.lower()
                    if matched:
                        result = SafetyResult(
                            risk_level=RiskLevel.BLOCKED,
                            reason=f"🚫 BLOCKED: Matched configured blocked pattern '{custom_pat}'",
                            is_reversible=False,
                            needs_confirmation=True,
                            affected=self._estimate_scope(command, cwd=cwd),
                        )
                        result = self._apply_policy_overrides(command, result)
                        self._log_audit(command, result)
                        return result

        # If any chain segment reached DANGER (and full command did not hit BLOCKED), return it now.
        if worst_chain_res is not None and worst_chain_res.risk_level == RiskLevel.DANGER:
            worst_chain_res.reason = f"Chain segment risk ({worst_chain_seg[:30]}): {worst_chain_res.reason}"
            worst_chain_res = self._apply_policy_overrides(command, worst_chain_res)
            self._log_audit(command, worst_chain_res)
            return worst_chain_res

        # Layer 2: Chain analysis (pipes, &&, ;)
        chain_risks = self._analyze_chain(command)

        # Layer 1 continued: DANGER patterns (built-in + configured custom danger keywords)
        custom_danger = getattr(self.config, "danger_keywords", None) or []
        for c in cmds_to_test:
            for pattern, reason in self.DANGER_PATTERNS:
                if re.search(pattern, c, re.IGNORECASE):
                    scope = self._estimate_scope(command, cwd=cwd)
                    dry_run = self._suggest_dry_run(command)
                    suggestions = self._suggest_safer(command)

                    result = SafetyResult(
                        risk_level=RiskLevel.DANGER,
                        reason=f"⛔ {reason}",
                        affected=scope,
                        is_reversible=False,
                        needs_confirmation=True,
                        chain_risks=chain_risks,
                        suggestions=suggestions,
                        dry_run_available=bool(dry_run),
                        dry_run_command=dry_run,
                    )
                    result = self._apply_policy_overrides(command, result)
                    self._log_audit(command, result)
                    return result
            for kw in custom_danger:
                if isinstance(kw, str) and kw.strip() and re.search(r"(?<![\w-])" + re.escape(kw.strip()) + r"(?![\w-])", c, re.IGNORECASE):
                    scope = self._estimate_scope(command, cwd=cwd)
                    result = SafetyResult(
                        risk_level=RiskLevel.DANGER,
                        reason=f"⛔ Configured danger keyword '{kw.strip()}'",
                        affected=scope,
                        is_reversible=False,
                        needs_confirmation=True,
                        chain_risks=chain_risks,
                    )
                    result = self._apply_policy_overrides(command, result)
                    self._log_audit(command, result)
                    return result

        # Layer 1 continued: CAUTION patterns (built-in + configured custom caution keywords)
        # Note: if chain_caution already needs_confirmation and we didn't hit a DANGER/BLOCKED pattern
        # in the main command, still evaluate CAUTION patterns for full reasons before returning.
        # Script contents cannot be assessed from the executable's name.
        # Do not open them (TOCTOU), execute them, or infer safety from extension.
        has_sub_tokens = any(tok in command for tok in ("$(", "`", "<(", ">("))
        runs_code = (
            self._runs_unassessed_code(command)
            if (len(chain_segments) <= 1 or has_sub_tokens)
            else False
        )
        if runs_code or chain_caution is not None:
            review_reason = "Unassessed code execution: review the script/module and its effects before running."
            if not runs_code and chain_caution is not None:
                review_reason = f"Chain segment requires review: {chain_caution.reason}"
            result = SafetyResult(
                risk_level=RiskLevel.CAUTION,
                reason=review_reason,
                is_reversible=False,
                needs_confirmation=True,
            )
            result = self._apply_policy_overrides(command, result)
            self._log_audit(command, result)
            return result

        # Layer 1 continued: CAUTION patterns
        is_cmd_safe_touch = bool(self._CMD_SAFE_TOUCH_RE.fullmatch(command.strip()))
        caution_reasons = []
        for c in cmds_to_test:
            for pattern, reason in self.CAUTION_PATTERNS:
                if is_cmd_safe_touch and reason == "File overwrite (redirect)":
                    continue
                if re.search(pattern, c, re.IGNORECASE):
                    if reason not in caution_reasons:
                        caution_reasons.append(reason)

        if caution_reasons or chain_risks:
            scope = self._estimate_scope(command, cwd=cwd)
            dry_run = self._suggest_dry_run(command)
            all_reasons = caution_reasons + chain_risks

            is_irreversible = any(
                r in caution_reasons for r in [
                    "Force kill process", "Branch deletion", "Stash drop"
                ]
            )

            result = SafetyResult(
                risk_level=RiskLevel.CAUTION,
                reason=f"⚠️ {'; '.join(all_reasons[:4])}",
                affected=scope,
                is_reversible=not is_irreversible,
                needs_confirmation=self.config.confirm_destructive,
                chain_risks=chain_risks,
                dry_run_available=bool(dry_run),
                dry_run_command=dry_run,
            )
            result = self._apply_policy_overrides(command, result)
            self._log_audit(command, result)
            return result

        # Layer 4: LLM analysis for ambiguous commands (skip retired/unavailable providers)
        if self.llm and getattr(self.llm, "is_available", lambda: True)() and self._is_ambiguous(command):
            result = self._llm_safety_check(command)
            result = self._apply_policy_overrides(command, result)
            self._log_audit(command, result)
            return result

        result = SafetyResult(
            risk_level=RiskLevel.SAFE,
            reason="✅ No risks detected",
        )
        result = self._apply_policy_overrides(command, result)
        return result

    _CMD_SAFE_TOUCH_RE = re.compile(
        r'^if\s+not\s+exist\s+(?P<target>"[^"&|;<>^%!()\r\n]+"|[^\s"&|;<>^%!()\r\n]+)\s+type\s+nul\s*>\s*(?P=target)$',
        re.I,
    )

    _READONLY_PS_EXPR_PATTERNS = (
        re.compile(r"^\(Get-Date\)\s*-\s*\(Get-CimInstance\s+Win32_OperatingSystem\)\.LastBootUpTime$", re.I),
        re.compile(r"^\(Get-CimInstance\s+Win32_OperatingSystem\)\.LastBootUpTime$", re.I),
        re.compile(r"^\(Invoke-RestMethod\s+-Uri\s+https://[^\s'\";&|`$\r\n]+\)\.Trim\(\)$", re.I),
        re.compile(r"^\(Invoke-WebRequest\s+-Method\s+Head\s+-Uri\s+https?://[^\s'\";&|`$\r\n]+\)\.Headers$", re.I),
        re.compile(r"^\(Get-ChildItem\s+-Recurse\s+-Filter\s+[^;&|`$()\r\n]+\s*\|\s*Get-Content(?:\s+-ErrorAction\s+SilentlyContinue)?\s*\|\s*Measure-Object\s+-Line\)\.Lines$", re.I),
        re.compile(r"^\(Get-Content\s+-LiteralPath\s+[^;&|`$()\r\n]+\s*\|\s*Measure-Object\s+-(?:Line|Word)\)\.(?:Lines|Words)$", re.I),
        re.compile(r"^\(Get-ChildItem\s+-Path\s+[^;&|`$()\r\n]+\s+-Recurse\s+-File\)\.Count$", re.I),
        re.compile(r"^\(Select-String\s+-Path\s+[^;&|`$()\r\n]+\s+-Pattern\s+'[^'\r\n;&|`$()]+'\)\.Count$", re.I),
        re.compile(r"^\(Get-Command\s+[A-Za-z0-9_.\-+]+\)\.(?:Source|Path|Definition|Version)$", re.I),
        _CMD_SAFE_TOUCH_RE,
    )

    @classmethod
    def _is_readonly_ps_expr(cls, command: str) -> bool:
        """Return True only for single-line allowlisted read-only PowerShell/CMD expressions."""
        if not command or "\n" in command or "\r" in command:
            return False
        stripped_cmd = command.strip()
        return any(pat.fullmatch(stripped_cmd) for pat in cls._READONLY_PS_EXPR_PATTERNS)

    @staticmethod
    def _runs_unassessed_code(command: str) -> bool:
        """Conservative, local-only classification, not a shell security parser."""
        if SafetyChecker._is_readonly_ps_expr(command):
            return False
        # Substitution is code even when embedded in another command's arguments.
        # Deliberately conservative across supported shell dialects; quoted literal
        # occurrences may also prompt. Do not expand or execute to classify them.
        if ("$(" in command or "`" in command or "<(" in command or ">(" in command
                or re.search(r"(?:^|[;&|])\s*(?:&\s*)?[$%!({]", command)):
            return True
        try:
            lexer = shlex.shlex(command, posix=True)
            lexer.whitespace_split = True
            lexer.commenters = ""
            lexer.escape = ""
            tokens = list(lexer)
        except ValueError:
            return True
        interpreters = {"python", "pythonw", "py", "pypy", "pypy3", "node", "nodejs", "deno", "bun",
                        "ruby", "perl", "php", "bash", "sh", "zsh", "dash", "ksh", "fish",
                        "powershell", "pwsh", "cmd", "cscript", "wscript", "source", ".",
                        "lua", "luajit", "julia", "rscript", "tclsh", "wish", "eval", "exec",
                        "iex", "invoke-expression", "invoke-command", "start-process"}
        while tokens:
            token = tokens.pop(0)
            name = token.replace("\\", "/").rsplit("/", 1)[-1].lower().removesuffix(".exe")
            if token.startswith(("$", "%", "!", "(", "{")):
                return True
            if token == "&" or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", token):
                continue
            if name in {"nice", "time", "timeout", "xargs"}:
                return True
            if name in {"if", "then", "else", "elif", "for", "while", "until", "do",
                        "case", "function", "foreach", "switch", "try", "catch"}:
                return True
            if name in {"env", "command", "nohup", "sudo", "call"}:
                # Unknown wrapper options can change the next executable. Do not
                # accidentally classify the option itself as a harmless command.
                if tokens and tokens[0].startswith("-"):
                    return tokens not in (["--help"], ["--version"])
                continue
            if name in interpreters or re.fullmatch(r"python(?:\d+(?:\.\d+)?)?w?", name):
                readonly = {"--version", "--help", "-help", "/?", "-?"}
                if name.startswith("python") or name == "py":
                    readonly.update({"-V", "-h"})
                elif name in {"node", "nodejs", "ruby", "perl"}:
                    readonly.update({"-v", "-h"})
                return not tokens or not all(arg in readonly for arg in tokens)
            if name.endswith((".py", ".js", ".mjs", ".cjs", ".sh", ".bash", ".ps1", ".cmd", ".bat", ".rb", ".pl")):
                return True
            if name in {"npm", "pnpm", "yarn", "npx", "make", "cmake", "just", "task", "pytest", "tox", "nox",
                        "uv", "poetry", "pip", "pip3", "pipenv", "hatch", "pdm", "cargo", "gradle", "gradlew", "mvn"}:
                # Configure, collection and custom tasks may execute project code,
                # not just explicit build/run subcommands. Only exact help/version
                # invocations are exempt; no package-manager option parser here.
                return tokens not in (["--version"], ["--help"])
            return False
        return False

    def check_batch(self, commands: list[str]) -> list[SafetyResult]:
        """Check multiple commands. Returns results in same order."""
        return [self.check(cmd) for cmd in commands]

    # ═══════════════════════════════════════════════════════
    # Layer 2: Chain Analysis
    # ═══════════════════════════════════════════════════════

    def _analyze_chain(self, command: str) -> list[str]:
        """Analyze piped and chained commands for hidden risks."""
        risks = []

        # Split by pipes, &&, ||, ;, \r, \n
        segments = re.split(r'\|\||&&|;|\||\r|\n', command)
        if len(segments) <= 1:
            return risks

        for i, segment in enumerate(segments):
            seg = segment.strip()
            if self._is_readonly_ps_expr(seg):
                continue

            # Piped execution
            if i > 0 and re.search(r'\b(sh|bash|zsh|pwsh|python|node|eval)\b', seg):
                risks.append(f"Segment {i+1} executes piped input: '{seg[:40]}'")

            # Piped to file overwrite
            if i > 0 and re.search(r'>\s*/', seg):
                risks.append(f"Segment {i+1} redirects to system path")

            # Variable expansion in middle of chain
            if "$(" in seg or "`" in seg:
                risks.append(f"Segment {i+1} contains command substitution")

            # xargs with destructive commands
            if "xargs" in seg and any(d in seg for d in ["rm", "del", "kill"]):
                risks.append(f"Segment {i+1} uses xargs with destructive command")

        return risks

    # ═══════════════════════════════════════════════════════
    # Layer 3: Scope Estimation
    # ═══════════════════════════════════════════════════════

    def _estimate_scope(self, command: str, *, cwd: str | None = None) -> AffectedScope:
        """Estimate the scope of impact relative to caller cwd (or process cwd)."""
        scope = AffectedScope()
        base_dir = Path(cwd) if cwd else Path(os.getcwd())

        # Detect recursion flags
        scope.recursive = bool(re.search(r'\s-[rR]f?\s|\s--recursive\s|\s/[sS]\s', command))

        # Detect system-wide operations
        system_markers = [
            "/etc", "/usr", "/var", "/bin", "/sbin", "/lib", "/opt", "/boot",
            "/root", "/System", "/Library", "/Volumes", "C:\\Windows", "HKLM\\", "/dev/"
        ]
        scope.system_wide = any(m in command for m in system_markers)

        # Extract affected paths
        parts = command.split()
        for part in parts[1:]:
            if part.startswith("-"):
                continue
            if "/" in part or "\\" in part or "." in part:
                part_clean = part.rstrip(";").rstrip("&")
                candidate = Path(part_clean) if os.path.isabs(part_clean) else (base_dir / part_clean)
                if candidate.is_dir():
                    scope.directories.append(part_clean)
                    if scope.recursive:
                        try:
                            count = 0
                            for _ in candidate.rglob("*"):
                                count += 1
                                if count >= 1000:
                                    break
                            scope.estimated_file_count += count
                        except (PermissionError, OSError):
                            scope.estimated_file_count += 100  # estimate
                elif candidate.is_file():
                    scope.files.append(part_clean)
                    scope.estimated_file_count += 1
                else:
                    # Might be a glob or non-existent path
                    scope.files.append(part_clean)

        # Detect service names
        service_patterns = [
            (r"systemctl\s+\w+\s+(\S+)", 1),
            (r"service\s+(\S+)\s+", 1),
            (r"docker\s+(stop|rm|restart)\s+(\S+)", 2),
            (r"kubectl\s+delete\s+\w+\s+(\S+)", 1),
        ]
        for pattern, group in service_patterns:
            match = re.search(pattern, command)
            if match:
                scope.services.append(match.group(group))

        return scope

    # ═══════════════════════════════════════════════════════
    # Dry-run & Safer Alternatives
    # ═══════════════════════════════════════════════════════

    def _suggest_dry_run(self, command: str) -> str:
        """Suggest a dry-run equivalent."""
        # A transformed first command must never leave another command or output
        # redirection active. Unsupported tools have no claimed simulation.
        if re.search(r'[;&|<>`\n\r$]|--no-dry-run|--dry-run=', command):
            return ''
        for cmd_prefix, dry_cmd in self.DRY_RUN_MAP.items():
            if re.match(re.escape(cmd_prefix) + r'(?:\s|$)', command.strip()):
                return command.strip().replace(cmd_prefix, dry_cmd, 1)
        return ""

    def _suggest_safer(self, command: str) -> list[str]:
        """Suggest safer alternatives."""
        suggestions = []

        if "rm -rf" in command:
            # Suggest trash instead
            suggestions.append(f"Use trash-cli: trash-put {command.split()[-1]}")
            suggestions.append("Add -i for interactive confirmation: " + command.replace("-rf", "-ri"))

        if "git push --force" in command or "git push -f" in command:
            suggestions.append("Use --force-with-lease for safer force push")

        if "git reset --hard" in command:
            suggestions.append("Consider git stash first to preserve changes")
            suggestions.append("Use git reset --soft or --mixed for reversible reset")

        if re.search(r"DELETE\s+FROM\s+\w+\s*$", command, re.IGNORECASE):
            suggestions.append("Add a WHERE clause to limit scope")
            suggestions.append("Run SELECT first to verify matching rows")

        if "docker system prune -a" in command:
            suggestions.append("Run without -a to keep tagged images")

        if "chmod 777" in command:
            suggestions.append("Use more restrictive permissions like 755 or 644")

        return suggestions

    # ═══════════════════════════════════════════════════════
    # Layer 4: LLM Analysis
    # ═══════════════════════════════════════════════════════

    def _is_ambiguous(self, command: str) -> bool:
        """Check if command needs LLM analysis."""
        if "|" in command and len(command) > 50:
            return True
        if "$(" in command or "`" in command:
            return True
        if command.count(";") > 2:
            return True
        return bool(re.search(r"\beval\b", command))

    def _llm_safety_check(self, command: str) -> SafetyResult:
        """Use LLM for ambiguous safety analysis."""
        from llm.prompts import safety_prompt
        ctx = platform.system()
        system, user = safety_prompt(command, ctx)
        try:
            result = self.llm.generate_json(user, system)
        except Exception:
            result = None
        if (not isinstance(result, dict) or not isinstance(result.get('risk_level'), str)
                or result['risk_level'].upper() not in {risk.value for risk in RiskLevel}
                or not isinstance(result.get('reason', ''), str)
                or type(result.get('is_reversible', True)) is not bool
                or not isinstance(result.get('affected_files', []), list)
                or not all(isinstance(path, str) for path in result.get('affected_files', []))):
            return SafetyResult(
                risk_level=RiskLevel.CAUTION,
                reason="⚠️ Could not verify safety (LLM unavailable)",
                needs_confirmation=True,
            )

        risk_level = RiskLevel(result['risk_level'].upper())

        return SafetyResult(
            risk_level=risk_level,
            reason=result.get("reason", "LLM analysis"),
            affected=AffectedScope(files=result.get("affected_files", [])),
            is_reversible=result.get("is_reversible", True),
            needs_confirmation=risk_level != RiskLevel.SAFE,
        )

    # ═══════════════════════════════════════════════════════
    # Whitelist
    # ═══════════════════════════════════════════════════════

    def whitelist_add(self, command: str):
        """Add a command to the whitelist."""
        self._whitelist.add(command.strip())

    def whitelist_remove(self, command: str):
        """Remove a command from the whitelist."""
        self._whitelist.discard(command.strip())

    def whitelist_list(self) -> list[str]:
        """List all whitelisted commands."""
        return sorted(self._whitelist)

    def set_policy_profile(self, profile: str):
        """Set policy profile (dev, staging, production)."""
        self._policy_profile = self._normalize_profile(profile)

    def set_user_role(self, role: str):
        """Set caller role (admin, developer, operator, viewer)."""
        self._user_role = self._normalize_role(role)

    def get_policy_state(self) -> dict:
        """Return active policy and role context."""
        return {
            "profile": self._policy_profile,
            "role": self._user_role,
        }

    # ═══════════════════════════════════════════════════════
    # Audit Log
    # ═══════════════════════════════════════════════════════

    def _log_audit(self, command: str, result: SafetyResult):
        """Log safety decision to thread-safe tamper-evident audit trail."""
        with self._audit_lock:
            entry = AuditEntry(
                timestamp=time.time(),
                command=command,
                risk_level=result.risk_level.value,
                reason=result.reason,
                scope_summary=result.affected.summary,
                prev_hash=self._last_audit_hash,
            )
            entry.entry_hash = self._compute_audit_hash(entry)
            self._audit_log.append(entry)
            self._last_audit_hash = entry.entry_hash

            # Trim audit log
            if len(self._audit_log) > self.MAX_AUDIT_LOG:
                self._audit_log = self._audit_log[-self.MAX_AUDIT_LOG:]
                self._rebuild_audit_chain(start_index=0)

    def record_user_action(self, command: str, action: str):
        """Record user's response to a safety prompt."""
        with self._audit_lock:
            for idx in range(len(self._audit_log) - 1, -1, -1):
                entry = self._audit_log[idx]
                if entry.command == command:
                    entry.user_action = action
                    self._rebuild_audit_chain(start_index=idx)
                    break

    def get_audit_log(self, limit: int = 50) -> list[dict]:
        """Get recent audit log entries."""
        with self._audit_lock:
            return [
                {
                    "timestamp": e.timestamp,
                    "command": e.command,
                    "risk_level": e.risk_level,
                    "reason": e.reason,
                    "user_action": e.user_action,
                    "scope": e.scope_summary,
                    "prev_hash": e.prev_hash,
                    "entry_hash": e.entry_hash,
                }
                for e in self._audit_log[-limit:]
            ]

    def export_audit_json(self, file_path: str, limit: int = 500) -> int:
        """Export recent audit entries to a JSON file. Returns count exported."""
        rows = self._export_audit_rows(limit)
        payload = {
            "exported_at": time.time(),
            "profile": self._policy_profile,
            "role": self._user_role,
            "count": len(rows),
            "entries": rows,
        }

        path = Path(file_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return len(rows)

    def export_audit_csv(self, file_path: str, limit: int = 500) -> int:
        """Export recent audit entries to CSV. Returns count exported."""
        rows = self._export_audit_rows(limit)
        path = Path(file_path)
        path.parent.mkdir(parents=True, exist_ok=True)

        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=[
                    "timestamp",
                    "command",
                    "risk_level",
                    "reason",
                    "user_action",
                    "scope",
                    "prev_hash",
                    "entry_hash",
                ],
            )
            writer.writeheader()
            for row in rows:
                writer.writerow(row)

        return len(rows)

    def write_export_digest(self, file_path: str) -> str:
        """Write SHA256 sidecar digest for an exported audit file."""
        path = Path(file_path)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        sidecar = path.with_suffix(path.suffix + ".sha256")
        sidecar.write_text(f"{digest}  {path.name}\n", encoding="utf-8")
        return digest

    def _export_audit_rows(self, limit: int) -> list[dict]:
        """Export a self-contained chain without changing the in-memory entries."""
        if type(limit) is not int or limit < 1:
            raise ValueError('Audit export limit must be a positive integer')
        rows = self.get_audit_log(limit)
        previous = ''
        for row in rows:
            row['prev_hash'] = previous
            row['entry_hash'] = self._compute_audit_hash_from_parts(
                row['timestamp'], row['command'], row['risk_level'], row['reason'],
                row['user_action'], row['scope'], previous)
            previous = row['entry_hash']
        return rows

    def verify_audit_export(self, file_path: str, *, require_digest: bool = False) -> dict:
        """Verify exported audit file chain integrity and optional/required sidecar digest."""
        path = Path(file_path)
        if not path.exists():
            return {"ok": False, "reason": "file_not_found", "entries_checked": 0, "digest_ok": None}

        required = {'timestamp', 'command', 'risk_level', 'reason', 'user_action', 'scope', 'prev_hash', 'entry_hash'}
        try:
            if path.suffix.lower() == ".json":
                payload = json.loads(path.read_text(encoding="utf-8"))
                if (not isinstance(payload, dict) or not isinstance(payload.get('entries'), list)
                        or type(payload.get('count')) is not int or payload['count'] != len(payload['entries'])):
                    raise ValueError('Invalid audit document')
                rows = payload['entries']
            elif path.suffix.lower() == ".csv":
                with open(path, newline="", encoding="utf-8") as f:
                    reader = csv.DictReader(f)
                    if not required.issubset(reader.fieldnames or []):
                        raise ValueError('Invalid audit columns')
                    rows = list(reader)
            else:
                return {"ok": False, "reason": "unsupported_extension", "entries_checked": 0, "digest_ok": None}
            if any(not isinstance(row, dict) or not required.issubset(row)
                   or any(not isinstance(row[key], str) for key in required - {'timestamp'}) for row in rows):
                raise ValueError('Invalid audit row')
        except (OSError, ValueError, csv.Error):
            return {'ok': False, 'reason': 'invalid_format', 'entries_checked': 0, 'digest_ok': self._verify_export_digest(path)}

        prev_hash = ""
        checked = 0
        for row in rows:
            command = row.get("command", "")
            risk_level = row.get("risk_level", "")
            reason = row.get("reason", "")
            user_action = row.get("user_action", "")
            scope_summary = row.get("scope", row.get("scope_summary", ""))
            row_prev_hash = row.get("prev_hash", "")
            entry_hash = row.get("entry_hash", "")

            if row_prev_hash != prev_hash:
                return {"ok": False, "reason": "broken_prev_hash_chain", "entries_checked": checked, "digest_ok": self._verify_export_digest(path)}

            timestamp_raw = row.get("timestamp", 0)
            try:
                timestamp = float(timestamp_raw)
                if isinstance(timestamp_raw, bool) or not math.isfinite(timestamp):
                    raise ValueError('Invalid timestamp')
            except (TypeError, ValueError):
                return {"ok": False, "reason": "invalid_timestamp", "entries_checked": checked, "digest_ok": self._verify_export_digest(path)}

            expected = self._compute_audit_hash_from_parts(
                timestamp=timestamp,
                command=command,
                risk_level=risk_level,
                reason=reason,
                user_action=user_action,
                scope_summary=scope_summary,
                prev_hash=row_prev_hash,
            )
            if entry_hash != expected:
                return {"ok": False, "reason": "entry_hash_mismatch", "entries_checked": checked, "digest_ok": self._verify_export_digest(path)}

            prev_hash = entry_hash
            checked += 1

        digest_ok = self._verify_export_digest(path)
        if require_digest and digest_ok is not True:
            return {
                "ok": False,
                "reason": "missing_digest" if digest_ok is None else "digest_mismatch",
                "entries_checked": checked,
                "digest_ok": digest_ok,
            }
        return {
            "ok": digest_ok is not False,
            "reason": "digest_mismatch" if digest_ok is False else "ok",
            "entries_checked": checked,
            "digest_ok": digest_ok,
        }

    def _compute_audit_hash(self, entry: AuditEntry) -> str:
        """Compute deterministic tamper-evident hash for an audit entry."""
        return self._compute_audit_hash_from_parts(
            timestamp=entry.timestamp,
            command=entry.command,
            risk_level=entry.risk_level,
            reason=entry.reason,
            user_action=entry.user_action,
            scope_summary=entry.scope_summary,
            prev_hash=entry.prev_hash,
        )

    def _compute_audit_hash_from_parts(
        self,
        timestamp: float,
        command: str,
        risk_level: str,
        reason: str,
        user_action: str,
        scope_summary: str,
        prev_hash: str,
    ) -> str:
        """Compute deterministic hash from JSON-framed normalized audit fields (collision-free)."""
        payload = json.dumps(
            [
                f"{float(timestamp):.6f}",
                command,
                risk_level,
                reason,
                user_action,
                scope_summary,
                prev_hash,
            ],
            separators=(",", ":"),
            ensure_ascii=False,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _verify_export_digest(self, path: Path) -> bool | None:
        """Verify optional sidecar digest. Returns None when no sidecar exists."""
        sidecar = path.with_suffix(path.suffix + ".sha256")
        if not sidecar.exists():
            return None

        try:
            line = sidecar.read_text(encoding="utf-8").strip().splitlines()[0]
            expected = line.split()[0]
            current = hashlib.sha256(path.read_bytes()).hexdigest()
            return expected == current
        except Exception:
            return False

    def _rebuild_audit_chain(self, start_index: int = 0):
        """Rebuild hash chain from a given index after audit mutation."""
        if not self._audit_log:
            self._last_audit_hash = ""
            return

        if start_index <= 0:
            prev_hash = ""
            start = 0
        else:
            start = min(start_index, len(self._audit_log) - 1)
            prev_hash = self._audit_log[start - 1].entry_hash

        for i in range(start, len(self._audit_log)):
            self._audit_log[i].prev_hash = prev_hash
            self._audit_log[i].entry_hash = self._compute_audit_hash(self._audit_log[i])
            prev_hash = self._audit_log[i].entry_hash

        self._last_audit_hash = self._audit_log[-1].entry_hash

    def get_audit_stats(self) -> dict:
        """Get audit log statistics."""
        if not self._audit_log:
            return {"total": 0}

        total = len(self._audit_log)
        by_level = {}
        approved = 0
        rejected = 0

        for entry in self._audit_log:
            by_level[entry.risk_level] = by_level.get(entry.risk_level, 0) + 1
            if entry.user_action == "approved":
                approved += 1
            elif entry.user_action == "rejected":
                rejected += 1

        return {
            "total": total,
            "by_level": by_level,
            "approved": approved,
            "rejected": rejected,
            "approval_rate": round(approved / max(1, approved + rejected) * 100, 1),
        }

    # ═══════════════════════════════════════════════════════
    # Utility
    # ═══════════════════════════════════════════════════════

    def _detect_affected_files(self, command: str) -> list[str]:
        """Detect files from command — legacy compatibility."""
        return self._estimate_scope(command).files

    def _normalize_profile(self, profile: str) -> str:
        if not profile or not str(profile).strip():
            return "dev"
        p = str(profile).strip().lower()
        return p if p in self.VALID_PROFILES else "production"

    def _normalize_role(self, role: str) -> str:
        if not role or not str(role).strip():
            return "developer"
        r = str(role).strip().lower()
        return r if r in self.VALID_ROLES else "viewer"

    def _has_high_impact_markers(self, command: str) -> bool:
        cmd = command.lower()
        return any(marker in cmd for marker in self.HIGH_IMPACT_MARKERS)

    def _apply_policy_overrides(self, command: str, result: SafetyResult) -> SafetyResult:
        """Apply profile and role governance to baseline safety result."""
        profile = self._policy_profile
        role = self._user_role

        # Dev profile keeps baseline behavior for flexibility.
        if profile == "dev":
            return result

        # Staging profile: upgrade caution to danger for non-admin users on recursive/system-wide ops.
        if profile == "staging":
            if result.risk_level == RiskLevel.CAUTION and role != "admin":
                if result.affected.recursive or result.affected.system_wide:
                    result.risk_level = RiskLevel.DANGER
                    result.needs_confirmation = True
                    result.reason = f"⛔ [staging/{role}] Escalated from CAUTION: {result.reason}"
                    result._refresh_badge()
            return result

        # Production profile: strict governance with role-based blocking.
        if profile == "production":
            if role == "viewer":
                if result.risk_level != RiskLevel.SAFE:
                    result.risk_level = RiskLevel.BLOCKED
                    result.needs_confirmation = True
                    result.reason = f"🚫 [production/viewer] Non-read-only command blocked: {result.reason}"
                    result._refresh_badge()
                    return result

            if role in {"developer", "operator"}:
                if result.risk_level == RiskLevel.CAUTION and (result.affected.recursive or result.affected.system_wide):
                    result.risk_level = RiskLevel.DANGER
                    result.needs_confirmation = True
                    result.reason = f"⛔ [production/{role}] Escalated from CAUTION: {result.reason}"
                    result._refresh_badge()

                if result.risk_level == RiskLevel.DANGER and self._has_high_impact_markers(command):
                    result.risk_level = RiskLevel.BLOCKED
                    result.needs_confirmation = True
                    result.reason = f"🚫 [production/{role}] High-impact command blocked by policy"
                    result._refresh_badge()

            # Admin retains explicit confirmation but is not auto-blocked by profile escalations.
            if role == "admin" and result.risk_level in {RiskLevel.CAUTION, RiskLevel.DANGER}:
                result.needs_confirmation = True

        return result
