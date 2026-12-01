# Shared execution scope continuation — 29 October 2026

This checkpoint continues the release-integrity audit. It closes reproduced scope
gaps across several execution boundaries; it does not certify every feature or
claim network containment. Existing uncommitted work was preserved.

## Findings and changes

- Native batch execution previously ignored daemon scope. It now loads the live
  session, translates against its edition, and checks the rendered command before
  execution. `--cyber` can additionally require cyber scope without mutating or
  downgrading the shared edition. Failure to obtain a decision prevents execution.
- Native pipeline upstream commands and agent steps previously bypassed this
  check. They now apply the impact confirmation gate and live scope check. Native
  GitHub/repository helpers and external application launching reject opaque
  operations when cyber scope is enabled.
- Web previews and their approval submissions now use `assess_execution`, which
  combines existing safety/role policy with live daemon scope. Blocking IPC runs
  in the bounded worker pool, outside the WebSocket event loop.
- MCP execution now checks live scope and uses expiring, single-use approval
  tickets bound to the exact command, directory, and shell. `confirm: true` alone
  cannot execute a confirmation-required command. Submissions recheck current
  safety, role policy, and scope; invalid tickets are audited.
- Python console execution checks scope again after confirmation/dependency
  checks. Only a server that successfully owns its endpoint registers an in-process
  authority. Its worker threads check locally, avoiding recursive IPC deadlocks.
- Downloader and scraper requests use a shared urllib wrapper. Initial URLs and
  each HTTP redirect are checked as structured targets, so a URL's path/query is
  not interpreted as shell syntax. Harvested document downloads and search API
  requests inherit those checks. Authorization is never cached between requests.
- Cyber scope refuses opaque code/compiler, browser, package, uninstall, and Git
  operations whose internal network activity cannot be inspected. Normal standard
  mode remains available. Read/format/help features do not require an authority.
  The code runner now prints failures returned before process launch.
- Removed automatic native/Python Nmap reruns with `-Pn`; ordinary command output
  is retained and another scan requires an explicit request. Removed the empty
  accidental `=50,` artifact. No broad feature deletion was performed.

The new Python IPC client has response-size and time limits, request-ID/schema
validation, cancellation-aware Windows pipe I/O, and bounded retries for pipe
contention before any request is written. A concurrency regression reproduced
both `ERROR_PIPE_BUSY` and transient missing pipe instances. Neither failures nor
old/incompatible services fall back to permissive local settings.

The authority remains temporary. No target grants were persisted to disk. Start
`python -m core.ipc_server` before standalone Python/web/MCP execution, or let the
native host start the service. Review edition and targets after a restart. All
clients must select the same IPC endpoint. Operational instructions and the MCP
approval change are in [PRODUCTION.md](PRODUCTION.md).

## Validation

| Check | Result |
| --- | --- |
| Full Windows Python suite, Python 3.12 | **1,926 passed / 32 skipped** |
| Full Linux source suite, Python 3.13.12 | **1,928 passed / 16 skipped** |
| New shared-scope regressions | **52 cases**, included in both full runs |
| Native build and CTest, Windows / Linux | **4/4 suites each** |
| Ruff | Passed |
| Type gate | **11 files clean; legacy 105 / unchanged 112 budget** |
| Fresh Windows statement + branch coverage | **64.704593388%**, 23,623 / 36,509 outcomes |
| Real Python 3.12 offline installation and repeat installation | Passed on Windows and Linux |
| Installed ONNX/tokenizer/C++ extension | Loaded from the installed runtime on both platforms |
| Installed native batch scope, MCP rejection, feature execution | Passed against private daemons on both platforms |
| MSI compilation and inventory inspection | **54 files match**, no MSI installation performed |
| Wheel/source comparison | **211 Python modules match byte-for-byte in each wheel** |

The new regression tests exercise concurrent real IPC, malformed/oversized
responses, edition changes, revocation, URL validation, redirected requests,
harvested downloads, opaque subprocess refusal, approval replay/substitution,
MCP expiry/cwd binding, WebSocket approval revocation, and real compiled batch and
feature calls. Process boundaries for potentially destructive commands are
mocked; local HTTP fixtures prove rejected requests do not reach the destination.

The test suite now owns a private scope service. Native CTest execution uses
`scripts/run_with_test_scope.py`; it no longer depends on or starts the operator's
daemon. Native test builds require a Python 3.11+ interpreter. The release builder
passes its own interpreter explicitly. CMake builds still emit pre-existing
compiler warnings; these were not presented as warning-free builds.

Coverage source selection, omissions, branch collection, and the **60% CI gate**
were unchanged. The user's **above-98% target remains open**: 12,156 additional
outcomes are needed at this revision. This measurement does not establish English
intent accuracy. No stale coverage was appended after functional changes.

Evidence is under `build/execution_scope_2026_10_29/`: full test logs,
`coverage_analysis.json`, lint/type logs, installed-runtime JSON reports, MSI
validation, wheel/source comparison, bundle inventories, and artifact checksums.
The raw coverage report is `coverage_scope.json`.

## Current local artifacts

The current unsigned Windows/Linux ZIPs and per-user MSI are in
`build/execution_scope_2026_10_29/validated_release/`. They supersede the earlier
release-integrity artifacts for these changes; nothing was published.

| Artifact | SHA-256 |
| --- | --- |
| `neuroshell-windows-x64.zip` | `47fcd1c69c7838477b19f04745ade24213d8068b2b56871957ce55ba85786f4d` |
| `neuroshell-linux-x64.zip` | `cdd9debf2116f1547df59bdefdee9ca4fc629fdc1517d0d04dc064cc23fd60bf` |
| `NeuroShell-windows-user-5.18.0.msi` | `31d573d33099031dd28863a4e00a246b3fe431940f7296630de072c331f7b2e6` |

Windows wheel: `0190421dec98c2a6c5501287ccfeb4877aa496b0555fe01c5dc4526ab7431c25`.
Linux wheel: `ac7fde4f004a445a88ea4316e5280d994d1e9bd331d9d0d5ad6b29d6c7fbb655`.

Root `NeuroShell.exe` was replaced with the verified Windows host, SHA-256
`419b034947a49c24a014d48b02592fc0b7d262a73f3cb8965e9986d281f3f055`.
Its backup is `build/execution_scope_2026_10_29/NeuroShell.before-scope.exe`
(SHA-256 `2f849632658e5c0c4cd039c82376ba6deb7d556f7eb645027f02782a4984c71e`).
The operator's existing Python daemon was preserved and needs a restart to load
the new modules. Smoke cleanup selected only its own unique endpoint processes.

## Remaining production work

1. **Scope is a preflight, not a sandbox.** General shell commands, interpreter
   scripts, tool configuration, DNS/proxies, plugins, and other tool APIs can hide
   network activity. The new HTTP checks authorize host names, not every resolved
   address. There is no atomic check-to-execution guarantee or cancellation of
   previously authorized in-flight work when scope changes. Native safety and
   Python role/safety policies also remain separate implementations.
2. **Interactive coverage is incomplete.** Batch and feature boundaries were
   driven through compiled hosts. All pipeline/agent/application-launch branches
   were reviewed and rebuilt, but not exhaustively driven through interactive
   terminals. Separate Python consoles and specialized tool APIs still need a
   broader state-ownership and enforcement audit.
3. **Coverage and model accuracy remain open.** Continue with high-impact missing
   paths in `main.py`, executor/process lifecycle, application/Git operations,
   context, providers and UI. Build an independent intent-evaluation corpus;
   catalog diagnostics alone cannot prove arbitrary request accuracy.
4. **Real deployment/platform gates remain.** Live providers, GPU training,
   macOS, container deployment, interactive load, signed distribution and MSI
   runtime/bootstrap/upgrade UX remain unverified. The MSI stages the bundle;
   offline Python runtime installation was tested separately.

Resume from this checkpoint without repeating the completed release audit or
discarding the existing working tree. Preserve temporary-authority semantics,
the operator's daemon, and the unchanged coverage/type budgets.
