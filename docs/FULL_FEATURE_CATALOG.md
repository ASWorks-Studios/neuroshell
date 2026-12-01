# NeuroShell — Full Feature Catalog (`v5.18.0` Dual-Engine v2)

This catalog documents every active subsystem in NeuroShell Standard `v5.18.0`, grounded directly in the current repository modules, alongside explicitly retired legacy capabilities.

---

## 1. Native C++20 Terminal Host (`cpp_engine/launcher/`)

- **True Kernel PTYs:** Native Windows **ConPTY** (`CreatePseudoConsole`) and POSIX `openpty`/`forkpty` supporting full-screen TUIs (`vim`, `nano`, `htop`, `tmux`, `ssh`).
- **Line Editor & Ghost Text (`history_store.hpp`, `line_editor.hpp`):** SQLite + FTS5-backed `~/.neuroshell/history.db` with `Tab` ghost-text suggestions, `Ctrl+R` fuzzy history search, and `Ctrl+L` screen clear.
- **Provenance & Telemetry UX (`main.cpp`):** Animated TTY `ScopedSpinner` (`Resolving...`) plus exact provenance & latency badges (`[Rule]`, `[Cached]`, `[BGE-Small]`, `[Coder-0.5B]`, `[Coder-0.5B Plan]`).
- **Interactive Review & Plan Runner (`main.cpp`, `ipc_client.hpp`):**
  - Single-command `[y] Run  [e] Edit  [x] Explain  [n] Cancel` flow with inline edit re-assessment (`assess_command`) and offline `[x]` explanation (`explain_command`).
  - Multi-step `TranslationStep` decoding, numbered plan card UI, `[y] Run plan / [x] Explain steps / [n] Cancel`, pre-flight `BlastRadiusGate` + `ValidateCommandScope`, and stop-on-first-failure execution.
- **Process Containment (`process_supervisor.hpp`):** Win32 Job Objects (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) on Windows and PGID teardown (`kill(-pgid, SIGTERM)`) on POSIX for 0-zombie execution.
- **Viewport DLP (`dlp_masker.hpp`):** Real-time stream secret redaction with `[Ctrl+U]` temporary unmasking toggle.
- **Blast-Radius Preview (`blast_radius.hpp`):** Bounded pre-execution dry-run inspection (`50,000` inodes / `500 ms` timeout) reporting affected file count, byte size, and untracked Git files.
- **Universal Undo (`undo_engine.hpp`):** Pre-execution CoW reflink / bounded copy (`<= 512 MB`) snapshots into `~/.neuroshell/undo/` with `undo` & `undo list`.
- **Cryptographically Signed Self-Update (`update_verifier.hpp`, `crypto/sha256.hpp`, `crypto/ed25519.hpp`):** Fail-closed verify-only Ed25519 signature checks, numeric-semver anti-downgrade, expiry checks, and atomic binary swap (active only when built with a provisioned release public key).
- **SHM Token Streaming (`shm_stream.hpp`):** Lock-free shared-memory ring buffer (daemon -> host) for incremental token streaming and cancellation.
- **Semantic Shell Markers:** ANSI OSC 133 prompt/execution/output/exit-code markers.

---

## 2. Dual-Engine v2 Offline AI Stack (`intelligence/`)

Zero cloud providers, zero API keys, and zero external daemon dependencies:

- **Tier-0 Rules & Request Language Guard (`intelligence/request_language.py`):** Normalizes English requests cleanly and preserves exact shell literal pass-through.
- **Personal Semantic Cache (`intelligence/personal_cache.py`):** Thread-safe SQLite table (`learned_translations` in `history.db`) providing `< 5 ms` exact matches and `384-d` cosine matches (`>= 0.92`) with strict numeric/port/filename/extension guards and destructive-command exclusion.
- **Tier-1 Vector Router (`intelligence/native_engine.py`, `action_contract.py`):**
  - Fine-tuned `BAAI/bge-small-en-v1.5` (`bge_small_int8.onnx`, `33,802,239` bytes, `384-d` L2-normalized, `128` max tokens) over **314 actions** (`1,152` English templates) spanning **PowerShell 5.1/7, CMD, Bash, Zsh, and Git + `gh`**.
  - Slot extraction (`slots-v2`), type validation, shell-dialect quoting (`render_slots`), ambiguity/clarification abstention (`clarification_reason`), and clean Top-K RAG filtering (`<= 190` chars, zero unresolved `{slot}` placeholders).
- **Tier-2 Generative SLM & `0 ms` Multi-LoRA (`intelligence/local_slm.py`):**
  - Lazy on-device `Qwen/Qwen2.5-Coder-0.5B-Instruct` (`neuroshell-coder-0.5b-q4_k_m.gguf`, `397,807,616` bytes, SFT + `978`-pair DPO) served via `llama.cpp b12785` CPU x86_64 (`bin/llama/`).
  - Compact `r=8` adapters (`neuroshell-fixer-lora.gguf` & `neuroshell-explain-lora.gguf`, `2,176,416` bytes each) preloaded with `--lora-init-without-apply` and switched in `0 ms` via `POST /lora-adapters` under one PID.
  - Built-in **Win32 Job Object** attachment inside `_start_server()` so orphaned `llama-server.exe` processes cannot survive parent exit, plus automatic `180 s` idle unload (`0 MB` idle RAM).
  - Constrained GBNF decoding (`_SINGLE_CMD_GBNF`, `_PLANNER_GBNF`), **Argument/Number Fidelity Guard** (`verify_argument_fidelity()` + `_deterministic_count_repair()`), cross-OS syntax validator (`validate_generated_command()`), and **Safe Multi-Step Planner** (`plan_steps()`, `2–4` steps).
- **Workspace Context Snapshot (`intelligence/workspace_snapshot.py`):** Zero-subprocess `< 60`-token workspace summary (stack markers, `.git/HEAD` branch, up to 8 non-secret entries, last failed command) injected cleanly into Tier-2 prompts.
- **Smart Error Shield (`intelligence/error_fixer.py`):** Fast regex error classifiers backed by the `0 ms` Fixer LoRA, filtered through `SafetyChecker`.
- **SHA-256 Model Manifest Contract (`intelligence/model_artifacts.py`):** Schema v2 fail-closed validation across all 8 files under `models/native_ai/manifest.json` (`validate_manifest(..., require_slm=True)`).

---

## 3. Safety, Policy, IPC & Execution Engine (`core/` & `intelligence/`)

- **4-Layer Safety Shield (`intelligence/safety.py`):** Pattern blocklist, pipe/chain/subshell guard, filesystem scope & threshold checks, and semantic/policy evaluation (`SAFE`, `CAUTION`, `DANGER`, `BLOCKED`).
- **RBAC Policy Engine (`core/policy_engine.py`, `core/command_policy.py`):** Profiles (`dev`, `staging`, `production`), roles (`admin`, `developer`, `operator`, `viewer`), immutable `CommandPlan`, one-use context-bound `ApprovalStore` tickets, and hash-chained audit export/verify.
- **Daemon IPC & Authority (`core/ipc_server.py`, `core/scope_client.py`, `core/session_state.py`):** High-concurrency Named Pipe / Unix Socket JSON-RPC 2.0 server with ThreadPool workers, Plan Mode enforcement (`/plan start`), shared scope authority, and stale-daemon auto-recycling in `main.cpp`.
- **Execution & Sandboxing (`core/executor.py`, `cpp_engine/launcher/sandbox_engine.hpp`):** Kernel-bounded AI command sandboxing (`Landlock` + `seccomp-bpf` on Linux, AppContainer profile on Windows), bounded stdout/stderr streaming (`MAX_OUTPUT_BUFFER`), and clean timeouts.
- **PII / Secret Scrubbing (`intelligence/pii_scrubber.py`):** Masks credentials before prompt assembly, audit logging, or MCP return payloads.

---

## 4. Configuration, Transfer & Provenance Tooling

- **Configuration Engine (`config.py`):** TOML config (`~/.neuroshell/config.toml`), named profiles, `NEUROSHELL_*` env overrides, hot-reload, legacy retired-provider/model migration, and Fernet v2 (`PBKDF2HMAC-SHA256`, `390,000` iterations) secrets storage.
- **Local Config Transfer (`sync export` / `sync import`):** Safe offline bundle transfer with masked diffs, hash checks, and automatic backups under `transfer_backups/`.
- **Supply Chain & Release Tooling (`scripts/`):**
  - `scripts/generate_sbom.py` (deterministic CycloneDX 1.5 SBOM)
  - `scripts/provenance.py` & `verify_provenance.py` (SLSA v1 in-toto + DSSE attestation)
  - `scripts/sign_release.py` (Ed25519 manifest signing)
  - `scripts/check_packaging_consistency.py` (`13`-manifest version & SHA-256 sentinel gate)
  - `scripts/build_release.py`, `prepare_release.py`, `build_windows_bundle.py`, `install_runtime.py`
  - `scripts/train/` & `scripts/evaluate_*.py` (5-ecosystem dataset builders, Kaggle orchestrator, ONNX quantizer, vector DB builder, request/SLM/LoRA evaluators, `qualify_supported_runtime.py`)

---

## 5. Optional Adapters (Outside Default Release Qualification)

- **Stdio MCP Server (`core/mcp_server.py` / `neuroshell-mcp`):** Exposes `neuroshell_execute` (two-phase `approval_ticket`), `neuroshell_translate`, `neuroshell_explain`, `neuroshell_safety_check`, strict admission bounds (`262,144` bytes), RBAC roles, read-only mode, and hash-chained `~/.neuroshell/mcp_audit.jsonl` ([details](MCP_SERVER.md)).
- **WASM/WASI Plugin Host (`neuroshell-plugin`):** Wasmtime sandbox with zero ambient FS/net/env and fuel/memory limits ([details](PLUGINS.md)).
- **Remote SSH Execution (`nsh user@host`):** Local translation, safety check, and DLP masking prior to SSH dispatch.
- **VS Code Extension (`vscode-extension/`):** Terminal profile, QuickPick translator, explain/fix actions over IPC with untrusted-workspace protection ([details](../vscode-extension/README.md)).

---

## 6. Explicitly Retired Subsystems (Not Supported)

The following historical `v5.x` modules/surfaces have been retired from the supported product and must not be relied upon:

- **Hosted Cloud LLM Providers & API Keys:** Groq, OpenAI, Anthropic, Google Gemini, OpenRouter, Ollama legacy integration, and `/api-key`.
- **Autonomous Multi-Turn Agents & Swarms:** `intelligence/agent.py` (`AgentPlanner`, `agent_plan` IPC returns tombstone error) and swarm/teammate workflows.
- **Browser HTTP/WebSocket Terminal & Dashboard:** `server.py` (`uvicorn server:app`) and `ui/web`.
- **Desktop Tk UI (`desktop_app.py`):** Retired; entry point redirects to console.
- **In-Process Python Plugins (`/plugins`):** Retired in favor of isolated WASI tooling; plugin records kept only as tombstones.
- **Cyber / Recon / Harvesting / Scheduler Automations:** Retired (`docs/*_RETIREMENT_AUDIT_2026_11_10.md`).
