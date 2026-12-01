# Browser terminal retirement — 10 November 2026

## Scope and findings

Continues the [November production plan](PRODUCTION_PLAN_2026_11_10.md) after
[scheduler retirement](SCHEDULER_RETIREMENT_AUDIT_2026_11_10.md). The approved product
is a reliable local-first Windows/Linux developer terminal, not a browser dashboard
or hosted agent. No new service or replacement agent is introduced.

The previous `server.py` initialized configuration, model client, executor, context,
history, translator, event subscriptions and worker infrastructure at import time.
It exposed dashboard/settings/safety routes and a second terminal execution loop
through WebSockets. Authentication, origin checks, bounded workers and approval
contracts already existed; this audit does **not** claim the authenticated server
was an unauthenticated remote exploit. Its duplicate lifecycle/execution surface
and mandatory release inclusion were unnecessary for the agreed product.

The standard release assembly, installer and Docker image requested `[native,server]`,
which installed FastAPI/Uvicorn even though browser support was deferred. Generated
browser assets remained package data. Old build/lib output can outlive source
removal, so dependency edits alone do not prove a package is retired.

## Implemented

- Replaced the browser runtime with a dependency-free inert `server.py` compatibility
  endpoint. Every HTTP path/method returns 410 without reading a body or credentials;
  WebSockets close with 1008 without accepting commands. ASGI lifespan handles only
  startup/shutdown acknowledgements. Direct script startup returns 2 and never binds.
- No HTTP framework, model, shell, configuration/history service, event subscriber,
  worker pool or telemetry is imported or started by this module. A separately
  launched ASGI host could serve the tombstone; it is not a NeuroShell listener.
- Removed the three owned browser assets and package-data entry. Source/assets were
  backed up under `build/web_adapter_retirement_2026_11_10/` before removal.
- The `server` extra is an empty migration alias, not an active feature. Removed
  FastAPI/Uvicorn from full/native release resolution and CI requirements. HTTPX
  remains in the optional full set because a separate MCP client imports it.
- Release assembly, installation and Docker now select `[native]`. Installed smoke
  checks expect browser assets absent rather than silently accepting historical UI.
- Bundle staging and install verification reject former web distributions, stale
  `ui/web/` payloads, duplicate wheel entries, missing/oversized metadata and any
  `server.py` other than the bounded inert release contract. Endpoint hashing
  normalizes CRLF/LF for Windows checkout compatibility; bundle hashes stay exact.
  Source removal cannot silently revive an old dashboard from a cached wheel.
- Removed test helpers tied to the deleted web implementation, replacing active-route
  assertions with negative HTTP/WebSocket/import/startup/package contracts. Shared
  safety checks, IPC/MCP live-scope and one-use approval tests remain intact.
- Kept literal developer commands such as `uvicorn app:app`, `python server.py`,
  `npm run dev`, Git, SSH and project scripts. No blanket web-program ban, dependency
  uninstall in the user's environment, credential deletion or config rewrite.

## Remaining adapter inventory — bounded source review, not qualification

| Surface | Current decision/evidence | Next gate |
|---|---|---|
| Browser dashboard/terminal | Retired in this slice | Fresh platform bundles must pass retirement inspection |
| Local private IPC | Retained terminal authority | Continue failure/restart/session/scope gates |
| MCP stdio server | Separate explicit entry point; existing policy, one-use approval IDs, DLP and live scope tests retained | Decide minimal supported tool set; align schema/docs, read-only behavior, absence/restart/failure contracts |
| IDE/LSP client | Deferred support; project language-server subprocess integration remains | Bound lifecycle and project trust; confirm what ships vs what is advertised |
| WASM/Python plugins | Deferred qualification; optional runtime and manifests remain | Audit install/entry routes, authority/capability boundaries and dependency inclusion |

For example, MCP documentation still describes `confirm: true` alone even though
its implementation consumes approval IDs bound to a command plan. That is a next
review item, not a reason to restore browser functionality. MCP/IDE/plugin removal
or production qualification is **not** claimed in this slice.

## Validation

Evidence: `build/web_adapter_retirement_2026_11_10/`.

- Windows full: **2,436 passed / 34 skipped**; Linux/WSL full: **2,439 passed / 17 skipped**.
  These runs predate only the final LF-normalized endpoint hash guard. Final
  packaging/adapter groups cover that change: **112 passed / 1 skipped** Windows,
  **113 passed** Linux. Native CTest: **4/4** on each platform, unchanged binaries.
- Ruff passes. Eleven strict type files pass; legacy debt **94** remains under the
  unchanged **112** budget, not a claim of a type-clean repository.
- **53** browser-negative contracts and **9** additional packaging guard cases.
- Fresh Windows wheel built from an isolated source snapshot. Final wheel SHA-256:
  `4fae1f2b452707b8373caaf5a479640a0d532a24d500a408b6b047c472f04237`.
  Relevant endpoint/installer sources match; browser assets are absent; the new
  wheel validator passes. Installed only into an isolated no-dependency environment:
  no FastAPI/Uvicorn/Starlette/httpx, no runtime services or user state loaded;
  HTTP 410 and WebSocket refusal pass. This is not native-model certification.
- App re-opened: PID **19176**; daemon launcher **21692**, worker **17636**. Native
  executable unchanged and matches the prior tested build. Live local IPC is ready;
  deterministic current-directory translation and retired routes still behave;
  out-of-scope validation remains denied without executing a target command.
- Session, scope, settings, operator configuration hashes/absence markers and legacy
  database hashes match pre-restart baselines. No user tasks or configuration changed.

The first Terminal launch did not remain present; a second launch was verified via
process inventory and CLI status. Cause not established. No visual UI or interactive
acceptance was performed. `runtime_after.json`, `processes_after.json`,
`installed_probe_final.log`, and `validation_summary.json` record bounded evidence.

## Release limitations

This does not certify fresh native-model inference, no-egress operation, a complete
installer upgrade/uninstall, Docker execution, standalone Linux, visual terminal
behavior or crash/soak recovery. A fresh native dependency dry-run still resolves
`huggingface_hub` and network-capable transitive libraries via tokenizers. Their
presence is not proof of runtime traffic; offline/egress qualification remains open.
No package was published or installed over the user's working runtime.
