# Python authority and execution continuation — 29 October 2026

This checkpoint completes the interrupted Python authority changes and validates
them in rebuilt Windows/Linux distributions. Existing uncommitted work and the
operator's running daemon were preserved. It does not certify every feature,
network containment, or arbitrary English accuracy.

## Findings and changes

- A second Python console previously retained independent edition/scope state.
  `RemoteSessionState` now attaches it to the existing daemon. Listener startup
  explicitly reports ownership; only the successful owner registers an in-process
  authority. Failed listeners are stopped without replacing the live authority.
  Reads refresh console state; failed mutations are not replayed or replaced with
  local grants. Optimistic revision checks reject stale updates.
- Planning previously changed presentation without consistently preventing work.
  The shared session now includes a required boolean `planning`. `/plan start`
  and `/plan finish` update that authority; command, URL, opaque-operation and
  local-write checks reject new work while planning. Native interactive dispatch
  refreshes the session, and batch/feature execution uses the same policy. Python
  input previews avoid convenience-handler execution. Deletion checks local-write
  permission before mutation, while its dry run remains available.
- Teammate and task-queue implementations previously fabricated completion after
  delays or temporary worktree activity. Their compatibility APIs now explicitly
  report execution unavailable. Unused coordinator, task-manager, session-memory,
  hard-coded MCP-client and LSP-client registrations were removed from startup.
  Retained coordinator routing no longer substitutes Git status for arbitrary
  requests or claims an unavailable translator fallback.
- Swarm previously performed trial execution and applied work before confirmation.
  It now returns a proposal after planning and static review. Empty/malformed
  output, unresolved constraints, and reviews other than exact `SAFE` are rejected.
  It never runs a trial, creates a worktree, or merges changes. Actual execution
  still requires the caller's normal confirmation, safety and scope checks.
- Direct foreground/background shell execution, opaque Git operations, GitHub CLI
  calls/installation, remote execution, and rendered recon commands now check live
  authority. GitHub API requests use the scoped network wrapper. `GitTool` uses
  its injected repository and requires explicit confirmation for clone, commit,
  push and pull. Additional recon target flags are checked in the final command.
- Background commands now receive normal preprocessing. Multiline CMD commands
  use temporary scripts retained until the child exits; failed launches clean up
  pending scripts and return failures rather than leaking exceptions/resources.

The session protocol number remains 1, but `planning` is now mandatory in both
Python and C++ clients. **Restart an existing daemon after upgrading**; old
responses are rejected. Edition, targets and planning are temporary session state.
Review edition and scope after restart. Commands already running are not stopped
by entering planning. See [operation instructions](PRODUCTION.md).

## Validation

| Check | Result |
| --- | --- |
| Full Windows Python suite, Python 3.12 | **1,973 passed / 32 skipped** |
| Full Linux source suite, Python 3.13.12 under Kali WSL | **1,974 passed / 17 skipped** |
| New Python authority regressions | **47 cases**, included in both full runs |
| Final pre-handoff affected suites | **279 passed / 1 skipped** |
| Fresh native builds and CTest | **4/4 suites each**, Windows and Linux |
| Ruff | Passed |
| Type gate | **11 files clean; legacy 97 / unchanged 112 budget** |
| Fresh Windows statement + branch coverage | **64.918472313%**, 23,729 / 36,552 outcomes |
| Offline Python 3.12 installation and repeat installation | Passed on both platforms |
| Installed ONNX, tokenizer and C++ extension | Loaded from the isolated installed runtime on both platforms |
| Fully initialized secondary Python console | Attached to the existing private daemon on both platforms |
| Shared edition/planning through secondary console and native slash commands | Passed on both platforms |
| Planning refuses native batch, program execution and deletion; finish restores execution | Passed on both platforms |
| Installed swarm proposal does not execute marker command | Passed with a deterministic fixture LLM |
| Native features, literal arguments/exit codes and MCP scope refusal | Passed against private daemons on both platforms |
| MSI compilation and read-only inventory inspection | **54 expected files match**; MSI not installed |
| ZIP contents and hashes | **54 files each**, matching the installed-smoke input inventories |
| Wheel/source comparison | **211 Python modules match byte for byte in each wheel** |

Installed checks copied bundles outside the source checkout, installed dependencies
offline, and used unique IPC endpoints. Cleanup targeted only Python processes
carrying each test's endpoint. The secondary-console check constructs the actual
`NeuroShell`, waits for module initialization, and uses `process_input`; it does
not simulate an entire terminal REPL. Swarm uses deterministic generated responses
to establish absence of execution, not live-provider review quality.

The first installed-smoke attempt incorrectly parsed the human-readable native
`--session` output as JSON. The harness was corrected to read structured state
through the session API, then both full installed smokes passed. Archive checking
also accounts for the archiver normalizing manifest CRLF to LF: inventories and
every file digest match. Neither harness correction required product changes.

Coverage source selection, exclusions, branch collection and the **60% CI gate**
remain unchanged. The user's **above-98% target remains open**, requiring 12,092
additional covered outcomes at this revision. Coverage does not measure intent
accuracy. This fresh run replaces previous coverage measurements for these sources.

Evidence is under `build/python_authority_2026_10_29/`: full test/build logs,
`coverage.json`, `coverage_analysis.json`, lint/type results, both installed-smoke
reports, source/wheel comparisons, MSI/ZIP inventory checks and executable hashes.
Earlier `execution_scope_2026_10_29` artifacts are historical.

## Current local artifacts

Unsigned local distributions are in
`build/python_authority_2026_10_29/validated_release/`; nothing was published.
MSI compilation and file inventory checks do not establish installation, bootstrap
or upgrade behavior on a clean Windows machine.

| Artifact | SHA-256 |
| --- | --- |
| `neuroshell-windows-x64.zip` | `46564a130d43df21b310f550ef4b0562f784af09fb3492c754f72a94e93af360` |
| `neuroshell-linux-x64.zip` | `972099bbca9edeccf42734e375b4f89e577b9d6b09abda88d973de68350dfef7` |
| `NeuroShell-windows-user-5.18.0.msi` | `c50451768fc582251f6a9f578748b0d07054328ee8d87a4b92df8a26fa4bf16c` |

The root `NeuroShell.exe` was replaced with the built/tested host, hash
`e8b61a8f350a59f3ef8f25510e85aa24562534d80624a91f5e72906e31d196a6`.
The old executable is preserved as
`build/python_authority_2026_10_29/NeuroShell.before-python-authority.exe`, hash
`419b034947a49c24a014d48b02592fc0b7d262a73f3cb8965e9986d281f3f055`.
The running operator daemon was not restarted or terminated.

## Remaining work

1. Review remaining native startup/background and specialized API paths. Inspection
   still finds `CheckForUpdatesAsync` launching a release lookup outside shared
   scope; it was not exercised or repaired in this checkpoint. Git's apparent
   read operations can invoke configured helpers such as fsmonitor/textconv and
   need a stricter boundary. Shared plan management also needs consistent UX across
   Python input and direct slash dispatch. None of these is network containment.
2. Exercise actual native interactive terminals, concurrent client state changes,
   sustained load, cancellation and cleanup. Current CTest PTY coverage and batch
   checks do not establish all interactive application paths.
3. Increase meaningful statement/branch coverage, especially orchestration,
   executor, IPC, GitHub/Git and error paths. Keep the source set and quality gates
   unchanged. Avoid tests that merely reproduce implementation details.
4. Independently evaluate intent interpretation and constraint preservation.
   Catalog/curated diagnostics and 80-recipe retrieval do not establish arbitrary
   English comprehension. Live providers and GPU training/export need validation.
5. Validate actual MSI installation/bootstrap/upgrade, macOS and Docker runtime,
   signing/publishing, and complete runtime-bundle updates. No release was
   published and no production certification is implied.

Scope remains an application preflight. Scripts, configuration, plugins, DNS and
proxies can hide activity; checking and starting work are not atomic. No semantic
review of every repository file or guarantee that every feature works is claimed.
