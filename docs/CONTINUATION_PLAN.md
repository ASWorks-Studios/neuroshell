# NeuroShell continuation plan — 27 October 2026

> **Current Windows candidate checkpoint (11 November):**
> [continuation and artifact caveats](WINDOWS_CANDIDATE_CONTINUATION_2026_11_11.md).
> Fresh native tests pass; self-contained/MSI qualification is in progress.
> First portable candidate misses app-local VC runtime DLLs; do not ship it.
> Public release remains NO-GO.

> **Current reliability checkpoint:** [MCP transport hardening](MCP_TRANSPORT_AUDIT_2026_11_10.md).
> Bounded input, notification refusal and disconnect cleanup; wider adapter
> qualification and offline release acceptance remain open.

> **Previous cleanup:** [legacy Python plugin retirement](PYTHON_PLUGIN_RETIREMENT_AUDIT_2026_11_10.md).
> In-process Python extensions and `/plugins` are retired; plugin files and trust
> records are preserved. The separate WASM runtime and MCP/IDE qualification remain open.

> **Previous checkpoint:** [browser terminal retirement](WEB_ADAPTER_RETIREMENT_AUDIT_2026_11_10.md).
> Browser HTTP/WebSocket execution and dashboard assets are removed. Local terminal
> and IPC remain; MCP/IDE/plugin qualification is separate and still open.

## Latest checkpoint — 10 November 2026

User direction and removal policy: [product scope](PRODUCT_DIRECTION.md).
Current broad plan: [production plan](PRODUCTION_PLAN_2026_11_10.md).
Previous continuation: [configuration transfer hardening](CONFIG_TRANSFER_AUDIT_2026_11_10.md),
after [auxiliary API retirement](AUXILIARY_API_RETIREMENT_AUDIT_2026_11_10.md),
after [legacy extension retirement](EXTENSION_RETIREMENT_AUDIT_2026_11_10.md),
after [offline diagnostics](OFFLINE_DIAGNOSTICS_AUDIT_2026_11_10.md).
Use these newer checkpoints rather than rerunning the historical October baseline.
Cloud/cyber/scraping retirement remains in force; do not restore obsolete tests.

Previous cleanup: [scheduler retirement](SCHEDULER_RETIREMENT_AUDIT_2026_11_10.md).
The prior scheduler decision is closed by retirement, not by implementing a new
autonomous task runner. Browser adapter retirement followed; continue with MCP/IDE/plugin scope and the remaining
execution, recovery, latency, and release gates in the November plan.

MCP bounded request admission and EOF recovery are implemented in the current
checkpoint. Next: decide adapter support and qualify idle/cancellation/output
backpressure, audit growth, and clean native-model offline/egress behavior.
Preserve shared scope, approvals, RBAC and DLP.

## Objective and working rules

Resume the existing audit/hardening work without discarding uncommitted changes.
Improve dependable natural-language translation, model integration, execution,
and delivery. An embedding model retrieves known actions; arbitrary intent
coverage and perfect accuracy cannot be established by catalog self-retrieval.
Record actual evidence and unresolved release gates rather than declaring them
complete without testing. No generated destructive commands need to be executed
to test their translation or approval requirements.

## Ordered work

1. **Recover and establish a baseline.** Inspect prior audit artifacts, current
   routing and model contracts, isolated test suite, lint, and type gates. Preserve
   prior changes. Save fresh outputs under `build/continuation_2026_10_27/`.
2. **Translation and model integration.** Trace exact/local/neural/provider routes,
   shell selection, arguments and constraints, compound requests, model readiness,
   and failure behavior. Reproduce concrete errors with translation-only probes.
   Fix root causes and add behavioral regression tests. Verify actual local ONNX
   inference separately from mocks and distinguish it from held-out accuracy.
3. **Execution and service boundaries.** Review CLI, native IPC, MCP and web
   approval, shell/cwd propagation, cancellation, timeouts, concurrency and
   resource cleanup. Repair discovered inconsistencies with bounded tests.
4. **Platform and delivery.** Check Windows native build, Python wheel smoke,
   frontend/extension build, training/export contracts and CI gates. Fix locally
   reproducible build and runtime defects; identify Linux/macOS/GPU checks that
   require their real environments.
5. **Verification and handoff.** Run affected regressions, then full required
   checks after changes. Update this document with evidence, remaining limitations,
   and exact commands for the next session. Correct unsupported product claims.

## Status

- **Cyber retirement (10 November):** Shared scope now belongs to core; old imports
  alias the same classes. Legacy restricted session state is preserved, not reset.
  Payload/scan/listener/staging/target/recursive/WSL implementations and native
  generators are retired. Local error suggestions never auto-execute. See the
  [cyber audit](CYBER_RETIREMENT_AUDIT_2026_11_10.md): Windows **2,175 / 33 skipped**,
  Linux **2,177 / 17**, final focused **92 each**, native **4/4 each**, lint/type pass.
  App/daemon **21560 / 18964** restarted; legacy database hashes preserved.
  App-management extensions, optional UI/integrations and release gates remain.

- **Next feature-retirement slice (10 November):** Scraping, bulk harvesting and RAG
  services are now inert migration shims; startup no longer creates/loads the RAG
  database. Native/Python/IPC commands explicitly reject; registry and translation
  routes removed. Pure local table/CSV conversion retained. Existing user RAG data
  hash is unchanged across restart. Current app/daemon: **8260 / 24164** at verification.
  Validation: Windows **2,158 passed / 33 skipped**, final Linux **2,160 / 17**,
  native **4/4 each**, 60 focused retirement checks per platform, Ruff/type pass.
  See [feature retirement evidence](FEATURE_RETIREMENT_AUDIT_2026_11_10.md).
  Cyber tooling, autonomous app management, optional surfaces and release packaging
  remain; do not conflate this bounded slice with complete product pruning.

- **Product reset / production roadmap (10 November):** User selected a reliable
  local-first Windows/Linux developer terminal and explicitly retired the cloud
  agent/unwanted features. Treat [PRODUCT_DIRECTION.md](PRODUCT_DIRECTION.md) as
  the current scope, superseding historical provider/agent expansion plans.
  [The detailed roadmap](PRODUCTION_PLAN_2026_11_10.md) contains code-backed
  findings, keep/remove/defer matrix, target contracts, 10 execution stages,
  adversarial workflow tests, latency budgets and release acceptance gates.
  First retirement slice is implemented and the workspace app/daemon restarted:
  hosted transports/SDK requirements, provider and credential controls, cloud
  fallback/voice, and autonomous agent/swarm execution are removed or inert.
  Retired native AI pipes reject before running upstream shell commands. Legacy
  tests now assert retirement rather than restoring the old features.
  Full isolated suites: Windows **2,139 passed / 33 skipped**, Linux **2,141 / 17**;
  final model-picker cleanup: **133 focused tests per platform**. Rebuilt final
  native hosts and **4/4 suites each** pass. See the
  [retirement audit](LOCAL_ONLY_RETIREMENT_AUDIT_2026_11_10.md) for exact sequence,
  live verification and remaining gates. Broad cyber/harvesting/fleet/RAG/UI
  pruning remains unfinished; historical packages are stale. The earlier
  policy/timeout probe describes removed code, not the current transport.
  Do not revive cloud/swarm/teammate features to satisfy historical tests.


- **Shortcut/latency fix (10 November):** Finished interrupted routing work.
  Native shortcuts (`z desk`, `run`, `/`, bookmarks and exact navigation aliases)
  bypass translation, preserving quoted argv and English constraints. Local-only
  translation no longer attempts generative fallback or full-context probes.
  Added exact current-directory resolution. Final Windows **2,199 passed /
  33 skipped**, Linux **2,201 / 17**, native **4/4 each**, Ruff/type gate pass
  (**11 clean files; legacy 96 / unchanged 112 budget**). Model-free `z desk`
  dispatch measured **3.51 ms Windows / 1.44 ms Linux**; live current-directory
  translation **6.97 ms warm**. First neural request can still take several
  seconds to load. Root executable backed up/replaced and app/daemon relaunched;
  live IPC reports ready. UI visibility was not exposed by automation, so manual
  console interaction remains unverified. Packaged releases were not rebuilt.
  See [the shortcut audit](SHORTCUT_ROUTING_AUDIT_2026_11_10.md) and
  `build/shortcut_routing_2026_11_10/` for evidence and process identities.

- **Coverage/recovery continuation (29 October):** Recovered the work after the
  Python authority report and completed full validation of safety/undo, Git,
  executor lifecycle, correction learning, planning UX and project detection.
  Additional regressions repaired context-probe scope checks, credential exposure
  in environment context, malformed safety confirmation, and huge confidence
  values. Native startup update lookup now checks live authority and synchronizes
  version display. Windows **2,189 passed / 33 skipped**, Linux **2,191 / 17**;
  native **4/4 each**, Ruff and type gate pass (**11 clean files; legacy 96 /
  unchanged 112 budget**). Fresh coverage **66.724781389%**; above 98% remains
  open (**11,481** additional outcomes). Both rebuilt wheels contain **211**
  source-matching Python modules. Real offline Python 3.12 installs, ONNX/C++
  loading, secondary-console/shared-planning and native/MCP checks pass on both
  platforms. Verified ZIPs are in
  `build/coverage_priority_2026_10_29/validated_release/`. Root executable updated
  with a backup; app and daemon subsequently **restarted on user request** and
  verified ready (`runtime_restart.json`). Earlier MSIs
  are historical and do not contain these changes. Continue from
  [the coverage/recovery audit](COVERAGE_RECOVERY_AUDIT_2026_10_29.md), especially
  meaningful coverage, remaining automatic/specialized boundaries, interactive
  testing, independent intent evaluation and real deployment. Earlier entries
  below are historical checkpoints.

- **Python authority continuation (29 October):** Secondary Python consoles now
  attach to the daemon's shared edition/scope/planning state. Plan mode blocks new
  execution through native/Python policy checks; swarm proposes without trial
  execution or merge. Fabricated teammate/task completion and unused startup
  wiring were removed; direct execution boundaries and background CMD cleanup
  were repaired. Full Windows **1,973 passed / 32 skipped**, Linux **1,974 / 17**;
  native **4/4 each**, Ruff and type gate pass (**11 clean files; legacy 97 /
  unchanged 112 budget**). Fresh coverage **64.918472313%**; above 98% remains open
  (**12,092** additional outcomes). Both real Python 3.12 offline installs verify
  secondary console initialization, shared planning, native feature/MCP scope,
  and ONNX/C++ loading. Current ZIPs and compiled/inventory-checked MSI are in
  `build/python_authority_2026_10_29/validated_release/`. Root executable replaced
  with a backup; operator daemon preserved and **requires restart**. Continue from
  [the Python authority audit](PYTHON_AUTHORITY_AUDIT_2026_10_29.md): remaining
  native update/background and Git configuration boundaries, native interactive
  testing, meaningful coverage, independent intent evaluation and deployment.
  MSI installation/upgrade remains untested. Earlier checkpoints are historical.

- **Shared execution scope continuation (29 October):** Native batch, pipelines,
  agent steps, web/MCP approvals, and Python network/program features now check
  live scope. Redirects and harvested downloads are checked before requests;
  unverifiable opaque operations are refused in cyber scope. MCP requires an
  expiring one-use ticket. Automatic Nmap reruns were removed. Full Windows
  **1,926/32 skipped**, Linux **1,928/16**; native **4/4 each**, Ruff and the expanded
  type gate pass (**11 clean files; legacy 105 / unchanged 112 budget**). Fresh
  coverage **64.704593388%**; above 98% remains open (**12,156** more outcomes).
  New offline Windows/Linux bundles and a compiled/inventory-checked MSI are in
  `build/execution_scope_2026_10_29/validated_release/`. Python 3.12 installed
  ONNX/C++/native/MCP checks pass on both platforms. Root executable updated with
  a backup; operator daemon preserved and needs restart. Continue from
  [the shared execution scope audit](EXECUTION_SCOPE_AUDIT_2026_10_29.md), especially
  remaining specialized/interactive execution paths, separate Python console
  state, meaningful coverage, independent intent evaluation and real deployment.
  Scope remains a heuristic preflight; MSI installation/upgrade remains untested.

- **Release integrity continuation (29 October):** Consolidated four legacy
  packagers into a fresh C++ build/native-test/runtime-bundle pipeline; repaired
  atomic bundle publication, exact manifest enforcement, isolated offline pip,
  synchronous Windows installer bootstrap, preservation/cleanup of runtimes,
  explicit MSI file enumeration and atomic archives. Final Windows/Linux ZIPs
  and a per-user MSI are in
  `build/release_integrity_2026_10_29/validated_release/` with checksums. Real
  Python 3.12 offline installs, ONNX/C++ loading, native features and private
  daemon session checks pass on both platforms. Windows full **1,874/32 skipped**,
  Linux full **1,876/16**; final packaging suites **63/1 Windows, 64/0 Linux**;
  native **4/4 each**, Ruff and expanded type gate pass (eight contract/release
  files clean, legacy **105 / unchanged 112 budget**). Final refreshed coverage
  **64.479532%**; above 98% remains open (**12,144** additional outcomes).
  See [the release integrity audit](RELEASE_INTEGRITY_AUDIT_2026_10_29.md) for
  exact artifacts and the distinction between MSI compilation and runtime
  bootstrap/upgrade validation. Root executable and operator daemon preserved.
  Next: execution policy across batch/web/MCP/features, meaningful coverage,
  independent intent evaluation, live providers and remaining real platforms.

- **Codebase and shared-scope continuation (29 October):** Inventoried 473 files
  and parsed all 301 Python files; this is not a semantic review of every file.
  Native/Python edition and scope now share one daemon protocol. Scope mutation,
  CIDR/IPv6/domain checks, package argument handling, uninstall selection and
  confirmation, and local-interface cleanup are repaired. The unused Tk terminal
  implementation was replaced with a supported-console entry point. Windows full
  **1,814 passed / 31 skipped**, Linux full **1,815 passed / 16 skipped**; final
  affected suites **269/1 Windows, 260/10 Linux** after the last two module fixes.
  Native **4/4 each**, installed-wheel/ONNX/C++/external-daemon checks, Ruff, and
  type gate (**105 / unchanged 112 budget**) pass. Incrementally refreshed coverage
  is **63.587981%**; **above 98% remains open** (12,415 additional outcomes).
  Root executable updated with a backup; the existing operator daemon was
  preserved and needs a restart. Continue from
  [the codebase/scope audit](CODEBASE_SCOPE_AUDIT_2026_10_29.md), especially separate
  batch/web/MCP policy boundaries, conservative command parsing, stale graphical
  installer tooling, remaining coverage, and real provider/platform validation.
  Earlier entries below are historical checkpoints.

- **Settings synchronization continuation (29 October):** C++ settings menus,
  Python API-key/model/config commands, and active clients now share validated
  settings. Atomic client publication, failed-save rollback, credential loading,
  config preservation, and daemon readiness are verified. Windows **1,690 passed /
  31 skipped**; Linux **1,691 passed / 16 skipped**; native suites **4/4 each**;
  installed-wheel/native-daemon/ONNX checks, Ruff, and the type gate pass
  (**106 / unchanged 112 budget**). The root executable was updated with a backup.
  Coverage is **62.5681%**; **above 98% remains open** (12,749 additional outcomes).
  Continue from [the settings synchronization audit](SETTINGS_SYNC_AUDIT_2026_10_29.md).
  Next: native/Python edition and scope ownership, external GUI/web settings,
  meaningful coverage, and independent intent evaluation. The existing operator
  daemon was preserved and needs a restart to load the updated modules.
  Entries below are historical checkpoints.

- **Native wiring continuation (29 October):** Shared Python/native module
  execution, literal argv in direct and interactive paths, runtime discovery,
  request-local slash output/cwd/errors, scraper/harvester CLI/export integrity,
  and Windows daemon/ConPTY handle routing are repaired and tested. Duplicate
  inline-Python fallbacks, shared temp files, and demo output were removed.
  Windows **1,629 passed / 31 skipped**; Linux **1,630 passed / 16 skipped**,
  plus 29 final Linux feature/job tests. Native suites **4/4 on both platforms**;
  installed-wheel/native-host/ONNX checks and unchanged lint/type gates pass.
  The root `NeuroShell.exe` was replaced with the verified build, with a backup.
  Coverage is **62.2316%**; **above 98% remains open** (12,746 additional outcomes).
  Continue from [the native wiring audit](NATIVE_WIRING_AUDIT_2026_10_29.md),
  including remaining native/Python state ownership and live-daemon restart work.
  The checkpoints below are historical.

- **Latest resumption (29 October):** The interrupted downloader repair is
  complete: staged publication, validated resume/checksums, confined filenames,
  redirect identity, and process locking. The later Windows full run also exposed
  and reproduced lost IPC rejection replies; that race is fixed. Windows full suite
  **1,570 passed / 31 skipped**; Linux **1,570 passed / 13 skipped**, followed by
  platform-specific IPC checks. Native
  suites **3/3 on both platforms** and English execution **125/125 Windows,
  101/101 Linux** pass. Rebuilt installed wheel verifies ONNX and C++ readiness;
  Ruff and the unchanged type budget pass. Final Windows coverage is **61.0954%**;
  **above 98% remains unfinished**, requiring 13,065 additional covered outcomes
  at this revision. Continue from the
  [29 October report](SESSION_RESUMPTION_2026_10_29.md); entries below are historical.
- **Previous resumption (28 October):** Windows **1,445 passed / 28 skipped**;
  Linux **1,456 passed / 13 skipped**. Fresh coverage **60.7109%** passes the
  unchanged 60% CI gate; the user's **above-98% target remains open**, requiring
  13,113 more covered outcomes at this revision. Native suites **3/3 on each
  platform**, native English diagnostics **125/125 Windows, 101/101 Linux**,
  curated translation/constraint diagnostics **1,540/1,540**. Ruff, the type
  gate (108 actual / 112 budget), rebuilt wheel and installed ONNX/C++ smoke
  pass. Settings, secret persistence/master-key races, profiles, runner arguments,
  and pager platform checks were corrected. See the
  [latest resumption report](SESSION_RESUMPTION_2026_10_28.md) for artifacts,
  exact cutoff, outstanding coverage, and the reproduced PowerShell CLIXML
  display issue. All entries below describe earlier checkpoints.
- **Latest application/provider continuation:** Windows **1,100 passed / 28
  skipped**; Linux **1,113 passed / 11 skipped**. Final coverage **55.28%**, still
  below the unchanged 60% gate. Shared application execution, provider transport,
  cancellation, script literal handling, and the WASI runtime were corrected.
  Ruff, the 112-diagnostic type budget, rebuilt Windows wheel, and installed ONNX /
  C++ extension smoke passed. See the
  [application/provider audit](APPLICATION_PROVIDER_AUDIT_2026_10_28.md) for exact
  artifacts, coverage measurement details, and remaining work. The figures below
  describe earlier checkpoints; do not restart the completed investigation.
- **28 October update:** continued through actual native Windows/Linux execution,
  1,540 English diagnostics, literal shell/session handling, and filesystem
  integrity fixes. See the [English execution audit](ENGLISH_EXECUTION_AUDIT_2026_10_28.md)
  for current evidence and remaining gates. The figures below describe the earlier
  27 October checkpoint.
- Current verification: Windows **980 passed / 70 skipped**, Linux **994 passed /
  52 skipped**; native **3/3 suites** on each; standalone shell checks **24/24
  Windows, 18/18 Linux**; **1,540/1,540** curated English outcomes. Coverage is
  **50.94%**, below 60%; retain this as a failing release gate. Final wheel smoke,
  Ruff, and the unchanged 112-diagnostic type budget passed. Continue with
  coverage, independent intent evaluation, macOS/Docker, and interactive load.

- Recovery: found previous audit and hardening report; extensive uncommitted work
  predates this continuation and is retained.
- Recovery and the interrupted CMD/IPC changes have been verified. Additional
  IPC transport, agent-plan, native-client, runtime-interface, and packaging fixes
  are implemented. See [session resumption evidence](SESSION_RESUMPTION_2026_10_27.md).
- The model passes its catalog/curated diagnostics; independent request accuracy
  remains unestablished. Final suite: 940 passed, 68 skipped; the command fails
  because coverage is 50.69%, below 60%. Native build and 2/2 native suites pass;
  lint, the 112-diagnostic type budget, and installed-wheel smoke pass.
- Next priorities: meaningful coverage, native interactive/other-platform testing,
  and independent evaluation. Do not rerun the initial audit or discard the
  existing working tree when resuming.
- Source of earlier results: `docs/HARDENING_REPORT.md`,
  `docs/audit_2026_10_26/AUDIT_REPORT.md`, and ignored `build/` evidence files.
