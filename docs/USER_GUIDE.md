# NeuroShell — User Guide (`v5.18.0` Dual-Engine v2)

Welcome to **NeuroShell** (*Powered by ASWorks*), a **local-first, zero-cloud AI developer terminal** written in native C++20 (`ConPTY` / POSIX PTY) backed by an on-device Python intelligence & safety daemon.

This guide explains how to use plain English, multi-step workflow planning, interactive command review, automatic error repair, safety previews, and productivity shortcuts in daily work.

---

## Table of Contents

1. [Launching & First-Run Basics](#1-launching--first-run-basics)
2. [How Dual-Engine v2 Works Behind Your Prompt](#2-how-dual-engine-v2-works-behind-your-prompt)
3. [Plain-English Commands Across 5 Ecosystems](#3-plain-english-commands-across-5-ecosystems)
4. [Provenance Badges, Latency & Spinner](#4-provenance-badges-latency--spinner)
5. [Interactive Review Prompt: `[y]` `[e]` `[x]` `[n]`](#5-interactive-review-prompt-y-e-x-n)
6. [Personal Semantic Cache (Learns Safely From You)](#6-personal-semantic-cache-learns-safely-from-you)
7. [Safe Multi-Step English Pipeline Planner](#7-safe-multi-step-english-pipeline-planner)
8. [Workspace Context Snapshot](#8-workspace-context-snapshot)
9. [Smart Error Shield (Auto-Diagnosis & Fixer LoRA)](#9-smart-error-shield-auto-diagnosis--fixer-lora)
10. [Safety Shield, Blast-Radius Preview & Universal Undo](#10-safety-shield-blast-radius-preview--universal-undo)
11. [Navigation, Task Supervisor, DLP & Session Governance](#11-navigation-task-supervisor-dlp--session-governance)

---

## 1. Launching & First-Run Basics

Start the native terminal (`NeuroShell.exe` on Windows, `./neuroshell` on Linux) or inspect health without launching an interactive shell:

```powershell
# Launch interactive terminal
.\NeuroShell.exe

# Bounded read-only daemon & model diagnostics
.\NeuroShell.exe --status

# Print native slash help without starting daemon or loading models
.\NeuroShell.exe --help
```

No API keys, cloud accounts, or Ollama installation are needed. NeuroShell detects your active shell (PowerShell on Windows, Bash on Linux, Zsh on macOS) and loads the verified on-device Tier-1 `BGE-Small INT8 ONNX` model immediately while keeping Tier-2 `Qwen2.5-Coder-0.5B` asleep at `0 MB` RAM until an open-ended request actually needs generative translation, error repair, or explanation.

Type `/status` inside the terminal anytime to verify model readiness and IPC status, or `/help` to view built-in shortcuts.

---

## 2. How Dual-Engine v2 Works Behind Your Prompt

Every line you enter is handled safely and predictably:

1. **Literal Shell Commands Pass Straight Through:** If you type `git status`, `pytest -q`, `ls -la`, or `docker ps`, NeuroShell passes it directly through safety/scope checks without triggering any AI model.
2. **Tier-0 Deterministic Rules (`< 1 ms`):** Built-in utilities and navigation (`z docs`, `..`, `ports`, `wifi`, `specs`, `undo`, `tasks`) resolve instantaneously.
3. **Personal Semantic Cache (`< 5 ms`):** Exact matches or `>= 0.92` semantic matches against commands you previously verified and executed run in milliseconds.
4. **Tier-1 `BGE-Small INT8 ONNX` Vector Router (`4.65 ms` median):** Matches **314** pre-verified recipes across 5 OS/shell ecosystems, fills extracted arguments cleanly (`slots-v2` with shell quoting), and serves as grounded RAG context for Tier-2.
5. **Tier-2 Lazy `Qwen2.5-Coder-0.5B Q4_K_M` (`~1–3 s`):** On open-ended or multi-step English requests, launches `llama-server` on demand with your lightweight **Workspace Context Snapshot** (`< 60` tokens), enforces **GBNF grammar**, validates **Argument/Number Fidelity** (exact counts, ports, filenames, extensions) and target OS/shell syntax, and unloads cleanly after inactivity (`180 s` default -> `0 MB` RAM).

Ambiguous or impossible requests (for example, bare `delete branch` with no branch name, or contradictory instructions) **fail closed** and ask for clarification instead of guessing a destructive command.

---

## 3. Plain-English Commands Across 5 Ecosystems

NeuroShell translates requests specifically for the active shell environment across all 5 supported ecosystems:

| Ecosystem | Plain-English Request | Translated Command |
| --- | --- | --- |
| **PowerShell 5.1 / 7 (Windows)** | `show my device ip address` | `Get-NetIPAddress -AddressFamily IPv4 \| Select-Object InterfaceAlias, IPAddress` |
| **PowerShell 5.1 / 7 (Windows)** | `show top 10 cpu processes` | `Get-Process \| Sort-Object CPU -Descending \| Select-Object -First 10 Name, Id, CPU` |
| **Windows CMD** | `show open listening ports` | `netstat -ano \| findstr LISTENING` |
| **Linux Bash** | `find log files larger than 50MB` | `find . -type f -name '*.log' -size +50M` |
| **macOS Zsh** | `compute sha256 hash of README.md` | `shasum -a 256 README.md` |
| **Git + GitHub CLI (`gh`)** | `list open pull requests` | `gh pr list --state open` |
| **Git + GitHub CLI (`gh`)** | `undo last commit keep staged` | `git reset --soft HEAD~1` |

> **Tip:** Numbers, ports, extensions, and file paths in your request are preserved faithfully (e.g., `top 7 cpu processes` preserves `-First 7` / `head -n 7` rather than defaulting to 10).

---

## 4. Provenance Badges, Latency & Spinner

While translating or generating on a TTY, NeuroShell renders an animated terminal spinner (`Resolving...`) and labels every translation with its exact source and latency:

- `[Rule · 0.4ms]` — Instant deterministic fast-path rule or built-in shortcut
- `[Cached · 3.2ms]` — Matched from your Personal Semantic Cache in `~/.neuroshell/history.db`
- `[BGE-Small · 4.7ms]` — Matched cleanly from the 314-action Tier-1 ONNX index
- `[Coder-0.5B · 1.8s]` — Generated on-device by Tier-2 `Qwen2.5-Coder-0.5B Q4_K_M`
- `[Coder-0.5B Plan · 3.0s]` — Multi-step `2–4` step pipeline generated and validated on-device

These badges let you immediately tell deterministic hits apart from newly synthesized commands.

---

## 5. Interactive Review Prompt: `[y]` `[e]` `[x]` `[n]`

When NeuroShell proposes a translated command (especially open-ended Tier-2 translations or commands requiring confirmation), it presents an interactive action prompt instead of blindly running shell code:

```text
  → Get-ChildItem -Recurse -Filter *.log | Measure-Object -Sum Length
  [SAFE]  [Coder-0.5B · 1.6s]
  [y] Run   [e] Edit   [x] Explain   [n] Cancel :
```

- **`y` (Run):** Approves execution through the Safety Shield, policy/scope gates, and (if mutating) Blast-Radius Preview + Undo snapshot. On success, safe non-destructive commands are saved to your Personal Semantic Cache.
- **`e` (Edit):** Lets you edit the command inline. Before execution, NeuroShell sends your edited command to `assess_command` (Python 4-Layer Safety Shield + RBAC PolicyEngine) so modified commands can never bypass safety checks.
- **`x` (Explain):** Hot-swaps the **Explainer LoRA** (`neuroshell-explain-lora.gguf`, `0 ms` adapter switch) to explain what each flag, pipe stage, and target does in plain English — then brings back `[y] Run  [e] Edit  [x] Explain  [n] Cancel` so you can decide safely.
- **`n` (Cancel) / `Esc`:** Cancels with nothing executed and nothing cached.

---

## 6. Personal Semantic Cache (Learns Safely From You)

Once you approve (`[y]`) or edit-and-approve (`[e]`) a translated command and it succeeds with exit code `0`, NeuroShell calls `record_translation` to save `(normalized English, active shell, verified command, 384-d vector)` into `learned_translations` inside `~/.neuroshell/history.db`.

Safety guards prevent unsafe cache reuse:
- Destructive commands (deletes, force kills, disk wipes, prunes) are **never** stored by default.
- Semantic cache hits require cosine similarity **`>= 0.92`** AND exact alignment of numbers/counts/ports (`5` vs `10`) and explicit filenames/extensions (`.log` vs `.py`).
- Cache entries are scoped per target shell (`powershell`, `cmd`, `bash`, `zsh`), so switching shells never replays incompatible syntax.

---

## 7. Safe Multi-Step English Pipeline Planner

For sequential workflows that clearly express multiple steps, NeuroShell switches automatically into its **Safe Multi-Step Planner** (`2–4` steps maximum):

```text
> create directory logs and check git status
  Plan  [Coder-0.5B Plan · 3.0s]  (2 steps)
    1. [SAFE] New-Item -ItemType Directory -Path logs -Force
    2. [SAFE] git status -s
  [y] Run plan   [x] Explain steps   [n] Cancel :
```

Built-in safeguards on every multi-step plan:
- Every individual step must pass OS/shell syntax validation, Argument Fidelity, and Safety assessment.
- Multi-step plans **always** require explicit confirmation (`needs_confirmation = true`) — never auto-run.
- Pre-flight Blast-Radius Preview and Session Scope checks inspect all steps before step 1 begins.
- Execution **stops immediately on the first failed step** (non-zero exit code) so later steps do not mutate an inconsistent workspace.
- `[x]` explains each step using the `0 ms` Explainer LoRA before you choose `[y]` or `[n]`.

---

## 8. Workspace Context Snapshot

When Tier-2 SLM handles an open-ended prompt, NeuroShell gathers a compact (`< 60` tokens, `<= 240` chars) zero-subprocess context snapshot in Python (`intelligence/workspace_snapshot.py`):
- **Project stack markers:** `python`, `node`, `rust`, `go`, `cpp`, `docker`
- **Active Git branch:** Read directly from `.git/HEAD` without spawning `git`
- **Visible directory entries:** Up to 8 non-secret file/folder names (automatically skipping `.env`, `.key`, `.pem`, `.pfx`, `.p12`, `.master.key`, `secret`, `token`, `credential`)
- **Last failed command:** Command text and non-zero exit code from your session if the previous command failed

This helps Tier-2 pick repo-appropriate tooling (for example, `pytest` vs `npm test` vs `cargo test`) with minimal prompt overhead and zero secret leakage.

---

## 9. Smart Error Shield (Auto-Diagnosis & Fixer LoRA)

When a command exits with a non-zero status code, NeuroShell's **Smart Error Shield** diagnoses the stderr output:
1. Pattern heuristics classify common failures (missing module, port in use, permission denied, wrong Git flag, missing binary) in milliseconds.
2. If heuristics have no fix and Tier-2 SLM is enabled, NeuroShell hot-swaps the **`r=8` Fixer LoRA** (`neuroshell-fixer-lora.gguf`, `0 ms` adapter swap under the existing `llama-server` process) to propose a single concrete repair command, which is itself checked against the Safety Shield (`RiskLevel.BLOCKED` repairs are suppressed).

---

## 10. Safety Shield, Blast-Radius Preview & Universal Undo

- **4-Layer Safety Shield:** Blocks catastrophic commands (`rm -rf /`, disk formatting, raw block overwrites, fork bombs), flags destructive commands (`DANGER` / `CAUTION`) for explicit approval, checks filesystem blast radius, and validates policy rules.
- **Blast-Radius Preview:** Before destructive file operations, walks target paths (bounded at `50,000` inodes / `500 ms`) to preview exact file count, size in MB, and files outside Git tracking.
- **Universal CoW Undo:** Pre-execution copy/reflink snapshots (`<= 512 MB` cap, stored in `~/.neuroshell/undo/<txn>`) let you restore modified or deleted workspace files cleanly even outside Git:

```text
undo list     # Inspect recent undo transactions
undo          # Restore files from the most recent transaction
```

---

## 11. Navigation, Task Supervisor, DLP & Session Governance

| Feature | Usage | Behavior |
| --- | --- | --- |
| **Deep Jump (`z`)** | `z api`, `..`, `...`, `cd -` | Frecency-ranked directory jump and parent shortcuts |
| **Background Tasks** | `start ...`, `tasks`, `stop <name\|all>` | Tracks concurrent workers inside Win32 Job Objects / POSIX PGIDs (`0` orphans) |
| **Parallel Tests** | `test`, `test changed` | Auto-detects project test runner (`pytest`, `npm test`, `cargo test`, etc.) |
| **Viewport DLP** | `Ctrl+U` / `/dlp` | Redacts API keys, JWTs, AWS keys, PEM secrets in output; `Ctrl+U` temporarily reveals |
| **Plan Mode (Read-Only)** | `/plan start` / `/plan finish` | Locks out command execution while reviewing plans |
| **Policy & Scope** | `/mode`, `/scope`, `policy`, `scope show` | Inspect active RBAC role, profile (`dev`/`staging`/`production`), and allowed targets |
| **Local Config Transfer** | `sync export [file]`, `sync import "file"` | Offline settings/profile transfer with masked diff preview & backup retention |
