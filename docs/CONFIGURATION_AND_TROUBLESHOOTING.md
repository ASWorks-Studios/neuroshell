# NeuroShell — Configuration & Troubleshooting Guide (`v5.18.0` Dual-Engine v2)

This guide covers `config.toml` configuration, environment variable overrides, named profiles, Fernet secret storage, Viewport DLP rules, Dual-Engine v2 diagnostics, and FAQ for **NeuroShell v5.18.0**.

---

## Table of Contents

1. [Configuration File (`config.toml`)](#1-configuration-file-configtoml)
2. [Environment Variables & Named Profiles](#2-environment-variables--named-profiles)
3. [Legacy Provider Migration & Offline Privacy](#3-legacy-provider-migration--offline-privacy)
4. [DLP Secret Masking Rules](#4-dlp-secret-masking-rules)
5. [Troubleshooting & Diagnostics](#5-troubleshooting--diagnostics)
6. [Frequently Asked Questions (FAQ)](#6-frequently-asked-questions-faq)

---

## 1. Configuration File (`config.toml`)

NeuroShell reads `~/.neuroshell/config.toml` (Windows: `%USERPROFILE%\.neuroshell\config.toml`, or `$NEUROSHELL_DATA_DIR/config.toml`) and supports automatic `hot_reload()` when edited on disk:

```toml
# NeuroShell v5.18.0 Configuration (Dual-Engine v2 Local-First)

default_shell = "powershell"     # Windows default: "powershell"; POSIX default: "bash"
raw_shell_mode = false           # Set true to disable AI translation completely
log_level = "INFO"               # DEBUG, INFO, WARNING, ERROR, CRITICAL
max_history = 10000
undo_snapshots = 10
session_recording = true
hints_enabled = true

[llm]
provider = "native"              # Strictly local-first Dual-Engine v2
model = "neuroshell-coder-0.5b"
base_url = ""
timeout = 30                     # Clamped [5, 300] seconds
max_tokens = 512                 # Clamped [64, 32768]
temperature = 0.3                # Clamped [0.0, 2.0]
retry_count = 3
cache_enabled = true
cache_ttl = 3600
streaming = true
airgap_mode = false              # True guarantees zero outbound network checks by optional tooling
allow_cloud_fallback = false     # Always false; hosted cloud providers are retired
slm_enabled = true               # Enable lazy Tier-2 Qwen2.5-Coder-0.5B + Multi-LoRA
slm_backend = "cpu"              # "cpu" (default, ~510 MB WS active), "vulkan", or "auto"
slm_ctx_size = 512
slm_idle_timeout_s = 180         # Auto-unload llama-server after 180s idle (0 MB RAM)

[safety]
enabled = true
confirm_destructive = true
audit_log_enabled = true
whitelist = []

[nlp]
intent_classifier_enabled = true
entity_extractor_enabled = true
semantic_search_enabled = true
sentiment_enabled = true
spacy_model = "en_core_web_sm"
embedding_model = "bge-small-en-v1.5"
intent_confidence_threshold = 0.7

[ui]
theme = "cyberpunk"              # cyberpunk, tokyo_night, dracula, matrix, nord, monokai
ghost_text = true
show_confidence = true
show_provenance = true           # Show [Rule], [Cached], [BGE-Small], [Coder-0.5B] badges
dashboard_default = false
vi_mode = false
syntax_highlighting = true
show_resource_usage = false
spinner_style = "dots"
max_output_lines = 500

[executor]
default_timeout = 300
max_background_jobs = 10
max_snapshot_size_mb = 50
max_snapshot_count = 20
max_output_buffer_mb = 10
enable_resource_monitoring = true

[history]
retention_days = 90
fts_enabled = true
auto_cleanup = true
export_format = "json"

[resilience]
llm_rate_limit = 60
llm_rate_period = 60
llm_hard_timeout = 60
circuit_failure_threshold = 5
circuit_recovery_timeout = 60
cache_max_entries = 200
audit_max_entries = 1000
```

> **Note:** Cloud API configuration fields (`groq`, `openai`, `anthropic`, `gemini`, `ollama`) are ignored by `Config._validate()`; `provider` is pinned to `"native"` and `allow_cloud_fallback` to `false`.

---

## 2. Environment Variables & Named Profiles

### Config Overrides Mapped in `config.py`

| Environment Variable | Config Path | Type |
| --- | --- | --- |
| `NEUROSHELL_MODEL` | `llm.model` | string |
| `NEUROSHELL_LLM_TIMEOUT` | `llm.timeout` | int (`5–300`) |
| `NEUROSHELL_LLM_TOKENS` | `llm.max_tokens` | int (`64–32768`) |
| `NEUROSHELL_LLM_TEMP` | `llm.temperature` | float (`0.0–2.0`) |
| `NEUROSHELL_SHELL` | `default_shell` | `powershell` / `cmd` / `bash` / `zsh` |
| `NEUROSHELL_LOG_LEVEL` | `log_level` | `DEBUG`..`CRITICAL` |
| `NEUROSHELL_THEME` | `ui.theme` | string |
| `NEUROSHELL_HISTORY_MAX` | `max_history` | int |
| `NEUROSHELL_PROFILE` | Active profile name | `~/.neuroshell/profiles/<name>.toml` |

### Runtime & Dual-Engine v2 Variables

| Environment Variable | Effect |
| --- | --- |
| `NEUROSHELL_DATA_DIR` | Redirects config, `history.db`, `logs/`, `sessions/`, `profiles/`, `.secrets.json` |
| `NEUROSHELL_MODEL_DIR` | Points to verified 5-file or 8-file `models/native_ai` bundle |
| `NEUROSHELL_LLAMA_DIR` | Points to `llama-server.exe` / `llama-server` directory (`bin/llama` default) |
| `NEUROSHELL_DISABLE_SLM` | Set `1` to disable Tier-2 SLM + LoRA + multi-step generation (keeps Tier-0, Cache, and Tier-1 ONNX active) |
| `NEUROSHELL_SLM_BACKEND` | Overrides `[llm].slm_backend` (`cpu`, `vulkan`, `auto`) |
| `NEUROSHELL_IPC_ENDPOINT` | Overrides Named Pipe or Unix socket path for multi-instance isolation |

Named profiles live under `~/.neuroshell/profiles/<name>.toml` (strict single-filename validation). Secrets stored via local tooling use **Fernet v2** (`AES-128-CBC + HMAC-SHA256`, `PBKDF2HMAC-SHA256` with `390,000` iterations bound to `.master.key` and machine identity).

---

## 3. Legacy Provider Migration & Offline Privacy

If upgrading from an older `v5.x` `config.toml`:
- Any retired cloud provider setting automatically falls back to `provider = "native"` with a logged warning (no silent cloud fallback ever happens).
- Any stale legacy model identifier in `[llm]` or `[nlp]` is migrated automatically in `_validate()` to `neuroshell-coder-0.5b` / `bge-small-en-v1.5`.
- Use `sync export [file]` and `sync import "file"` for offline configuration backup/transfer across machines; imports show masked diffs, preserve backups in `transfer_backups/`, and never auto-execute commands.

---

## 4. DLP Secret Masking Rules

NeuroShell's **Viewport Data Loss Prevention (DLP)** engine scans terminal streams before screen render and masks credentials in real time:

| Credential Type | Masked Screen Output Example |
| --- | --- |
| OpenAI / Provider API Keys | `sk-proj-********************************` |
| AWS Access Keys | `AKIA****************` |
| GitHub Personal Access Tokens | `ghp_************************************` |
| JSON Web Tokens (JWT) | `eyJhbGci...[REDACTED_JWT]...` |
| Inline Passwords / Private Keys | `password: "********"` / redacted PEM block |

- Press **`[Ctrl+U]`** to toggle temporary reveal/re-masking.
- Run **`/dlp`** to inspect active masking status.

---

## 5. Troubleshooting & Diagnostics

### Check Health Without Hanging
```powershell
.\NeuroShell.exe --status
```
Or inside the terminal: type `/status` (or `/doctor` / `/health`). `--status` executes a single bounded, read-only RPC and never loads Tier-2 GGUF weights into RAM.

### Common Issues & Fixes

1. **`backend: keyword_only` / Missing Tier-1 Model Warning:**
   - **Cause:** `models/native_ai/` is missing one of the 5 core files (`bge_small_int8.onnx`, `vocab.txt`, `canonical_recipes.json`, `action_vectors.db`, `manifest.json`) or SHA-256 verification failed.
   - **Fix:** Verify `NEUROSHELL_MODEL_DIR` and run `validate_manifest(Path("models/native_ai"), require_slm=True)` in Python 3.12 to inspect the exact mismatched filename.

2. **Tier-2 Generative SLM Not Responding / Only Tier-1 Matches Run:**
   - **Cause:** `NEUROSHELL_DISABLE_SLM=1`, `[llm].slm_enabled = false`, missing `neuroshell-coder-0.5b-q4_k_m.gguf` or LoRA files, or missing `llama-server.exe` in `bin/llama/`.
   - **Fix:** Check `$env:NEUROSHELL_DISABLE_SLM`, verify `models/native_ai/manifest.json` lists `slm_files`, and confirm `bin/llama/llama-server.exe` exists and is executable.

3. **Multi-Step Request Abstains Instead of Generating Steps:**
   - **Cause:** When `NEUROSHELL_DISABLE_SLM=1` or Tier-1 manifest is unready, multi-step synthesis intentionally fails closed (`abstain`) rather than guessing partial commands; alternatively, one proposed step failed Argument Fidelity, cross-OS validation, or Safety assessment.
   - **Fix:** Ensure Tier-2 SLM is enabled, specify concrete file paths/counts, or break a complex task into clearer `2–4` sequential steps.

4. **Upgraded `NeuroShell.exe` Shows Old AI Behavior:**
   - **Cause:** An older background Python IPC daemon from a prior binary remained bound to `\\.\pipe\neuroshell_ipc` (or `~/.neuroshell/ipc.sock`).
   - **Fix:** `NeuroShell.exe` detects stale daemons and recycles them automatically on startup; if needed, run `tasks` / exit all sessions so a clean daemon spawns.

5. **Port Already In Use (`8080` / `3000`):**
   - Run `ports` to list listening sockets and `kill whatever is on port 8080` (with confirmation prompt). To terminate all supervised background services started in NeuroShell, type `stop all`.

---

## 6. Frequently Asked Questions (FAQ)

**Q1: Does NeuroShell send any terminal commands, workspace filenames, or errors to external cloud APIs?**
**A:** No. All AI components—Tier-1 `BGE-Small INT8 ONNX`, Personal Semantic Cache, Workspace Context Snapshot, Tier-2 `Qwen2.5-Coder-0.5B Q4_K_M`, Fixer LoRA, and Explainer LoRA—execute 100% locally on your machine. Hosted cloud providers are retired. External network traffic occurs only when *you* explicitly run network tools (`git push`, `gh`, `curl`, package managers, `/download`, or `/update`).

**Q2: How much RAM does the Dual-Engine v2 AI stack consume?**
**A:** When idle or using only Tier-1 rules/ONNX (`4.65 ms` median), `llama-server.exe` stays stopped (`0 MB` SLM RAM) and Tier-1 ONNX stays compact. When Tier-2 activates for open-ended queries, LoRA swaps (`[x] Explain` / Error Fixer), or Multi-Step planning, measured peak `llama-server.exe` footprint on Windows x64 is **`510.07 MB`–`515.76 MB` Working Set (`197.42 MB` Private bytes)** and drops back to **`0 MB`** after `180 s` idle.

**Q3: Does the Personal Semantic Cache ever replay a command with the wrong count or filename?**
**A:** No. Semantic cache matches (`cosine >= 0.92`) require identical normalized target shells AND exact alignment of numbers/ports and explicit filenames/extensions, and never auto-store destructive commands.

**Q4: How do I change themes or enable Vi editing mode?**
**A:** Run `/theme` interactively or set `theme = "tokyo_night"` (and `vi_mode = true` if desired) under `[ui]` in `~/.neuroshell/config.toml`.
