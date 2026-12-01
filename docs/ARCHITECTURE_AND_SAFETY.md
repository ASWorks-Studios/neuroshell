# NeuroShell — Architecture & Safety Deep Dive (`v5.18.0` Dual-Engine v2)

This document details the internal architecture, Dual-Engine v2 offline AI pipeline, `0 ms` Multi-LoRA hot-swap mechanics, low-latency IPC protocol, and defense-in-depth safety shield powering **NeuroShell v5.18.0**.

---

## Table of Contents

1. [Dual-Engine v2 Host & Daemon Architecture](#1-dual-engine-v2-host--daemon-architecture)
2. [3-Tier Offline AI Translation & Planning Pipeline](#2-3-tier-offline-ai-translation--planning-pipeline)
3. [0 ms r=8 Multi-LoRA Hot-Swap Architecture](#3-0-ms-r8-multi-lora-hot-swap-architecture)
4. [4-Layer Safety Shield, Fidelity Guard & Sandboxing](#4-4-layer-safety-shield-fidelity-guard--sandboxing)
5. [Low-Latency JSON-RPC 2.0 IPC & SHM Streaming](#5-low-latency-json-rpc-20-ipc--shm-streaming)
6. [Viewport DLP & Real-Time Secret Masker](#6-viewport-dlp--real-time-secret-masker)
7. [Process Supervision & Zero-Zombie Guarantee](#7-process-supervision--zero-zombie-guarantee)

---

## 1. Dual-Engine v2 Host & Daemon Architecture

NeuroShell separates UI responsiveness from Python AI/policy evaluation through a **decoupled native C++20 host + local Python daemon** architecture:

```text
+--------------------------------------------------------------------------------------+
|                       NEUROSHELL NATIVE C++20 TERMINAL HOST                          |
|  - True Windows ConPTY API (CreatePseudoConsole) & POSIX openpty / forkpty           |
|  - VT100 Line Editor, Ghost-Text Autocomplete & FTS5 History Store (history.db)      |
|  - TTY ScopedSpinner & Provenance Badges ([Rule], [Cached], [BGE-Small], [Coder])    |
|  - Interactive [y]/[e]/[x]/[n] Review & Numbered Multi-Step Plan Runner              |
|  - Blast-Radius Dry-Run Gate, CoW Universal Undo, Viewport DLP, Kernel Sandbox       |
|  - Win32 Job Object Manager & Signed Ed25519 Update Verifier                         |
+------------------------------------------+-------------------------------------------+
                                           |
                                           | JSON-RPC 2.0 (+ SHM Token Stream Ring)
                                           | Windows: \\.\pipe\neuroshell_ipc
                                           | POSIX:   ~/.neuroshell/ipc.sock (0600)
                                           v
+--------------------------------------------------------------------------------------+
|                    PYTHON INTELLIGENCE & SAFETY DAEMON (LOCAL-ONLY)                  |
|  - Tier-0 Deterministic Rules & Request Normalization (< 1 ms)                       |
|  - Personal Semantic Cache (SQLite + 384-d Cosine >= 0.92, strict number/file guard) |
|  - Tier-1 BGE-Small INT8 ONNX Router (314 actions across 5 ecosystems, 4.65 ms med.) |
|  - Workspace Context Snapshot (< 60 tokens, zero subprocesses, secret exclusion)     |
|  - Tier-2 Lazy Qwen2.5-Coder-0.5B Q4_K_M Server (llama.cpp CPU x64 + 0ms Multi-LoRA) |
|  - 4-Layer Safety Shield, RBAC PolicyEngine, Scope Authority & Audit Hash Chain      |
+--------------------------------------------------------------------------------------+
```

### Why Decoupled?
1. **Zero UI Block:** Keystroke handling and PTY rendering run in compiled C++20 and never stall on Python GC or SLM token generation.
2. **Stale-Daemon Auto-Recycle:** When an upgraded `NeuroShell.exe` connects to an older running daemon missing current capabilities or model state, the host automatically recycles it and boots the matching daemon.
3. **Zero Idle SLM Memory:** Tier-2 `llama-server.exe` does not start until needed, auto-terminates cleanly after `slm_idle_timeout_s` (`180 s` default -> `0 MB` idle RAM), and never leaks orphan workers.

---

## 2. 3-Tier Offline AI Translation & Planning Pipeline

```mermaid
flowchart TD
    IN["User Input + Active Shell + CWD"] --> LIT{"Literal Shell Command?"}
    LIT -- Yes --> SHIELD["4-Layer Safety Shield + Scope Check"]
    LIT -- No --> T0{"Tier-0 Rules & Built-Ins"}
    T0 -- Hit --> BADGE0["Return [Rule]"]
    T0 -- Miss --> CACHE{"Personal Semantic Cache (cos >= 0.92 + Arg Match)"}
    CACHE -- Hit --> BADGEC["Return [Cached]"]
    CACHE -- Miss --> T1["Tier-1 BGE-Small INT8 ONNX (314 actions, slots-v2)"]
    T1 -- High Confidence & Clean Slots --> BADGE1["Return [BGE-Small]"]
    T1 -- Open-Ended / Multi-Step --> MULTI{"Multi-Step Workflow?"}
    MULTI -- Single Command --> CTX["Workspace Snapshot (<60 tok) + Top-K RAG"]
    MULTI -- "2-4 Sequential Steps" --> PLAN["Tier-2 Planner (GBNF + Per-Step Fidelity & Safety)"]
    CTX --> SLM["Tier-2 Qwen2.5-Coder-0.5B Q4_K_M (GBNF + Fidelity Guard + Validator)"]
    SLM --> REVIEW["[y] Run  [e] Edit  [x] Explain  [n] Cancel"]
    PLAN --> PLANREV["Numbered Plan Card: [y] Run plan  [x] Explain steps  [n] Cancel"]
    REVIEW -- "e (Edit)" --> ASSESS["IPC assess_command Re-Check"]
    REVIEW -- "x (Explain)" --> LORA_EX["0 ms Explainer LoRA Hot-Swap"]
    ASSESS --> SHIELD
    SHIELD --> EXEC["Execute in PTY (+ Blast-Radius / Undo Snapshot)"]
    EXEC -- "Exit 0 Safe Single Command" --> LEARN["IPC record_translation -> Personal Cache"]
```

### Pipeline Fidelity Protections
- **RAG Contamination Filter:** Top-K Tier-1 examples with unresolved `{slot}` placeholders or length `> 190` chars are filtered out (`native_engine.py`, `local_slm.py`) so raw slot templates never pollute Tier-2 output.
- **Argument/Number Fidelity Guard (`verify_argument_fidelity`):** Confirms numeric thresholds, counts, and filenames requested by the user appear in generated syntax; `_deterministic_count_repair()` corrects common count drift (such as `-First 10` when user asked for `7`) in `0 ms`.
- **Cross-OS & Shell Validation (`validate_generated_command`):** Rejects Linux-only pipelines on PowerShell (`ps aux`, `ls -la`, `&&` chaining in PS 5.1 mode, nested `powershell -Command`) and enforces AST validity.
- **Abstention Preservation:** If `NEUROSHELL_DISABLE_SLM=1` or Tier-1 artifacts are unready, ambiguous and multi-step open-ended prompts abstain cleanly rather than falling back to unsafe guesses.

---

## 3. 0 ms r=8 Multi-LoRA Hot-Swap Architecture

NeuroShell avoids running multiple multi-hundred-megabyte GGUF models by pairing one fine-tuned base SLM (`neuroshell-coder-0.5b-q4_k_m.gguf`, `379.38 MiB`) with two compact **`r=8`** LoRA adapters (`2.08 MiB` each, `4.15 MiB` combined `<= 20 MiB` threshold):

1. `LocalSLMEngine._start_server()` launches a **single** `llama-server.exe` process with `--lora neuroshell-fixer-lora.gguf,neuroshell-explain-lora.gguf --lora-init-without-apply` and zero-initializes adapter scales via `POST /lora-adapters` at startup.
2. **Base Translation / Multi-Step Planning:** Both adapters stay at scale `0.0` (`hotswap_active: true`).
3. **Smart Error Shield (`diagnose_error`):** Temporarily sets `neuroshell-fixer-lora.gguf` scale to `1.0` (`neuroshell-explain-lora.gguf` `0.0`) via `POST /lora-adapters` (`0 ms` model reload, same `llama-server` PID), generates the repair, and resets scales.
4. **Interactive `[x]` Explain (`explain_command`):** Sets `neuroshell-explain-lora.gguf` scale to `1.0` under the exact same PID, explains flags and risks in plain English, and restores scales.

Observed local peak footprint during active translation + Multi-LoRA swap: **`510.07 MB`–`515.76 MB` Working Set** (**`197.42 MB` Private bytes**).

---

## 4. 4-Layer Safety Shield, Fidelity Guard & Sandboxing

Every command—literal, edited (`[e]`), cached, Tier-1, Tier-2 single-step, multi-step plan step, or Fixer LoRA repair—is gated before touching disk:

1. **Layer 1 — Pattern & Catastrophic Blocklist:** Immediately rejects `rm -rf /`, drive formats, fork bombs, and raw block-device overwrites (`RiskLevel.BLOCKED` cannot be bypassed).
2. **Layer 2 — Pipe, Subshell & Chain Guard:** Flags injected subshells, unexpected redirections, and destructive pipe targets.
3. **Layer 3 — Blast-Radius & Filesystem Scope Auditor:** Inspects target paths (`<= 50,000` inodes, `500 ms` hard cap) to compute affected file counts, byte sizes, and untracked Git files before deletion prompts.
4. **Layer 4 — PolicyEngine RBAC & Immutable Approval Tickets (`core/command_policy.py`):** Binds confirmation to immutable `(command, cwd, shell)` `CommandPlan` instances, enforces `/plan start` read-only locks, and logs policy decisions to a hash-chained audit file.
5. **Kernel Sandboxing (`sandbox_engine.hpp`):** Constrains AI-proposed commands with `Landlock` + `seccomp-bpf` (Linux) or `AppContainer` profiles (Windows) per policy mode.
6. **Artifact Integrity (`intelligence/model_artifacts.py`):** Verifies SHA-256 hashes of all 8 model files against `models/native_ai/manifest.json` before inference (missing/tampered assets fail closed).

---

## 5. Low-Latency JSON-RPC 2.0 IPC & SHM Streaming

- **Windows:** Full-duplex message-mode Named Pipe (`\\.\pipe\neuroshell_ipc`) with owner DACL restriction.
- **Linux / macOS:** Mode `0600` Unix Domain Socket (`~/.neuroshell/ipc.sock`) bounded to `10 MB` max payload and concurrent worker pool.
- **Read vs Stateful Locking:** Latency-sensitive read/inference RPCs (`ping`, `status`, `translate`, `explain_command`, `assess_command`, `record_translation`, `diagnose_error`) execute concurrently without blocking on a global lock; only stateful mutations (`slash`, `settings`, `session`, `scope_*`) synchronize on `_state_lock`.

### Sample Request & Response (`translate`)

```json
// C++ Host -> Python Daemon
{
  "jsonrpc": "2.0",
  "id": 42,
  "method": "translate",
  "params": {
    "query": "show top 7 cpu processes",
    "cwd": "C:\\Users\\dev\\project",
    "shell": "powershell"
  }
}

// Python Daemon -> C++ Host
{
  "jsonrpc": "2.0",
  "id": 42,
  "result": {
    "command": "Get-Process | Sort-Object CPU -Descending | Select-Object -First 7 Name, Id, CPU",
    "steps": [],
    "risk_level": "SAFE",
    "source": "coder_05b",
    "confidence": 0.91,
    "latency_ms": 1420.5,
    "explanation": "Sorts running processes by CPU usage descending and shows the top 7.",
    "needs_confirmation": true
  }
}
```

Additional v2 RPCs:
- `explain_command` (`{command, shell}` -> `{explanation, latency_ms, source}`)
- `assess_command` (`{command, cwd, shell}` -> `{allowed, risk_level, needs_confirmation, is_destructive, reason}`)
- `record_translation` (`{query, shell, command}` -> `{recorded}`)

---

## 6. Viewport DLP & Real-Time Secret Masker

The C++20 renderer inspects PTY output streams before display and masks credentials inline:
- OpenAI / API keys (`sk-proj-...`)
- AWS access keys (`AKIA...`)
- GitHub tokens (`ghp_...`, `gho_...`)
- JWTs (`eyJhbGci...`) and PEM private keys
- Database URIs and password key/value assignments

Press **`[Ctrl+U]`** to toggle temporary reveal/re-mask, or run **`/dlp`** to inspect active redaction counts. Python's `intelligence/pii_scrubber.py` separately scrubs prompts and MCP/audit outputs.

---

## 7. Process Supervision & Zero-Zombie Guarantee

- **Windows Job Objects:** Both `process_supervisor.hpp` (for shell tasks like `start frontend and backend`) and `LocalSLMEngine._start_server()` (for `llama-server.exe`) assign spawned processes to a Win32 Job Object configured with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`. Even an abrupt terminal termination causes the Windows kernel to terminate the entire process tree cleanly.
- **POSIX Process Groups:** Tasks run in dedicated PGIDs (`kill(-pgid, SIGTERM)` propagation on teardown).
