# NeuroShell documentation

**Powered by ASWorks.** The current product direction is a local-first Windows/Linux developer terminal (`v5.18.0` development candidate) powered by Dual-Engine v2 on-device AI (`Tier-1 BGE-Small INT8 ONNX` + lazy `Tier-2 Qwen2.5-Coder-0.5B Q4_K_M SFT+DPO` with `0 ms` hot-swap `r=8` Multi-LoRAs). Start with the living manuals and current status documents, not historical release claims.

> **Public launch: NO-GO.** Documentation and build scripts describe development
> candidates. No document here establishes marketplace approval, model licensing
> clearance, code signing, or complete installed-runtime qualification.

## Start here

| Document | Purpose |
| --- | --- |
| [Project overview](../README.md) | Product scope, Dual-Engine v2 overview, build commands, and verified candidate metrics |
| [Product direction](PRODUCT_DIRECTION.md) | Supported local-first Dual-Engine v2 scope and explicitly retired capabilities |
| [Launch assessment](GLOBAL_LAUNCH_READINESS_2026_11_11.md) | Release blockers, qualification evidence, and acceptance gates |
| [Production roadmap](PRODUCTION_PLAN_2026_11_10.md) | Remaining implementation, qualification, and release gates |
| [Operations and validation](PRODUCTION.md) | Runtime paths, offline diagnostics, training/evaluation workflow, and release tools |
| [Windows distribution](WINDOWS_SELF_CONTAINED_BUNDLE.md) | Bundled offline Windows app/model strategy, branding, and submission checklist |
| [Security policy](../SECURITY.md) | Reporting vulnerabilities, local-first boundaries, and security limitations |

## User and developer documentation

- [User guide](USER_GUIDE.md) — plain-English workflows across all 5 ecosystems, provenance badges, interactive `[y]/[e]/[x]/[n]` review, Personal Semantic Cache, Safe Multi-Step Planner, Smart Error Shield, Blast-Radius Preview, and Universal Undo
- [Command reference](COMMAND_REFERENCE.md) — 314-action categories, slash commands, hotkeys, CLI flags, JSON-RPC 2.0 IPC methods, environment variables, and retired directives
- [Full feature catalog](FULL_FEATURE_CATALOG.md) — module-by-module inventory of implemented `v5.18.0` capabilities and retired subsystems
- [Architecture and safety deep dive](ARCHITECTURE_AND_SAFETY.md) — 3-tier translation pipeline, `r=8` `0 ms` Multi-LoRA hot-swap, 4-Layer Safety Shield, Viewport DLP, and Win32 Job Objects
- [Configuration and troubleshooting guide](CONFIGURATION_AND_TROUBLESHOOTING.md) — `config.toml` schema, named profiles, secret encryption, diagnostics, and FAQ
- [Model provenance and digests](MODEL_PROVENANCE.md) & [artifact inventory](MODEL_PROVENANCE.artifacts.json) — exact lineage, byte sizes, and SHA-256 digests for `models/native_ai/`

## Adapters, supply chain, and security

- [MCP server mode](MCP_SERVER.md) and [AI agent integration](AI_AGENT_INTEGRATION.md) — local stdio JSON-RPC integration for AI coding clients
- [WASM plugin runtime](PLUGINS.md) and [execution-scope audit](EXECUTION_SCOPE_AUDIT_2026_10_29.md) — capability-scoped WASI runtime and shared policy bounds
- [Threat model](THREAT_MODEL.md), [supply chain](SUPPLY_CHAIN.md), [update security](UPDATE_SECURITY.md), and [incident playbook](INCIDENT_PLAYBOOK.md) — security designs (not independent release certification)
- [Engineering roadmap](ENGINEERING_ROADMAP.md) — shipped Phases 1–11 and remaining v5.19+ work

## Latest qualification checkpoints

- [Supported-runtime qualification](PRODUCTION_QUALIFICATION_CHECKPOINT_2026_11_11.md)
- [Execution audit](LAUNCH_EXECUTION_AUDIT_2026_11_11.md)
- [Installer audit](LAUNCH_INSTALLER_AUDIT_2026_11_11.md)
- [Native IPC and PTY audit](LAUNCH_NATIVE_IPC_AUDIT_2026_11_11.md)

A test result applies only to the revision, platform, artifact, and scope actually recorded. A complete evidence inventory is not automatic launch authorization.

## Retirement and migration records

- [Hosted inference and cloud integrations](LOCAL_ONLY_RETIREMENT_AUDIT_2026_11_10.md)
- [Unrelated feature retirement](FEATURE_RETIREMENT_AUDIT_2026_11_10.md)
- [Cyber automation retirement](CYBER_RETIREMENT_AUDIT_2026_11_10.md)
- [Browser terminal retirement](WEB_ADAPTER_RETIREMENT_AUDIT_2026_11_10.md)
- [In-process Python plugin retirement](PYTHON_PLUGIN_RETIREMENT_AUDIT_2026_11_10.md)
- [Scheduler retirement](SCHEDULER_RETIREMENT_AUDIT_2026_11_10.md)
- [MCP transport hardening](MCP_TRANSPORT_AUDIT_2026_11_10.md)

## Historical material

Dated audit checkpoints, session-resumption reports, and historical entries in the [change log](../CHANGELOG.md) preserve earlier designs and point-in-time evidence. Their older feature lists and performance numbers may be superseded; prefer the living guides above, [product direction](PRODUCT_DIRECTION.md), and the [launch assessment](GLOBAL_LAUNCH_READINESS_2026_11_11.md) whenever records disagree.
