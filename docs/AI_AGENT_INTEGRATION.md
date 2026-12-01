# NeuroShell — AI Agent Integration Guide (`v5.18.0`)

> **Candidate status:** Optional local stdio MCP and CLI adapter documentation;
> see [MCP server mode](MCP_SERVER.md) and [launch readiness](GLOBAL_LAUNCH_READINESS_2026_11_11.md).

This guide explains how **Autonomous AI Coding Agents** (Antigravity, Claude Code, Cursor, Windsurf, Aider, and MCP-compatible clients) can use **NeuroShell** as a safety-gated, zero-zombie local execution shell across Windows and Linux.

---

## Table of Contents

1. [Why AI Agents Need NeuroShell](#1-why-ai-agents-need-neuroshell)
2. [Configuring NeuroShell as Default Shell for Agents](#2-configuring-neuroshell-as-default-shell-for-agents)
3. [Model Context Protocol (MCP) Integration](#3-model-context-protocol-mcp-integration)
4. [Non-Interactive CLI Flags & Structured JSON Output](#4-non-interactive-cli-flags--structured-json-output)
5. [Semantic Shell ANSI OSC 133 Protocol](#5-semantic-shell-ansi-osc-133-protocol)
6. [Standard Agent Rule Templates (`AGENTS.md` & `CLAUDE.md`)](#6-standard-agent-rule-templates-agentsmd--claudemd)

---

## 1. Why AI Agents Need NeuroShell

When coding agents execute raw shell commands directly in PowerShell or Bash, four common failures occur:
1. **Orphaned Zombie Processes:** Cancelled background dev servers stay alive and keep ports locked.
2. **Cross-Platform Syntax Divergence:** Agents frequently issue POSIX syntax on Windows PowerShell or vice versa.
3. **Destructive Command Risks:** Mistaken `rm`, `del`, or `git reset --hard` calls run immediately without dry-run blast-radius previews.
4. **Secret Exposure:** API keys or tokens in stdout flow unfiltered into transcripts.

**NeuroShell solves these locally:**
- **0-Zombie Process Trees:** Win32 Job Objects (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) and POSIX PGIDs terminate all child subprocesses cleanly.
- **Dual-Engine v2 Offline Assistance:** `BGE-Small INT8 ONNX` (314 cross-ecosystem actions) + `Qwen2.5-Coder-0.5B Q4_K_M` + `0 ms` Explainer LoRA run 100% locally with zero cloud telemetry.
- **4-Layer Safety Shield + Two-Phase `approval_ticket` Gating:** Blocks catastrophic patterns and forces explicit human approval tickets on destructive operations.
- **DLP & PII Scrubbing + OSC 133 Markers:** Scrubs secrets and emits deterministic exit-code boundaries.

---

## 2. Configuring NeuroShell as Default Shell for Agents

### VS Code / Cursor / Windsurf (`settings.json`)

```json
{
  "terminal.integrated.defaultProfile.windows": "NeuroShell",
  "terminal.integrated.defaultProfile.linux": "NeuroShell",
  "terminal.integrated.profiles.windows": {
    "NeuroShell": {
      "path": "${env:LOCALAPPDATA}\\Programs\\NeuroShell\\NeuroShell.exe",
      "args": []
    }
  },
  "terminal.integrated.profiles.linux": {
    "NeuroShell": {
      "path": "/usr/local/bin/neuroshell",
      "args": []
    }
  }
}
```

### CLI Agent Environments

```bash
# Linux
export SHELL=/usr/local/bin/neuroshell
```

```powershell
# Windows PowerShell
$env:SHELL = "$env:LOCALAPPDATA\Programs\NeuroShell\NeuroShell.exe"
$env:COMSPEC = "$env:LOCALAPPDATA\Programs\NeuroShell\NeuroShell.exe"
```

---

## 3. Model Context Protocol (MCP) Integration

NeuroShell exposes a dependency-free newline-delimited JSON-RPC 2.0 **stdio MCP server** via `neuroshell-mcp` (or `python -m core.mcp_server`). See [MCP Server Mode](MCP_SERVER.md) for full protocol bounds and audit-chain verification.

```json
{
  "mcpServers": {
    "neuroshell": {
      "command": "neuroshell-mcp",
      "env": {
        "NEUROSHELL_MCP_ROLE": "developer"
      }
    }
  }
}
```

### Active MCP Tools (`core/mcp_server.py`)

| Tool | Purpose | Execution Behavior |
| --- | --- | --- |
| `neuroshell_execute` | Run commands through RBAC `PolicyEngine`, 4-Layer Safety Shield & DLP scrubbing | Executes SAFE/CAUTION; DANGER requires preview + `confirm: true` + `approval_ticket`; BLOCKED always refused |
| `neuroshell_translate` | Translate plain English across 5 ecosystems via Dual-Engine v2 | Read-only (returns command + risk grade) |
| `neuroshell_explain` | Explain command flags and risk profile via Explainer LoRA / heuristics | Read-only |
| `neuroshell_safety_check` | Grade risk level without executing | Read-only |

Set `"NEUROSHELL_MCP_READONLY": "1"` to disable `neuroshell_execute` while keeping translation, explanation, and safety checking available. Every decision is hash-chained into `~/.neuroshell/mcp_audit.jsonl`.

---

## 4. Non-Interactive CLI Flags & Structured JSON Output

```bash
NeuroShell -c "test changed"
NeuroShell --json "ports"
```

Example JSON response:
```json
{
  "status": "success",
  "exit_code": 0,
  "execution_time_ms": 12,
  "data": [
    { "pid": 14208, "port": 3000, "service": "node.exe", "state": "LISTENING" }
  ]
}
```

---

## 5. Semantic Shell ANSI OSC 133 Protocol

NeuroShell emits standard **OSC 133** markers so automation can segment prompts, commands, output, and exit codes deterministically:
- `\033]133;A\007` — Start of prompt
- `\033]133;B\007` — Command execution triggered
- `\033]133;C\007` — Command output begins
- `\033]133;D;<exit_code>\007` — Command finished with exact exit code

---

## 6. Standard Agent Rule Templates (`AGENTS.md` & `CLAUDE.md`)

```markdown
# AGENTS.md — Terminal Execution Policy

## Primary Shell Runtime: NeuroShell
Run terminal commands through `NeuroShell` or `neuroshell-mcp` so safety checks,
DLP secret scrubbing, and 0-zombie Job Object teardown remain enforced.

### Recommended Shortcuts
- Start background tasks cleanly: `tasks`, `stop <name|all>`
- Run project tests: `test`, `test changed`
- Inspect listening ports: `ports`
- Non-interactive execution: `NeuroShell -c "<cmd>"`
```
