<div align="center">
  <img src="assets/logo.png" alt="NeuroShell logo" width="128">
  <h1>NeuroShell Terminal</h1>
  <p>A pitch-black, GPU-accelerated developer terminal with Dual-Engine v2 100% local AI.</p>
  <p><strong>Powered by ASWorks</strong> · Version <strong>5.20.0</strong></p>
  <p>
    <a href="https://github.com/ASWorks-Studios/neuroshell/releases/latest/download/NeuroShell-Terminal-Setup-5.20.0-x64.exe">
      <img src="https://img.shields.io/badge/⬇_Download_NeuroShell_Terminal-Windows_x64_One--Click_Installer-22c55e?style=for-the-badge" alt="Download NeuroShell Terminal Installer for Windows x64">
    </a>
  </p>
  <p>
    <a href="https://github.com/ASWorks-Studios/neuroshell/releases/latest/download/NeuroShellTerminal-5.20.0-win-x64-portable.zip">Portable ZIP (Windows x64)</a> ·
    <a href="https://github.com/ASWorks-Studios/neuroshell/releases/latest">All Release Assets</a> ·
    <a href="#automatic-first-launch-ai-setup">Auto AI Setup</a>
  </p>
</div>

**Version:** 5.20.0 · **Official repository:** [ASWorks-Studios/neuroshell](https://github.com/ASWorks-Studios/neuroshell)

---

## One-Click Download & Zero-Config Install (Windows 10/11 x64)

1. **Click Download:** [`NeuroShell-Terminal-Setup-5.20.0-x64.exe`](https://github.com/ASWorks-Studios/neuroshell/releases/latest/download/NeuroShell-Terminal-Setup-5.20.0-x64.exe) (~32 MB).
2. **Install in 1 Click:** Installs cleanly into your user folder (`%LOCALAPPDATA%\Programs\NeuroShell Terminal`) with **no admin prompt** and **no Python installation required** — an isolated Python 3.12 runtime is bundled inside.
3. **Open & Use Immediately:** Launch **NeuroShell Terminal** — your PowerShell / CMD / Git Bash / WSL terminal is usable on frame 1 while the local AI models set up silently in the background.

### Automatic First-Launch AI Setup

When you open NeuroShell Terminal for the first time, it automatically configures local AI in the background without blocking your shell:

1. **Background Download & SHA-256 Verification:** Downloads the signed-off Dual-Engine v2 pack (`Tier-1 BGE-Small INT8 ONNX` ~24 MB + `Tier-2 Qwen2.5-Coder-0.5B Q4_K_M` + LoRAs ~384 MB + `llama.cpp` runtime ~20 MB) into `~/.neuroshell/models/native_ai` with live progress shown in a compact bottom-right pop-up and in the footer `AI:` indicator (`Downloading %` → `Verifying...` → `Model Loading...` → `AI: Local Ready`).
2. **Resumable & Offline After Setup:** If interrupted offline, partial downloads resume seamlessly (`Retry` button right in the pop-up or footer pill). Once verified, NeuroShell runs **100% offline** with zero cloud API keys or subscriptions.

## What NeuroShell does

NeuroShell ships both the **NeuroShell Terminal Desktop App** (`NeuroShellTerminal.exe` — Tauri v2 + `xterm.js` WebGL + real `ConPTY` + live CPU/RAM/Network/Ports HUD + Smart NL command translation) and the **native C++20 CLI host** (`NeuroShell.exe`), backed by a **local Python intelligence & safety daemon** over Named Pipes / Unix Domain Sockets:

- **Execute literal shell commands** natively in PowerShell 5.1/7, Windows CMD, Linux Bash, macOS Zsh, and Git + GitHub CLI (`gh`).
- **Dual-Engine v2 Offline AI Translation**: Instant rule/cache hits (`< 5 ms`), a **314-action** fine-tuned **Tier-1 `BGE-Small INT8 ONNX`** vector router (`4.65 ms` median), and a lazy on-device **Tier-2 `Qwen2.5-Coder-0.5B Q4_K_M` (SFT+DPO)** generative coder + **`0 ms` hot-swappable `r=8` Fixer & Explainer LoRAs** powered locally by `llama.cpp` (`0 MB` idle RAM).
- **Safe Multi-Step English Planner**: Converts sequential multi-step plain-English requests into validated `2–4` step plans with per-step risk badges, forced user confirmation, Blast-Radius / Scope pre-flight checks, and stop-on-first-failure execution.
- **Interactive Review & Personal Semantic Cache**: Every open-ended translation pauses at `[y] Run  [e] Edit  [x] Explain  [n] Cancel`, re-evaluates edits before execution, explains flags offline via the Explainer LoRA, and remembers verified safe translations in `~/.neuroshell/history.db`.
- **Defense-in-Depth Safety Controls**: 4-Layer Safety Shield, `PolicyEngine` RBAC, Blast-Radius Preview, CoW Universal Undo, Viewport DLP secret redaction (`Ctrl+U`), Win32 Job Object (`0`-zombie guarantee) / POSIX PGID process containment, and SHA-256 `manifest.json` model verification.

> **Scope & Accuracy Boundary:** NeuroShell runs strictly on-device with zero cloud LLM providers or hosted inference fallbacks. Tier-2 generation uses constrained GBNF decoding, deterministic Argument/Number Fidelity verification, and cross-OS command validation, not unrestricted autonomous execution. Always review proposed commands before approving execution; heuristic safety checks are not an OS security sandbox.

Hosted inference, cloud voice, autonomous `AgentPlanner`/Swarm workflows, cyber automation, the browser HTTP/WebSocket terminal, Tk GUI, conversational scheduler, and in-process Python `/plugins` have been retired from the supported product. Legacy entry points may remain as compatibility or refusal shims. See [product scope](docs/PRODUCT_DIRECTION.md) and the [current command reference](docs/COMMAND_REFERENCE.md).

---

## Architecture at a Glance

```text
User Prompt ──▶ C++20 Terminal Host (ConPTY / PTY · Line Editor · FTS5 Ghost Text · DLP)
                    │  JSON-RPC 2.0 (\\.\pipe\neuroshell_ipc or ~/.neuroshell/ipc.sock)
                    ▼
             Python Intelligence & Safety Daemon
               ├── Tier-0 Deterministic Rules (< 1 ms)
               ├── Personal Semantic Cache (SQLite + 384-d cosine >= 0.92, < 5 ms)
               ├── Tier-1 BGE-Small INT8 ONNX Router (314 actions, 4.65 ms median)
               └── Tier-2 Lazy Qwen2.5-Coder-0.5B Q4_K_M (llama.cpp CPU x64)
                     ├── Workspace Context Snapshot (< 60 tokens, zero subprocesses)
                     ├── Argument/Number Fidelity Guard + GBNF + OS/Shell Validator
                     ├── Safe Multi-Step Planner (2–4 validated steps, forced review)
                     └── 0 ms r=8 Hot-Swap LoRAs: Fixer (Error Shield) & Explainer ([x])
```

| Tier / Component | Underlying Engine / Store | Coverage & Role | Measured Latency / RAM |
| --- | --- | --- | --- |
| **Tier-0 Deterministic Rules** | C++ / Python fast path (`native_engine.py`, `canonical_recipes.json`) | Exact shortcuts, navigation, literal shell pass-through | `< 1 ms` / Negligible |
| **Personal Semantic Cache** | `~/.neuroshell/history.db` (`learned_translations`) | Verified safe personal translations (384-d cosine `>= 0.92`, strict number/file guards) | `< 5 ms` / Negligible |
| **Tier-1 Vector Router** | `BAAI/bge-small-en-v1.5` (`bge_small_int8.onnx`, 32.24 MiB) | **314** canonical actions (`1,152` templates) across **5 ecosystems** + Top-K RAG | `4.65 ms` median (`6.47 ms` p95) |
| **Tier-2 Generative SLM** | `Qwen/Qwen2.5-Coder-0.5B-Instruct` (`Q4_K_M` SFT+DPO, 379.38 MiB) | Open-ended single commands & 2–4 step safe pipelines | `~1–3 s` · `510.07 MB` WS (`197.42 MB` Private) active · `0 MB` idle |
| **Tier-2 `r=8` Multi-LoRA** | `neuroshell-fixer-lora.gguf` + `neuroshell-explain-lora.gguf` (2.08 MiB each) | Auto-repair (`diagnose_error`) & `[x] Explain` under same `llama-server` PID | `0 ms` adapter hot-swap (`<= 20 MB` threshold) |

---

## Key Capabilities (`v5.20.0` Dual-Engine v2)

1. **Argument & Number Fidelity Guard (#1):** Verifies quantities, counts, ports, extensions, and target filenames preserved from plain English into generated commands, backed by `978` reference-cached DPO preference pairs and clean RAG slot filtering.
2. **0 ms Hot-Swappable `r=8` Multi-LoRAs & Telemetry UX (#2):** Error Fixer and Explainer adapters preload with `--lora-init-without-apply` and switch in `0 ms` via `POST /lora-adapters` alongside an animated TTY `ScopedSpinner` and provenance/latency badges (`[Rule · Xms]`, `[Cached · Xms]`, `[BGE-Small · Xms]`, `[Coder-0.5B · X.Xs]`, `[Coder-0.5B Plan · X.Xs]`).
3. **314-Action 5-Ecosystem Catalog (#3):** Expanded from `134` to `314` cross-ecosystem actions (`GIT`, `FILESYSTEM`, `SYSTEM`, `NETWORK`, `POLYGLOT_DEV`, `DOCKER`, `SYSADMIN_CORE`, `K8S`, `PROCESS`) targeting PowerShell 5.1/7, CMD, Bash, Zsh, and Git + `gh`.
4. **Zero-Subprocess Workspace Context Snapshot (#4):** Injects a bounded `< 60`-token workspace summary (detected stacks `python`/`node`/`rust`/`go`/`cpp`/`docker`, `.git/HEAD` branch, up to 8 non-secret entries excluding `.env`/`.key`/`.pem`/secrets, and last failed command) into Tier-2 prompts without spawning child processes.
5. **Interactive Review & Personal Semantic Cache (#5):** `[y] Run  [e] Edit  [x] Explain  [n] Cancel` flow with live safety re-assessment on edits, instant local Explainer LoRA explanations, and automatic caching of verified safe translations.
6. **Safe Multi-Step Pipeline Planner (#6):** Generates `2–4` ordered shell steps for multi-step workflows, enforces per-step OS/fidelity/safety validation, forces confirmation, runs pre-flight Blast-Radius and Scope checks, and stops on first step failure.
7. **Enterprise Terminal Infrastructure:** SQLite FTS5 history & ghost-text completion, Win32 Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) containment for all child processes including `llama-server.exe`, Blast-Radius dry-run gate, CoW Universal Undo, Viewport DLP (`Ctrl+U`), local config transfer (`sync export` / `sync import`), Ed25519 self-update verification, CycloneDX SBOM & SLSA v1 provenance tooling, plus optional stdio MCP server (`neuroshell-mcp`) and capability-scoped WASI plugin tooling.

---

## Model Packaging

The verified local production model pack (`models/native_ai/`) consists of **8 SHA-256-bound files** under `manifest.json` (`schema_version: 2`, totaling **`439,479,519 bytes` / `419.12 MiB`**), plus the `ggml-org/llama.cpp` (`b12785`, CPU x86_64) server binaries in `bin/llama/`:

| Tier | Artifact | Size (bytes) | Role |
| --- | --- | ---: | --- |
| Tier-1 | `bge_small_int8.onnx` | 33,802,239 | `QUInt8` fine-tuned `BAAI/bge-small-en-v1.5` sentence encoder (`384-d`, 128 tokens) |
| Tier-1 | `action_vectors.db` | 3,125,248 | Pre-computed 384-d embeddings for 314 canonical actions |
| Tier-1 | `canonical_recipes.json` | 159,033 | 314 multi-ecosystem recipes & 1,152 English templates |
| Tier-1 | `vocab.txt` | 231,508 | WordPiece tokenizer vocabulary |
| Tier-2 | `neuroshell-coder-0.5b-q4_k_m.gguf` | 397,807,616 | SFT + DPO fine-tuned `Qwen/Qwen2.5-Coder-0.5B-Instruct` (`Q4_K_M`) |
| Tier-2 | `neuroshell-fixer-lora.gguf` | 2,176,416 | `r=8` hot-swap Error Fixer LoRA adapter |
| Tier-2 | `neuroshell-explain-lora.gguf` | 2,176,416 | `r=8` hot-swap Command Explainer LoRA adapter |
| Manifest | `manifest.json` | 1,043 | Schema v2 encoding contract & SHA-256 integrity manifest |

- **Tier-1 Core Subset:** `37,318,028 bytes` (`35.59 MiB`, or `37,319,071 bytes` with `manifest.json`). Can run independently with `NEUROSHELL_DISABLE_SLM=1` or `[llm] slm_enabled = false`.
- **Integrity Contract & Auto-Setup:** On first launch, `NeuroShellTerminal.exe` automatically downloads Tier-1, Tier-2, and `llama.cpp` from official GitHub Releases into `~/.neuroshell/models/native_ai` and validates every SHA-256 checksum via both Rust and `intelligence.model_artifacts.validate_manifest()`. Do not ship full-precision training checkpoints or datasets (`scripts/train/`).

See [Model Provenance](docs/MODEL_PROVENANCE.md) and [Machine-Readable Artifact Inventory](docs/MODEL_PROVENANCE.artifacts.json) for exact SHA-256 digests and lineage.

---

## Installation Options

| Package | What it contains | Notes |
| --- | --- | --- |
| **One-Click Windows Installer** (`NeuroShell-Terminal-Setup-5.20.0-x64.exe`) | `NeuroShellTerminal.exe`, `NeuroShell.exe`, isolated private Python 3.12 runtime + deps, VC++ CRT DLLs | **Recommended.** Zero prerequisites; local AI models auto-download and verify in the background on first launch. |
| **Portable Windows Archive** (`NeuroShellTerminal-5.20.0-win-x64-portable.zip`) | Self-contained runnable folder identical to the installer | Extract anywhere and run `NeuroShellTerminal.exe`. |
| **CLI Self-Contained Candidate** (`scripts/build_windows_bundle.py`) | Native C++20 `NeuroShell.exe`, private CPython 3.12 runtime, Tier-1 model files | Unsigned developer bundle; see [Windows Self-Contained Bundle Guide](docs/WINDOWS_SELF_CONTAINED_BUNDLE.md). |

---

## Development, Build & Verification

Development targets **Python 3.12** and a **C++20** toolchain (MSVC Build Tools + CMake on Windows; GCC/Clang + CMake on Linux).

### 1. Python & Native C++20 Setup (Windows PowerShell)

```powershell
git clone https://github.com/ASWorks-Studios/neuroshell.git
cd neuroshell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m pip install ".[native]"

# Build native C++20 Release host (NeuroShell.exe) & run CTest
cmake -S cpp_engine -B build/cpp_release -DCMAKE_BUILD_TYPE=Release
cmake --build build/cpp_release --config Release
ctest --test-dir build/cpp_release -C Release --output-on-failure
```

### 2. Local Verification Commands

```powershell
.venv\Scripts\python.exe -m ruff check .
.venv\Scripts\python.exe scripts/check_types.py
.venv\Scripts\python.exe scripts/check_packaging_consistency.py check
.venv\Scripts\python.exe -m scripts.train.benchmark_inference --model-dir models/native_ai --output build/model-results.json
.venv\Scripts\python.exe scripts/evaluate_requests.py
.venv\Scripts\python.exe scripts/evaluate_slm_5ecosystems.py
.venv\Scripts\python.exe scripts/qualify_supported_runtime.py
.venv\Scripts\python.exe scripts/run_tests.py -q
```

### Measured Local Verification Snapshot (Development Candidate, `2026-11-27`)

*These figures reflect local verification on Windows x86_64 (`NEUROSHELL_TEST_HOST=NeuroShell.exe`); they are developer verification results on the current tree, not independent release certification.*

| Verification Gate | Result | Measured Details |
| --- | --- | --- |
| Full Python + Native Host Suite (`scripts/run_tests.py -q`) | **PASS** | **`3,169 passed, 88 skipped, 0 failed`** |
| C++20 Release Build & CTest (`NeuroShell.exe`) | **PASS** | **`4/4` native test targets passed** |
| Tier-1 ONNX Benchmark (`benchmark_inference.py`) | **PASS** | **`314/314` canonical** · **`4.65 ms` median** (`6.47 ms` p95) |
| Request & Catalog Constraints (`evaluate_requests.py`) | **PASS** | **`260/260` requests** · **`5,024/5,024` catalog constraint checks** |
| Tier-2 5-Ecosystem SLM + Multi-LoRA (`evaluate_slm_5ecosystems.py`) | **PASS** | **`15/15` translations**, **`3/3` fixer**, **`2/2` explain**, `hotswap_active: true`, `same_server_pid_across_loras: true`, `510.07 MB` peak WS (`197.42 MB` Private), `0` orphans post-shutdown |
| Execution & Qualification Harnesses | **PASS** | `verify_native_execution.py` (**`24/24`**), `verify_english_execution.py` (**`125/125`**), `qualify_supported_runtime.py` (**`314` actions**) |
| Static & Packaging Gates | **PASS** | `ruff check .` (`0` errors), `check_types.py` (`0` strict issues, `6` debt `<= 112`), `check_packaging_consistency.py` (`13` declarations agree on `5.20.0`) |

---

## Documentation

### Core User & Technical Manuals
- [Documentation index](docs/README.md) — full map of living guides and historical checkpoints
- [User guide](docs/USER_GUIDE.md) — Dual-Engine v2 workflow, 5 ecosystems, `[y]/[e]/[x]/[n]` review, multi-step plans, Error Shield & Undo
- [Command reference](docs/COMMAND_REFERENCE.md) — 314-action categories, slash commands, hotkeys, CLI flags, JSON-RPC IPC, env vars & retired directives
- [Full feature catalog](docs/FULL_FEATURE_CATALOG.md) — complete implemented architecture, modules & retired surfaces
- [Architecture and safety deep dive](docs/ARCHITECTURE_AND_SAFETY.md) — Dual-Engine pipeline, `0 ms` LoRA hot-swap, 4-Layer Safety Shield, DLP & Win32 Job Objects
- [Configuration and troubleshooting guide](docs/CONFIGURATION_AND_TROUBLESHOOTING.md) — `config.toml` schema, profiles, env overrides, diagnostics & FAQ

### Governance, Security, Packaging & Provenance
- [Product direction and supported scope](docs/PRODUCT_DIRECTION.md)
- [Model provenance and SHA-256 inventory](docs/MODEL_PROVENANCE.md) · [Artifact JSON](docs/MODEL_PROVENANCE.artifacts.json)
- [Production validation and model maintenance](docs/PRODUCTION.md)
- [Windows self-contained bundle guide](docs/WINDOWS_SELF_CONTAINED_BUNDLE.md)
- [MCP server mode](docs/MCP_SERVER.md) · [AI agent integration](docs/AI_AGENT_INTEGRATION.md) · [WASM plugin runtime](docs/PLUGINS.md)
- [Threat model](docs/THREAT_MODEL.md) · [Supply chain verification](docs/SUPPLY_CHAIN.md) · [Update security](docs/UPDATE_SECURITY.md) · [Incident playbook](docs/INCIDENT_PLAYBOOK.md)
- [Engineering roadmap](docs/ENGINEERING_ROADMAP.md) · [Launch readiness assessment](docs/GLOBAL_LAUNCH_READINESS_2026_11_11.md)
- [Security policy](SECURITY.md) · [Third-party notices](THIRD_PARTY_NOTICES.md) · [Change history](CHANGELOG.md)

Dated audit reports describe evidence from specific historical checkpoints. The living manuals above, [product direction](docs/PRODUCT_DIRECTION.md), and the [launch assessment](docs/GLOBAL_LAUNCH_READINESS_2026_11_11.md) take precedence whenever historical records differ.

---

## License and attribution

The application source is distributed under [Apache License 2.0](LICENSE). That license does not automatically cover upstream model weights (`BAAI/bge-small-en-v1.5` MIT, `Qwen/Qwen2.5-Coder-0.5B-Instruct` Apache-2.0), training datasets (`westenfelder/NL2SH-ALFA` MIT), `ggml-org/llama.cpp` (MIT), tokenizer/data assets, dependencies, logos, or trademarks. Their provenance and applicable terms must be reviewed and their required notices included before distributing a bundled release. Do not infer model clearance from the application license.

"Powered by ASWorks" identifies the application and model-pack distribution; it does not claim ownership of third-party model technology or replace upstream attribution. Current Windows candidates are unsigned; a code-signing certificate has not been supplied.

The repository's visual assets are in [`assets/`](assets/), including the logo and Windows icon. Publication also requires verified branding rights, consistent publisher identity, and the signing requirements of the chosen distribution channel.

## Contributing and reporting problems

See [contribution guidance](CONTRIBUTING.md). Open reproducible bug reports and focused proposals in the [official issue tracker](https://github.com/ASWorks-Studios/neuroshell/issues). Include platform, app revision, steps, and sanitized diagnostics; omit secrets and private command history. Follow [SECURITY.md](SECURITY.md) for security issues.
