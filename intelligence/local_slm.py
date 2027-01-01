# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Managed Tier-2 On-Device SLM Engine (Qwen2.5-Coder-0.5B Q4_K_M + Multi-LoRA).

Runs an isolated localhost ``llama-server.exe`` lazily when Tier-0/Tier-1 rules do
not resolve a request, enforces GBNF structured JSON output and zero-execution shell
syntax validation, supports 0 ms hot-swappable Error Fixer & Explainer LoRAs, and
auto-unloads after idle inactivity so background RAM returns to 0 MB.
"""
from __future__ import annotations

import atexit
import ctypes
import json
import logging
import os
import platform
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from intelligence.action_contract import clarification_reason
from intelligence.model_artifacts import validate_manifest

_log = logging.getLogger("neuroshell.local_slm")

_TRANSLATOR_SYSTEM = (
    "You are NeuroShell, an offline command translator. Output ONLY valid JSON: "
    '{"command":"...","shell":"...","explanation":"...","needs_clarification":false}. '
    "Use exact native syntax for the target OS/shell. Never wrap PowerShell $_ inside powershell -Command. "
    "If ambiguous, missing required arguments, conditional, negated, an explanation request, or not a shell task, "
    'set command="" and needs_clarification=true.'
)

_FIXER_SYSTEM = (
    "You are NeuroShell Error Fixer. Given failed command, target shell, and stderr, output ONLY valid JSON: "
    '{"fix_command":"...","root_cause":"...","explanation":"..."}. '
    "Return an exact safe corrected command, or fix_command=\"\" if manual source code editing is required."
)

_EXPLAIN_SYSTEM = (
    "You are NeuroShell Explainer. Explain the given shell command clearly in 2-3 concise English sentences, "
    "noting each main flag/pipe and whether the command modifies files or system state."
)

_PLANNER_SYSTEM = (
    "You are NeuroShell Multi-Step Planner. Output ONLY valid JSON: "
    '{"steps":[{"command":"...","explanation":"..."}],"needs_clarification":false}. '
    "Break a safe multi-step request into 2 to 4 sequential native shell commands for the target OS/shell. "
    "Never wrap PowerShell $_ inside powershell -Command. "
    "If ambiguous, missing required arguments, destructive without explicit targets, conditional, or unsafe, "
    'set steps=[] and needs_clarification=true.'
)

# GBNF grammars guarantee syntactically valid JSON objects even at 0.5B scale.
_TRANSLATOR_GBNF = r"""
root   ::= "{" ws "\"command\"" ws ":" ws string "," ws "\"shell\"" ws ":" ws string "," ws "\"explanation\"" ws ":" ws string "," ws "\"needs_clarification\"" ws ":" ws boolean ws "}"
string ::= "\"" ( [^"\\\x00-\x1f] | "\\" ["\\/bfnrt] )* "\""
boolean ::= "true" | "false"
ws     ::= [ \t\n]*
""".strip()

_FIXER_GBNF = r"""
root   ::= "{" ws "\"fix_command\"" ws ":" ws string "," ws "\"root_cause\"" ws ":" ws string "," ws "\"explanation\"" ws ":" ws string ws "}"
string ::= "\"" ( [^"\\\x00-\x1f] | "\\" ["\\/bfnrt] )* "\""
ws     ::= [ \t\n]*
""".strip()

_PLANNER_GBNF = r"""
root      ::= "{" ws "\"steps\"" ws ":" ws steps "," ws "\"needs_clarification\"" ws ":" ws boolean ws "}"
steps     ::= "[]" | "[" ws step ( ws "," ws step )* ws "]"
step      ::= "{" ws "\"command\"" ws ":" ws string "," ws "\"explanation\"" ws ":" ws string ws "}"
string    ::= "\"" ( [^"\\\x00-\x1f] | "\\" ["\\/bfnrt] )* "\""
boolean   ::= "true" | "false"
ws        ::= [ \t\n]*
""".strip()

_POSIX_ONLY_IN_WINDOWS = re.compile(
    r"(?:^|[|;&]\s*)(?:ps\s+aux|df\s+-|free\s+-|grep\s+|egrep\s+|fgrep\s+|ls\s+-|"
    r"apt(?:-get)?\s+|systemctl\b|journalctl\b|ip\s+(?:-\d+\s+)?(?:a|addr|route|link)\b|"
    r"ifconfig\b|chmod\s+|chown\s+|chgrp\s+|sudo\s+|wc\s+-|du\s+-|head\s+-|tail\s+-|"
    r"awk\s+|sed\s+|lsof\b|ss\s+-|uname\b|kill\s+-9|pkill\b|lsblk\b|lscpu\b|lspci\b|"
    r"lsusb\b|lshw\b|cat\s+|rm\s+-[rRf]+|touch\s+|find\s+\S*\s+-(?:name|iname|type|size|mmin|mtime)|"
    r"which\s+|sort\s+-u|zip\s+|unzip\s+|xargs\b|mkdir\s+-p|pwd\b|diff\s+|"
    r"xclip\b|pbcopy\b|pbpaste\b|brew\s+|launchctl\b|diskutil\b|sysctl\b)",
    re.I,
)

_PS_CMDLET_RE = re.compile(
    r"(?:^|[|;&]\s*)(?:Get|Set|New|Remove|Start|Stop|Restart|Test|Select|Where|Sort|"
    r"Format|Measure|Compress|Expand|Clear|Resolve|Invoke|Out|Write)-[A-Z][a-zA-Z0-9]+\b"
)

_WIN_ONLY_IN_POSIX = re.compile(
    r"(?:^|[|;&]\s*)(?:ipconfig|tasklist|taskkill|findstr|systeminfo|schtasks|winget|"
    r"netsh|certutil|wmic|powercfg|reg\s+query|sc\s+query)\b",
    re.I,
)

_LINUX_ONLY_IN_MACOS = re.compile(
    r"(?:^|[|;&]\s*)(?:free\s+-|ss\s+-|ip\s+(?:-\d+\s+)?(?:a|addr|link|route)\b|"
    r"systemctl\b|journalctl\b|apt(?:-get)?\b|dnf\b|yum\b|pacman\b|"
    r"lscpu\b|lsblk\b|lsusb\b|lspci\b|lshw\b|xclip\b|xsel\b|"
    r"sha256sum\b|md5sum\b|ufw\b|useradd\b|userdel\b)|--sort=-%",
    re.I,
)


def _attach_win_job_object(proc: subprocess.Popen[bytes]) -> int:
    """Bind child process to a kill-on-close Windows Job Object so crashes never leak."""
    if sys.platform != "win32":
        return 0

    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_ulonglong),
            ("WriteOperationCount", ctypes.c_ulonglong),
            ("OtherOperationCount", ctypes.c_ulonglong),
            ("ReadTransferCount", ctypes.c_ulonglong),
            ("WriteTransferCount", ctypes.c_ulonglong),
            ("OtherTransferCount", ctypes.c_ulonglong),
        ]

    class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", ctypes.c_uint32),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", ctypes.c_uint32),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", ctypes.c_uint32),
            ("SchedulingClass", ctypes.c_uint32),
        ]

    class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", _IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    job: int = 0
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        kernel32.CreateJobObjectW.restype = ctypes.c_void_p
        kernel32.SetInformationJobObject.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_uint32,
        ]
        kernel32.SetInformationJobObject.restype = ctypes.c_int
        kernel32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        kernel32.AssignProcessToJobObject.restype = ctypes.c_int
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_int

        job = int(kernel32.CreateJobObjectW(None, None) or 0)
        if not job:
            return 0
        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = kernel32.SetInformationJobObject(
            ctypes.c_void_p(job),
            9,  # JobObjectExtendedLimitInformation
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        proc_handle = getattr(proc, "_handle", None)
        if not ok or not proc_handle:
            kernel32.CloseHandle(ctypes.c_void_p(job))
            return 0
        if not kernel32.AssignProcessToJobObject(ctypes.c_void_p(job), ctypes.c_void_p(int(proc_handle))):
            kernel32.CloseHandle(ctypes.c_void_p(job))
            return 0
        return job
    except Exception as exc:
        _log.debug("Windows Job Object attach skipped: %s", exc)
        if job:
            try:
                ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(job))
            except Exception:
                pass
        return 0


@dataclass
class SLMTranslation:
    command: str
    shell: str
    explanation: str
    needs_clarification: bool
    latency_ms: float = 0.0


@dataclass
class SLMFix:
    fix_command: str
    root_cause: str
    explanation: str
    latency_ms: float = 0.0


@dataclass
class SLMPlanStep:
    command: str
    explanation: str


@dataclass
class SLMPlan:
    steps: list[SLMPlanStep]
    needs_clarification: bool
    explanation: str = ""
    latency_ms: float = 0.0


def _balanced_delimiters(text: str) -> bool:
    """Check minimal quote and brace balance outside single/double quotes."""
    in_sq = False
    in_dq = False
    parens = 0
    braces = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\" and in_dq and i + 1 < n:
            i += 2
            continue
        if ch == "'" and not in_dq:
            if in_sq and i + 1 < n and text[i + 1] == "'":
                i += 2
                continue
            in_sq = not in_sq
        elif ch == '"' and not in_sq:
            in_dq = not in_dq
        elif not in_sq and not in_dq:
            if ch == "(":
                parens += 1
            elif ch == ")":
                parens -= 1
            elif ch == "{":
                braces += 1
            elif ch == "}":
                braces -= 1
            if parens < 0 or braces < 0:
                return False
        i += 1
    return (not in_sq) and (not in_dq) and parens == 0 and braces == 0


def validate_generated_command(command: str, shell: str) -> tuple[bool, str]:
    """Validate generated shell command before returning it to the safety gate."""
    cmd = (command or "").strip()
    if not cmd:
        return False, "Empty command"
    if any(ord(c) < 32 and c not in ("\t",) for c in cmd) or "```" in cmd or len(cmd) > 600:
        return False, "Disallowed control characters, code fence, or excessive length"
    if not _balanced_delimiters(cmd):
        return False, "Unbalanced quotes or delimiters"

    low_shell = (shell or "").lower()
    low_cmd = cmd.lower()
    if low_shell in {"powershell", "pwsh"}:
        if low_cmd.startswith(("powershell -", "powershell.exe -")) and ("$_" in cmd or "$(" in cmd):
            return False, "Nested powershell -Command around $_ would corrupt expression"
        unquoted = re.sub(r"'[^']*'|\"[^\"]*\"", "", cmd)
        if "&&" in unquoted and not low_cmd.startswith(("cmd ", "cmd.exe ")):
            return False, "POSIX '&&' chain operator is unsupported in PowerShell 5.1"
        if "||" in unquoted and not low_cmd.startswith(("cmd ", "cmd.exe ")):
            return False, "POSIX '||' chain operator is unsupported in PowerShell 5.1"
        if re.search(r"(?<![<>=-])<(?![<=-])", unquoted) and not low_cmd.startswith(("cmd ", "cmd.exe ")):
            return False, "POSIX '<' input redirection is reserved in PowerShell"
        if re.search(r"\bdir\s+/(?:s|b|a)\b", unquoted, re.I):
            return False, "CMD 'dir /s /b' syntax is unsupported in PowerShell"
        if _POSIX_ONLY_IN_WINDOWS.search(cmd):
            return False, "POSIX-only utility generated for PowerShell target"
    elif low_shell == "cmd":
        if _POSIX_ONLY_IN_WINDOWS.search(cmd):
            return False, "POSIX-only utility generated for CMD target"
        if not low_cmd.startswith(("powershell ", "powershell.exe ", "pwsh ", "pwsh.exe ")) and _PS_CMDLET_RE.search(cmd):
            return False, "PowerShell cmdlet generated for CMD target without powershell wrapper"
    elif low_shell in {"bash", "sh"}:
        if _PS_CMDLET_RE.search(cmd):
            return False, "PowerShell cmdlet generated for POSIX bash/sh target"
        if _WIN_ONLY_IN_POSIX.search(cmd):
            return False, "Windows-only utility generated for POSIX bash/sh target"
    elif low_shell == "zsh":
        if _PS_CMDLET_RE.search(cmd):
            return False, "PowerShell cmdlet generated for macOS zsh target"
        if _WIN_ONLY_IN_POSIX.search(cmd):
            return False, "Windows-only utility generated for macOS zsh target"
        if _LINUX_ONLY_IN_MACOS.search(cmd):
            return False, "Linux-only utility generated for macOS zsh target"
    return True, ""


_FIDELITY_COUNT_RE = re.compile(
    r"\b(?:top|first|last|highest|lowest|recent|past)\s+(\d+)\b(?!\s*(?:hours?|hr|kb|mb|gb|tb)\b)"
    r"|\b(\d+)\s+(?:commits?|lines?|files?|processes?|apps?|items?|rows?|entries|days?|minutes?|mins?|seconds?)\b",
    re.I,
)
_FIDELITY_HOURS_RE = re.compile(r"\b(\d+)\s+hours?\b", re.I)
_FIDELITY_PORT_RE = re.compile(r"\bport\s+(\d{1,5})\b", re.I)
_FIDELITY_SIZE_RE = re.compile(r"\b(\d+)\s*(kb|mb|gb|tb|kilobytes?|megabytes?|gigabytes?|terabytes?)\b", re.I)
_SIZE_UNIT_ALIASES = {
    "kb": ("kb", "kib", "k", "kilobyte", "kilobytes"),
    "kilobyte": ("kb", "kib", "k", "kilobyte", "kilobytes"),
    "kilobytes": ("kb", "kib", "k", "kilobyte", "kilobytes"),
    "mb": ("mb", "mib", "m", "megabyte", "megabytes"),
    "megabyte": ("mb", "mib", "m", "megabyte", "megabytes"),
    "megabytes": ("mb", "mib", "m", "megabyte", "megabytes"),
    "gb": ("gb", "gib", "g", "gigabyte", "gigabytes"),
    "gigabyte": ("gb", "gib", "g", "gigabyte", "gigabytes"),
    "gigabytes": ("gb", "gib", "g", "gigabyte", "gigabytes"),
    "tb": ("tb", "tib", "t", "terabyte", "terabytes"),
    "terabyte": ("tb", "tib", "t", "terabyte", "terabytes"),
    "terabytes": ("tb", "tib", "t", "terabyte", "terabytes"),
}
_FRAMEWORK_NAMES = frozenset({
    "node.js", "next.js", "vue.js", "react.js", "nuxt.js", "express.js",
    "three.js", "d3.js", "alpine.js", "chart.js", "socket.io", "asp.net",
})
_FIDELITY_DOT_EXT_RE = re.compile(r"(?:^|\s|\*)\.([a-z0-9]{1,6})\b", re.I)
_FIDELITY_PAIRED_EXT_RE = re.compile(
    r"\b(pdf|png|jpg|jpeg|webp|mp3|mp4|csv|json|xml|yaml|yml|zip|txt|log|md|python|rust|go|golang|typescript|javascript|java|cpp)\s+(?:files?|images?|videos?|archives?|audio)\b",
    re.I,
)
_PAIRED_EXT_ALIAS = {
    "python": ("py", "python"),
    "rust": ("rs", "rust"),
    "golang": ("go", "golang"),
    "typescript": ("ts", "tsx", "typescript"),
    "javascript": ("js", "mjs", "javascript"),
    "cpp": ("cpp", "cc", "cxx"),
}
_FIDELITY_QUOTED_FILE_RE = re.compile(r"['\"]([^'\"]+\.[a-zA-Z0-9]{1,6})['\"]")
_FIDELITY_FILENAME_RE = re.compile(r"(?<![/\w])([a-zA-Z0-9_\-]+\.[a-zA-Z0-9]{1,6})(?![/\w])")


def verify_argument_fidelity(query: str, command: str) -> tuple[bool, str]:
    """Verify explicit user counts, ports, sizes, extensions, and filenames survive translation."""
    q = (query or "").strip()
    cmd = (command or "").strip()
    if not q or not cmd:
        return True, ""

    low_cmd = cmd.lower()
    missing: list[str] = []

    def _has_number(options: list[str]) -> bool:
        return any(re.search(rf"(?<!\d){re.escape(opt)}(?!\d)", cmd) for opt in options)

    for m in _FIDELITY_COUNT_RE.finditer(q):
        num = next((g for g in m.groups() if g), "")
        if num and not _has_number([num]):
            missing.append(num)

    for m in _FIDELITY_HOURS_RE.finditer(q):
        hrs = int(m.group(1))
        if not _has_number([str(hrs), str(hrs * 60), str(hrs * 3600)]):
            missing.append(f"{hrs}h")

    for m in _FIDELITY_PORT_RE.finditer(q):
        port = m.group(1)
        if not _has_number([port]):
            missing.append(f"port {port}")

    for m in _FIDELITY_SIZE_RE.finditer(q):
        sz = m.group(1)
        unit = m.group(2).lower()
        unit_opts = _SIZE_UNIT_ALIASES.get(unit, (unit,))
        # Match `<num><unit>` or `<num>*1<unit>` (PowerShell `50MB`) or bare bytes conversion.
        unit_pat = "|".join(re.escape(u) for u in unit_opts)
        has_exact_size = bool(re.search(rf"(?<!\d){re.escape(sz)}\s*(?:{unit_pat})\b", low_cmd))
        has_num_only = _has_number([sz])
        if not has_exact_size:
            if has_num_only and any(re.search(rf"\b(?:1024|1000|{unit_pat})\b", low_cmd) for _ in (0,)):
                # Allow e.g. PowerShell `$_.Length -gt 50MB` or arithmetic scaling
                if not re.search(rf"(?<!\d){re.escape(sz)}\s*\*?\s*(?:1\s*)?(?:{unit_pat}|1024|1000)\b", low_cmd):
                    missing.append(f"{sz}{unit[:2].upper()}")
            else:
                missing.append(f"{sz}{unit[:2].upper()}")

    for m in _FIDELITY_DOT_EXT_RE.finditer(q):
        ext = m.group(1).lower()
        if not re.search(rf"(?<![a-z0-9])\*?\.{re.escape(ext)}\b", low_cmd):
            missing.append(f".{ext}")

    for m in _FIDELITY_PAIRED_EXT_RE.finditer(q):
        ext = m.group(1).lower()
        candidates = _PAIRED_EXT_ALIAS.get(ext, (ext,))
        if not any(re.search(rf"(?:(?<![a-z0-9])\*?\.|\b){re.escape(cand)}\b", low_cmd) for cand in candidates):
            missing.append(ext)

    quoted_hits = set()
    for m in _FIDELITY_QUOTED_FILE_RE.finditer(q):
        qname = m.group(1).strip()
        quoted_hits.add(qname.lower())
        if qname.lower() not in low_cmd:
            missing.append(qname)

    for m in _FIDELITY_FILENAME_RE.finditer(q):
        fname = m.group(1)
        low_f = fname.lower()
        if (
            low_f in _FRAMEWORK_NAMES
            or low_f.endswith((".com", ".org", ".net", ".io", ".dev"))
            or re.fullmatch(r"\d+\.\d+", fname)
        ):
            continue
        if low_f not in low_cmd:
            missing.append(fname)

    if missing:
        deduped = list(dict.fromkeys(missing))
        return False, f"Constraint mismatch: user requested {', '.join(deduped)}, but generated command omitted or altered it"
    return True, ""


_COUNT_FLAG_REPLACE_RE = re.compile(
    r"((?:-(?:First|Last|Tail|TotalCount|Newest|n)|--max-count=|\bhead\s+-n|\btail\s+-n)\s*)\d+\b",
    re.I,
)
_GIT_LOG_SHORT_NUM_RE = re.compile(r"\b(git\s+log\b[^\r\n]*?\s-)\d+\b")


def _deterministic_count_repair(query: str, command: str) -> str | None:
    """Repair a single mismatched count flag in 0 ms without reloading a LoRA adapter."""
    counts = [next((g for g in m.groups() if g), "") for m in _FIDELITY_COUNT_RE.finditer(query)]
    counts = [c for c in counts if c]
    if len(counts) != 1:
        return None
    target_num = counts[0]
    repaired = _COUNT_FLAG_REPLACE_RE.sub(rf"\g<1>{target_num}", command, count=1)
    if repaired == command:
        repaired = _GIT_LOG_SHORT_NUM_RE.sub(rf"\g<1>{target_num}", command, count=1)
    if repaired != command and verify_argument_fidelity(query, repaired)[0]:
        return repaired
    return None


def _resolve_default_models_dir(root: Path | None = None) -> Path:
    base = root if root is not None else Path(__file__).resolve().parent.parent
    override = os.environ.get("NEUROSHELL_MODEL_DIR")
    if override:
        return Path(override).expanduser()
    candidates = [
        base / "models" / "native_ai",
        Path(sys.prefix) / "share" / "neuroshell" / "models" / "native_ai",
        Path.home() / ".neuroshell" / "models" / "native_ai",
    ]
    for folder in candidates:
        if folder.is_dir() and (folder / "neuroshell-coder-0.5b-q4_k_m.gguf").is_file():
            return folder
    for folder in candidates:
        if folder.is_dir() and (folder / "manifest.json").is_file():
            return folder
    return base / "models" / "native_ai"


def _resolve_llama_server() -> Path | None:
    root = Path(__file__).resolve().parent.parent
    exe_name = "llama-server.exe" if sys.platform == "win32" else "llama-server"
    override = os.environ.get("NEUROSHELL_LLAMA_DIR")
    candidates = ([Path(override).expanduser()] if override else []) + [
        root / "bin" / "llama",
        Path(sys.prefix) / "share" / "neuroshell" / "bin" / "llama",
        Path.home() / ".neuroshell" / "bin" / "llama",
    ]
    for folder in candidates:
        candidate = folder / exe_name
        if candidate.is_file() and not candidate.is_symlink():
            return candidate
    return None


class LocalSLMEngine:
    """Thread-safe lazy daemon manager + Multi-LoRA client for Qwen2.5-Coder-0.5B."""

    def __init__(
        self,
        *,
        models_dir: Path | None = None,
        backend: str = "cpu",
        ctx_size: int = 512,
        idle_timeout_s: int = 180,
    ) -> None:
        root = Path(__file__).resolve().parent.parent
        self.models_dir = Path(models_dir) if models_dir else _resolve_default_models_dir(root)
        env_backend = os.environ.get("NEUROSHELL_SLM_BACKEND", "").strip().lower()
        self.backend = env_backend if env_backend in {"cpu", "vulkan", "auto"} else backend
        self.ctx_size = max(512, min(4096, int(ctx_size)))
        self.idle_timeout_s = max(30, int(idle_timeout_s))

        self.server_bin = _resolve_llama_server()
        self.base_gguf = self.models_dir / "neuroshell-coder-0.5b-q4_k_m.gguf"
        self.fixer_gguf = self.models_dir / "neuroshell-fixer-lora.gguf"
        self.explain_gguf = self.models_dir / "neuroshell-explain-lora.gguf"

        self._lock = threading.RLock()
        self._proc: subprocess.Popen[bytes] | None = None
        self._job_handle: int = 0
        self._port: int = 0
        self._api_key: str = ""
        self._loaded_mode: str | None = None
        self._hotswap_active: bool = False
        self._last_used: float = 0.0
        self._artifacts_ok: bool = False
        self._load_error: str = ""
        self._closed: bool = False
        self._watchdog_started: bool = False

        self._check_artifacts()
        atexit.register(self.shutdown)

    def _pid_file(self) -> Path:
        data_dir = Path(os.environ.get("NEUROSHELL_DATA_DIR", str(Path.home() / ".neuroshell"))).expanduser()
        data_dir.mkdir(parents=True, exist_ok=True)
        return data_dir / f"slm-server-{os.getpid()}.pid"

    @staticmethod
    def _sanitize_chatml(text: str) -> str:
        """Neutralize ChatML special tokens in untrusted user input."""
        if not text:
            return ""
        return (
            text.replace("<|im_start|>", "<| im_start |>")
            .replace("<|im_end|>", "<| im_end |>")
            .replace("<|endoftext|>", "<| endoftext |>")
        )

    def _is_expected_posix_server_pid(self, pid: int) -> bool:
        """Verify that a POSIX PID belongs to our llama-server process before signaling."""
        expected_name = self.server_bin.name.lower() if self.server_bin else "llama-server"
        cmdline = ""
        proc_cmdline = Path(f"/proc/{pid}/cmdline")
        if proc_cmdline.is_file():
            try:
                cmdline = proc_cmdline.read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="ignore").lower()
            except OSError:
                cmdline = ""
        if not cmdline:
            try:
                cp = subprocess.run(
                    ["ps", "-p", str(pid), "-o", "args="],
                    capture_output=True, text=True, timeout=3,
                )
                if cp.returncode == 0:
                    cmdline = (cp.stdout or "").lower()
            except Exception:
                cmdline = ""
        return "llama-server" in cmdline or (bool(expected_name) and expected_name in cmdline)

    def _reap_orphan(self) -> None:
        pid_path = self._pid_file()
        if not pid_path.is_file():
            return
        try:
            raw = pid_path.read_text(encoding="utf-8").strip()
            pid_path.unlink(missing_ok=True)
            pid = int(raw)
            if pid <= 0 or pid == os.getpid():
                return
            if sys.platform == "win32":
                nw = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                out = subprocess.run(
                    ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                    capture_output=True, text=True, timeout=5, creationflags=nw,
                ).stdout.lower()
                if "llama-server.exe" in out:
                    subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, timeout=5, creationflags=nw)
            else:
                if self._is_expected_posix_server_pid(pid):
                    os.kill(pid, 15)
        except Exception:
            pass

    def _check_artifacts(self) -> None:
        if os.environ.get("NEUROSHELL_DISABLE_SLM", "").strip().lower() in {"1", "true", "yes"}:
            self._artifacts_ok = False
            self._load_error = "Disabled via NEUROSHELL_DISABLE_SLM"
            return
        if self.server_bin is None:
            self._artifacts_ok = False
            self._load_error = "llama-server runtime binary not installed"
            return
        if not self.base_gguf.is_file():
            self._artifacts_ok = False
            self._load_error = f"Missing SLM weights: {self.base_gguf.name}"
            return
        try:
            validate_manifest(self.models_dir, require_slm=True)
            self._artifacts_ok = True
            self._load_error = ""
        except Exception as exc:
            self._artifacts_ok = False
            self._load_error = str(exc)

    def is_available(self) -> bool:
        if os.environ.get("NEUROSHELL_DISABLE_SLM", "").strip().lower() in {"1", "true", "yes"}:
            return False
        return self._artifacts_ok and not self._closed

    def is_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def get_status(self) -> dict[str, Any]:
        return {
            "available": self.is_available(),
            "running": self.is_running(),
            "backend": self.backend,
            "ctx_size": self.ctx_size,
            "model": "neuroshell-coder-0.5b-q4_k_m",
            "server_bin": str(self.server_bin) if self.server_bin else "",
            "error": self._load_error,
        }

    @staticmethod
    def _free_port() -> int:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return int(sock.getsockname()[1])

    def _http_json(self, path: str, payload: Any = None, *, timeout: float = 20.0) -> Any:
        url = f"http://127.0.0.1:{self._port}{path}"
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        headers = {"Authorization": f"Bearer {self._api_key}"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _start_watchdog(self) -> None:
        if self._watchdog_started:
            return
        self._watchdog_started = True

        def _loop() -> None:
            while not self._closed:
                time.sleep(15.0)
                with self._lock:
                    if (
                        self._proc is not None
                        and self._proc.poll() is None
                        and self._last_used > 0.0
                        and (time.monotonic() - self._last_used) >= self.idle_timeout_s
                    ):
                        _log.info("Stopping idle llama-server after %ds inactivity", self.idle_timeout_s)
                        self._stop_locked()

        t = threading.Thread(target=_loop, name="neuroshell-slm-watchdog", daemon=True)
        t.start()

    def _stop_locked(self) -> None:
        if self._proc is not None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=3)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None
        if self._job_handle:
            if sys.platform == "win32":
                try:
                    ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(self._job_handle))
                except Exception:
                    pass
            self._job_handle = 0
        self._port = 0
        self._loaded_mode = None
        try:
            self._pid_file().unlink(missing_ok=True)
        except Exception:
            pass

    def shutdown(self) -> None:
        self._closed = True
        with self._lock:
            self._stop_locked()

    def _supports_hotswap_loras(self) -> bool:
        if not (self.fixer_gguf.is_file() and self.explain_gguf.is_file()):
            return False
        try:
            total = self.fixer_gguf.stat().st_size + self.explain_gguf.stat().st_size
            return total <= 20 * 1024 * 1024
        except OSError:
            return False

    def _apply_lora_mode_locked(self, mode: str) -> bool:
        adapters = [
            {"id": 0, "scale": 1.0 if mode == "fixer" else 0.0},
            {"id": 1, "scale": 1.0 if mode == "explain" else 0.0},
        ]
        try:
            self._http_json("/lora-adapters", adapters, timeout=5.0)
            self._loaded_mode = mode
            return True
        except Exception:
            return False

    def _ensure_started_locked(self, mode: str = "base") -> bool:
        if not self.is_available():
            return False
        if self._proc is not None and self._proc.poll() is None:
            if self._loaded_mode == mode:
                return True
            if self._hotswap_active and self._apply_lora_mode_locked(mode):
                return True
            self._stop_locked()

        self._reap_orphan()
        assert self.server_bin is not None
        port = self._free_port()
        api_key = f"nsh_{secrets.token_hex(24)}"
        ngl = "99" if self.backend == "vulkan" else "0"
        threads = str(min(4, os.cpu_count() or 2))

        hotswap = self._supports_hotswap_loras()
        cmd = [
            str(self.server_bin),
            "-m", str(self.base_gguf),
        ]
        if hotswap:
            cmd.extend([
                "--lora", str(self.fixer_gguf),
                "--lora", str(self.explain_gguf),
                "--lora-init-without-apply",
            ])
        elif mode == "fixer" and self.fixer_gguf.is_file():
            cmd.extend(["--lora", str(self.fixer_gguf)])
        elif mode == "explain" and self.explain_gguf.is_file():
            cmd.extend(["--lora", str(self.explain_gguf)])
        cmd.extend([
            "--host", "127.0.0.1",
            "--port", str(port),
            "--api-key", api_key,
            "-c", str(self.ctx_size),
            "-b", "64",
            "-ub", "64",
            "--no-warmup",
            "-fa", "on",
            "-ctk", "q8_0",
            "-ctv", "q8_0",
            "-t", threads,
            "-np", "1",
            "-ngl", ngl,
        ])
        kwargs: dict[str, Any] = {
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "stdin": subprocess.DEVNULL,
            "cwd": str(self.server_bin.parent),
        }
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        else:
            env = os.environ.copy()
            lib_dir = str(self.server_bin.parent)
            lib_var = "DYLD_LIBRARY_PATH" if sys.platform == "darwin" else "LD_LIBRARY_PATH"
            existing = env.get(lib_var, "")
            env[lib_var] = f"{lib_dir}:{existing}" if existing else lib_dir
            kwargs["env"] = env

        proc = subprocess.Popen(cmd, **kwargs)
        self._proc = proc
        self._job_handle = _attach_win_job_object(proc)
        self._port = port
        self._api_key = api_key
        self._hotswap_active = hotswap
        self._loaded_mode = "base" if hotswap else mode

        try:
            self._pid_file().write_text(str(proc.pid), encoding="utf-8")
        except Exception:
            pass

        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                self._stop_locked()
                self._load_error = "llama-server exited during startup"
                return False
            try:
                if self._http_json("/health", timeout=1.0).get("status") == "ok":
                    self._last_used = time.monotonic()
                    self._start_watchdog()
                    if self._hotswap_active:
                        if not self._apply_lora_mode_locked(mode):
                            _log.warning("LoRA hot-swap failed for mode '%s'; disabling hot-swap fallback", mode)
                            self._hotswap_active = False
                            if mode != "base":
                                self._stop_locked()
                                self._load_error = f"LoRA adapter swap failed for mode {mode}"
                                return False
                    return True
            except Exception:
                time.sleep(0.1)

        self._stop_locked()
        self._load_error = "llama-server healthcheck timed out"
        return False

    def _complete_locked(
        self,
        *,
        system: str,
        user: str,
        mode: str = "base",
        max_tokens: int = 160,
        grammar: str | None = None,
    ) -> tuple[str, float]:
        if not self._ensure_started_locked(mode):
            return "", 0.0
        safe_user = self._sanitize_chatml(user)
        prompt = (
            f"<|im_start|>system\n{system}<|im_end|>\n"
            f"<|im_start|>user\n{safe_user}<|im_end|>\n"
            "<|im_start|>assistant\n"
        )
        payload: dict[str, Any] = {
            "prompt": prompt,
            "n_predict": max_tokens,
            "temperature": 0.0,
            "top_k": 1,
            "cache_prompt": True,
            "stop": ["<|im_end|>", "<|endoftext|>"],
        }
        if grammar:
            payload["grammar"] = grammar
        started = time.perf_counter()
        try:
            res = self._http_json("/completion", payload, timeout=25.0)
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, json.JSONDecodeError, ValueError) as exc:
            _log.debug("Local SLM completion request failed: %s", exc)
            # Recycle a hung/5xx llama-server so subsequent calls start fresh instead of stalling.
            if isinstance(exc, (TimeoutError, urllib.error.HTTPError)) and getattr(exc, "code", 500) >= 500:
                self._stop_locked()
            return "", (time.perf_counter() - started) * 1000.0
        self._last_used = time.monotonic()
        ms = (time.perf_counter() - started) * 1000.0
        return str(res.get("content") or "").strip(), ms

    def translate_command(
        self,
        query: str,
        *,
        shell: str = "powershell",
        os_name: str | None = None,
        rag_examples: list[tuple[str, str]] | None = None,
        workspace_context: str = "",
    ) -> SLMTranslation | None:
        """Translate open-ended plain English into target shell JSON command."""
        reason = clarification_reason(query)
        if reason:
            return SLMTranslation(
                command="",
                shell=shell,
                explanation=reason,
                needs_clarification=True,
                latency_ms=0.0,
            )
        target_os = os_name or platform.system()
        clean_rag = [
            (nl, cmd)
            for nl, cmd in (rag_examples or [])
            if cmd and not re.search(r"\{[a-z][a-z0-9_]*\}", cmd) and len(cmd) <= 190
        ][:2]
        lines = [f"OS: {target_os} | Shell: {shell}"]
        if workspace_context:
            lines.append(f"Workspace: {workspace_context.strip()}")
        if clean_rag:
            ex = "; ".join(f"{nl} => {cmd}" for nl, cmd in clean_rag)
            lines.append(f"Examples: {ex}")
        lines.append(f"Request: {query}")
        user_prompt = "\n".join(lines)

        with self._lock:
            raw, ms = self._complete_locked(
                system=_TRANSLATOR_SYSTEM,
                user=user_prompt,
                mode="base",
                max_tokens=160,
                grammar=_TRANSLATOR_GBNF,
            )
            if not raw:
                return None
            try:
                data = json.loads(raw)
            except ValueError:
                return None

            cmd = str(data.get("command") or "").strip()
            clar = bool(data.get("needs_clarification", False))
            expl = str(data.get("explanation") or "").strip()
            out_shell = str(data.get("shell") or shell).strip() or shell

            if clar or not cmd:
                return SLMTranslation(
                    command="",
                    shell=out_shell,
                    explanation=expl or "Please specify explicit arguments or targets.",
                    needs_clarification=True,
                    latency_ms=ms,
                )

            ok, err = validate_generated_command(cmd, shell)
            if ok:
                ok_arg, err_arg = verify_argument_fidelity(query, cmd)
                if not ok_arg:
                    det = _deterministic_count_repair(query, cmd)
                    if det and validate_generated_command(det, shell)[0]:
                        cmd = det
                    else:
                        ok, err = False, err_arg
            if not ok:
                # 1 silent syntax/fidelity repair pass via Error Fixer LoRA
                fix_user = f"Shell: {shell}\nOriginal Request: {query}\nFailed Command: {cmd}\nStderr:\n{err}"
                raw_fix, fix_ms = self._complete_locked(
                    system=_FIXER_SYSTEM,
                    user=fix_user,
                    mode="fixer",
                    max_tokens=160,
                    grammar=_FIXER_GBNF,
                )
                ms += fix_ms
                try:
                    repaired = str(json.loads(raw_fix).get("fix_command") or "").strip()
                except ValueError:
                    repaired = ""
                ok2, _ = validate_generated_command(repaired, shell)
                if ok2:
                    ok2, _ = verify_argument_fidelity(query, repaired)
                if not ok2 and clean_rag:
                    no_rag_lines = [f"OS: {target_os} | Shell: {shell}"]
                    if workspace_context:
                        no_rag_lines.append(f"Workspace: {workspace_context.strip()}")
                    no_rag_lines.append(f"Request: {query}")
                    raw_retry, retry_ms = self._complete_locked(
                        system=_TRANSLATOR_SYSTEM,
                        user="\n".join(no_rag_lines),
                        mode="base",
                        max_tokens=160,
                        grammar=_TRANSLATOR_GBNF,
                    )
                    ms += retry_ms
                    try:
                        retry_data = json.loads(raw_retry)
                    except ValueError:
                        retry_data = {}
                    retry_cmd = str(retry_data.get("command") or "").strip()
                    if not retry_data.get("needs_clarification") and retry_cmd:
                        if validate_generated_command(retry_cmd, shell)[0]:
                            if verify_argument_fidelity(query, retry_cmd)[0]:
                                repaired = retry_cmd
                                ok2 = True
                            else:
                                det2 = _deterministic_count_repair(query, retry_cmd)
                                if det2 and validate_generated_command(det2, shell)[0]:
                                    repaired = det2
                                    ok2 = True
                if not ok2:
                    return None
                cmd = repaired

            return SLMTranslation(
                command=cmd,
                shell=out_shell,
                explanation=expl or "Generated locally by NeuroShell SLM.",
                needs_clarification=False,
                latency_ms=ms,
            )

    def fix_error(
        self,
        command: str,
        stderr: str,
        *,
        shell: str = "powershell",
    ) -> SLMFix | None:
        """Suggest a safe repaired command from stderr using Error Fixer LoRA (id=0)."""
        trimmed_err = "\n".join((stderr or "").strip().splitlines()[:12])[:600]
        user_prompt = f"Shell: {shell}\nFailed Command: {command}\nStderr:\n{trimmed_err}"
        with self._lock:
            raw, ms = self._complete_locked(
                system=_FIXER_SYSTEM,
                user=user_prompt,
                mode="fixer",
                max_tokens=160,
                grammar=_FIXER_GBNF,
            )
        if not raw:
            return None
        try:
            data = json.loads(raw)
        except ValueError:
            return None
        fix_cmd = str(data.get("fix_command") or "").strip()
        if fix_cmd and fix_cmd.casefold() == (command or "").strip().casefold():
            fix_cmd = ""
        if fix_cmd:
            ok, _ = validate_generated_command(fix_cmd, shell)
            if not ok:
                fix_cmd = ""
        return SLMFix(
            fix_command=fix_cmd,
            root_cause=str(data.get("root_cause") or "execution_error"),
            explanation=str(data.get("explanation") or ""),
            latency_ms=ms,
        )

    def explain_command(self, command: str, *, shell: str = "powershell") -> tuple[str, float]:
        """Explain any CLI command concisely using Explainer LoRA (id=1)."""
        user_prompt = f"Shell: {shell}\nCommand: {command.strip()}"
        with self._lock:
            return self._complete_locked(
                system=_EXPLAIN_SYSTEM,
                user=user_prompt,
                mode="explain",
                max_tokens=120,
                grammar=None,
            )

    def plan_steps(
        self,
        query: str,
        *,
        shell: str = "powershell",
        os_name: str | None = None,
        workspace_context: str = "",
        max_steps: int = 4,
    ) -> SLMPlan | None:
        """Break a safe multi-step English request into 2..max_steps validated native shell commands."""
        reason = clarification_reason(query)
        if reason:
            return SLMPlan(steps=[], needs_clarification=True, explanation=reason, latency_ms=0.0)

        target_os = os_name or platform.system()
        lines = [f"OS: {target_os} | Shell: {shell}"]
        if workspace_context:
            lines.append(f"Workspace: {workspace_context.strip()}")
        lines.append(f"Request: {query}")
        user_prompt = "\n".join(lines)

        with self._lock:
            raw, ms = self._complete_locked(
                system=_PLANNER_SYSTEM,
                user=user_prompt,
                mode="base",
                max_tokens=240,
                grammar=_PLANNER_GBNF,
            )
        if not raw:
            return None
        try:
            data = json.loads(raw)
        except ValueError:
            return None

        clar = bool(data.get("needs_clarification", False))
        raw_steps = data.get("steps")
        if clar or not isinstance(raw_steps, list) or not (2 <= len(raw_steps) <= max_steps):
            return SLMPlan(
                steps=[],
                needs_clarification=True,
                explanation="Multi-step request could not be planned safely.",
                latency_ms=ms,
            )

        valid_steps: list[SLMPlanStep] = []
        for item in raw_steps:
            if not isinstance(item, dict):
                return None
            step_cmd = str(item.get("command") or "").strip()
            step_expl = str(item.get("explanation") or "").strip() or "Executes planned step."
            ok_cmd, _ = validate_generated_command(step_cmd, shell)
            if not ok_cmd:
                return None
            valid_steps.append(SLMPlanStep(command=step_cmd, explanation=step_expl))

        combined_cmds = " ".join(s.command for s in valid_steps)
        if not verify_argument_fidelity(query, combined_cmds)[0]:
            return None

        return SLMPlan(
            steps=valid_steps,
            needs_clarification=False,
            explanation=f"Multi-step plan ({len(valid_steps)} steps)",
            latency_ms=ms,
        )


_SHARED_SLM: LocalSLMEngine | None = None
_SHARED_SLM_LOCK = threading.Lock()


def get_local_slm() -> LocalSLMEngine:
    """Process-wide LocalSLMEngine singleton respecting current config settings."""
    global _SHARED_SLM
    with _SHARED_SLM_LOCK:
        if _SHARED_SLM is None or _SHARED_SLM._closed:
            try:
                from config import load_config
                cfg = load_config().llm
                _SHARED_SLM = LocalSLMEngine(
                    backend=getattr(cfg, "slm_backend", "cpu"),
                    ctx_size=int(getattr(cfg, "slm_ctx_size", 512)),
                    idle_timeout_s=int(getattr(cfg, "slm_idle_timeout_s", 180)),
                )
            except Exception:
                _SHARED_SLM = LocalSLMEngine()
        return _SHARED_SLM


def shutdown_local_slm() -> None:
    """Shut down the process-wide LocalSLMEngine singleton if initialized."""
    global _SHARED_SLM
    with _SHARED_SLM_LOCK:
        if _SHARED_SLM is not None:
            try:
                _SHARED_SLM.shutdown()
            except Exception:
                pass
            _SHARED_SLM = None


def reload_local_slm() -> LocalSLMEngine:
    """Reset the shared LocalSLMEngine singleton so newly downloaded weights take effect."""
    shutdown_local_slm()
    return get_local_slm()
