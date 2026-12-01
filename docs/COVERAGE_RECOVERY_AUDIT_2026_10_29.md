# Coverage, recovery and automatic probes — 29 October 2026

## Recovered cutoff

The exported conversation stops at an old downloader failure. The checkout and
`CONTINUATION_PLAN.md` contain several completed continuations after that point.
The newest completed report was `PYTHON_AUTHORITY_AUDIT_2026_10_29.md` (1,973
Windows passes and 64.918472313% coverage). Later, unreported work under
`build/coverage_priority_2026_10_29/` added five behavioral test modules and
repaired safety/recovery, Git operations, command lifecycle, orchestration and
project context. Its final saved command was the type gate, before full-suite
verification. Existing changes were preserved.

A fresh baseline verified those interrupted repairs: **2,165 passed / 33 skipped
on Windows** and **2,137 / 47 on Linux**. The first Linux run omitted the native
host environment variable, accounting for additional native-feature skips.
The final Linux run below explicitly selects the rebuilt native host.

## Interrupted repairs now verified

- Safety previews retain only supported, nonmutating dry-run forms. Chained or
  redirected commands are not converted into an apparently safe preview.
  Exact whitelists cannot override blocked commands or role policy. Invalid LLM
  safety responses require review. Audit exports validate retained chains and
  optional sidecar hashes, rejecting malformed structures and digest mismatches.
- Undo snapshots use the executor's working directory and enforce per-file and
  total byte limits. Binary restoration uses staged replacement; failed restores
  remain retryable. Link substitutions are refused, and planning cannot consume
  or restore a snapshot.
- Git wrappers report command failures instead of empty success, reject option
  injection through references, stop multi-step discard after a failure, preserve
  local clone destinations, and check live scope even for apparent reads whose
  configuration can launch helpers. Tests use disposable local repositories.
- Explicit empty stdin reaches child EOF; Unicode output stays within the byte
  budget. Invalid command, confidence and role-policy values fail closed. Tests
  exercise real child cancellation, timeout, output retention and job cleanup.
- Failed or denied corrective commands are not learned as successful repairs.
  Direct slash dispatch refreshes shared planning state. Session management stays
  available while planning; status renders the shared scope without requiring a
  console-local scope object. Optional reporting-hook failures preserve the
  actual execution result.
- Project detection reads the correct Rust package section, Go module after
  comments and Python dependency lines. Git porcelain whitespace is preserved;
  bare repositories are not worktrees. Empty tool caches are reusable and missing
  working directories return a usable empty listing.

## Additional findings and fixes in this resumption

Twenty-four additional Python regression cases reproduced **23 failures** before
the fixes; the remaining case establishes valid boolean confirmation behavior.

- `ContextManager` could start Git helpers, Docker endpoints, runtime programs,
  TCP connectivity checks and DNS queries while planning or outside cyber scope.
  These automatic probes now consult live authority, including each Git helper.
  They do not launch when authority is unavailable. Refusal leaves local manifest
  detection usable. These opaque probes are unavailable under active cyber scope.
- Environment context included proxy URLs that can carry passwords. Proxy URLs
  and `DOCKER_HOST` are no longer included in the environment context.
- An extremely large integer confidence raised `OverflowError` rather than
  producing a blocked decision. Range validation now precedes float conversion.
  Safety results must contain a real boolean confirmation flag.
- The native startup release lookup launched network tools without checking
  shared scope. Its worker now owns a separate IPC client and checks permission
  before lookup and again before publishing the cache. It never starts a daemon
  to obtain permission. Native tests exercise live standard/cyber/planning
  transitions against a private authority, without contacting a release server.
  A mutex protects publication, clearing and display of the shared version string.

Scope remains an application preflight, not network containment. Permission checks
and process creation are not atomic; already running operations are not stopped
by entering planning. The native release-check test establishes the permission
boundary, not the behavior of a real remote release endpoint or interactive UI.

## Final verification

| Check | Result |
| --- | --- |
| Windows full Python suite, Python 3.12 | **2,189 passed / 33 skipped**, 466.96 seconds |
| Linux full Python suite, Python 3.13.12 in Kali WSL | **2,191 passed / 17 skipped**, 303.03 seconds |
| Affected context/lifecycle/core/authority/application suites | **192 passed** |
| Fresh native builds and CTest | **4/4 each**, Windows and Linux |
| Ruff | Passed |
| Type gate | **11 files clean; legacy 96 / unchanged 112 budget** |
| Fresh Windows statement + branch coverage | **66.724781389%**, 24,494 / 36,709 outcomes |
| Statement coverage / branch coverage | **69.9330% / 57.3908%** |
| Rebuilt wheel/source comparisons | **211 Python modules** match byte for byte in each platform wheel |
| Offline Python 3.12 install and repeat install | Passed on both platforms, outside the checkout |
| Installed ONNX model, tokenizer and C++ extension | Loaded successfully on both platforms |
| Installed secondary console, shared planning, native features and MCP checks | Passed on both platforms against private daemons |
| ZIP inventory and content hashes | **54 members each**, including the inventory; all 53 payload hashes verified |

Coverage uses the unchanged source selection, exclusions and **60% CI gate**.
The user's **above-98% target remains open**: 11,481 additional covered outcomes
are needed at this revision. This is a fresh full measurement, not an append of
coverage collected against older source. Coverage is not English intent accuracy.

The first Windows wheel attempt used `--no-build-isolation`, but the development
environment lacks `pybind11`. The normal isolated build installed the declared
build dependencies and succeeded. This was a build invocation error and required
no product or dependency change.

Installed checks also verify literal arguments, failure exit codes, native
batch/program/deletion refusal during planning, and restoration after planning.
The swarm check uses a deterministic fixture LLM to establish that proposals do
not execute; it does not measure a live model's review quality. The installed
harnesses are the existing `build/python_authority_2026_10_29/smoke_bundle.py`
and `secondary_console.py`, run against this checkpoint's fresh bundles. Their
cleanup targets only processes associated with the private test endpoints.

Evidence lives in `build/coverage_priority_2026_10_29/`, especially
`windows_final.log`, `linux_final.log`, `coverage_final.json`,
`coverage_final_analysis.json`, `probes_before.log`, `probes_after.log`, native
build/test logs, lint/type logs and wheel integrity reports. Earlier before/after
logs in that directory belong to the interrupted work and remain available.

## Current artifacts and runtime state

Unsigned, local archives are in
`build/coverage_priority_2026_10_29/validated_release/`. Nothing was published.

| Archive | SHA-256 |
| --- | --- |
| `neuroshell-windows-x64.zip` | `6d8e2907a0c4b0cccc0a51d6cd58e1a43c7a5213fff43605e601445620eae3f6` |
| `neuroshell-linux-x64.zip` | `9c466c691dcb78624d9dd60a3c19ebb5a0db9f77e6b2713123dda52b30b96e64` |

`SHA256SUMS` and `archive_validation.json` record the verified archives. The root
`NeuroShell.exe` now matches the tested build, SHA-256
`3aba5dcbc50bbe40c4b7558685024afc904279886ba05dc2fcdce12d54c28c4e`.
The previous executable remains at
`build/coverage_priority_2026_10_29/NeuroShell.before-coverage-recovery.exe`,
SHA-256 `e8b61a8f350a59f3ef8f25510e85aa24562534d80624a91f5e72906e31d196a6`.

The operator daemon was not stopped or restarted. **Restart it to load the Python
changes**, then review edition, scope and planning state as described in
`PRODUCTION.md`. Earlier MSI files were not rebuilt and remain historical.

Follow-up: the user explicitly requested restarting both the app and daemon.
The old daemon was stopped, the updated daemon reports ready, and the app is
running in a dedicated visible console. Session state is standard edition,
planning off, with scope enabled and loopback defaults. Runtime PIDs and restart
time are recorded in `build/coverage_priority_2026_10_29/runtime_restart.json`.
The restart instruction above describes the state at the initial checkpoint;
it has now been completed.

To continue validation from the repository root in PowerShell:

```powershell
.venv/Scripts/python.exe scripts/run_tests.py tests -q --tb=short --cov=. --cov-report=json:build/coverage_priority_2026_10_29/coverage_next.json
.venv/Scripts/python.exe scripts/analyze_coverage.py build/coverage_priority_2026_10_29/coverage_next.json
.venv/Scripts/python.exe -m ruff check .
.venv/Scripts/python.exe scripts/check_types.py
wsl -d kali-linux -- env NEUROSHELL_TEST_HOST=/tmp/neuroshell-native-build-20261028/neuroshell /tmp/neuroshell-validation-clean-20261028/bin/python scripts/run_tests.py tests -q --tb=short
```

The WSL paths are local validation environments, not shipped dependencies. Rebuild
the host before subsequent validation if C++ sources change. Fresh coverage is
required after Python changes; do not append this report's old measurements.

## Remaining work

1. Increase meaningful coverage, led by `main.py`, smart-open orchestration,
   provider transport, IPC, translation and GitHub operations. Preserve the
   measured source set and quality gates. Above 98% is not achieved.
2. Review other specialized and automatic operation boundaries, including the
   legacy Python update checker and status-time WSL detection. The checks added
   here do not establish that every process/network entry point is covered.
3. Exercise actual native interactive terminals, sustained concurrent clients,
   cancellation and cleanup. Unit, PTY and batch checks do not validate all UI
   interactions or a live provider.
4. Independently evaluate intent/constraint accuracy beyond curated/catalog
   diagnostics. Existing 80-recipe ONNX readiness is not evidence that arbitrary
   English requests are understood correctly. GPU training/export remains open.
5. Validate MSI bootstrap/upgrade on clean Windows, macOS and Docker runtime,
   signing/publishing and complete runtime upgrades. Earlier MSI artifacts do not
   include this checkpoint's changes. No release was published.
