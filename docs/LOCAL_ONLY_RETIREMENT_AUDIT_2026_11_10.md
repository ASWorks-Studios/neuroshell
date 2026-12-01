# Local-only retirement audit — 10 November 2026

## Product decision and scope

The user explicitly retired the cloud agent and chose a reliable local-first
Windows/Linux developer terminal with safe AI assistance. That decision is
recorded in [PRODUCT_DIRECTION.md](PRODUCT_DIRECTION.md) and the
[detailed production plan](PRODUCTION_PLAN_2026_11_10.md). The plan contains a
keep/remove/defer matrix, code-backed findings, ten stages, test matrix, latency
budgets, and release gates. This audit records the first implementation slice;
it is **not** full production certification or a claim that all unwanted features
have been deleted.

## Implemented

- `llm/client.py`: hosted SDK/transports, provider fallback and provider timeout
  workers replaced by a local compatibility facade. Generation/chat return
  explicit unsupported errors; streaming yields no generated content. Retrieval
  remains in the native translator, not a generative agent.
- `core/provider_catalog.py`, `config.py`, `core/runtime_settings.py`: native-only
  provider catalog and settings; obsolete provider configuration migrates to
  native; hosted credentials/fallback cannot re-enable a provider. Stored user
  secrets are not erased. Secret redaction for developers' projects is retained.
- `llm/model_manager.py`: bundled native inventory; exact/partial model selection
  cannot route to a hosted or Ollama backend. Removed misleading autonomous-backend
  labeling. SDK requirements and provider/credential UI controls were removed.
- `intelligence/agent.py`, `intelligence/swarm.py`,
  `intelligence/offline_fallback.py`, `intelligence/voice/whisper_bridge.py`, and
  `neuroshell_cli.py`: autonomous/cloud orchestration and cloud voice replaced by
  inert retirement compatibility entry points. Python startup/IPC no longer
  constructs an executable autonomous planner. Legacy plan execution raises before
  contacting a model or executor.
- Native `@agent`, `/agent`, `@swarm`, `/swarm` decline execution. Retired
  `| @ai`, `| @fix`, `| @explain`, and `| @agent` decline **before upstream execution**.
  Their old help advertisements were removed. Native regressions attempt a file
  write upstream and assert no file exists, alongside agent rejection/help tests.
- Preserved deterministic shortcuts, literal shell execution, code running, local
  retrieval, history, policy checks, secret masking and ordinary developer
  networking. `cd -` now preserves previous-directory history after failed changes
  and toggles between successful directories.
- Replaced tests for successful hosted generation/autonomous self-healing with
  explicit retirement contracts. Did not restore retired code or hide failures by
  skipping those contracts.

## Validation and chronology

Evidence directory: `build/production_review_2026_11_10/` (ignored local artifacts).
All Python tests used `scripts/run_tests.py` with test-owned state/endpoints, not
operator credentials. Linux evidence is WSL Kali, not a fresh physical Linux
installation.

| Gate | Result | Evidence |
|---|---|---|
| Full Windows Python suite | 2,139 passed, 33 skipped; 262.92 s | `final_windows2.log` |
| Full Linux Python suite | 2,141 passed, 17 skipped; 232.47 s | `final_linux2.log` |
| Subsequent model-picker/retirement contracts, Windows | 133 passed | `final_model_contracts.log` |
| Same subsequent contracts, Linux | 133 passed | `final_model_contracts_linux.log` |
| Final Windows native rebuild and CTest | 4/4 passed, 13.93 s | `final_native_windows_build.log`, `final_native_windows_tests.log` |
| Final Linux native rebuild and CTest | 4/4 passed, 3.60 s | `final_native_linux_build.log`, `final_native_linux_tests.log` |
| Ruff | Passed | `final_ruff2.log` |
| Type gate | 11 clean files; 96 legacy diagnostics within unchanged 112 budget | `final_types2.log` |

The full Python runs precede the final small model-picker cleanup and native
AI-pipe/help rejection patch. Those changes have the focused tests/native suites
above; do not describe the full runs as a later all-tree rerun. Earlier failing
logs are retained for chronology, not the final result. Coverage was not remeasured;
type debt and compiler warnings remain. Lower suite totals than the earlier
shortcut audit reflect retired-feature test replacement, not removed skips or an
accuracy gain.

## Live workspace restart

Backed up the previous root executable to `NeuroShell.before-retirement.exe`,
verified the identities of app 20592 and daemon 8580/1304, and stopped only those
processes. Copied the rebuilt executable, hash-verified it, and launched it through
Windows Terminal. The source checkout daemon uses this repository's Python modules.

At verification:

- App PID **7700**, daemon launcher **19880**, daemon worker **21832**;
  Windows Terminal parent **18952**.
- Root executable and `build/Release/NeuroShell.exe` SHA-256:
  `E8FBFD97C1E8166640A5D99ADF1D64E3D2B318F774FF6EEC2F864B0369190335`.
- IPC reports ready, native / `embeddinggemma-2-270m`, standard edition, strict scope
  enabled, planning off. Provider list contains only native and no credential prompt.
- Live `agent_plan` returns no steps and an explicit retirement error; `ai_pipe`
  reports generative AI unavailable, not a fabricated successful answer.
- Translation-only current-directory request returns `Get-Location` (17.63 ms in
  this single probe). This is not a p95 latency claim or neural cold-start benchmark.
  An initial probe used the wrong parameter (`text` instead of `query`) and was
  correctly rejected as empty; both observations remain in the evidence.

See `runtime_restart.json`, `live_retirement.json`, `executable_hashes.json`, and
`processes_{before,after}_restart.json`. Process/IPC behavior is verified; visual
window rendering, focus, and manual interactive acceptance are **not verified**.
No wheel/installer/archive was rebuilt or published. Old installed distributions
and prior bundled releases must not be represented as containing this cleanup.

## Later same-day continuation

Scraping, harvesting and RAG retirement is now implemented in the
[feature-retirement audit](FEATURE_RETIREMENT_AUDIT_2026_11_10.md). Its restart
supersedes the process IDs and executable hash above. The list below is the
backlog at this earlier checkpoint, not a claim that the later slice is pending.

## Remaining work — do not confuse with completed removal

1. Remove cyber/harvesting/fleet/RAG and duplicate or unsupported UI/workflow
   surfaces per the approved matrix, including registry, dependency, documentation,
   packaging and test cleanup. They still exist; hiding help is not removal.
2. Finish generative-analysis UI/IPC compatibility consolidation; some entry points
   remain as explicit unsupported shims. Remove dead code without weakening shared
   execution, scope or DLP safety.
3. Make local help/diagnostics independent of daemon availability while preserving
   fail-closed execution, then validate persistent shell semantics and extract the
   deterministic registry. Missing-model shortcuts are covered; daemon absence is
   a separate unresolved contract.
4. Certify cold model loading, cancellation, bounded queues/output, IPC contention,
   filesystem/process lifecycle and supported cross-platform workflows. Single
   warm timing observations are not load or percentile evidence.
5. Rebuild/install clean Windows/Linux packages; verify dependency/AI-egress absence,
   upgrade/rollback/uninstall, independent intent evaluation, coverage, and manual
   terminal behavior. Existing developer environments can still contain obsolete
   SDKs; uninstalling arbitrary user packages was not part of this cleanup.

The inherited large modified/untracked working tree was preserved. No commit,
push or release publication was performed.
