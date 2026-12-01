# Auxiliary HTTP API retirement — 10 November 2026

**Later checkpoint:** [the browser terminal is also retired](WEB_ADAPTER_RETIREMENT_AUDIT_2026_11_10.md).
References below to its retained status describe this earlier checkpoint.

## Scope and verified findings

Continues M1 and NS-007 of the [production plan](PRODUCTION_PLAN_2026_11_10.md)
after [legacy extension retirement](EXTENSION_RETIREMENT_AUDIT_2026_11_10.md).

`extensions.platform_features.NeuroShellAPI` was a duplicate `HTTPServer` with
no authentication, request-size bound, lifecycle stop/join, or shared request-context
contract. It accepted a caller-provided bind address, directly called the translator,
reported a hard-coded old version, and swallowed start errors behind a boolean.
The main application constructed it and exposed `api start` / `start api`.
These are source findings, not claims of a demonstrated remote compromise.

## Changes

- Removed the HTTP listener/handler and background-thread implementation. The old
  class is an explicit throwing tombstone; even deserialized/injected instances
  cannot start a server or call a translator. Its old curl usage hint is gone.
- Removed startup construction, package-level public export, and legacy start
  handler. No dependencies or operator config were uninstalled/deleted.
- Exact auxiliary aliases are rejected in Python input, slash and translation
  paths before models, context lookup or injected services. Native interactive
  dispatch and `--slash` reject them before IPC and never spawn Python.
- Matching is intentionally limited to `/api` and owned two-word actions:
  `api start|stop|status|restart` / `start|stop|restart api` (case/whitespace tolerant).
  `/api-key`, API filenames, `/api/v1`, curl, uvicorn and npm project scripts are
  not retired by this predicate. Normal shell commands and explicit downloads stay.
- Shared scope/planning/approval controls remain; a no-action migration message
  is not an execution bypass. Web/MCP adapters and their auth are not changed here.

## Evidence and runtime

Local evidence directory: `build/aux_api_retirement_2026_11_10/`.

Windows full suite: **2,291 passed, 33 skipped**, 229.51 s (`full_windows.log`).
Native suites: **4/4 Windows and 4/4 Linux**. Linux full regression follows below.
66 new tests cover injected services, socket/thread traps, public exports,
Python input/slash/translation, literal non-matches and real offline CLI routes.
Initial focused suite: 104 passed. Native dispatch has real offline regression
coverage and alias/non-alias parity on Windows/Linux. Full runs recorded below.
Ruff and strict type checks pass; existing type debt remains 95 (budget 112).

Validated source hashes and a pre-update executable rollback copy are retained.
Installation/restart is not inferred from a source build; runtime evidence follows
only once the validated executable is running.

## Next work and limits

The auxiliary API item is removed, not certified as an optional endpoint.
Config import/export (`MachineSync`), scheduled workflows, optional startup objects,
web/MCP/IDE/plugin/remote distribution boundaries and generative UI remnants remain.
Configuration transfer is file-based, not fleet control; avoid deleting it blindly.
Further unify capability metadata rather than indefinitely duplicating parsers.

Persistent-shell semantics, cancellation/output limits, independent intent quality,
clean installers/upgrades and visual UI qualification remain production gates.
No commit, push, publication, dependency uninstall or user-data deletion.

## Final Linux and installed checkpoint

- Linux full suite: **2,293 passed, 17 skipped**, 152.49 s (`full_linux.log`).
- Windows full suite: **2,291 passed, 33 skipped**, 229.51 s. Both final suites
  used the final runtime sources; no failures remain.
- Native suites: **4/4 each platform**. Targeted retirement regressions: **104 passed**.
- Lint passes. Strict types: 11 source files pass; existing debt 95, budget 112.

Installed the validated Windows executable, SHA-256
`df9a3449d846a7a5f4ed74d142262541f199871fd2d444e8f829729519783c45`.
Rollback: `build/aux_api_retirement_2026_11_10/NeuroShell.before-aux-api-retirement.exe`.
Restarted only identified app/daemon processes. New native PID 20696, launcher
22080, worker 17540. Private IPC and native diagnostics report ready; live `/api`
and `/api start` return retirement. Installed `--slash` aliases exit 2 without
starting a server. No listener on port 9876 (`port_9876_after.json`).

Session/settings and legacy database hashes are unchanged; explicit out-of-scope
checking remains denied. Local `show current directory` resolves to `Get-Location`
in 15 ms without executing it. Voice/agent/cyber/scraping retirement remains intact.
See `runtime_after.json`, `installed_native_retirement.json`, `hashes_after.json`.

This verifies the workspace executable and daemon, not a fresh installer, all optional
adapters, or visible UI interaction. No CUA/visual acceptance or production
certification is claimed.
