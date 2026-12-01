# Codebase, session-state, and package-operation audit — 29 October 2026

This continuation builds on the verified settings checkpoint. It does not
certify that every feature is production ready. Existing uncommitted work and
the operator's running daemon were preserved. No software was installed or
uninstalled by the package-operation tests.

## Review coverage

The working-tree inventory contains 473 files, including 301 Python files and
89,506 lines across Python/C++/TypeScript/JavaScript source at the inventory
checkpoint. Model data, prior audit output, and other text are not counted as
source-code lines. Temporary coverage subprocess files are excluded from this
inventory, not from coverage measurement.

All inventoried Python files parsed successfully. An AST scan found no accidental
duplicate module/class definitions: the one repeated symbol is HistoryStore's
intentional property getter/setter. The inventory is not a claim of complete
semantic review of every file. Targeted review covered session ownership,
scope validation, native IPC and execution, package operations, the alternate
terminal, and selected release scripts. See `file_inventory_final.json` and
`inventory_summary_final.json` under `build/codebase_audit_2026_10_29/`.

## Changes

### One edition and scope state per Python daemon

`core/session_state.py` owns the edition/scope protocol used by Python commands
and the native host. Native `/mode`, `/edition`, and `/scope` now use Python's
handlers. The native status display and execution preflight refresh shared
state instead of relying on independent private-network defaults or a second
IPv4 parser. Mode aliases remain supported.

Scope updates validate the entire request before publication, publish copies
under a reentrant lock, and support optimistic revision checks. Returned
snapshots cannot mutate the live scope. Invalid requests preserve existing
authorization. IPv4/IPv6 addresses, whole CIDRs, URL hosts, IDNA domains,
explicit wildcard domains, and single-label hostnames use shared normalization.
Bare domains authorize only themselves; subdomains require `*.example.test`.
Explicit `localhost` remains usable after replacing the default scope.

- `/scope add TARGET...` adds authorization.
- `/scope set TARGET...` replaces the entire target list, including defaults.
- `/scope remove TARGET...` removes explicitly listed entries atomically.
- `/scope clear` revokes every target.
- `/scope reset` restores loopback defaults. The legacy Python `clear_scope()`
  API retains its historical reset behavior.

Scope and edition last for the daemon lifetime; they are not persisted as
authorization for future sessions. Relaxed enforcement is rejected explicitly.
The existing programmatic disable API remains visible in snapshots and status.

New native diagnostics, which do not execute the supplied command:

```text
NeuroShell.exe --session
NeuroShell.exe --session cyber
NeuroShell.exe --check-scope "nmap 192.0.2.8"
```

Scope-check exit statuses are 0 for allowed, 3 for denied, and 1 for service
failure. Native `--slash` returns 2 for rejected/unknown commands.

### Package execution and selection

The downloader passes validated package IDs as literal arguments. Windows uses
exact package matching. Linux repository refresh and installation are separate
steps; a failed refresh prevents installation. Shell metacharacters, option
injection, local paths, and unresolved multiword package identifiers are rejected.

The uninstaller no longer guesses a winget command for undiscovered applications
or silently selects the first ambiguous result. Exact names/IDs are preferred;
same-name entries with different IDs remain visible. Application suffixes are
preserved as part of the name. `confirm=True` now actually requires confirmation,
including when silent mode is selected; absent input cancels. CLI `--yes` is an
explicit way to confirm removal of the uniquely resolved application.

Manager commands use literal argument lists. Windows registry commands use
`shell=False` with an explicitly selected executable, preserving quoted paths
and rejecting ambiguous paths and shell wrappers. Normal and quiet registry
commands are separate; MSI maintenance `/I` is converted to removal `/X`.
Launch failures and nonzero exit codes remain failures. Unsupported uninstallers
direct the user to operating-system application settings.

Local interface discovery uses `ip -j` with a literal interface argument and
parses the address locally. Its fallback socket closes even after route errors.

### Removed duplicate terminal implementation

The experimental `ui/standalone_terminal.py` Tk implementation had no internal
callers or registered application entry point. It ran translated commands outside
the shared policy, constructed independent settings/clients, and reported unknown
slash commands as executed. Its implementation is retired. The old module path
now launches the supported console, preserving direct invocations without
maintaining another execution frontend. This does not remove the native C++ host
or the authenticated web terminal.

## Boundaries and remaining production gates

The command-line scope checker is a conservative preflight, not a network sandbox
or complete parser for every shell/tool. It rejects several computed, ranged,
file-supplied, and mixed target forms, but arbitrary scripts, wrappers, DNS changes,
redirects, and all tool-specific option grammars are not proven contained. Some
ambiguous operands are rejected. Whole-CIDR authorization is checked, but there
is no execution-time network isolation or lock tying a check to later execution.

Ordinary native interactive external execution now requires the policy daemon
even in standard edition, so shared edition changes are observed before running.
A missing/old daemon blocks that path. Explicit batch execution, direct Python
feature modules, MCP, and web execution are separate entry points; this change
does not establish daemon-wide scope enforcement across all of them. Existing
running daemons must restart to load the new modules. The operator daemon was
not terminated during validation.

Four `shell=True` sites remain from the nine initially inventoried. They were
classified rather than blindly removed: the WSL bridge intentionally executes
shell bodies; GitHub CLI installation uses platform-generated commands; an
uncalled `run_local_command` helper remains; and the legacy graphical packaging
script uses a fixed compiler command. That packaging script can continue after
native compilation fails and package a stale host. Its packaging flow needs
replacement/consolidation with the current release tooling before release use.
It was not executed during this audit.

The requested above-98% branch-plus-statement coverage remains open. Coverage
sources, exclusions, branch collection, and the 60% CI threshold are unchanged.
Further gates include real provider credentials/availability, independent intent
evaluation, macOS and distribution installers, browser/interactive terminal
behavior under load, and elimination of existing typing debt. Mocked installer
tests do not prove real package-manager behavior on every platform.

## Verification

Evidence is recorded under `build/codebase_audit_2026_10_29/`:

| Validation | Result | Artifact |
|---|---|---|
| Windows full suite | 1,814 passed / 31 skipped | `pytest_windows_final.txt` |
| Linux full suite | 1,815 passed / 16 skipped | `pytest_linux_final.txt` |
| Windows final affected suites | 269 passed / 1 skipped | `pytest_windows_release_affected.txt` |
| Linux final affected suites | 260 passed / 10 skipped | `pytest_linux_release_affected.txt` |
| Windows and Linux native builds | Passed | `build_windows_final.txt`, `build_linux.txt` |
| Native suites | 4/4 on each platform | `ctest_windows.txt`, `ctest_linux.txt` |
| Ruff | Passed | `ruff_final.txt` and final console check |
| Type gate | 105 existing diagnostics / unchanged 112 budget | `types_release.txt` |
| Installed wheel, ONNX, C++ extension, external native features | Passed | `installed_smoke_release.json` |
| Installed external native daemon, settings, edition/scope | Passed | `installed_session.json` |

The last two functional fixes changed only the uninstaller and scope guard after
the full suites started. Both platforms then reran all eight affected suites.
Before collecting final Windows coverage, stale records for those two modules
were discarded with `CoverageData.purge_files`; the affected run appended fresh
records. Coverage for unchanged files was retained. The original full-run data
is backed up as `coverage_before_final_fixes.sqlite`; `coverage_refresh.txt`
identifies the two refreshed files. This is an incremental final measurement,
not a second full-suite run or a sum of duplicate test counts.

Final statement-plus-branch coverage is **63.587980929%**: **22,940 / 36,076**
outcomes. Statement coverage is **66.9281%**, branch coverage **53.7933%**.
Exceeding 98% still requires **12,415 additional covered outcomes** at this
revision. See `coverage_release.json` and `coverage_analysis_release.json`.

The installed wheel is
`wheels_release/neuroshell-5.18.0-cp312-cp312-win_amd64.whl`, SHA256
`b15be54d56cb6618bbef37ce14fd157e9ac73772b9c03da5d0e55e3cf918a591`.
Installed hashes of all nine changed Python runtime files matched the working
tree. Provider switching in the smoke uses fixture model names and does not
claim live cloud-provider validation.

The verified build replaced the root `NeuroShell.exe`, SHA256
`2f849632658e5c0c4cd039c82376ba6deb7d556f7eb645027f02782a4984c71e`.
The prior executable is preserved as `NeuroShell.before-scope.exe` in the audit
artifact directory, SHA256
`aaea75a59ec6c77b4927e88a012c9424374d8454ded588a029f9cb6a044189a1`.
The running operator daemon was preserved and must restart to load new modules.

Next work should prioritize consolidating execution entry-point scope policy,
replacing stale graphical packaging, meaningful coverage of remaining outcomes,
and real platform/provider/interactive validation. Avoid treating the inventory,
passing tests, or recipe retrieval as proof that every feature is correct.
