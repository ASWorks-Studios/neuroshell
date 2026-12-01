# NeuroShell product direction

> **Current checkpoint:** [legacy Python plugin retirement](PYTHON_PLUGIN_RETIREMENT_AUDIT_2026_11_10.md).
> In-process Python extensions and `/plugins` are retired; plugin files and trust
> records are preserved. The separate WASM runtime and MCP/IDE qualification remain open.

> **Previous checkpoint:** [browser terminal retirement](WEB_ADAPTER_RETIREMENT_AUDIT_2026_11_10.md).
> Browser HTTP/WebSocket execution and dashboard assets are removed. Local terminal
> and IPC remain; MCP/IDE/plugin qualification is separate and still open.

Decision recorded 10 November 2026, from the user's explicit instructions.

## Supported product

A reliable **local-first developer terminal on Windows and Linux**, with safe
local AI assistance. The cloud agent has been retired and must not return through
fallback settings, legacy credentials, a provider picker, or optional dependencies.

- Keep literal shell execution, navigation, completion, history, project tasks,
  code running, local Dual-Engine v2 intent translation/explanation/error-repair,
  approval, cancellation, and diagnostics.
- AI suggests supported actions; it does not own unrestricted execution.
- No hosted AI providers, automatic cloud fallback, cloud agents, swarms, or
  simulated teammates in the supported product.
- The local AI stack combines a **Tier-1 `BGE-Small INT8 ONNX` retriever**
  (`314` cross-ecosystem actions) with an optional, lazy on-device **Tier-2
  `Qwen2.5-Coder-0.5B Q4_K_M` generative SLM** (`llama.cpp` + `0 ms` hot-swap
  `r=8` Fixer and Explainer LoRAs). Tier-2 is strictly bounded by GBNF grammar,
  Argument/Number Fidelity checking, cross-OS validation, 4-Layer Safety
  assessment, and forced user review for single edits and `2–4` step plans —
  not unrestricted autonomous execution or general chat.
- An external **Ollama** daemon is not part of this native-model-only supported
  product; its legacy integration remains retired from default installation and
  advertised capabilities.
- Local-first does not mean blocking user-requested Git, package-manager,
  download, or SSH traffic. Separate explicit developer network operations from
  AI inference and automatic background network probes.
- Keep safety, secret redaction, and execution policy when removing editions and
  agents. They protect ordinary developer workflows too.

## Scope discipline

Cloud removal is authorized. Do not delete unrelated user data, stored credentials,
repositories, model files, or generated releases as a side effect. Retired config
must migrate with a clear message and backup, never silently select a remote backend.
Compatibility tombstones may explain a removed command, but must not construct its
old implementation or advertise it in help/completion.

Default distribution excludes cyber reconnaissance/payload/staging/listener features,
scraping/harvesting suites, fleet management, and autonomous-agent orchestration.
Remove these from boot paths, help, installers and default dependencies first;
delete code only after dependency/call-site verification. Web, MCP, IDE, remote and
plugin adapters are not release-critical and stay outside the core until tested
against the same command/session contract.

This is the intended product contract, **not a claim that the current working tree
already complies**. See [the production plan](PRODUCTION_PLAN_2026_11_10.md) for the
verified gaps, removal order and release gates.

## Implementation checkpoints

The [cloud retirement audit](LOCAL_ONLY_RETIREMENT_AUDIT_2026_11_10.md) records the
first slice. The [feature retirement audit](FEATURE_RETIREMENT_AUDIT_2026_11_10.md)
records subsequent scraping/harvesting/RAG retirement. These checkpoints do not
certify that every out-of-scope capability has already been removed.

Latest cleanup checkpoint: [cyber retirement and shared scope](CYBER_RETIREMENT_AUDIT_2026_11_10.md).

Latest core reliability checkpoint: [offline help, diagnostics and startup](OFFLINE_DIAGNOSTICS_AUDIT_2026_11_10.md).

Latest removal checkpoint: [legacy extension and voice retirement](EXTENSION_RETIREMENT_AUDIT_2026_11_10.md).

Latest cleanup: [auxiliary HTTP API retirement](AUXILIARY_API_RETIREMENT_AUDIT_2026_11_10.md).

Latest retained-feature hardening: [local configuration transfer](CONFIG_TRANSFER_AUDIT_2026_11_10.md).

Latest removal checkpoint: [natural-language scheduler retirement](SCHEDULER_RETIREMENT_AUDIT_2026_11_10.md).
NeuroShell no longer generates or installs scheduled tasks from conversational
requests. Explicit `crontab`, `schtasks`, `systemctl`, and project scripts remain
subject to the normal execution/approval policy. Existing OS tasks are untouched.
