# Cyber automation retirement audit — 10 November 2026

## Outcome and safety boundary

Continues the [production plan](PRODUCTION_PLAN_2026_11_10.md) and prior
[feature retirement](FEATURE_RETIREMENT_AUDIT_2026_11_10.md). This bounded slice
removes NeuroShell cyber automation, not ordinary shell programs.

- Moved scope validation to core/scope_guard.py. The old module re-exports the
  exact same classes. AST comparison verifies behavior is unchanged except its
  module description. Grants, parsing, locks, revisions, command/URL checks and
  fail-closed behavior are retained.
- The legacy session wire value cyber remains a restricted scope profile, not a
  feature edition. Old IPC clients and inherited restrictions must not silently
  become unrestricted. New interactive cyber requests report retirement; scope
  and planning controls remain usable.
- Removed eager cyber imports, graph/recursive-learner startup, scanner, payload,
  webshell, listener, staging, WSL and formatter implementations, Python cyber
  generation, and native scan/fuzz generators. No automatic WSL rewriting.
- Compatibility modules fail explicitly before service/network/file work. Existing
  databases remain untouched. Formatter IPC is pass-through with a retirement
  error, never target ingestion. About 2,727 implementation lines retired,
  excluding the guard moved intact; see source_retirement.json.
- Recursive correction never executes or learns. Local error-fix suggestions
  remain diagnostic only; the user must explicitly submit any proposed command.
- Ordinary Git, SSH, package commands, downloads, explicit shell commands, local
  networking diagnostics, approvals, scope and DLP remain supported.

## Verification

Evidence: build/cyber_retirement_2026_11_10/ (ignored local artifacts).

| Gate | Result | Artifact |
|---|---|---|
| Full Windows | 2,175 passed / 33 skipped | full_windows2.log |
| Full Linux/WSL | 2,177 passed / 17 skipped | full_linux2.log |
| Final focused retirement/native/latency | 92 passed per platform | final_native_python_windows.log, final_native_python_linux.log |
| Final native suites | 4/4 each | native_windows_final5.log, native_linux_final5.log |
| Scope migration | AST unchanged except description; same alias classes | scope_migration.json |
| Ruff / types | Pass; 11 clean files, legacy 95 / unchanged 112 budget | ruff_final.log, types_final.log |

Full suites precede the last native generator/help refinements and two scan tests.
Final native suites and focused tests cover these edits; the final Linux help-only
refinement was followed by CTest. Earlier failing logs preserve retired-test,
concurrent-build and changing-source-introspection failures; they are not the final
result. This milestone has no fresh coverage measurement or installer build.

## Workspace restart

App PID 21560, daemon launcher 19868, worker 18964 at verification. Workspace
executable matches the rebuilt hash in executable_hashes.json; previous binary
backed up. Only identified NeuroShell processes were stopped. This supersedes
prior feature-retirement process IDs. Manual visible-window behavior is unverified.

Live runtime_restart.json confirms native-only readiness; payload, stager,
listener, target/report/toolchain, recursive and cyber-mode requests rejected;
local Get-Location resolution still works. Shared scope display works and an
out-of-scope check is denied without executing it. Session state is unchanged.
Target-graph and learned-pattern database SHA-256 hashes are unchanged.

## Remaining work

Autonomous app-management extensions, optional web/MCP/IDE/plugin surfaces,
remaining generative UI shims and historical package/documentation claims remain.
Next core reliability gates: daemon-independent help/diagnostics, persistent shell
semantics, bounded cancellation/output and clean installation/upgrade evidence.
Historical installers are stale. No production certification is claimed.

No commit, push, publication, dependency uninstall or user database removal.
Inherited work is preserved; ignored backup sources are not runtime routes.
