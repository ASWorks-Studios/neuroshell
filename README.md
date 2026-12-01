<div align="center">

# ⌬ NeuroShell v5.18.0
### **AI-Native Terminal Platform — Native C++20 Host • On-Device EmbeddingGemma 2 Core • Dual RAG • Standard & Cyber Editions**

[![Release](https://img.shields.io/badge/GitHub%20Release-v5.18.0-blue.svg?logo=github)](https://github.com/ASWorks-Studios/neuroshell/releases/latest)
[![VS Code Extension](https://img.shields.io/badge/VS%20Code%20Extension-v5.18.0-blue.svg?logo=visual-studio-code)](https://github.com/ASWorks-Studios/neuroshell/releases/latest/download/neuroshell-vscode-5.18.0.vsix)
[![AI Core](https://img.shields.io/badge/On--Device%20AI-EmbeddingGemma%202%20INT8-purple.svg)](intelligence/native_engine.py)
[![Native Host](https://img.shields.io/badge/Terminal%20Host-C%2B%2B20%20ConPTY%2FPTY-orange.svg)](cpp_engine/launcher/main.cpp)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-green.svg)](LICENSE)
[![SLSA v1](https://img.shields.io/badge/SLSA-Level%201%20Provenance-blue.svg)](docs/SUPPLY_CHAIN.md)

[Overview](#-overview) •
[Architecture](#%EF%B8%8F-system-architecture) •
[Standard vs Cyber Edition](#%EF%B8%8F-editions-standard--cyber---cyber) •
[Capabilities](#-key-capabilities) •
[Installation](#-installation--setup) •
[Usage](#-interactive-usage--command-reference) •
[Security & Supply Chain](#%EF%B8%8F-enterprise-security-privacy--supply-chain) •
[Docs](#-documentation)

</div>

---

## 🌟 Overview

**NeuroShell** pairs a **Native C++20 Terminal Host** (`CreatePseudoConsole` / POSIX PTY) with an **Autonomous Python Intelligence Daemon** over zero-latency JSON-RPC 2.0 IPC and an 8 MB lock-free shared-memory ring buffer (`SHM ABI v3`).

Instead of relying solely on external cloud APIs or static phrase tables, NeuroShell runs an **on-device EmbeddingGemma 2 (270M, INT8 ONNX)** neural core with 256-dimensional Matryoshka embeddings, **Dual RAG** semantic retrieval across developer and security corpora, and **Recursive Learning (`AutoDream`)** that diagnoses failed executions and consolidates verified fixes in SQLite WAL memory.

NeuroShell ships with two specialized operating modes and multiple surfaces:
- **Standard Edition** (`editions/standard/`) — Polyglot code runner (9 languages), Git/GitHub lifecycle tools, streaming downloader & multi-site web scraper/harvester, smart project scaffolding (`mk`), and executive Markdown/table rendering.
- **Cyber Edition** (`--cyber`, `editions/cyber/`) — Authorized security orchestration with transparent **WSL2 Kali Linux** bridging on Windows, CIDR `ScopeGuard`, persistent `TargetGraph` topology, `Nmap` / `Nuclei` / `Gobuster` / `SQLmap` / `Nikto` / `Hashcat` output cards, payload crafting, and staging/listener automation.
- **Multi-Surface Ecosystem** — Native C++20 terminal, Python REPL (`main.py`), CustomTkinter Desktop Cockpit (`desktop_app.py`), FastAPI/WebSocket server (`server.py`), MCP stdio server (`neuroshell-mcp`), built-in SSH client (`nsh`), WASM/WASI plugin runtime (`neuroshell-plugin`), and VS Code / Cursor extension.

---

## 🏛️ System Architecture

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                        NEUROSHELL NATIVE C++20 TERMINAL HOST                           │
│  • Win32 ConPTY (`CreatePseudoConsole`) & POSIX `openpty`/`forkpty` (vim/htop/tmux)   │
│  • Ghost-Text Predictions • `Ctrl+R` Frecency History • Deep Jumper (`z`) • Multi-Tabs │
│  • Concurrent TaskSupervisor (0-Zombie PGID/Job Objects) • Parallel TestOrchestrator   │
│  • Real-Time Viewport DLP Masker (`Ctrl+U`) • Native Crash Guards & Split Panes        │
└──────────────────────────┬──────────────────────────────────┬──────────────────────────┘
                           │ JSON-RPC 2.0 IPC                 │ 8 MB SPSC Ring Buffer
                           │ Win: \\.\pipe\neuroshell_ipc     │ SHM ABI v3 Streaming
                           │ Unix: ~/.neuroshell/ipc.sock     │
                           ▼                                  ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                     PYTHON INTELLIGENCE, SAFETY & OPERATIONS DAEMON                    │
├─────────────────────────────┬───────────────────────────────┬──────────────────────────┤
│ 🧠 On-Device Neural & RAG   │ 🛡️ Zero-Trust Safety & Undo   │ ⚡ Universal Operations   │
│ • EmbeddingGemma 2 INT8     │ • 4-Layer Safety Shield       │ • Polyglot Code Runner   │
│ • 256d Matryoshka Vectors   │ • Blast-Radius Impact Preview │ • Streaming Downloader   │
│ • Dual RAG (BM25 + Vector)  │ • CoW/Reflink Undo Snapshots  │ • Multi-Site Web Scraper │
│ • Recursive AutoDream WAL   │ • Landlock / seccomp Sandbox  │ • Safe Trash Deleter     │
│ • Workspace ProjectGraph    │ • SHA-256 SOC2 Audit Chain    │ • Cross-OS App Uninstaller│
│ • Optional Multi-LLM Router │ • Outbound PII Scrubber       │ • Executive MD/Table UI  │
├─────────────────────────────┴───────────────────────────────┴──────────────────────────┤
│ ⚔️ Editions & Surfaces: Standard • Cyber (`--cyber`, WSL2 Kali, ScopeGuard, TargetGraph)│
│ • Built-in `nsh` SSH • MCP Server (`neuroshell-mcp`) • WASM Plugins • Desktop & REST   │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## ⚔️ Editions: Standard & Cyber (`--cyber`)

| Area | Standard Edition (Default) | Cyber Edition (`python main.py --cyber` / `neuroshell-cyber`) |
| :--- | :--- | :--- |
| **Target Workflow** | Software development, DevOps, polyglot builds, Git & cloud ops | Authorized penetration testing, recon, red/blue team orchestration |
| **AI & RAG Corpora** | EmbeddingGemma 2 core + `dev_polyglot` & `git_lifecycle` RAG | EmbeddingGemma 2 core + `gtfobins`, `lolbas`, `kali_tools`, `web_security` RAG |
| **OS & Tool Routing** | Native Windows / macOS / Linux shells + `ProjectGraph` context | Transparent **WSL2 Kali Linux Bridge** on Windows for `nmap`, `gobuster`, `ffuf`, `nuclei`, `sqlmap`, `nikto`, `hashcat`, `hydra`, `msfconsole`, etc. |
| **Safety Controls** | 4-Layer Safety Shield, Blast-Radius Preview, CoW `undo`, Landlock | **Engagement `ScopeGuard`** (CIDR/domain whitelist) + all core safety layers |
| **Telemetry & UI** | Executive Markdown viewer (`read`), adaptive Unicode tables | Persistent SQLite WAL **`TargetGraph`** (hosts/ports/services) + **`CyberFormatter`** ANSI cards & auto `-Pn` stealth retry |
| **Automation** | Polyglot `code_runner`, `downloader`, `harvester`, `mk`, `git_ops` | `NmapRunner`, `NucleiScanner`, `WebFuzzer`, `PayloadGenerator`, `StagingServerManager`, `ListenerManager` + `TTYStabilizer` |

---

## ⚡ Key Capabilities

### 🧠 On-Device AI, Dual RAG & Recursive Learning
- **Autonomous EmbeddingGemma 2 Core (`intelligence/native_engine.py`)**: Quantized 270M INT8 ONNX model + HuggingFace tokenizer (`models/native_ai/`) running 256d Matryoshka dot-product retrieval against `action_vectors.db` with dynamic slot filling and `<10ms` CPU inference — offline and cloud-free.
- **Dual RAG Knowledge Engine (`intelligence/rag_engine.py`)**: Hybrid BM25 + Matryoshka semantic search over 6 built-in corpora (`gtfobins`, `lolbas`, `kali_tools`, `web_security`, `dev_polyglot`, `git_lifecycle`).
- **Recursive Learner & AutoDream (`intelligence/recursive_learner.py`, `intelligence/memory/auto_dream.py`)**: Classifies failures (network filtering, WAF rate limits, port timeouts, git conflicts, missing tools, compilation errors), synthesizes 1-key corrected commands, and caches verified fixes in SQLite WAL memory.
- **Workspace Semantic Graph (`intelligence/project_graph.py`)**: Discovers repo manifests, build systems, Docker files, and Git state in `<2ms` to ground translations and agent plans.
- **Optional Multi-LLM Routing (`llm/client.py`)**: Supports **Ollama** (local), **Groq**, **OpenAI**, **Anthropic**, **Google Gemini**, and **OpenRouter** with circuit breakers, LRU response caching, and automatic offline fallback.

### 🚀 Universal Terminal Operations & Presentation
- **Polyglot Code Runner (`operations/code_runner.py`)**: Auto-detects toolchains, compiles when required, and streams execution for **Python, C, C++, Java, Rust, Go, TypeScript, JavaScript, and C#**.
- **Universal Downloader & Harvester (`operations/downloader.py`, `operations/scraper.py`, `operations/harvester.py`)**: Installs apps via `winget`/`brew`/`apt`, clones via `git`/`gh`, downloads files over HTTP/HTTPS with `Range` resume and SHA-256 verification, and scrapes multi-site web content & HTML tables (with Playwright SPA fallback).
- **Safe Deleter & Cross-OS Uninstaller (`operations/deleter.py`, `operations/uninstaller.py`)**: Trash/Recycle Bin-protected deletion by path, wildcard, or semantic category (with CoW snapshot tracking) and unified uninstall across `winget`, Windows Registry, `scoop`, `choco`, `brew`, `apt`, `dnf`, `pacman`, `snap`, and `flatpak`.
- **Executive Terminal Presentation (`ui/markdown_renderer.py`, `ui/table_formatter.py`)**: Renders Markdown/README files (`read <file>`) with Unicode frames and pill badges, and formats structured outputs into terminal-width-aware box tables with red `stderr` highlighting.
- **GitHub & Smart Scaffolder (`operations/github_access.py`, `main.py`)**: Lists repositories (`repos`), manages PRs/issues/workflows, scaffolds projects (`mk`), and opens files/URLs/apps (`intelligence/smart_open.py`).

### 🌐 Remoting, Agents, Plugins & Multi-Surface Access
- **Built-In Remote SSH Execution (`nsh`, `core/remote_executor.py`)**: Available both standalone (`nsh user@host "cmd"`) and directly inside the main REPL, applying local safety validation and DLP scrubbing before remote execution.
- **Autonomous Swarm & Agent Modes (`intelligence/agent.py`, `intelligence/swarm.py`)**: Multi-step task decomposition with step-by-step approval cards, `GitSandbox` isolated worktree testing, and automatic rollback on failure.
- **Model Context Protocol Server (`neuroshell-mcp`, `core/mcp_server.py`)**: Exposes `neuroshell_execute`, `neuroshell_translate`, `neuroshell_explain`, and `neuroshell_safety_check` over JSON-RPC 2.0 stdio for Claude Desktop, Cursor, and other MCP clients.
- **WASM/WASI Plugin Runtime (`neuroshell-plugin`, `core/plugin_runtime.py`)**: Executes capability-scoped WebAssembly plugins via Wasmtime with preopened paths, env allowlists, CPU fuel metering, and memory caps.
- **Desktop GUI & REST/WebSocket API (`desktop_app.py`, `server.py`)**: CustomTkinter Mission Control cockpit plus FastAPI server (`/api/dashboard`, `/ws/terminal`, `/ws/telemetry`, `/ws/sysmon`).

---

## 🚀 Installation & Setup

### ✅ Package Managers (SHA-256 Pinned)

| Platform | Channel | Command |
| :--- | :--- | :--- |
| 🪟 **Windows** | **winget** | `winget install epl-lang.NeuroShell` |
| 🪟 **Windows** | **scoop** | `scoop bucket add neuroshell https://github.com/ASWorks-Studios/neuroshell` → `scoop install neuroshell` |
| 🍎 **macOS** | **Homebrew** | `brew install https://raw.githubusercontent.com/ASWorks-Studios/neuroshell/main/Formula/neuroshell.rb` |
| 🐧 **Arch Linux** | **AUR** | `yay -S neuroshell` |
| 🐧 **Debian / Ubuntu** | **apt (`.deb`)** | Download `neuroshell_5.18.0_<arch>.deb` from [Releases](https://github.com/ASWorks-Studios/neuroshell/releases) → `sudo apt install ./neuroshell_*.deb` |
| 🐉 **Kali Linux** | **Cyber `.deb`** | Build via `bash packaging/debian_kali/build_deb.sh` (`neuroshell-cyber`) |
| 🌍 **Any (Python 3.10+)** | **pip** | `pip install neuroshell` |
| 💻 **VS Code / Cursor** | Marketplace | `code --install-extension epl-lang.neuroshell-vscode` |

### 🔐 Verified Standalone Binary Install

Every release ships with `checksums.txt`, an Ed25519-signed `manifest.json`, SLSA v1 `provenance.intoto.json`, and a CycloneDX 1.5 SBOM. See **[docs/SUPPLY_CHAIN.md](docs/SUPPLY_CHAIN.md)** for full verification steps:

```bash
TAG=v5.18.0
BASE=https://github.com/ASWorks-Studios/neuroshell/releases/download/$TAG
curl -fsSL -O "$BASE/checksums.txt" -O "$BASE/NeuroShell-linux-x86_64.tar.gz"
sha256sum -c checksums.txt --ignore-missing
tar -xzf NeuroShell-linux-x86_64.tar.gz && sudo ./install.sh
```

### 🛠️ Run from Source (Python + Optional C++20 Host)

```bash
git clone https://github.com/ASWorks-Studios/neuroshell.git
cd neuroshell
pip install -r requirements.txt

# Launch Standard Edition REPL
python main.py

# Launch Cyber Edition REPL
python main.py --cyber

# Launch Desktop Cockpit GUI or FastAPI Server
python desktop_app.py
python server.py

# (Optional) Build the Native C++20 Terminal Host
cmake -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release
```

### 🐚 Inline Shell Integration Hooks

Add inline AI translation (`Ctrl+Space` / `Alt+E` on POSIX, `Alt+Space` on PowerShell) to your existing shell:
- **Zsh (`~/.zshrc`)**: `source /path/to/neuroshell/integrations/neuroshell.zsh`
- **Bash (`~/.bashrc`)**: `source /path/to/neuroshell/integrations/neuroshell.bash`
- **Fish (`~/.config/fish/config.fish`)**: `source /path/to/neuroshell/integrations/neuroshell.fish`
- **PowerShell (`$PROFILE`)**: `. "C:\path\to\neuroshell\integrations\neuroshell.ps1"`

---

## 🎮 Interactive Usage & Command Reference

### 1. Natural Language & AI Pipes
```bash
# On-device neural translation (works offline)
⌬ C:\workspace\app (main) ❯ convert all png files to webp with 85 quality

# Pipe live stdout/stderr into AI reasoning or auto-fix
cargo build 2>&1 | @fix
git diff | @ai "write a conventional commit message"

# Autonomous multi-step task orchestration with approval cards
@agent "Set up PostgreSQL 16 in docker-compose, configure .env, and run migrations"
```

### 2. Built-In Productivity Shortcuts, Task Supervisor & Remoting
| Command | Action |
| :--- | :--- |
| `ports` / `specs` / `wifi` / `repos` | Inspect listening TCP ports, system hardware, Wi-Fi profiles, or GitHub repos |
| `test` / `test changed` | Auto-detect ecosystem and run parallel tests (or only Git-changed targets) |
| `start <svc1> and <svc2>` / `stop all` | Concurrent background process supervisor with 0-zombie cleanup |
| `read <file.md>` | Render Markdown/README cleanly inside the terminal |
| `mk <spec>` | Smart file & directory scaffolder |
| `z <dir>` | Fuzzy deep directory jumper |
| `undo` / `/snapshots undo` | Roll back destructive file changes from pre-execution CoW snapshots |
| `nsh user@host "<cmd>"` | Execute vetted remote SSH commands directly from the REPL or CLI |
| `/model`, `/api-key`, `/theme`, `/sandbox`, `/help` | Interactive configuration menus and kernel sandboxing controls |

### 3. Hotkeys (Native C++20 Host)
- `F1` / `Ctrl+Shift+P` — Command Palette
- `Ctrl+R` — Frecency + CWD Ranked History Search
- `Ctrl+T` / `Ctrl+W` — New / Close Tab
- `Ctrl+U` — Toggle Viewport DLP Secret Unmasking
- `Tab` / `Right Arrow` — Accept Ghost-Text Prediction

### 4. MCP Server & WASM Plugins
```bash
# Start MCP JSON-RPC 2.0 stdio server
neuroshell-mcp

# Manage capability-scoped WASM/WASI plugins
neuroshell-plugin install ./formatter.wasm --yes
neuroshell-plugin list
neuroshell-plugin run formatter -- file.py
```

---

## 🛡️ Enterprise Security, Privacy & Supply Chain

- **4-Layer Zero-Trust Safety Shield (`intelligence/safety.py`)**:
  1. **Pattern & AST Guard** — blocks catastrophic commands (`rm -rf /`, fork bombs, disk formats).
  2. **Pipeline Chain Guard** — inspects dangerous pipes and shell redirections.
  3. **Filesystem Scope & Blast-Radius Preview** — estimates affected files and byte impact before confirmation.
  4. **Semantic LLM Audit** — verifies intent for elevated operations.
- **Cryptographic Audit Chain**: Every execution is hash-chained in `~/.neuroshell/audit/audit_YYYY-MM-DD.jsonl` (`SHA256(prev_hash : timestamp : user : role : command : risk : action : cwd : exit_code)`).
- **Viewport DLP & PII Scrubbing**: Redacts API keys, JWTs, bearer tokens, and passwords both in terminal output (`DLPMasker`) and prior to any cloud LLM request (`PIIScrubber`).
- **Kernel Sandboxing**: Linux Landlock LSM + seccomp-BPF confinement (`/sandbox project|strict|off`).
- **Supply Chain Integrity (`scripts/`)**: Deterministic CycloneDX 1.5 SBOM (`generate_sbom.py`), SLSA v1 provenance (`provenance.py`, `verify_provenance.py`), Ed25519 signed update manifests (`sign_release.py`), and cross-manifest version/digest consistency gate (`check_packaging_consistency.py`).

---

## 📚 Documentation

| Guide | Contents |
| :--- | :--- |
| [**User Guide**](docs/USER_GUIDE.md) | Getting started, installation, and daily developer workflows |
| [**Command & Syntax Reference**](docs/COMMAND_REFERENCE.md) | Natural language prompts, 1-word shortcuts, `@` directives, `nsh`, MCP & hotkeys |
| [**Full Feature Catalog**](docs/FULL_FEATURE_CATALOG.md) | Module-by-module architecture breakdown across all subsystems |
| [**Architecture & Safety**](docs/ARCHITECTURE_AND_SAFETY.md) | C++20 ConPTY host, JSON-RPC / SHM IPC, 4-Layer Shield, and DLP internals |
| [**AI Agent Integration**](docs/AI_AGENT_INTEGRATION.md) | Connecting Claude, Cursor, Windsurf, and coding agents via MCP |
| [**Supply Chain Security**](docs/SUPPLY_CHAIN.md) | Checksums, Ed25519 signing, SLSA v1 provenance, and SBOM verification |
| [**Threat Model**](docs/THREAT_MODEL.md) | Security boundaries, non-goals, and incident response |

---

## 🧪 Running Verification Locally

```bash
# Python test suite
pytest tests/ -v

# Packaging & version pin consistency gate
python scripts/check_packaging_consistency.py check

# Linter
ruff check .

# Native C++20 tests (after CMake build)
ctest --test-dir build --output-on-failure
```

---

## 📄 License & Credits

- **Founder & Lead Developer**: Abneesh Singh ([@abneeshsingh21](https://github.com/abneeshsingh21))
- **Organization**: [ASWorks-Studios](https://github.com/ASWorks-Studios/neuroshell)
- **Copyright**: © 2024-2026 Abneesh Singh. All rights reserved.
- **License**: Licensed under the **Apache License, Version 2.0**. See [LICENSE](LICENSE) for full terms.
