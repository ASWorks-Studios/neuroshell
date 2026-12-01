<div align="center">

# ⌬ NeuroShell v5.18.0
### **The Tier-1 Enterprise Flagship AI Terminal**
*High-Performance Native C++20 Host • On-Device EmbeddingGemma 2 Neural Core • Sub-Millisecond JSON-RPC IPC • True ConPTY Fidelity • 4-Layer Zero-Trust Safety Shield • Dual RAG & Cyber Edition*

[![Release](https://img.shields.io/badge/GitHub%20Release-v5.18.0-blue.svg?logo=github)](https://github.com/ASWorks-Studios/neuroshell/releases/latest)
[![VS Code Marketplace](https://img.shields.io/badge/VS%20Code%20Extension-v5.18.0-blue.svg?logo=visual-studio-code)](https://github.com/ASWorks-Studios/neuroshell/releases/latest/download/neuroshell-vscode-5.18.0.vsix)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-green.svg)](LICENSE)
[![Python Tests](https://img.shields.io/badge/Python%20Tests-695%20Passed%20(100%25)-brightgreen.svg)](tests/)
[![Native C++ Checks](https://img.shields.io/badge/Native%20C%2B%2B%20Checks-654%20Passed%20(100%25)-brightgreen.svg)](cpp_engine/tests/)
[![Linter](https://img.shields.io/badge/Ruff-0%20Errors-brightgreen.svg)](pyproject.toml)
[![SLSA v1](https://img.shields.io/badge/SLSA-Level%201%20Provenance-blue.svg)](docs/SUPPLY_CHAIN.md)

---

### 📦 Install with your package manager (sha256-pinned, verified channels)

| Platform | Package manager | One-liner |
| :--- | :--- | :--- |
| 🪟 **Windows** | **winget** | `winget install epl-lang.NeuroShell` |
| 🪟 **Windows** | **scoop** | `scoop bucket add neuroshell https://github.com/ASWorks-Studios/neuroshell` → `scoop install neuroshell` |
| 🍎 **macOS** | **Homebrew** | `brew install https://raw.githubusercontent.com/ASWorks-Studios/neuroshell/main/Formula/neuroshell.rb` |
| 🐧 **Arch** | **AUR** | `yay -S neuroshell` |
| 🐧 **Debian/Ubuntu** | **apt (.deb)** | download the pinned `.deb` from the [release assets](https://github.com/ASWorks-Studios/neuroshell/releases) → `sudo apt install ./neuroshell_*.deb` |
| 🌍 **Any (Python)** | **pip** | `pip install neuroshell` |
| 💻 **VS Code / Cursor** | Marketplace | Search **`NeuroShell`** (publisher `epl-lang`) or `code --install-extension epl-lang.neuroshell-vscode` |

Every manifest above pins an **exact version + SHA-256** — no floating
`latest` downloads. See
**[docs/SUPPLY_CHAIN.md](docs/SUPPLY_CHAIN.md)** to verify a release before
running it: checksums, Ed25519-signed update manifest, SLSA v1 provenance,
and a CycloneDX SBOM ship with every release.

---

</div>

## 🌟 Overview

**NeuroShell** is an industry-defining, enterprise-grade AI terminal uniting a high-performance **Native C++20 Terminal Host** with an intelligent **Python AI Daemon** over zero-latency IPC (Windows Named Pipes & POSIX Domain Sockets).

Powered by an **on-device EmbeddingGemma 2 (INT8) neural core**, **Dual RAG semantic retrieval**, **recursive failure learning**, and optional **Multi-LLM routing**, NeuroShell translates plain English into platform-specific commands in milliseconds. Whether you pipe live compiler errors into AI, run polyglot code, orchestrate autonomous agent swarms, operate in **Cyber Edition (`--cyber`)** with transparent WSL2 Kali bridging, or run full-screen curses applications (`vim`, `htop`, `tmux`, `ssh`), NeuroShell delivers sub-millisecond responsiveness with 4-layer cryptographic safety validation.

---

## 🏛️ System Architecture

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                        NEUROSHELL NATIVE C++20 TERMINAL HOST                           │
│  • True Windows ConPTY API (`CreatePseudoConsole`) & POSIX `openpty`/`forkpty`         │
│  • Raw Console VT100 Engine • Ghost-Text Predictions • Reverse History (Ctrl+R)        │
│  • Interactive Arrow-Key Menu GUI • Deep Jumper (`z <dir>`) • Multi-Tabs (Ctrl+T)      │
└───────────────────────────────────────────┬────────────────────────────────────────────┘
                                            │
                                            │ High-Speed JSON-RPC 2.0 IPC
                                            │ Windows: \\.\pipe\neuroshell_ipc
                                            │ Unix:    ~/.neuroshell/ipc.sock
                                            ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                        PYTHON INTELLIGENCE & SAFETY DAEMON                             │
├───────────────────────────┬────────────────────────────┬───────────────────────────────┤
│  🧠 Native AI & Dual RAG  │  🛡️ 4-Layer Safety Shield  │  🤖 Autonomous Swarm Planner  │
│  • EmbeddingGemma 2 INT8  │  1. AST & Pattern Regex    │  • Multi-step decomposition   │
│  • 256d Matryoshka Vector │  2. Pipeline Chain Guard   │  • Interactive step approval  │
│  • Dual RAG (BM25+Vector) │  3. Filesystem Scope Audit │  • GitSandbox safe worktrees  │
│  • Recursive AutoDream    │  4. Semantic LLM Audit     │  • Auto-rollback on failure   │
│  • Optional Multi-LLM     │  • SHA-256 SOC2 Hash Chain │  • Workspace ProjectGraph     │
├───────────────────────────┴────────────────────────────┴───────────────────────────────┤
│  ⚡ Universal Operations & Cyber Edition (`--cyber`)                                   │
│  • Polyglot Runner • Streaming Downloader & Scraper • Safe Deleter & App Uninstaller   │
│  • Executive Markdown/Table UI • Built-in `nsh` SSH • WSL2 Kali Bridge & Scope Guard   │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## ⚡ Key Capabilities

| Capability | Description | Example / Shortcut |
| :--- | :--- | :--- |
| **🧠 On-Device EmbeddingGemma 2** | Sub-10ms CPU inference via 256d Matryoshka vectors & slot filling — works offline with zero cloud dependencies. | `show open listening ports and process owners` |
| **📚 Dual RAG & Recursive Learning** | BM25 + vector retrieval over dev & security corpora plus AutoDream SQLite WAL memory for delta auto-fixes. | Automatic recovery on failed commands |
| **🗣️ Plain English & Multi-LLM Routing** | Translates natural language locally or via Groq, OpenAI, Claude, Gemini, OpenRouter, or Ollama. | `find all large mp4 files and sort by size` |
| **🌊 First-Class AI Pipings** | Pipe stdout/stderr directly into streaming LLM reasoning. | `pytest 2>&1 \| @fix` or `git diff \| @ai "write commit"` |
| **🤖 Autonomous Agent Swarms** | Multi-step task execution with workspace `ProjectGraph` context and step-by-step TUI approval cards. | `@agent "Setup PostgreSQL 16 docker-compose & run migrations"` |
| **🛡️ 4-Layer Zero-Trust Safety** | Blocks dangerous commands before execution with SHA-256 hash-chained audit logs. | Catches `rm -rf /`, fork bombs, unauthorized drops |
| **💥 Blast-Radius Impact Preview** | Dry-run recursive file/byte analysis with danger severity grading. | `/security policy`, destructive command confirmation |
| **⏪ Universal Undo Engine** | Pre-execution CoW/reflink snapshotting with 1-command rollback. | `undo` or `/snapshots undo` |
| **🔒 Kernel Sandboxing (Landlock)** | Kernel-level syscall & path confinement for AI-translated commands. | `/sandbox project\|strict\|off` |
| **⚔️ NeuroShell Cyber Edition** | Dedicated security mode (`--cyber`) with WSL2 Kali bridge, `ScopeGuard`, `TargetGraph`, Nmap/Nuclei runners & rich port cards. | `python main.py --cyber` |
| **🚀 Universal Terminal Operations** | Polyglot code runner (9 languages), streaming HTTP/package downloader, multi-site scraper/harvester, safe trash deleter & app uninstaller. | `run app.rs`, `download <url>`, `uninstall <app>` |
| **📊 Executive Terminal Presentation** | Styled Markdown/README viewer and adaptive Unicode box-drawing table formatter. | `cat README.md` rendered cleanly in-terminal |
| **🌐 Remote SSH Execution (`nsh`)** | Built-in REPL remote execution over SSH with local-first safety vetting & DLP. | `nsh user@host "tail -f /var/log/syslog"` |
| **🔌 WASM/WASI Plugin Runtime** | Capability-scoped WebAssembly plugins with CPU fuel & memory caps. | `neuroshell-plugin install plugin.wasm` |
| **🤖 Model Context Protocol (MCP)** | JSON-RPC 2.0 stdio server mode exposing translation & execution. | `neuroshell-mcp` |
| **💻 ConPTY Console Fidelity** | 100% interactive terminal fidelity for full-screen curses apps. | `vim`, `nano`, `htop`, `fzf`, `tmux`, `ssh`, `docker exec` |
| **⌨️ Ghost-Text Autocomplete** | Real-time predictive inline suggestions from Markov & neural learning. | Press `Right Arrow` or `Tab` to accept |
| **⚙️ Interactive Slash Menus** | TrueColor arrow-key configuration for models, keys, and themes. | `/model`, `/api-key`, `/theme`, `/update`, `/repos` |
| **📦 Supply Chain Provenance** | CycloneDX 1.5 SBOM + SLSA v1 in-toto tamper-evident build attestations. | `verify_provenance.py --dsse ...` |

---

## 🚀 Installation & Setup

### ✅ Recommended — package managers (sha256-pinned)

Package-manager installs verify the artifact digest for you and track a
pinned release version — no piping network content into a shell.

#### 🪟 1. Windows
```powershell
winget install epl-lang.NeuroShell
# or with scoop:
scoop bucket add neuroshell https://github.com/ASWorks-Studios/neuroshell
scoop install neuroshell
```

#### 🍎 2. macOS
```bash
brew install https://raw.githubusercontent.com/ASWorks-Studios/neuroshell/main/Formula/neuroshell.rb
```

#### 🐧 3. Linux
```bash
# Arch (AUR):
yay -S neuroshell
# Debian/Ubuntu (pinned .deb from the release assets):
sudo apt install ./neuroshell_5.18.0_amd64.deb
# Any distro (Python package):
pip install neuroshell
```

#### 🧩 4. Visual Studio Code & Cursor Extension

1. Open VS Code or Cursor $\rightarrow$ Extensions tab (`Ctrl+Shift+X`).
2. Search for **`NeuroShell`** (Publisher: `epl-lang`) and click **Install**.
3. *Alternatively*, install via command line:
   ```bash
   code --install-extension epl-lang.neuroshell-vscode
   ```
4. **Auto-Installer**: If the native engine is not found, the extension will display a 1-click installer with a **live progress bar** (`XX MB / YY MB %`) that automatically configures NeuroShell as your default integrated terminal!

---

### 🔐 Verified install (standalone binaries)

If you install a standalone binary, verify it first — every release ships
with `checksums.txt`, an Ed25519-signed `manifest.json`, SLSA v1
`provenance.intoto.json`, and a CycloneDX SBOM. Full walkthrough:
**[docs/SUPPLY_CHAIN.md](docs/SUPPLY_CHAIN.md)**. The short version:

```bash
TAG=v5.18.0
BASE=https://github.com/ASWorks-Studios/neuroshell/releases/download/$TAG
curl -fsSL -O "$BASE/checksums.txt" -O "$BASE/NeuroShell-linux-x86_64.tar.gz"
sha256sum -c checksums.txt --ignore-missing        # digest gate
tar -xzf NeuroShell-linux-x86_64.tar.gz && sudo ./install.sh
```

---

### ⚠️ Fallback — 1-line install scripts (not recommended)

> **These pipe remote content straight into a shell.** They predate the
> verified-install tooling above and are kept only as a documented fallback
> for automated environments. If you use them, use the checksum-verified
> variant shown here — never the blind `curl … | bash` form.

```bash
# POSIX — download, verify against the published checksums, THEN run:
curl -fsSL -O https://raw.githubusercontent.com/ASWorks-Studios/neuroshell/main/scripts/install.sh
curl -fsSL -O https://github.com/ASWorks-Studios/neuroshell/releases/latest/download/checksums.txt
# verify the installer itself is the published one before executing:
grep " install.sh" checksums.txt || echo "checksum entry missing — stop here"
shasum -a 256 -c --ignore-missing <(grep " install.sh" checksums.txt)
bash install.sh
```

```powershell
# Windows PowerShell fallback — download, verify, then run:
irm https://raw.githubusercontent.com/ASWorks-Studios/neuroshell/main/scripts/install.ps1 `
  -OutFile install.ps1
# compare the hash against the published checksums before executing:
Get-FileHash install.ps1 -Algorithm SHA256
powershell -ExecutionPolicy Bypass -File install.ps1
```

---

### 🐚 Native Shell Integration Hooks

If you prefer using your existing default shell (`zsh`, `bash`, `fish`, `powershell`) with inline NeuroShell AI translation:

- **macOS Zsh (`~/.zshrc`)**:
  ```bash
  source /path/to/neuroshell/integrations/neuroshell.zsh
  ```
  *(Press `Ctrl+Space` or `Alt+E` on any line to translate English to shell commands inline!)*
- **Linux Bash (`~/.bashrc`)**:
  ```bash
  source /path/to/neuroshell/integrations/neuroshell.bash
  ```
- **Fish Shell (`~/.config/fish/config.fish`)**:
  ```fish
  source /path/to/neuroshell/integrations/neuroshell.fish
  ```
- **PowerShell 7 / Windows Terminal (`$PROFILE`)**:
  ```powershell
  . "C:\path\to\neuroshell\integrations\neuroshell.ps1"
  ```
  *(Press `Alt+Space` to trigger instant AI translation)*

---

## 🎮 Interactive Usage Guide

### 1. Plain English Translation (On-Device Neural Core)
Simply type what you want to achieve. The on-device **EmbeddingGemma 2** core resolves intent in milliseconds without cloud round-trips, and complex tasks can route to your active LLM:
```text
⌬ C:\workspace\app (main) ❯ convert all png files to webp with 85 quality
  ✔ Transformed → for %f in (*.png) do magick "%f" -quality 85 "%~nf.webp"
```

### 2. First-Class AI Command Pipings
Pipe real-time terminal output into AI directives:
```bash
# Analyze runtime log files
cat /var/log/nginx/error.log | @ai "explain the cause of 502 bad gateway"

# Automatically fix compiler or test failures
cargo build 2>&1 | @fix

# Generate commit messages from live diffs
git diff | @ai "write a conventional commit message"
```

### 3. Autonomous Multi-Agent Swarms
Let NeuroShell orchestrate complex, multi-step engineering tasks:
```text
⌬ C:\workspace (main) ❯ @agent "Setup PostgreSQL 16 docker-compose, configure .env, and run migrations"

  ╭── ⌬ Swarm Orchestration Plan (3 Steps) ─────────────────────────╮
  │ 1. [⬜ PENDING] Generate docker-compose.yml with postgres:16     │
  │    ❯ cat << 'EOF' > docker-compose.yml ...                      │
  │ 2. [⬜ PENDING] Start database container in detached mode       │
  │    ❯ docker compose up -d                                       │
  │ 3. [⬜ PENDING] Run database migrations                         │
  │    ❯ python manage.py migrate                                   │
  ╰──────────────────────────────────────────────────────────────────╯

  [y] Approve & Run   [n] Skip   [a] Auto-Approve All   [q] Abort:
```

### 4. Cyber Edition (`--cyber`)
Launch NeuroShell in Cyber mode for authorized security assessments with **ScopeGuard**, persistent **TargetGraph** topology, transparent **WSL2 Kali** execution on Windows, and structured port/vulnerability cards:
```bash
python main.py --cyber
```

### 5. Interactive Configuration & Help
- **`?` or `/help`**: Interactive TrueColor documentation directory (see [docs/](docs/README.md)).
- **`/model`**: Switch LLM providers with arrow keys (Groq, OpenAI, Anthropic, Gemini, OpenRouter, Ollama).
- **`/api-key`**: Encrypted credential manager using PBKDF2 + Fernet AES-128.
- **`/theme`**: Live theme picker (Cyberpunk Neon, Nord Frost, Dracula, Monokai, Synthwave, Solarized).
- **`/snapshots undo` or `undo`**: Roll back filesystem changes via pre-execution CoW/reflink snapshots.
- **`/sandbox project|strict|off`**: Configure kernel-level Landlock/seccomp confinement.

---

## 🛡️ Enterprise Security & SOC2 Compliance

- **Zero-Trust 4-Layer Safety Shield**:
  1. *Layer 1 (Regex AST)*: Blocks catastrophic operations (`rm -rf /`, fork bombs, volume format).
  2. *Layer 2 (Pipeline Chain Guard)*: Inspects dangerous piping and redirection targets.
  3. *Layer 3 (Scope Estimator)*: Evaluates file impact counts and disk space consequences.
  4. *Layer 4 (Semantic LLM Audit)*: Performs semantic intent verification for elevated actions.
- **Tamper-Evident Cryptographic Audit Logging**:
  All executions are chained via SHA-256 hashes in `~/.neuroshell/audit/audit_YYYY-MM-DD.jsonl`:
  $$\text{entry\_hash} = \text{SHA256}(\text{prev\_hash} : \text{timestamp} : \text{user} : \text{role} : \text{command} : \text{risk} : \text{action} : \text{cwd} : \text{exit\_code})$$
- **Automatic PII Scrubbing**: Strips passwords, authorization bearer tokens, API keys, and IP addresses before cloud LLM transmission.
- **Air-Gapped Privacy**: Works 100% offline with the on-device **EmbeddingGemma 2 (INT8)** neural core, Dual RAG engine, or local Ollama.

---

## 🧪 Test Suite & Verification

NeuroShell includes an exhaustive, multi-tier automated test suite covering core execution, native neural routing, Dual RAG, Cyber Edition, resilience circuit breakers, IPC protocols, WASM plugins, supply chain, and native C++20 acceleration:

```bash
# Run full Python test suite
pytest tests/ -v

# Run Native C++20 test suite (MSVC / Clang / GCC)
./dist/native_tests.exe
```

```text
====================== 695 passed, 66 skipped in 39.27s (100% Pass Rate) =======================
654 checks, 0 failures (Native C++20 Test Suite)
All checks passed! (Ruff static analysis)
```

---

## 📄 License & Terms

- **Founder & Lead Developer**: Abneesh Singh ([@abneeshsingh21](https://github.com/abneeshsingh21))
- **Organization**: [ASWorks-Studios](https://github.com/ASWorks-Studios/neuroshell)
- **Copyright**: © 2024-2026 Abneesh Singh. All rights reserved.
- **License**: Licensed under the **Apache License, Version 2.0** (the "License"). You may obtain a copy of the License at [LICENSE](LICENSE) or [http://www.apache.org/licenses/LICENSE-2.0](http://www.apache.org/licenses/LICENSE-2.0).
