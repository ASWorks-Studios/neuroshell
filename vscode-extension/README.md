# NeuroShell for Visual Studio Code & Cursor (`v5.19.0` Candidate)

### **Local-First Developer Terminal & Offline AI Command Assistance**

[![Version](https://img.shields.io/badge/Version-v5.19.0-blue.svg)](package.json)
[![Publisher](https://img.shields.io/badge/Publisher-epl--lang-purple.svg)](package.json)
[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](../LICENSE)

> **Candidate Notice:** Development-candidate VS Code integration for NeuroShell
> (`Powered by ASWorks`). See root [README](../README.md) and
> [launch readiness](../docs/GLOBAL_LAUNCH_READINESS_2026_11_11.md) for current
> platform qualification limits.

Seamlessly integrates **NeuroShell** into Visual Studio Code, Antigravity IDE, Cursor, and VSCodium over local IPC with zero cloud LLM dependencies.

---

## Features

- **Native Terminal Profile Provider:** Registers the **`NeuroShell`** integrated terminal profile backed by the native C++20 PTY host.
- **Direct TypeScript IPC Client (`net.Socket`):** Connects to Windows Named Pipes (`\\.\pipe\neuroshell_ipc`) or Unix Domain Sockets (`~/.neuroshell/ipc.sock`) for low-latency Dual-Engine v2 translation without spawning extra Python processes.
- **Offline Dual-Engine v2 Command QuickPick (`Ctrl+Alt+N` / `Cmd+Alt+N`):** Translates plain English into PowerShell, CMD, Bash, Zsh, or Git + `gh` commands using local `BGE-Small INT8 ONNX` + lazy `Qwen2.5-Coder-0.5B Q4_K_M`.
- **Context Menu Actions (`explainSelection` & `fixTerminalError`):**
  - Right-click editor selection -> *"NeuroShell: Explain Code / Command Selection"* (uses the offline `0 ms` Explainer LoRA).
  - Right-click terminal -> *"NeuroShell: Explain & Fix Last Error"* (uses `diagnose_error` + `0 ms` Fixer LoRA).
- **Untrusted Workspace Safety:** Declares `capabilities.untrustedWorkspaces: "limited"` and refuses workspace-supplied executable paths and automatic terminal configuration inside untrusted workspaces.

---

## Getting Started

1. Build or point `neuroshell.executablePath` to your verified local `NeuroShell.exe` / `neuroshell` runtime bundle (`v5.19.0`).
2. Open the Integrated Terminal dropdown (`+`) and select **`NeuroShell`**.
3. Type plain English (for example, `show my device ip address`, `find log files larger than 50MB`, `list open pull requests`) or open QuickPick with **`Ctrl+Alt+N`**.

---

## Shortcuts & Commands

| Command | Keybinding | Action |
| --- | --- | --- |
| `neuroshell.openTerminal` | Command Palette | Opens a native NeuroShell integrated terminal |
| `neuroshell.askAI` | `Ctrl+Alt+N` (`Cmd+Alt+N`) | Prompts for plain English and translates via Dual-Engine v2 |
| `neuroshell.explainSelection` | Right-Click Selection | Explains selected code or command offline |
| `neuroshell.fixTerminalError` | Right-Click Terminal | Diagnoses error text and suggests a safety-checked repair |
| `neuroshell.injectDefaultTerminal` | Command Palette | Configures NeuroShell as default integrated profile (trusted workspaces only) |
| `neuroshell.downloadEngine` | Command Palette | Downloads/updates verified engine archive when configured |

---

## Extension Settings

| Setting | Default | Description |
| --- | --- | --- |
| `neuroshell.executablePath` | `""` | Custom path to `NeuroShell.exe` / `neuroshell` (ignored in untrusted workspaces) |
| `neuroshell.enableIPC` | `true` | Enables direct IPC communication with the local NeuroShell daemon |

---

## License & Terms

- **Founder & Lead Developer:** Abneesh Singh ([@abneeshsingh21](https://github.com/abneeshsingh21))
- **Publisher:** `epl-lang`
- **Copyright:** (c) 2024-2026 Abneesh Singh. All rights reserved.
- **License:** **Apache License 2.0**. See [LICENSE](../LICENSE) for details.
