# NeuroShell — Complete Command Reference (`v5.18.0` Dual-Engine v2)

This reference covers active natural-language capabilities, interactive review keys, slash commands, shell shortcuts, keyboard hotkeys, CLI flags, JSON-RPC 2.0 IPC methods, environment variables, and explicitly retired directives.

---

## 1. 314-Action Natural-Language Catalog (5 Ecosystems)

Tier-1 (`bge_small_int8.onnx`) indexes **314 actions** (`1,152` English templates) tailored cleanly to **PowerShell 5.1/7**, **Windows CMD**, **Linux Bash**, **macOS Zsh**, and **Git + GitHub CLI (`gh`)**, with **Tier-2 `Qwen2.5-Coder-0.5B Q4_K_M`** handling open-ended single commands and `2–4` step plans:

| Catalog Category | Action Count | Example Plain-English Prompts |
| --- | ---: | --- |
| `GIT` | 85 | `git status`, `undo last commit keep staged`, `list open pull requests`, `create branch feat/cache`, `show git stash list` |
| `FILESYSTEM` | 47 | `find files larger than 100MB`, `compress folder logs into backup.tar.gz`, `count lines in app.py`, `compute sha256 hash of README.md` |
| `SYSTEM` | 36 | `show system specs`, `check disk space`, `show uptime`, `show environment variables`, `check battery status` |
| `NETWORK` | 35 | `show my device ip address`, `show listening ports`, `flush dns cache`, `ping example.com 4 times`, `show wifi password` |
| `POLYGLOT_DEV` | 34 | `create python virtual environment`, `run pytest`, `format python code`, `install dependencies`, `build release cmake` |
| `DOCKER` | 30 | `list running docker containers`, `show stopped docker containers`, `build docker image`, `show docker logs` |
| `SYSADMIN_CORE` | 17 | `show failed systemd services`, `check tail of syslog`, `show active firewall rules`, `check disk inode usage` |
| `K8S` | 16 | `list all kubernetes pods`, `describe pod`, `show cluster nodes`, `tail logs from pod` |
| `PROCESS` | 14 | `show top 10 cpu processes`, `list top 5 memory processes`, `kill whatever is on port 8080`, `find process matching python` |

Total Tier-1 canonical actions: **`314`**.

---

## 2. Interactive Review & Multi-Step Plan Controls

### Single-Command Review Prompt

```text
[y] Run   [e] Edit   [x] Explain   [n] Cancel
```

| Key | Action | Security Behavior |
| --- | --- | --- |
| `y` / `Enter` (when default) | Execute proposed command | Passes Safety Shield, scope check, Blast-Radius Preview, Undo snapshot; records safe hits into `learned_translations` |
| `e` | Edit command inline | Sends edited command to `assess_command` IPC RPC before execution; never bypasses safety checks |
| `x` | Explain command offline | Hot-swaps `neuroshell-explain-lora.gguf` (`0 ms`), displays breakdown, returns to prompt |
| `n` / `Esc` | Abort | Cancels with zero side effects and does not update semantic cache |

### Multi-Step Plan Prompt (`2–4` Steps)

```text
[y] Run plan   [x] Explain steps   [n] Cancel
```

- Multi-step plans always set `needs_confirmation: true`.
- Pre-flight Blast-Radius and Scope validation runs across every step prior to step 1.
- Execution stops immediately if any step returns a non-zero exit code.

---

## 3. Built-In Slash Commands

| Command | Behavior |
| --- | --- |
| `/help` (or `help`) | Displays the native C++20 quick-reference box |
| `/status`, `/doctor`, `/health` | Runs a bounded, read-only diagnostics check (`provider`, `model`, `edition`, `platform`, Tier-1/Tier-2 status) |
| `/model` | Displays active Dual-Engine v2 model info (`neuroshell-coder-0.5b` + `bge-small-en-v1.5`) or selects compatible local config |
| `/theme` | Opens terminal theme selector (`cyberpunk`, `tokyo_night`, `dracula`, `matrix`, `nord`, `monokai`, etc.) |
| `/dlp` | Displays Viewport DLP redaction statistics and active secret rules |
| `/mode`, `/edition`, `/standard`, `/scope` | Inspects active edition/session state and authorized scope |
| `/plan start` | Enables read-only Plan Mode (blocks new command execution across native batch, Python, network, and mutating features) |
| `/plan finish` | Exits Plan Mode and restores assessed execution |
| `/repos`, `/gh`, `/github` | GitHub CLI (`gh`) repository/PR/issue helpers using explicit user-configured local `gh` auth |
| `/download <url>` | Integrity-verified download staged beside destination with SHA-256 verification and resume support |
| `/update` | Ed25519 signature-verified binary self-updater (fails closed unless build includes a provisioned release public key) |
| `/config` | Inspects or updates runtime configuration settings in `~/.neuroshell/config.toml` |

---

## 4. Native Shell Shortcuts & Governance Utilities

| Command | Category | Description |
| --- | --- | --- |
| `z <dir>` | Navigation | Fuzzy frecency jump to matching directory in history |
| `..` / `...` / `cd -` | Navigation | Jump up 1 level / 2 levels / return to previous working directory |
| `undo` / `undo list` | Rollback | Restore last transaction files from `~/.neuroshell/undo/` or list snapshots |
| `ports` | Diagnostics | Display active TCP/UDP listening sockets & owning processes |
| `wifi` | Diagnostics | Inspect active Wi-Fi interface / saved network info |
| `specs` | Diagnostics | Summarize CPU, RAM, OS, and disk statistics |
| `tasks` | Supervisor | List running supervised background workers & resource metrics |
| `stop <name\|all>` | Supervisor | Terminate one worker or full process tree via Job Object / PGID |
| `test` / `test changed` | Dev Workflow | Auto-detect and run project test suite (all or Git-changed files) |
| `policy` | Governance | Inspect/set profile (`dev`/`staging`/`production`), role (`admin`/`developer`/`operator`/`viewer`), or export/verify audit CSV/JSON |
| `scope show` / `scope reset` / `scope clear` / `scope add <ip/cidr>` | Governance | Manage session target scope |
| `sync export [file]` / `sync import "file"` | Config Transfer | Transfer `~/.neuroshell/config.toml` locally with masked diff preview & backup retention |

---

## 5. Keyboard Shortcuts (Native C++20 Host)

| Key | Action |
| --- | --- |
| `Tab` | Accept ghost-text completion from SQLite FTS5 history / native completer |
| `Ctrl+R` | Interactive FTS5 fuzzy command history search |
| `Ctrl+U` | Toggle temporary Viewport DLP unmasking / re-masking |
| `Ctrl+L` | Clear terminal screen cleanly |
| `Ctrl+C` | Interrupt current foreground command (or cancel input line) |
| `F1` | Open native Command Palette |
| `Esc` | Cancel prompt / exit search or review |

*(Note: In Python fallback REPL mode, `F2` displays session metrics & trace summary via `HelpSystem`.)*

---

## 6. CLI Flags (`NeuroShell.exe` / `neuroshell` & Companion Binaries)

| Invocation | Mode | Behavior |
| --- | --- | --- |
| `NeuroShell.exe` | Interactive TTY | Launches C++20 ConPTY host + async Python intelligence daemon |
| `NeuroShell.exe --help` | Native Read-Only | Prints usage immediately with zero model load or daemon launch |
| `NeuroShell.exe --version` | Native Read-Only | Prints `5.18.0` and exits `0` |
| `NeuroShell.exe --slash /` | Native Read-Only | Lists supported slash directives and exits `0` |
| `NeuroShell.exe --status` (or `--doctor`) | Bounded Diagnostics | Single read-only status RPC (`0` healthy, `1` unhealthy/missing; never loads SLM weights) |
| `NeuroShell.exe -c "<cmd>"` | Non-Interactive | Evaluates and executes single command/request under active safety/policy rules |
| `NeuroShell.exe --json "<cmd>"` | Structured JSON | Emits structured JSON result + exit code for scripts/automation |
| `neuroshell-mcp` (or `python -m core.mcp_server`) | MCP Server | Runs newline-delimited JSON-RPC 2.0 MCP server over stdio (`docs/MCP_SERVER.md`) |
| `neuroshell-plugin <subcmd>` | WASI Plugins | Manages capability-scoped `.wasm` plugins (`docs/PLUGINS.md`) |

---

## 7. JSON-RPC 2.0 IPC Methods (`core/ipc_server.py`)

Transport: Named Pipe `\\.\pipe\neuroshell_ipc` (Windows) or Unix Domain Socket `~/.neuroshell/ipc.sock` (`0600`, POSIX).

| Method | Purpose | Notable Behavior |
| --- | --- | --- |
| `ping` | Liveness check | Non-blocking concurrent read path |
| `status` | Daemon health | Reports `status`, `provider`, `model`, `edition`, `platform` |
| `translate` | NL -> Command / Plan | Runs Tier-0 -> Cache -> Tier-1 (`BGE-Small`) -> Tier-2 (`Coder-0.5B`) or Multi-Step Planner; returns `command`, `steps`, `risk_level`, `source`, `confidence`, `latency_ms`, `explanation`, `needs_confirmation` |
| `explain_command` | Offline Explanation | Hot-swaps `neuroshell-explain-lora.gguf` (`0 ms`), falls back safely to heuristic explanation if SLM disabled |
| `assess_command` | Pre-Execution Assessment | Evaluates edited/proposed command via `PolicyEngine` + `SafetyChecker`; returns `allowed`, `risk_level`, `needs_confirmation`, `is_destructive`, `reason` |
| `record_translation` | Semantic Cache Write | Persists verified non-destructive `(query, shell, command)` + `384-d` vector into `learned_translations` |
| `diagnose_error` | Error Analysis & Fix | Runs `ErrorFixer` heuristics + `0 ms` Fixer LoRA; suppresses `BLOCKED` repairs |
| `slash` | Stateful Slash Dispatch | Runs validated `/commands` (blocks security/training/backup mutations over IPC) |
| `settings` | Runtime Settings Read/Write | Queries or updates runtime configuration manager |
| `session` / `scope_check` / `scope_validate` | Session Scope Authority | Shared session edition, plan-mode state, and scope validation |
| `ai_pipe` / `ai_pipe_stream` | Local Analysis Stream | Local SLM analysis with PII scrubbing (plus SHM ring token streaming) |
| `agent_plan` | **Tombstoned** | Returns explicit retirement error (`"Agent planning is retired; use supported local commands."`) |

---

## 8. Key Environment Variables

| Variable | Default | Effect |
| --- | --- | --- |
| `NEUROSHELL_MODEL_DIR` | `models/native_ai` | Override path to verified Dual-Engine v2 model bundle |
| `NEUROSHELL_LLAMA_DIR` | `bin/llama` | Override path to `llama-server.exe` / `llama-server` directory |
| `NEUROSHELL_DISABLE_SLM` | unset (`0`) | Set to `1` to force Tier-1 ONNX + rule/cache only (never spawns `llama-server`, disables Tier-2 multi-step fallback) |
| `NEUROSHELL_SLM_BACKEND` | `cpu` (`[llm].slm_backend`) | Override Tier-2 backend (`cpu`, `vulkan`, `auto`) |
| `NEUROSHELL_SHELL` | `powershell` (Win) / `bash` (POSIX) | Override target shell dialect (`powershell`, `cmd`, `bash`, `zsh`) |
| `NEUROSHELL_DATA_DIR` | `~/.neuroshell` | Override config, SQLite `history.db`, `logs`, `undo`, `secrets` base directory |
| `NEUROSHELL_IPC_ENDPOINT` | Default pipe/socket | Custom Named Pipe or Unix socket path for host <-> daemon |
| `NEUROSHELL_POLICY_PROFILE` / `NEUROSHELL_USER_ROLE` | `dev` / `developer` | Initial safety profile and RBAC role |
| `NEUROSHELL_MCP_ROLE` / `NEUROSHELL_MCP_READONLY` | `guest` / `0` | Per-client RBAC role or read-only mode for `neuroshell-mcp` |

---

## 9. Explicitly Retired Commands & Directives

These directives remain documented solely so users migrating from legacy `v5.x` versions recognize their retirement behavior:

| Legacy Directive | Former Behavior | Current `v5.18.0` Status |
| --- | --- | --- |
| `/api-key` | Configure Groq/OpenAI/Anthropic/Gemini/OpenRouter keys | **Retired** — notifies user that NeuroShell runs offline on local models |
| `@agent <goal>` / `agent_plan` | Autonomous multi-turn agent & multi-agent swarm | **Retired** — replaced by user-confirmed Safe Multi-Step Planner (`2–4` steps) |
| `<cmd> \| @ai ...` / `\| @fix` (cloud) | Remote LLM stdout piping | **Retired** for hosted LLMs — use interactive `[x] Explain`, automatic Smart Error Shield, or local `ai_pipe` |
| `/plugins` | In-process arbitrary Python plugin loader | **Retired** — replaced by capability-scoped WASI tooling (`docs/PLUGINS.md`) |
| `/cyber`, `/payload`, `/stage`, `/rag`, `/target`, `/report` | Offensive / cyber-toolkit automation | **Retired** from Standard Edition scope (`docs/CYBER_RETIREMENT_AUDIT_2026_11_10.md`) |
| `/scrape`, `/harvest` | Automated bulk web scraping/harvesting | **Retired** (`docs/FEATURE_RETIREMENT_AUDIT_2026_11_10.md`) |
| Conversational scheduler (`remind me every...`) | Natural-language cron / schtasks installer | **Retired** (`docs/SCHEDULER_RETIREMENT_AUDIT_2026_11_10.md`) |
| `uvicorn server:app` | Browser HTTP/WebSocket terminal UI | **Retired** (`docs/WEB_ADAPTER_RETIREMENT_AUDIT_2026_11_10.md`) |
