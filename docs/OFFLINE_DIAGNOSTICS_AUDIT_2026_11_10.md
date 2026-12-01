# Offline diagnostics and startup audit — 10 November 2026

## Bounded implementation

Continues NS-004 in the [production plan](PRODUCTION_PLAN_2026_11_10.md), not a
restart of the retirement audit. Cloud, scraping, cyber and agent retirement stay
in force. No optional features were restored to satisfy historical tests.

- Native help (`help`, `/help`, `/`, `/?`) and bare `run`/`/run` usage now dispatch
  before the session RPC. These are an exact read-only allowlist, not an execution
  bypass. Arguments cannot promote `run <file>` into this offline path.
- Added native `--help`/`-h`, `--status`, `--doctor` and informational `--slash`
  paths that do not launch Python or the daemon. Exit/quit were already local.
- `/status`, `/doctor` and `/health` use one status RPC with a 750 ms transport
  deadline, instead of synchronous startup/settings/session waits. Malformed or
  unavailable responses produce a clear degraded diagnostic; CLI exits 1.
- Status validates response id, version, shape and state. Displayed details use
  DLP masking. Configured model and daemon readiness are explicitly **not** a
  successful inference claim; diagnostics never load or warm a model.
- Interactive construction no longer waits for settings/session/daemon readiness.
  Service probing/spawning is asynchronous. Prompt shows `[POLICY PENDING]`
  until live session policy is read. Failed reads clear the known-policy marker.
- Session reads use a 1-second transport deadline; mutations retain the existing
  longer deadline. Every executing command/navigation path still requires live
  shared policy, and existing execution-time scope/approval checks remain.
  Offline help does not change history, configuration, scope, or planning state.

## Evidence

Artifacts: `build/offline_diagnostics_2026_11_10/` (ignored local build evidence).

- Final Windows native build and CTest: **4/4 passed** (`native_windows_final3.log`).
- Final Linux native build and CTest: **4/4 passed** (`native_linux_final2.log`).
- Windows full suite: **2,196 passed, 33 skipped**, 319.32 s (`full_windows.log`).
  This collection predates final CLI-help, status-detail and session-read deadline
  refinements. Final Windows scope/authority/native/offline regressions:
  **189 passed** (`focused_windows_final.log`).
- Final offline integration: **23 passed on each platform**, including actual
  absent/stalled/loading/malformed endpoints, DLP details, no-RPC help, preserved
  CLI options/version, and the stalled 1-second session deadline.
- Initial Linux full run: 2,194 passed, 17 skipped, 5 failures in the new test
  fixture (Unix endpoint was a string instead of `Path`). Corrected the fixture;
  all 23 offline cases then passed. Final full rerun recorded below.
- Offline execution still fails closed. Help cannot alter scope/planning/settings.
  New test lint and touched-file whitespace checks pass. Existing compiler warnings
  remain; no global warning-free claim.
- 15 fresh Windows processes per offline path, measured during wider testing:
  help p50 46 ms, bare slash 31 ms, runner usage 32 ms, unavailable status 32 ms;
  observed p95 47 ms each. Includes process startup; not a fleet benchmark or
  inference-latency measurement. Stalled status is separately bounded by tests.

## Release boundary and next work

No production certification, installer publication, commit or push. Historical
packages remain stale. No databases, dependencies or unrelated work were removed.
Native warning cleanup, interactive focus/resize/cancel verification, persistent
shell semantics, cancellation/output resource limits, optional feature pruning,
and clean installation/upgrade certification remain open. Status intentionally
does not diagnose or certify the embedding model itself.

## Final Linux and installed-workspace evidence

Final Linux full run: **2,202 passed, 17 skipped**, 190.33 s
(`full_linux_final.log`). Source/executable hashes were recorded and unchanged
through final validation. No full-suite failures remain in this checkpoint.

Replaced the workspace `NeuroShell.exe` with the verified Windows build; SHA-256
`4b246d5cd7e20f0d4ff76a0cedc169b7264762c8ae8e71d5db22ba9ad1103a0c`.
Rollback copy: `build/offline_diagnostics_2026_11_10/NeuroShell.before-offline-diagnostics.exe`.
The old app had already exited; stopped only the identified daemon Python pair.
Started a new Windows Terminal app: native PID 21468, launcher 19340, worker 19076.
Private IPC and the installed CLI both report ready; live CLI help/slash/runner
usage work. Plain local intent resolves to `Get-Location` in 16 ms without executing
it. Retired agent/scraping/listener routes remain unavailable. An out-of-scope
check remains denied; shared session/settings and the legacy database hashes are
unchanged (`runtime_after.json`, `processes_after.json`, `hashes_after.json`).

This verifies the workspace executable and daemon, **not** a freshly installed
package or visual terminal interaction. No CUA/visible UI acceptance was performed.

