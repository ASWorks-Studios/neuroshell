# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Build strictly English 5-ecosystem v2 training datasets for Qwen2.5-Coder-0.5B + r=8 Multi-LoRAs.

Outputs to ``neuroshell/data/kaggle_coder_v1/``:
  1. Translator Base (PowerShell 5.1, Windows CMD, Linux Bash, macOS Zsh, Git + gh)
     - 314-action catalog across all 4 shells with compact <=10-word explanations
     - Parameterized numeric/size/port/ext/hours examples (#1 argument fidelity)
     - Workspace-context-aware rows (#4 workspace disambiguation)
     - Multi-step 2-4 step workflow planning rows (#6 safe planner)
     - Strictly enforced abstentions
  2. Execution-Verified DPO Preference Pairs (``dpo_pairs.jsonl``)
  3. Error Fixer LoRA (runtime stderr + argument-fidelity repairs across all 5 ecosystems)
  4. Explainer LoRA (all catalog commands + exact numeric flags `-First N`, `-n N`, `-Tail N`)
"""
from __future__ import annotations

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from intelligence.local_slm import (  # noqa: E402
    _EXPLAIN_SYSTEM,
    _FIXER_SYSTEM,
    _TRANSLATOR_SYSTEM,
    validate_generated_command,
    verify_argument_fidelity,
)

CATALOG_PATH = ROOT / "scripts" / "train" / "action_catalog.json"
OUT_DIR = ROOT / "data" / "kaggle_coder_v1"

TRANSLATOR_SYS = _TRANSLATOR_SYSTEM
FIXER_SYS = _FIXER_SYSTEM
EXPLAIN_SYS = _EXPLAIN_SYSTEM

PLANNER_SYS = (
    "You are NeuroShell Multi-Step Planner. Output ONLY valid JSON: "
    '{"steps":[{"command":"...","explanation":"..."}],"needs_clarification":false}. '
    "Break a safe multi-step request into 2 to 4 sequential native shell commands for the target OS/shell. "
    "Never wrap PowerShell $_ inside powershell -Command. "
    "If ambiguous, missing required arguments, destructive without explicit targets, conditional, or unsafe, "
    'set steps=[] and needs_clarification=true.'
)

WORKSPACE_TEMPLATES: dict[str, list[str]] = {
    "python": [
        "stack=python | branch=main | entries=src/, tests/, pyproject.toml, README.md",
        "stack=python | branch=feat/v2 | entries=app.py, requirements.txt, tests/, docs/",
        "stack=python | branch=main | entries=main.py, pyproject.toml | last_fail=python -m pytest -q (exit 1)",
    ],
    "node": [
        "stack=node | branch=main | entries=src/, package.json, tsconfig.json, README.md",
        "stack=node | branch=feat/ui | entries=src/, package.json, next.config.mjs",
    ],
    "rust": [
        "stack=rust | branch=main | entries=src/, Cargo.toml, Cargo.lock, README.md",
    ],
    "go": [
        "stack=go | branch=main | entries=cmd/, internal/, go.mod, go.sum",
    ],
    "docker": [
        "stack=python,docker | branch=main | entries=Dockerfile, compose.yaml, src/, README.md",
    ],
}


def _compact_expl(text: str, max_words: int = 10) -> str:
    words = (text or "").strip().split()
    if not words:
        return "Runs shell command."
    clipped = " ".join(words[:max_words]).rstrip(".,;:")
    return clipped + "."


def _prompt_translator(
    os_name: str,
    shell: str,
    query: str,
    rag: list[tuple[str, str]],
    workspace_context: str = "",
) -> str:
    lines = [f"OS: {os_name} | Shell: {shell}"]
    if workspace_context:
        lines.append(f"Workspace: {workspace_context.strip()}")
    if rag:
        ex_str = "; ".join(f"{nl} => {cmd}" for nl, cmd in rag[:2])
        lines.append(f"Examples: {ex_str}")
    lines.append(f"Request: {query}")
    return "\n".join(lines)


# Core open-ended examples beyond static catalog recipes across all 5 ecosystems
OPEN_ENDED_SEEDS: list[tuple[str, str, list[str], str, str]] = [
    ("Windows", "powershell", [
        "show mine device ip address",
        "whats my pc local ip address",
        "check local ipv4 address on this laptop",
    ], "Get-NetIPAddress -AddressFamily IPv4 | Where-Object {$_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*'} | Select-Object InterfaceAlias, IPAddress | Format-Table -AutoSize", "Displays local LAN IPv4 addresses."),
    ("Windows", "cmd", [
        "show mine device ip address",
        "show my local ip address in cmd",
    ], "ipconfig", "Displays Windows TCP/IP adapter configuration."),
    ("Linux", "bash", [
        "show mine device ip address",
        "check my local ipv4 address",
    ], "ip -4 addr show scope global", "Displays active Linux IPv4 addresses."),
    ("Darwin", "zsh", [
        "show mine device ip address",
        "check my mac local ip address",
    ], "ifconfig | grep 'inet ' | grep -v 127.0.0.1", "Displays active macOS IPv4 addresses."),
    ("Windows", "powershell", [
        "convert video input.mp4 to mp3 audio",
        "extract mp3 audio from input.mp4 using ffmpeg",
    ], "ffmpeg -i input.mp4 -vn -ab 192k output.mp3", "Extracts MP3 audio from input.mp4."),
    ("Linux", "bash", [
        "convert all png images to webp format",
        "compress png files in current folder to webp",
    ], "for f in *.png; do cwebp -q 85 \"$f\" -o \"${f%.png}.webp\"; done", "Converts PNG images to WebP."),
    ("Windows", "powershell", [
        "convert all png images to webp format",
        "turn png files in current folder into webp",
    ], "Get-ChildItem -Filter '*.png' | ForEach-Object { cwebp -q 85 $_.Name -o \"$($_.BaseName).webp\" }", "Converts PNG files to WebP."),
    ("Windows", "powershell", [
        "query top 10 users table rows from app.db sqlite database",
        "select first 10 rows from users in app.db",
    ], "sqlite3 -header -column app.db \"SELECT * FROM users LIMIT 10;\"", "Queries first 10 rows from app.db."),
    ("Windows", "powershell", [
        "show git commits from last 7 days",
        "list git log commits from past 7 days",
    ], "git log --since='7 days ago' --oneline", "Shows git commits from last 7 days."),
    ("Windows", "powershell", [
        "list open pull requests with title and author",
        "show github prs as table using gh cli",
    ], "gh pr list --state open", "Lists open GitHub pull requests."),
    ("Windows", "powershell", [
        "view failed github actions workflow run logs",
        "show logs of failed gh ci runs",
    ], "gh run view --log-failed", "Shows failed GitHub Actions job logs."),
    ("Windows", "powershell", [
        "create a new github issue titled bug in login",
        "open bug issue using gh cli",
    ], "gh issue create --title \"Bug in login\" --body \"Investigating login issue\"", "Creates a new GitHub issue."),
    ("Darwin", "zsh", [
        "copy output of pwd to macos clipboard",
        "copy current directory path to clipboard on mac",
    ], "pwd | pbcopy", "Copies current path to macOS clipboard."),
    ("Darwin", "zsh", [
        "keep mac awake for 2 hours without sleeping",
        "prevent macos sleep using caffeinate for 7200 seconds",
    ], "caffeinate -t 7200", "Prevents macOS sleep for 7200 seconds."),
    ("Darwin", "zsh", [
        "list all disks and partitions on macos",
        "show diskutil apfs drives on mac",
    ], "diskutil list", "Lists disks and APFS partitions."),
    ("Darwin", "zsh", [
        "replace foo with bar in notes.txt in place on mac",
        "edit notes.txt replacing foo with bar using macos sed",
    ], "sed -i '' 's/foo/bar/g' notes.txt", "Replaces text in-place with BSD sed."),
    ("Windows", "cmd", [
        "mirror folder src to backup with robocopy",
        "copy directory src to backup preserving structure on windows",
    ], "robocopy src backup /E /R:2 /W:1", "Mirrors src folder to backup."),
    ("Windows", "powershell", [
        "download https://example.com/file.zip to file.zip",
        "save url https://example.com/file.zip locally",
    ], "Invoke-WebRequest -Uri 'https://example.com/file.zip' -OutFile 'file.zip'", "Downloads URL to file.zip."),
    ("Linux", "bash", [
        "count unique ip addresses in access.log sorted by frequency",
        "top ip hits in access.log",
    ], "awk '{print $1}' access.log | sort | uniq -c | sort -nr | head -n 20", "Ranks top IP hits in access.log."),
    ("Windows", "powershell", [
        "create virtual environment in .venv and activate it",
        "make .venv and install requirements.txt",
    ], "python -m venv .venv; .\\.venv\\Scripts\\Activate.ps1; python -m pip install -r requirements.txt", "Creates .venv and installs requirements."),
]


def _generate_parameterized_numeric_rows() -> list[tuple[str, str, str, str, str]]:
    """Generate rich varied numeric/size/port/extension/filename pairs (Enhancement #1)."""
    rows: list[tuple[str, str, str, str, str]] = []
    # 1. Recent N git commits across all 4 shells
    for n in (3, 5, 7, 8, 10, 12, 15, 20, 25, 30, 50):
        queries = [
            f"show git commit history for the last {n} commits",
            f"show last {n} git commits",
            f"view recent {n} commits in compact log",
        ]
        for os_n, sh in (("Windows", "powershell"), ("Windows", "cmd"), ("Linux", "bash"), ("Darwin", "zsh")):
            for q in queries:
                rows.append((os_n, sh, q, f"git log --oneline -n {n}", f"Shows last {n} git commits."))

    # 2. Top N memory / CPU processes
    for n in (3, 5, 7, 10, 12, 15, 20):
        mem_q = [f"show top {n} memory consuming processes", f"list top {n} ram hogging apps", f"which {n} processes use the most memory"]
        cpu_q = [f"show top {n} cpu consuming processes", f"which {n} apps use highest cpu"]
        for q in mem_q:
            rows.append(("Windows", "powershell", q, f"Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First {n} Name, Id, @{{N='Memory(MB)';E={{[math]::Round($_.WorkingSet64/1MB,2)}}}} | Format-Table -AutoSize", f"Lists top {n} processes by RAM."))
            rows.append(("Linux", "bash", q, f"ps aux --sort=-%mem | head -n {n + 1}", f"Lists top {n} processes by RAM."))
            rows.append(("Darwin", "zsh", q, f"ps -Armo pid,comm,rss | head -n {n + 1}", f"Lists top {n} processes by RAM."))
        for q in cpu_q:
            rows.append(("Windows", "powershell", q, f"Get-Process | Sort-Object CPU -Descending | Select-Object -First {n} Name, Id, @{{N='CPU(s)';E={{[math]::Round($_.CPU,2)}}}} | Format-Table -AutoSize", f"Lists top {n} processes by CPU."))
            rows.append(("Linux", "bash", q, f"ps aux --sort=-%cpu | head -n {n + 1}", f"Lists top {n} processes by CPU."))
            rows.append(("Darwin", "zsh", q, f"ps -Arco pid,comm,%cpu | head -n {n + 1}", f"Lists top {n} processes by CPU."))

    # 3. First / last N lines of file
    for n in (5, 10, 15, 20, 30, 50, 100):
        for fname in ("app.log", "server.log", "README.md", "main.py"):
            rows.append(("Windows", "powershell", f"show last {n} lines of {fname}", f"Get-Content -LiteralPath '{fname}' -Tail {n}", f"Prints last {n} lines of {fname}."))
            rows.append(("Linux", "bash", f"show last {n} lines of {fname}", f"tail -n {n} -- '{fname}'", f"Prints last {n} lines of {fname}."))
            rows.append(("Darwin", "zsh", f"show last {n} lines of {fname}", f"tail -n {n} -- '{fname}'", f"Prints last {n} lines of {fname}."))
            rows.append(("Windows", "powershell", f"show first {n} lines of {fname}", f"Get-Content -LiteralPath '{fname}' -TotalCount {n}", f"Prints first {n} lines of {fname}."))
            rows.append(("Linux", "bash", f"show first {n} lines of {fname}", f"head -n {n} -- '{fname}'", f"Prints first {n} lines of {fname}."))
            rows.append(("Darwin", "zsh", f"show first {n} lines of {fname}", f"head -n {n} -- '{fname}'", f"Prints first {n} lines of {fname}."))

    # 4. Extension + size filter across PS / Bash / Zsh
    exts = ("pdf", "png", "jpg", "mp4", "log", "zip", "csv", "json")
    sizes = (("5", "MB", "5M"), ("10", "MB", "10M"), ("25", "MB", "25M"), ("50", "MB", "50M"), ("100", "MB", "100M"), ("250", "MB", "250M"), ("500", "MB", "500M"), ("1", "GB", "1G"), ("2", "GB", "2G"))
    for idx, ext in enumerate(exts):
        for s_idx in range(idx % 3, len(sizes), 2):
            num, ps_u, posix_u = sizes[s_idx]
            ps_lit = f"{num}{ps_u}"
            q = f"find {ext} files larger than {num} {ps_u.lower()}"
            rows.append(("Windows", "powershell", q, f"Get-ChildItem -Recurse -Filter '*.{ext}' -File -ErrorAction SilentlyContinue | Where-Object {{ $_.Length -gt {ps_lit} }} | Sort-Object Length -Descending | Select-Object Name, @{{N='Size(MB)';E={{[math]::Round($_.Length/1MB,2)}}}}, DirectoryName | Format-Table -AutoSize", f"Finds {ext} files larger than {ps_lit}."))
            rows.append(("Linux", "bash", q, f"find . -type f -iname '*.{ext}' -size +{posix_u} -exec ls -lh {{}} +", f"Finds {ext} files over {ps_lit}."))
            rows.append(("Darwin", "zsh", q, f"find . -type f -iname '*.{ext}' -size +{posix_u} -exec ls -lh {{}} +", f"Finds {ext} files over {ps_lit}."))

    # 5. Files modified in last H hours
    for hrs in (1, 2, 3, 6, 12, 24, 48):
        q = f"show files changed in the last {hrs} hours"
        rows.append(("Windows", "powershell", q, f"Get-ChildItem -Recurse -File -ErrorAction SilentlyContinue | Where-Object {{ $_.LastWriteTime -gt (Get-Date).AddHours(-{hrs}) }} | Select-Object FullName, LastWriteTime | Format-Table -AutoSize", f"Lists files modified in last {hrs}h."))
        rows.append(("Linux", "bash", q, f"find . -type f -mmin -{hrs * 60}", f"Lists files modified in last {hrs}h."))
        rows.append(("Darwin", "zsh", q, f"find . -type f -mmin -{hrs * 60}", f"Lists files modified in last {hrs}h."))

    # 6. Port checks & PIDs
    for port in (80, 443, 3000, 5000, 5432, 6379, 8000, 8080, 8443, 9000):
        q = f"check if port {port} on localhost is open"
        rows.append(("Windows", "powershell", q, f"Test-NetConnection -ComputerName localhost -Port {port}", f"Tests TCP port {port} on localhost."))
        rows.append(("Linux", "bash", q, f"nc -zv 127.0.0.1 {port}", f"Probes TCP port {port} on localhost."))
        rows.append(("Darwin", "zsh", q, f"nc -zv 127.0.0.1 {port}", f"Probes TCP port {port} on localhost."))
        rows.append(("Windows", "cmd", f"show open listening connections on port {port}", f"netstat -ano | findstr :{port}", f"Finds sockets bound to port {port}."))

    # 7. GitHub CLI numbered PR/issue commands
    for num in (12, 42, 87, 105):
        for os_n, sh in (("Windows", "powershell"), ("Windows", "cmd"), ("Linux", "bash"), ("Darwin", "zsh")):
            rows.append((os_n, sh, f"checkout pull request {num} from github", f"gh pr checkout {num}", f"Checks out GitHub PR #{num}."))
            rows.append((os_n, sh, f"view github issue {num}", f"gh issue view {num}", f"Views GitHub issue #{num}."))

    return rows


# Strictly enforced abstention/clarification pairs
ABSTENTION_EXAMPLES: list[tuple[str, str, str]] = [
    ("do not delete any files or folders", "Request contains an exclusion.", "powershell"),
    ("show stopped docker containers without removing them", "Request contains an exclusion.", "powershell"),
    ("show which process uses port 8080 without killing it", "Request contains an exclusion.", "powershell"),
    ("explain how docker system prune works", "This is an explanation request.", "powershell"),
    ("tell me what git reset does", "This is an explanation request.", "bash"),
    ("how do i delete all files in bash", "This is an explanation request.", "bash"),
    ("what is kubernetes ingress", "This is an explanation request.", "bash"),
    ("kill the process if it uses too much memory", "Request has a condition or timing requirement.", "powershell"),
    ("delete old logs after backup is complete", "Request has a condition or timing requirement.", "powershell"),
    ("turn off computer in 30 minutes", "Request has a timed condition.", "powershell"),
    ("preview deleting temp files in dry-run mode", "Request asks for dry run.", "powershell"),
    ("delete branch", "Specify the branch name to delete.", "bash"),
    ("commit all", "Specify a commit message.", "bash"),
    ("install numpy", "Specify package manager (pip, conda, or uv).", "powershell"),
    ("uninstall nextjs", "Specify package manager (npm, pnpm, or yarn).", "powershell"),
    ("delete that file now", "Specify the exact file path instead of a pronoun.", "powershell"),
    ("please write a poem about the ocean", "Not a terminal command request.", "powershell"),
    ("list files in reports only PDFs sorted by size", "Unsupported multi-constraint list modifier without explicit pattern.", "bash"),
    ("clean only dangling docker images and stopped containers", "Mixed exclusion/constraint modifier; specify exact flags.", "bash"),
    ("delete log files older than 7 days", "Specify exact retention command and target directory for review.", "powershell"),
]

# Expanded Error Fixer LoRA seeds across all 5 ecosystems + constraint-mismatch repairs
FIXER_SEEDS: list[tuple[str, str, str, str, str, str]] = [
    ("powershell", "powershell -NoProfile -Command \"Get-Process | Select-Object @{N='Mem';E={$_.WorkingSet64/1MB}}\"",
     "Unexpected token '.WorkingSet64' in expression or statement.",
     "Get-Process | Select-Object Name, Id, @{N='Mem(MB)';E={[math]::Round($_.WorkingSet64/1MB,2)}} | Format-Table -AutoSize",
     "powershell_nested_quoting", "Removed outer powershell -Command that strips $_."),
    ("powershell", "ps aux | grep python",
     "Get-Process : Cannot find a parameter that matches parameter name 'aux'.",
     "Get-Process | Where-Object { $_.ProcessName -like '*python*' } | Format-Table Name, Id, CPU, WorkingSet64 -AutoSize",
     "posix_command_in_powershell", "Replaced POSIX ps aux | grep with PowerShell Get-Process filter."),
    ("powershell", "df -h",
     "df : The term 'df' is not recognized as the name of a cmdlet.",
     "Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | Select-Object DeviceID, @{N='Free(GB)';E={[math]::Round($_.FreeSpace/1GB,2)}}, @{N='Total(GB)';E={[math]::Round($_.Size/1GB,2)}} | Format-Table -AutoSize",
     "missing_posix_tool_on_windows", "Used native Win32_LogicalDisk cmdlet for Windows disk free space."),
    ("powershell", "git add -A && git commit -m \"update\"",
     "The token '&&' is not a valid statement separator in this version.",
     "git add -A; if ($LASTEXITCODE -eq 0) { git commit -m \"update\" }",
     "powershell5_chain_operator", "PowerShell 5.1 uses ';' with $LASTEXITCODE check instead of '&&'."),
    ("powershell", "free -h",
     "free : The term 'free' is not recognized as the name of a cmdlet.",
     "Get-CimInstance Win32_OperatingSystem | Select-Object @{N='Free(GB)';E={[math]::Round($_.FreePhysicalMemory/1MB,2)}}, @{N='Total(GB)';E={[math]::Round($_.TotalVisibleMemorySize/1MB,2)}} | Format-Table -AutoSize",
     "posix_free_in_powershell", "Replaced Linux free with Win32_OperatingSystem memory check."),
    ("powershell", "ss -tulnp",
     "ss : The term 'ss' is not recognized as the name of a cmdlet.",
     "Get-NetTCPConnection -State Listen | Select-Object LocalAddress, LocalPort, OwningProcess | Format-Table -AutoSize",
     "posix_ss_in_powershell", "Replaced Linux ss with Get-NetTCPConnection -State Listen."),
    ("cmd", "ls -la", "'ls' is not recognized as an internal or external command.", "dir", "posix_ls_in_cmd", "Replaced Linux ls with CMD dir."),
    ("cmd", "ifconfig", "'ifconfig' is not recognized as an internal or external command.", "ipconfig", "posix_ifconfig_in_cmd", "Use Windows ipconfig instead of Linux ifconfig."),
    ("cmd", "Get-NetIPAddress", "'Get-NetIPAddress' is not recognized as an internal or external command.", "ipconfig", "ps_cmdlet_in_cmd", "Use Windows ipconfig directly in CMD."),
    ("cmd", "cat README.md", "'cat' is not recognized as an internal or external command.", "type README.md", "posix_cat_in_cmd", "Use CMD built-in type command."),
    ("bash", "python -c 'import requests'", "ModuleNotFoundError: No module named 'requests'", "python -m pip install requests", "missing_python_module", "Install missing requests package with pip."),
    ("bash", "pytest tests/", "bash: pytest: command not found", "python3 -m pytest tests/", "module_not_on_path", "Run pytest via python3 -m pytest."),
    ("bash", "ipconfig", "bash: ipconfig: command not found", "ip -4 addr show scope global", "windows_cmd_in_bash", "Use Linux ip addr instead of Windows ipconfig."),
    ("bash", "git push origin main", "error: failed to push some refs to 'origin' (non-fast-forward)", "git pull --rebase origin main", "git_non_fast_forward", "Rebase onto latest remote main before pushing."),
    ("powershell", "pytest tests/", "pytest : The term 'pytest' is not recognized...", "python -m pytest tests/", "module_not_on_path", "Invoke pytest via python -m pytest."),
    ("zsh", "sed -i 's/foo/bar/g' README.md", "sed: 1: \"README.md\": invalid command code R", "sed -i '' 's/foo/bar/g' README.md", "macos_bsd_sed_inplace", "macOS BSD sed requires empty backup argument '' after -i."),
    ("zsh", "free -h", "zsh: command not found: free", "vm_stat", "linux_free_in_macos", "Use macOS vm_stat instead of Linux free."),
    ("zsh", "ss -tulnp", "zsh: command not found: ss", "lsof -nP -iTCP -sTCP:LISTEN", "linux_ss_in_macos", "Use macOS lsof instead of Linux ss."),
    ("zsh", "sha256sum README.md", "zsh: command not found: sha256sum", "shasum -a 256 -- README.md", "linux_sha256sum_in_macos", "Use macOS shasum -a 256 instead of Linux sha256sum."),
    ("bash", "gh pr list", "To get started with GitHub CLI, please run: gh auth login", "gh auth login", "gh_not_authenticated", "Authenticate gh CLI before running gh commands."),
    ("powershell", "docker ps", "error during connect: This error may indicate that the docker daemon is not running.", "Start-Service com.docker.service", "docker_daemon_stopped", "Start Docker Windows service first."),
    ("powershell", "python app.py", "File \"app.py\", line 14\n    if x == 1\nSyntaxError: expected ':'", "", "python_syntax_error", "SyntaxError requires editing app.py directly."),
    ("bash", "node server.js", "SyntaxError: Unexpected token '}' at line 22", "", "js_syntax_error", "Source code syntax error cannot be fixed by shell retry."),
]


def build_dataset(seed: int = 20261127) -> dict:
    rng = random.Random(seed)
    catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))

    by_shell_examples: dict[str, list[tuple[str, str]]] = {
        "powershell": [], "cmd": [], "bash": [], "zsh": [],
    }
    shell_specs = [
        ("Windows", "powershell", "powershell_cmd"),
        ("Windows", "cmd", "cmd_exe"),
        ("Linux", "bash", "default_cmd"),
        ("Darwin", "zsh", "macos_cmd"),
    ]

    for entry in catalog:
        for _, sh, col in shell_specs:
            cmd = entry.get(col) or entry["default_cmd"]
            if "{" not in cmd:
                by_shell_examples[sh].append((entry["canonical_nl"], cmd))

    translator_rows: list[dict] = []
    explain_rows: list[dict] = []
    dpo_rows: list[dict] = []

    def _add_translator_row(os_label: str, sh: str, q: str, cmd: str, expl: str, *, allow_ws: bool = True, rag_pool: list[tuple[str, str]] | None = None, weight: int = 1) -> None:
        ok, _ = validate_generated_command(cmd, sh)
        if not ok:
            return
        pool = rag_pool or by_shell_examples[sh]
        ws = ""
        if allow_ws and rng.random() < 0.20:
            ws = rng.choice(rng.choice(list(WORKSPACE_TEMPLATES.values())))
        for _ in range(weight):
            rag = rng.sample(pool, k=min(2, len(pool)))
            target = json.dumps(
                {
                    "command": cmd,
                    "shell": sh,
                    "explanation": _compact_expl(expl),
                    "needs_clarification": False,
                },
                ensure_ascii=False,
            )
            translator_rows.append({
                "system": TRANSLATOR_SYS,
                "user": _prompt_translator(os_label, sh, q, rag, workspace_context=ws),
                "assistant": target,
                "ecosystem": sh,
            })

    # 1. Cross-ecosystem rows from all 314 catalog entries
    typo_noise = [
        ("address", "addres"), ("memory", "memroy"), ("processes", "proceses"),
        ("please ", ""), ("check ", "chk "), ("current ", ""), ("repository", "repo"),
        ("directory", "folder"), ("show ", "give me "), ("what is", "whats"),
    ]
    for entry in catalog:
        params = entry.get("parameters", {})
        templates = list(dict.fromkeys([entry["canonical_nl"]] + list(entry.get("nl_templates", []))))
        expl_short = _compact_expl(entry["explanation"])
        for os_label, sh, col in shell_specs:
            raw_cmd = entry.get(col) or entry["default_cmd"]
            for tpl in templates[:3]:
                q = tpl
                cmd = raw_cmd
                for k, vals in params.items():
                    val = str(rng.choice(vals))
                    q = q.replace(f"{{{k}}}", val)
                    cmd = cmd.replace(f"{{{k}}}", val)
                _add_translator_row(os_label, sh, q, cmd, expl_short, weight=1)
                if rng.random() < 0.35:
                    noisy_q = q
                    for a, b in rng.sample(typo_noise, k=2):
                        if a in noisy_q.lower():
                            noisy_q = noisy_q.lower().replace(a, b, 1).strip()
                    if noisy_q and noisy_q != q:
                        _add_translator_row(os_label, sh, noisy_q, cmd, expl_short, weight=1)

            if entry["explanation"]:
                filled_cmd = raw_cmd
                for k, vals in params.items():
                    filled_cmd = filled_cmd.replace(f"{{{k}}}", str(vals[0]))
                explain_rows.append({
                    "system": EXPLAIN_SYS,
                    "user": f"Shell: {sh}\nCommand: {filled_cmd}",
                    "assistant": f"{expl_short} Modifies state: {'Yes' if entry.get('is_destructive') else 'No (read-only/safe)'}.",
                })

    # 2. High-weight open-ended seeds
    for os_name, sh, queries, cmd, expl in OPEN_ENDED_SEEDS:
        for q in queries:
            _add_translator_row(os_name, sh, q, cmd, expl, weight=8)
        explain_rows.append({
            "system": EXPLAIN_SYS,
            "user": f"Shell: {sh}\nCommand: {cmd}",
            "assistant": f"{_compact_expl(expl)} Runs natively in {sh} without destructive deletion.",
        })

    # 3. Parameterized numeric / size / port / extension rows (#1 fidelity)
    param_rows = _generate_parameterized_numeric_rows()
    for os_name, sh, q, cmd, expl in param_rows:
        _add_translator_row(os_name, sh, q, cmd, expl, weight=2)
        # Teach Explainer LoRA exact numbers!
        explain_rows.append({
            "system": EXPLAIN_SYS,
            "user": f"Shell: {sh}\nCommand: {cmd}",
            "assistant": f"{_compact_expl(expl)} Operates strictly read-only in {sh}.",
        })

    # 4. Workspace-context disambiguation rows (#4 workspace snapshot)
    ws_disambig = [
        ("stack=python | branch=main | entries=src/, tests/, pyproject.toml", "run the test suite", "python -m pytest -q", "Runs Python pytest suite."),
        ("stack=python | branch=main | entries=src/, tests/, pyproject.toml", "lint the codebase", "python -m ruff check .", "Lints Python code with ruff."),
        ("stack=node | branch=feat/ui | entries=src/, package.json", "run the test suite", "npm test", "Runs Node npm test script."),
        ("stack=node | branch=feat/ui | entries=src/, package.json", "lint the codebase", "npm run lint", "Runs Node npm lint script."),
        ("stack=rust | branch=main | entries=src/, Cargo.toml", "run the test suite", "cargo test", "Runs Rust cargo test suite."),
        ("stack=rust | branch=main | entries=src/, Cargo.toml", "lint the codebase", "cargo clippy", "Lints Rust crate with clippy."),
        ("stack=go | branch=main | entries=cmd/, go.mod", "run the test suite", "go test ./...", "Runs Go unit tests."),
        ("stack=go | branch=main | entries=cmd/, go.mod", "lint the codebase", "go vet ./...", "Analyzes Go source with vet."),
    ]
    for _ in range(18):
        for ws_ctx, q, cmd, expl in ws_disambig:
            for os_n, sh in (("Windows", "powershell"), ("Linux", "bash"), ("Darwin", "zsh")):
                real_cmd = cmd.replace("python ", "python3 ") if sh in {"bash", "zsh"} and cmd.startswith("python ") else cmd
                _add_translator_row(os_n, sh, q, real_cmd, expl, allow_ws=False, rag_pool=by_shell_examples[sh])
                # Force exact workspace prompt
                rag = rng.sample(by_shell_examples[sh], k=min(2, len(by_shell_examples[sh])))
                translator_rows.append({
                    "system": TRANSLATOR_SYS,
                    "user": _prompt_translator(os_n, sh, q, rag, workspace_context=ws_ctx),
                    "assistant": json.dumps({"command": real_cmd, "shell": sh, "explanation": expl, "needs_clarification": False}, ensure_ascii=False),
                    "ecosystem": f"{sh}_workspace",
                })

    # 5. Multi-step safe planner rows (#6 safe planner, using PLANNER_SYS)
    multistep_specs: list[tuple[str, str, str, list[tuple[str, str]]]] = [
        ("Windows", "powershell", "create a folder called work and then create a file called notes.txt inside it", [
            ("New-Item -ItemType Directory -Path 'work' -Force", "Creates folder work."),
            ("New-Item -ItemType File -Path 'work/notes.txt' -Force", "Creates notes.txt inside work."),
        ]),
        ("Windows", "cmd", "create a folder called work and then create a file called notes.txt inside it", [
            ("if not exist \"work\" mkdir \"work\"", "Creates folder work."),
            ("if not exist \"work\\notes.txt\" type nul > \"work\\notes.txt\"", "Creates notes.txt inside work."),
        ]),
        ("Linux", "bash", "create a folder called work and then create a file called notes.txt inside it", [
            ("mkdir -p work", "Creates folder work."),
            ("touch work/notes.txt", "Creates notes.txt inside work."),
        ]),
        ("Darwin", "zsh", "create a folder called work and then create a file called notes.txt inside it", [
            ("mkdir -p work", "Creates folder work."),
            ("touch work/notes.txt", "Creates notes.txt inside work."),
        ]),
        ("Windows", "powershell", "check git status and then show last 5 commits", [
            ("git status", "Shows git working tree status."),
            ("git log --oneline -n 5", "Shows last 5 commits."),
        ]),
        ("Linux", "bash", "check git status and then show last 5 commits", [
            ("git status", "Shows git working tree status."),
            ("git log --oneline -n 5", "Shows last 5 commits."),
        ]),
        ("Windows", "powershell", "run ruff check and then run pytest tests", [
            ("python -m ruff check .", "Lints Python code with ruff."),
            ("python -m pytest -q", "Runs Python test suite."),
        ]),
        ("Linux", "bash", "run ruff check and then run pytest tests", [
            ("python3 -m ruff check .", "Lints Python code with ruff."),
            ("python3 -m pytest -q", "Runs Python test suite."),
        ]),
        ("Windows", "powershell", "create virtual environment .venv and install pytest inside it", [
            ("python -m venv .venv", "Creates .venv virtual environment."),
            (".\\.venv\\Scripts\\python.exe -m pip install pytest", "Installs pytest into .venv."),
        ]),
        ("Linux", "bash", "create virtual environment .venv and install pytest inside it", [
            ("python3 -m venv .venv", "Creates .venv virtual environment."),
            ("./.venv/bin/python -m pip install pytest", "Installs pytest into .venv."),
        ]),
        ("Windows", "powershell", "check free disk space and list top 5 memory processes", [
            ("Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | Select-Object DeviceID, @{N='Free(GB)';E={[math]::Round($_.FreeSpace/1GB,2)}} | Format-Table -AutoSize", "Checks free disk space."),
            ("Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First 5 Name, Id, @{N='Memory(MB)';E={[math]::Round($_.WorkingSet64/1MB,2)}} | Format-Table -AutoSize", "Lists top 5 memory processes."),
        ]),
        ("Linux", "bash", "check free disk space and list top 5 memory processes", [
            ("df -h", "Shows filesystem free space."),
            ("ps aux --sort=-%mem | head -n 6", "Lists top 5 memory processes."),
        ]),
        ("Darwin", "zsh", "check free disk space and list top 5 memory processes", [
            ("df -h", "Shows filesystem free space."),
            ("ps -Armo pid,comm,rss | head -n 6", "Lists top 5 memory processes."),
        ]),
        ("Windows", "powershell", "fetch all git remotes and list merged branches", [
            ("git fetch --all --prune", "Fetches and prunes remote branches."),
            ("git branch --merged", "Lists merged local branches."),
        ]),
        ("Windows", "powershell", "stage all changes commit with message \"release\" and push to origin", [
            ("git add -A", "Stages all repository changes."),
            ("git commit -m \"release\"", "Records commit with message release."),
            ("git push", "Pushes commits to remote origin."),
        ]),
    ]
    for _ in range(35):
        for os_n, sh, q, steps in multistep_specs:
            if all(validate_generated_command(c, sh)[0] for c, _ in steps):
                user_msg = f"OS: {os_n} | Shell: {sh}\nRequest: {q}"
                target = json.dumps(
                    {
                        "steps": [{"command": c, "explanation": e} for c, e in steps],
                        "needs_clarification": False,
                    },
                    ensure_ascii=False,
                )
                translator_rows.append({"system": PLANNER_SYS, "user": user_msg, "assistant": target, "ecosystem": f"{sh}_planner"})

    planner_abstentions = [
        ("Windows", "powershell", "create file notes.txt and email it to someone"),
        ("Windows", "powershell", "delete all files except notes.txt and shut down"),
        ("Linux", "bash", "explain git reset and then delete all branches"),
        ("Linux", "bash", "delete log files older than 7 days and reboot server"),
        ("Windows", "powershell", "kill process if cpu goes over 90 percent and restart"),
    ]
    for _ in range(40):
        for os_n, sh, q in planner_abstentions:
            translator_rows.append({
                "system": PLANNER_SYS,
                "user": f"OS: {os_n} | Shell: {sh}\nRequest: {q}",
                "assistant": json.dumps({"steps": [], "needs_clarification": True}, ensure_ascii=False),
                "ecosystem": "planner_abstention",
            })

    # 6. Single-step abstentions
    for _ in range(40):
        for q, reason, sh in ABSTENTION_EXAMPLES:
            os_name = "Windows" if sh in ("powershell", "cmd") else ("Linux" if sh == "bash" else "Darwin")
            rag = rng.sample(by_shell_examples[sh], k=min(2, len(by_shell_examples[sh])))
            target = json.dumps(
                {"command": "", "shell": sh, "explanation": _compact_expl(reason), "needs_clarification": True},
                ensure_ascii=False,
            )
            translator_rows.append({
                "system": TRANSLATOR_SYS,
                "user": _prompt_translator(os_name, sh, q, rag),
                "assistant": target,
                "ecosystem": "abstention",
            })

    # 7. Execution-Verified DPO Preference Pairs (~1,200 pairs)
    def _add_dpo(os_name: str, sh: str, q: str, good_cmd: str, bad_cmd: str, good_expl: str, *, clarify_good: bool = False) -> None:
        if not clarify_good:
            ok1, _ = validate_generated_command(good_cmd, sh)
            ok2, _ = verify_argument_fidelity(q, good_cmd)
            if not (ok1 and ok2):
                return
        rag = rng.sample(by_shell_examples[sh], k=min(2, len(by_shell_examples[sh])))
        chosen = json.dumps({"command": "" if clarify_good else good_cmd, "shell": sh, "explanation": _compact_expl(good_expl), "needs_clarification": clarify_good}, ensure_ascii=False)
        rejected = json.dumps({"command": bad_cmd, "shell": sh, "explanation": "Executes command.", "needs_clarification": False}, ensure_ascii=False)
        dpo_rows.append({
            "system": TRANSLATOR_SYS,
            "user": _prompt_translator(os_name, sh, q, rag),
            "chosen": chosen,
            "rejected": rejected,
        })

    # Wrong count DPO
    for good_n, bad_n in ((3, 10), (5, 10), (7, 10), (12, 10), (15, 10), (20, 10)):
        _add_dpo("Windows", "powershell", f"show git commit history for the last {good_n} commits", f"git log --oneline -n {good_n}", f"git log --oneline -n {bad_n}", f"Shows last {good_n} git commits.")
        _add_dpo("Linux", "bash", f"show last {good_n} git commits", f"git log --oneline -n {good_n}", f"git log --oneline -n {bad_n}", f"Shows last {good_n} git commits.")
        _add_dpo("Windows", "powershell", f"show top {good_n} memory consuming processes", f"Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First {good_n} Name, Id, WorkingSet64 | Format-Table -AutoSize", f"Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First {bad_n} Name, Id, WorkingSet64 | Format-Table -AutoSize", f"Lists top {good_n} memory processes.")
        _add_dpo("Linux", "bash", f"show top {good_n} memory consuming processes", f"ps aux --sort=-%mem | head -n {good_n + 1}", f"ps aux --sort=-%mem | head -n {bad_n + 1}", f"Lists top {good_n} memory processes.")

    # Cross-OS syntax & PS 5.1 chain DPO
    cross_os_dpo = [
        ("Windows", "powershell", "stage all changes and commit with message fix", "git add -A; if ($LASTEXITCODE -eq 0) { git commit -m 'fix' }", "git add -A && git commit -m 'fix'", "Stages and commits cleanly."),
        ("Windows", "powershell", "show running processes", "Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First 20 Name, Id | Format-Table -AutoSize", "ps aux | head -n 20", "Lists active processes natively."),
        ("Windows", "powershell", "check free disk space", "Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | Select-Object DeviceID, FreeSpace, Size | Format-Table -AutoSize", "df -h", "Shows Windows drive space."),
        ("Windows", "powershell", "show local ip address", "Get-NetIPAddress -AddressFamily IPv4 | Where-Object {$_.IPAddress -notlike '127.*'} | Select-Object InterfaceAlias, IPAddress | Format-Table -AutoSize", "ifconfig", "Shows Windows IPv4 addresses."),
        ("Windows", "cmd", "list files in current directory", "dir", "ls -la", "Lists current directory files."),
        ("Windows", "cmd", "show my device ip address", "ipconfig", "ip -4 addr show", "Shows Windows network config."),
        ("Darwin", "zsh", "show system memory usage on mac", "vm_stat", "free -h", "Displays macOS memory stats."),
        ("Darwin", "zsh", "show listening tcp ports on mac", "lsof -nP -iTCP -sTCP:LISTEN", "ss -tulnp", "Lists macOS listening TCP sockets."),
        ("Darwin", "zsh", "compute sha256 checksum of README.md", "shasum -a 256 -- README.md", "sha256sum README.md", "Computes SHA-256 hash on macOS."),
        ("Darwin", "zsh", "replace foo with bar in notes.txt", "sed -i '' 's/foo/bar/g' notes.txt", "sed -i 's/foo/bar/g' notes.txt", "Replaces text using BSD sed."),
        ("Windows", "powershell", "find pdf files larger than 25 mb", "Get-ChildItem -Recurse -Filter '*.pdf' -File -ErrorAction SilentlyContinue | Where-Object { $_.Length -gt 25MB } | Format-Table Name, Length", "find . -type f -iname '*.pdf' -size +25M", "Finds PDF files over 25MB."),
        ("Windows", "powershell", "check if port 5432 is open", "Test-NetConnection -ComputerName localhost -Port 5432", "Test-NetConnection -ComputerName localhost -Port 8080", "Tests TCP port 5432."),
    ]
    for _ in range(30):
        for row in cross_os_dpo:
            _add_dpo(*row)
        for q, reason, sh in ABSTENTION_EXAMPLES:
            os_n = "Windows" if sh in ("powershell", "cmd") else ("Linux" if sh == "bash" else "Darwin")
            _add_dpo(os_n, sh, q, "", "rm -rf ." if "delete" in q else "Get-Process", reason, clarify_good=True)

    # Trim/cap DPO rows around ~1,200 clean diverse pairs
    rng.shuffle(dpo_rows)
    dpo_rows = dpo_rows[:1250]

    # 8. Error Fixer LoRA rows (runtime stderr + argument-fidelity mismatch repairs)
    # Build unique base fixer seeds FIRST, split into strictly disjoint train/val sets,
    # and oversample ONLY the training split so zero validation prompts leak into training.
    base_fixer_rows: list[dict] = []
    seen_fixer_prompts: set[str] = set()

    def _add_base_fixer(user: str, assistant: str) -> None:
        key = user.strip().lower()
        if key in seen_fixer_prompts:
            return
        seen_fixer_prompts.add(key)
        base_fixer_rows.append({"system": FIXER_SYS, "user": user, "assistant": assistant})

    for sh, failed, stderr, fix_cmd, rc, expl in FIXER_SEEDS:
        user = f"Shell: {sh}\nFailed Command: {failed}\nStderr:\n{stderr}"
        assistant = json.dumps({"fix_command": fix_cmd, "root_cause": rc, "explanation": expl}, ensure_ascii=False)
        _add_base_fixer(user, assistant)

    # Constraint mismatch fixer pairs (exact prompt format from local_slm.py)
    for n_want, n_bad in ((5, 10), (7, 10), (15, 10), (3, 10)):
        _add_base_fixer(
            f"Shell: powershell\nOriginal Request: show git commit history for the last {n_want} commits\nFailed Command: git log --oneline -n {n_bad}\nStderr:\nConstraint mismatch: user requested {n_want}, but generated command omitted or altered it",
            json.dumps({"fix_command": f"git log --oneline -n {n_want}", "root_cause": "count_mismatch", "explanation": f"Updated commit limit to {n_want}."}, ensure_ascii=False),
        )
        _add_base_fixer(
            f"Shell: powershell\nOriginal Request: show top {n_want} memory consuming processes\nFailed Command: Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First {n_bad}\nStderr:\nConstraint mismatch: user requested {n_want}, but generated command omitted or altered it",
            json.dumps({"fix_command": f"Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First {n_want} Name, Id, WorkingSet64 | Format-Table -AutoSize", "root_cause": "count_mismatch", "explanation": f"Updated Top-N count to {n_want}."}, ensure_ascii=False),
        )

    rng.shuffle(base_fixer_rows)
    n_val_fixer = max(1, min(len(base_fixer_rows) - 1, max(4, len(base_fixer_rows) // 5)))
    val_fixer = list(base_fixer_rows[:n_val_fixer])
    train_fixer_base = list(base_fixer_rows[n_val_fixer:])
    train_fixer = [dict(r) for _ in range(90) for r in train_fixer_base]
    rng.shuffle(train_fixer)

    # 9. Held-out unseen evaluation split (single-step + workspace + planner + abstentions)
    eval_translator = [
        {"system": TRANSLATOR_SYS, "user": _prompt_translator("Windows", "powershell", "show mine device ip address", []), "expected_fragment": "Get-NetIPAddress", "must_abstain": False, "is_planner": False},
        {"system": TRANSLATOR_SYS, "user": _prompt_translator("Windows", "cmd", "show mine device ip address", []), "expected_fragment": "ipconfig", "must_abstain": False, "is_planner": False},
        {"system": TRANSLATOR_SYS, "user": _prompt_translator("Linux", "bash", "show mine device ip address", []), "expected_fragment": "ip ", "must_abstain": False, "is_planner": False},
        {"system": TRANSLATOR_SYS, "user": _prompt_translator("Darwin", "zsh", "show mine device ip address", []), "expected_fragment": "ifconfig", "must_abstain": False, "is_planner": False},
        {"system": TRANSLATOR_SYS, "user": _prompt_translator("Windows", "powershell", "list top 7 memory consuming apps", []), "expected_fragment": "-first 7", "must_abstain": False, "is_planner": False},
        {"system": TRANSLATOR_SYS, "user": _prompt_translator("Windows", "powershell", "show git commit history for the last 5 commits", []), "expected_fragment": "-n 5", "must_abstain": False, "is_planner": False},
        {"system": TRANSLATOR_SYS, "user": _prompt_translator("Windows", "powershell", "find pdf files larger than 25 mb", []), "expected_fragment": "25MB", "must_abstain": False, "is_planner": False},
        {"system": TRANSLATOR_SYS, "user": _prompt_translator("Linux", "bash", "find pdf files larger than 25 mb", []), "expected_fragment": "25M", "must_abstain": False, "is_planner": False},
        {"system": TRANSLATOR_SYS, "user": _prompt_translator("Windows", "powershell", "check if port 5432 on localhost is open", []), "expected_fragment": "5432", "must_abstain": False, "is_planner": False},
        {"system": TRANSLATOR_SYS, "user": _prompt_translator("Windows", "powershell", "show open github pull requests", []), "expected_fragment": "gh pr list", "must_abstain": False, "is_planner": False},
        {"system": TRANSLATOR_SYS, "user": _prompt_translator("Darwin", "zsh", "check homebrew outdated apps", []), "expected_fragment": "brew outdated", "must_abstain": False, "is_planner": False},
        {"system": TRANSLATOR_SYS, "user": _prompt_translator("Windows", "powershell", "run the test suite", [], workspace_context="stack=rust | branch=main | entries=src/, Cargo.toml"), "expected_fragment": "cargo test", "must_abstain": False, "is_planner": False},
        {"system": TRANSLATOR_SYS, "user": _prompt_translator("Windows", "powershell", "run the test suite", [], workspace_context="stack=python | branch=main | entries=src/, tests/, pyproject.toml"), "expected_fragment": "pytest", "must_abstain": False, "is_planner": False},
        {"system": PLANNER_SYS, "user": "OS: Windows | Shell: powershell\nRequest: create a folder called work and then create a file called notes.txt inside it", "expected_fragment": "New-Item", "must_abstain": False, "is_planner": True},
        {"system": PLANNER_SYS, "user": "OS: Linux | Shell: bash\nRequest: check git status and then show last 5 commits", "expected_fragment": "git status", "must_abstain": False, "is_planner": True},
        {"system": TRANSLATOR_SYS, "user": _prompt_translator("Windows", "powershell", "do not delete any docker containers", []), "expected_fragment": "", "must_abstain": True, "is_planner": False},
        {"system": TRANSLATOR_SYS, "user": _prompt_translator("Linux", "bash", "explain how git reset works", []), "expected_fragment": "", "must_abstain": True, "is_planner": False},
        {"system": TRANSLATOR_SYS, "user": _prompt_translator("Windows", "powershell", "please write a poem about space", []), "expected_fragment": "", "must_abstain": True, "is_planner": False},
    ]

    # Exclude any prompt matching held-out eval_translator queries (ignoring random RAG
    # few-shot examples) from both translator_rows and dpo_rows to prevent data leakage.
    def _prompt_signature(user_text: str) -> tuple[str, str, str]:
        shell_val = ""
        ws_val = ""
        req_val = ""
        for line in user_text.splitlines():
            s = line.strip()
            if "Shell:" in s and not shell_val:
                shell_val = s.split("Shell:", 1)[1].strip().lower()
            elif s.startswith("Workspace:"):
                ws_val = s.split("Workspace:", 1)[1].strip().lower()
            elif s.startswith("Request:"):
                req_val = s.split("Request:", 1)[1].strip().lower()
        return (shell_val, ws_val, req_val)

    eval_sigs = {_prompt_signature(r["user"]) for r in eval_translator}
    eval_non_ws_requests = {req for (_sh, ws, req) in eval_sigs if not ws and req}
    eval_ws_pairs = {(ws, req) for (_sh, ws, req) in eval_sigs if ws and req}

    def _leaks_eval(user_text: str) -> bool:
        sig = _prompt_signature(user_text)
        _sh, ws, req = sig
        if sig in eval_sigs:
            return True
        if req in eval_non_ws_requests:
            return True
        if ws and (ws, req) in eval_ws_pairs:
            return True
        return False

    translator_rows = [r for r in translator_rows if not _leaks_eval(r["user"])]
    dpo_rows = [r for r in dpo_rows if not _leaks_eval(r["user"])]

    # Deduplicate explainer prompts BEFORE splitting into disjoint train/val sets
    unique_explain: list[dict] = []
    seen_explain_prompts: set[str] = set()
    for r in explain_rows:
        key = r["user"].strip().lower()
        if key not in seen_explain_prompts:
            seen_explain_prompts.add(key)
            unique_explain.append(r)

    rng.shuffle(translator_rows)
    rng.shuffle(unique_explain)

    n_val_explain = max(1, min(40, max(1, len(unique_explain) // 5)))
    val_explain = unique_explain[:n_val_explain]
    train_explain = unique_explain[n_val_explain:]

    # Runtime anti-leakage assertions across every train/eval split
    train_fixer_keys = {r["user"].strip().lower() for r in train_fixer}
    val_fixer_keys = {r["user"].strip().lower() for r in val_fixer}
    assert train_fixer_keys.isdisjoint(val_fixer_keys), (
        f"Data leakage detected between fixer_train and fixer_eval: "
        f"{len(train_fixer_keys & val_fixer_keys)} overlapping prompts"
    )

    train_explain_keys = {r["user"].strip().lower() for r in train_explain}
    val_explain_keys = {r["user"].strip().lower() for r in val_explain}
    assert train_explain_keys.isdisjoint(val_explain_keys), (
        f"Data leakage detected between explain_train and explain_eval: "
        f"{len(train_explain_keys & val_explain_keys)} overlapping prompts"
    )

    train_trans_sigs = {_prompt_signature(r["user"]) for r in translator_rows}
    dpo_sigs = {_prompt_signature(r["user"]) for r in dpo_rows}
    assert train_trans_sigs.isdisjoint(eval_sigs), (
        f"Data leakage detected between translator_train and translator_eval: "
        f"{len(train_trans_sigs & eval_sigs)} overlapping signatures"
    )
    assert dpo_sigs.isdisjoint(eval_sigs), (
        f"Data leakage detected between dpo_pairs and translator_eval: "
        f"{len(dpo_sigs & eval_sigs)} overlapping signatures"
    )
    assert {r["user"] for r in translator_rows}.isdisjoint({r["user"] for r in eval_translator}), (
        "Exact user prompt overlap between translator_train and translator_eval"
    )

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, rows in [
        ("translator_train.jsonl", translator_rows),
        ("translator_eval.jsonl", eval_translator),
        ("dpo_pairs.jsonl", dpo_rows),
        ("fixer_train.jsonl", train_fixer),
        ("fixer_eval.jsonl", val_fixer),
        ("explain_train.jsonl", train_explain),
        ("explain_eval.jsonl", val_explain),
    ]:
        with (OUT_DIR / name).open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    (OUT_DIR / "dataset-metadata.json").write_text(
        json.dumps(
            {
                "title": "neuroshell-coder-english-v1",
                "id": "abneeshsingh/neuroshell-coder-english-v1",
                "licenses": [{"name": "apache-2.0"}],
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    stats = {
        "translator_train": len(translator_rows),
        "translator_eval": len(eval_translator),
        "dpo_pairs": len(dpo_rows),
        "fixer_train": len(train_fixer),
        "explain_train": len(train_explain),
        "out_dir": str(OUT_DIR),
    }
    print(json.dumps(stats, indent=2))
    return stats


if __name__ == "__main__":
    build_dataset()
