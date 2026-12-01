> **Latest: global launch NO-GO.** [11 November launch audit, fixes and remaining gates](GLOBAL_LAUNCH_READINESS_2026_11_11.md).

# NeuroShell: local-first production engineering plan

> Latest continuation: [supported-runtime qualification checkpoint](PRODUCTION_QUALIFICATION_CHECKPOINT_2026_11_11.md). Final runtime checks remain blocked; no production certification.

> **Current reliability checkpoint:** [MCP transport hardening](MCP_TRANSPORT_AUDIT_2026_11_10.md).
> Bounded input, notification refusal and disconnect cleanup; wider adapter
> qualification and offline release acceptance remain open.

> **Previous cleanup:** [legacy Python plugin retirement](PYTHON_PLUGIN_RETIREMENT_AUDIT_2026_11_10.md).
> In-process Python extensions and `/plugins` are retired; plugin files and trust
> records are preserved. The separate WASM runtime and MCP/IDE qualification remain open.

> **Previous checkpoint:** [browser terminal retirement](WEB_ADAPTER_RETIREMENT_AUDIT_2026_11_10.md).
> Browser HTTP/WebSocket execution and dashboard assets are removed. Local terminal
> and IPC remain; MCP/IDE/plugin qualification is separate and still open.

**Date:** 10 November 2026  
**Product owner decision:** dependable Windows/Linux developer terminal; safe local
AI assistance; cloud agent retired; remove unsupported/unwanted features.  
**Status:** engineering plan and bounded source/behavioral audit, not production certification.

## Implementation update (same session)

Previous removal checkpoint: [natural-language scheduler retirement](SCHEDULER_RETIREMENT_AUDIT_2026_11_10.md).
Removed unsafe optional task generation rather than expanding it into another
execution path. Retired scheduler requests fail locally, without model access or
OS task installation. Explicit OS tools and project scripts remain available.

Latest retained-feature hardening: [configuration transfer](CONFIG_TRANSFER_AUDIT_2026_11_10.md).
Validated preview/confirmation, bounded input, backups, atomic publication and
truthful rollback results replace direct unreviewed file merging. The separately
inventoried optional scheduler has now been retired; adapter decisions remain open.

Previous slice: [auxiliary HTTP API retirement](AUXILIARY_API_RETIREMENT_AUDIT_2026_11_10.md).
Removed the duplicate unauthenticated listener and startup/command routes; optional
MCP/IDE/plugin adapters remain separate and unqualified; the browser terminal is now retired.

Latest M1 slice: [legacy extension/voice retirement](EXTENSION_RETIREMENT_AUDIT_2026_11_10.md).
The remaining template project-agent executor and worker tool are inert; recovery
is separate and package exports are lazy. Removed the overlooked voice SDK/microphone
route. This does not certify every optional adapter or historical package.

Latest core reliability slice: native offline help/runner usage, asynchronous
startup, and bounded daemon diagnostics; see
[offline diagnostics audit](OFFLINE_DIAGNOSTICS_AUDIT_2026_11_10.md).
Read-only information bypasses policy lookup; execution still fails closed.


The audit below describes the starting state. The first retirement slice is now
implemented in source: hosted inference transports/SDK dependencies, provider
catalog and credential UI, model fallback, cloud voice, agent/swarm orchestration,
and cloud health probes are removed or replaced by inert retirement shims. Legacy
provider configuration migrates to native; no credentials are erased. The C++
agent handler and Python/IPC agent routes refuse execution. Native retired AI
pipes reject before executing the upstream command, and native help no longer
advertises them. The workspace executable and daemon are restarted and verified.
See the [retirement audit](LOCAL_ONLY_RETIREMENT_AUDIT_2026_11_10.md) and
`build/production_review_2026_11_10/` for validation. The next slice also retires scraping/harvesting and RAG service implementations,
startup and executable routes; see [the feature audit](FEATURE_RETIREMENT_AUDIT_2026_11_10.md).
Cyber automation is also retired in the [cyber audit](CYBER_RETIREMENT_AUDIT_2026_11_10.md):
shared scope was moved to core without semantic changes, offensive/WSL/recursive
services and native generators retired. Legacy template app-agent retirement follows in the extension audit; optional surfaces remain open; this is not full production
certification. The original policy/timeout probe is **before-change evidence**;
its vulnerable generation/timeout implementation no longer exists in the client.

## 1. Executive assessment

NeuroShell is not short of features. Its principal problem is that an oversized
surface area is not governed by a sufficiently small, consistent product contract.
Command routing, session state, capabilities, execution, provider selection and
help are spread across native, Python, web and integration layers. Fixing one route
does not prove that the others behave the same way.

The answer is **reduce, unify, measure, then expand**, not add another agent layer.
Retain the useful existing safety and delivery work. Do not rewrite the entire
application, build a new GUI, train a larger model, or raise coverage numbers by
excluding difficult modules as a substitute for terminal correctness.

### What this review establishes

- Earlier final verification: Windows **2,199 passed / 33 skipped**, Linux
  **2,201 / 17**; native **4/4 each**; Ruff and type-debt gates pass.
- These are valuable regression results, not proof of supported workflow quality.
  Some tests explicitly expect now-retired provider/agent features.
- A fresh source inventory covers **350** selected Python/C++/TypeScript files,
  **91,963 lines**, including tests and generated phrase tables. It is not a
  production-LOC or complexity score. `main.cpp` has **6,363 lines**; `main.py`
  has **3,831**, including an **872-line** `_process_input` function at review time.
- The current catalog advertises `native`, `ollama`, `groq`, `openai`, `anthropic`,
  `gemini`, and `openrouter`. Cloud removal is **not complete** in the source.
- A network-free probe shows `allow_cloud_fallback=True` enables the old cloud
  policy, and the claimed hard timeout leaves an already-running worker alive.
- A concrete native `cd -` state bug was repaired during this review; Windows
  and Linux native builds and **4/4 suites each** pass with the new regression.

Evidence: `build/production_review_2026_11_10/source_inventory.json`,
`policy_timeout_probe.json`, native build/test logs; previous live/test evidence
in `build/shortcut_routing_2026_11_10/`. Line references below are review-time
anchors; use function names after edits. No cloud calls or destructive workflow
probes were needed. No agents were delegated and no release was published.

## 2. Keep, remove, and defer

| Area | Decision | Concrete boundary |
|---|---|---|
| Native Windows/Linux prompt, PTY, shell integration | Keep; highest priority | Real shell behavior and explicit batch contract |
| Navigation, bookmarks, completion, history, file viewing | Keep | Deterministic; no inference or network prerequisite |
| Project detection, named build/test/lint tasks, code runner | Keep | Manifest-driven, exact argv, workspace trust |
| Local ONNX retrieval and exact action dictionary | Keep | Supported actions with abstention, versioned artifacts |
| Approval, scope enforcement, secret redaction, bounded undo | Keep | Independent of editions, agents, and model availability |
| Hosted inference: Groq/OpenAI/Anthropic/Gemini/OpenRouter | Remove | Clients, fallback, settings, env overrides, dependencies, help and tests |
| Cloud/agent/swarm/team orchestration | Remove | Boot imports, slash/@ routes, IPC plans, task tools, UI and claims |
| Simulated teammate/worker compatibility | Remove from product | At most a short migration tombstone; no pretend execution |
| Legacy Ollama integration | Remove from default supported build | Not cloud, but unnecessary for the native-retrieval release; future separate decision |
| Generative chat, generated scripts/docs, AI output pipelines | Remove unsupported modes | Retain deterministic parsing/formatting under honest names |
| Cyber scans, payloads, staging, listeners, exploit/CVE menus | Remove from developer distribution | Do not remove shared execution safety with them |
| Scraping/harvesting and autonomous app management | Remove from default | Keep ordinary shell tools and explicit downloads |
| Fleet management, RAG ingestion services | Defer/outside default | No startup services, models or dependencies for these |
| Web terminal/dashboard | Remove — implemented | Inert HTTP 410/WebSocket refusal; no bundled browser assets or web dependencies |
| MCP, IDE adapter, WASM plugins | Defer core support / qualify separately | Never bypass policy; no public listener by default |
| Legacy in-process Python plugin loader | Remove — implemented | No startup loader, trust writes, dynamic import or plugin hooks |
| WASM plugin and remote-executor wrappers | Defer | Keep ordinary shell `ssh`; optional APIs require the same contract |
| macOS and additional package formats | No new support promise | Preserve working code; certify Windows/Linux first |

“Remove” means remove the advertised and executable capability, not merely hide a
button. Do not globally remove names such as OpenAI from secret-redaction patterns:
developers' projects can contain those secrets even when NeuroShell has no AI API.
Do not delete the user's credential store or unrelated Git/package credentials.

## 3. Verified findings and investigation backlog

Severity: **P0** blocks the agreed release contract, **P1** breaks a core workflow,
**P2** limits maintainability/experience. “Observed” means source or bounded probe;
“needs test” is not a confirmed exploit or failure.

| ID | Priority/status | Evidence and impact | Required outcome |
|---|---|---|---|
| NS-001 | P0 observed | `core/provider_catalog.py`, `LLMClient.__init__`, `_cloud_allowed` at `llm/client.py:351`, `RuntimeSettings.update`, provider SDK requirements. Retired cloud can still be selected/re-enabled. | Native-only capability/config contract; zero AI egress, even with stale keys/config/env. |
| NS-002 | P0 observed | `main.py:215,314,3024`, native agent dispatch around `main.cpp:5783`, IPC `agent_plan`, help and teammate/task remnants. Unsupported planning still has entry points. | Remove agent/swarm construction, commands, routes and packaging; migration errors only. |
| NS-003 | P1 observed, fixed in tree | `main.cpp` cd handler set `lastDir=prevCwd` before reading it for `cd -`. Failed cd also destroyed navigation history. | Only successful directory changes update history; repeated `cd -` toggles; failed changes preserve history. |
| NS-004 | P1 fixed; workspace CLI/IPC verified; visual acceptance open | `ExecuteCommand` requests IPC session before `/help` and other handlers (`main.cpp:5078`). Help is unavailable when authority is down. | Local help/version/doctor/exit work independently; executing commands still fail closed when required authority is unavailable. |
| NS-005 | P1 needs workflow certification | `PlatformProcessRunner::Execute`, `RunBatchCommand`, `ShellExecutor` start child shells. Native handling special-cases cwd. | Decide/verify persistent shell semantics for exports, aliases, functions, activation, prompt hooks and jobs. Do not imply a persistent shell when only cwd persists. |
| NS-006 | P1 reproduced | `LLMClient._with_hard_timeout` around line 418 returns on `future.result` timeout but cannot terminate the running callable. Probe confirmed continued work. | Delete retired provider worker paths. Surviving inference/operations have cancel/deadline semantics and bounded capacity. |
| NS-007 | P1 observed architecture risk | Native dispatch, Python `_process_input`/slash map, `core.native_commands`, MCP and other retained adapters carry separate decisions; web execution is retired. | One capability/action schema and policy result; parity tests across retained adapters. |
| NS-008 | P1 observed | Local first neural request was ~3.9 s under validation load; warm ~194 ms. Status reports daemon readiness, not necessarily model readiness/capability. | Distinct service/model states, stage timings and optional background warmup; deterministic actions stay independent. |
| NS-009 | P1 observed | `has_any_llm` returns true for native configuration while `is_available` returns false; embeddings are presented through generative facade. | Explicit `can_retrieve`, `can_generate=False`, model-ready state; unavailable features never offered. |
| NS-010 | P1 release gate open | `docs/PRODUCTION.md` records uncertified MSI bootstrap/upgrade; latest local changes are not in historical packages. | Clean-machine install/upgrade/repair/uninstall and version/hash/source alignment. |
| NS-011 | P1 needs load test | IPC already has a client semaphore and separate stateful lock; web has queues and cancellation. Their existence does not establish saturation/disconnect guarantees. | Slow-client, daemon-restart, queue-saturation and resource-leak tests; no duplicate execution. |
| NS-012 | P2 observed | Coverage gate is 60%; last recorded full statement+branch figure 66.72%, branch 57.39%; unchanged 112 legacy type budget, 96 current diagnostics. | Risk-weighted critical-path coverage and strict new contracts; no claim that a test count/98% alone certifies safety. |
| NS-013 | P2 observed | README/help/settings contain cloud/agent promises; two very large dispatch modules. | Generated help from actual capabilities; no dead advertised commands; incremental extraction. |
| NS-014 | P1 needs adversarial tests | Current approvals bind command/cwd/shell and expire; live policy is checked. Files/workspace/authority can change after review. | Define ticket invalidation and revalidation on plan/context changes and daemon restart; prove replay refusal. |
| NS-015 | P1 verification gap | Current UI automation did not enumerate the launched terminal despite running app/daemon processes. | Actual Windows Terminal and Linux PTY interaction, resize, Ctrl+C, EOF, Unicode and focus tests. |

### Important existing strengths to preserve

Private test authorities avoid modifying operator scope; policy assessment and
one-use tickets already exist; execution preserves literal arguments in key paths;
IPC has bounded client admission; web output has backpressure; native PTY and
process-group/job cleanup have tests; models and release bundles verify hashes.
Extend these implementations rather than introducing parallel “safer” copies.

## 4. Target architecture and invariants

```text
Native terminal / separately qualified adapter
  -> command lexer + capability registry
     -> UI-local help/navigation/status presentation
     -> literal shell request / manifest task / exact local action
     -> optional local retrieval (can abstain)
  -> immutable ActionPlan + current SessionContext
  -> safety/policy assessment -> review/one-use approval when required
  -> execution supervisor -> bounded output/event stream
  -> real result + history + available recovery
```

Do not move every keystroke into Python or RPC just to centralize code. Generate
native command metadata from one schema and keep UI-local paths local. Centralize
execution authority/semantics while preserving native input and display latency.

### Contracts

- `Capability`: ID, aliases, argument grammar, handler, help, needs-model,
  mutates-state, requires-authority, side effects, platform support and visibility.
- `SessionContext`: session ID/revision, cwd, selected shell/dialect, workspace
  trust, scoped environment, planning state; no global `chdir` in the daemon.
- `ActionPlan`: version, request ID, source, argv or explicit shell script,
  cwd/shell, declared effects, confidence provenance, context fingerprint.
- `ExecutionResult`: job ID, exit status, structured error code, stdout/stderr
  accounting, cancellation/timeout, timings and recovery ID if genuinely available.
- Events: accepted, resolving, awaiting-approval, running, output, completed,
  cancelled, failed. Exactly one terminal result; bounded event/output retention.

### Non-negotiable invariants

1. Explicit commands and supported shortcuts never need an AI model.
2. Unknown English never silently becomes shell source.
3. No hosted AI call, fallback, provider warmup or credential-driven activation.
4. Local-only inference is separate from explicit developer network commands.
5. Confidence is not authorization; preview matches the exact executed payload.
6. Constraints and literal filenames survive every routing stage.
7. Cancellation has an observable completion state and owns the entire process tree.
8. Losing authority never grants new execution rights. Harmless help remains usable.
9. Capability/model state is truthful; embeddings never masquerade as chat/planning.
10. Failures are visible and structured, not swallowed into success or endless retry.
11. Shell sessions do not leak cwd/environment/approval into other tabs or clients.
12. User config/data survive upgrades and feature retirement.

## 5. Delivery sequence — small, reviewable work packages

Estimates are rough **focused engineer-days**, not promises or elapsed schedules.
Use dependency order; one green, reversible work package at a time. Full removal
will intentionally change tests that assert retired behavior; replace those with
negative contracts instead of deleting their safety coverage.

### M0 — Freeze scope and reproduce baseline (1–2 days)

- Adopt `PRODUCT_DIRECTION.md`; inventory every command, feature, dependency,
  boot-time service and external endpoint; assign keep/remove/defer.
- Preserve the dirty worktree; capture hashes, baseline logs, config schema and
  current release manifests before deletion. Do not make a bulk commit for the user.
- Add a supported-workflow matrix and label each capability verified/degraded/absent.
- Record known limitations, benchmark hardware and model/cache state.

**Done:** no ambiguous release scope; every visible command has an owner and test.

### M1 — Remove cloud and unsupported capability surface (3–5 days; release blocker)

1. Replace provider-choice semantics with native-model status/artifact settings.
   Do not silently redirect old `openai`/`groq` config to an arbitrary local model.
2. Migrate legacy provider/fallback/base-URL fields: back up config, retire fields,
   display one clear notice; environment variables must not resurrect providers.
   Preserve unrelated secrets, settings and extension sections.
3. Remove hosted transports and fallback from `llm/client.py`/`llm/runtime.py`;
   replace the generative facade with local resolver/capability contracts.
   Delete dead SDK dependencies from requirements, extras and release wheelhouses.
4. Remove agent/swarm/team boot imports, slash/@ handlers, `agent_plan` IPC,
   teammate/task tools, task-progress UI, help, completions, docs and demos.
5. Remove unavailable chat/script-generation/AI-pipeline menus. Retain deterministic
   inspection, safe file viewing and explicit project scripts as separate features.
6. Remove cyber/scrape/harvest/fleet entry points and default dependencies.
   Use reference/import/package scans before deleting shared code. Leave a short
   “removed capability” response for known old commands, without loading services.
7. Restrict catalog/help/settings across native/Python/web/MCP/IDE to the supported
   build manifest. Old adapters must reject retired RPC methods explicitly.

**Acceptance:** with fake old keys, provider configs and all legacy toggles set,
network traps observe **zero AI outbound requests** during boot, help, status,
translation, error handling and retired commands. No remote provider in settings,
help or completion. Cloud SDKs absent from a freshly installed core bundle. Built-ins
work with missing/corrupt models. Legacy data preserved. Tests expecting successful
hosted generation become tests for explicit unavailability, not skipped tests.

### M2 — Terminal semantics and deterministic command registry (5–8 days)

- Land `cd -` repair/regression; handle deleted bookmarks, denied directories,
  nonexistent cwd and Windows UNC/Unicode paths without crashing or changing history.
- Extract classifier, navigation, local help and dispatch registry from `main.cpp`;
  extract Python route table without changing execution semantics in the same patch.
- Decide persistent shell ownership: a real per-tab PowerShell/Bash/Zsh session
  for terminal mode, with robust command framing; isolated subprocess for batch tasks.
  Spike prompt markers, multiline, exported variables and activation before choosing.
- Define `run <file>` versus `run tests` versus explicit raw-shell command grammar.
  Generate help and completions from the registry; preserve quoted/empty argv.
- Render help and basic diagnostics offline; do not bypass required policy for execution.
- Certify Ctrl+C, EOF, Ctrl+D/Ctrl+Z differences, resize, paste, ANSI, Unicode,
  stdout/stderr, binary/control output, interactive programs and exit codes.

**Acceptance:** persistent variables/functions/virtualenv activation behave as
documented; cwd round trips and tab isolation pass; no shortcut reaches retrieval;
normal shell syntax does not get “translated”; daemon-down help works; malformed
commands produce usage rather than guessed execution. Real ConPTY/openpty tests.

### M3 — Execution supervisor, authority and recovery (4–7 days)

- Extend existing `CommandPlan`/executor contracts, not duplicate policy.
- Unify job IDs, admission limits, timeout budget and cancellation across retained
  surfaces; bounded output with explicit truncation accounting.
- Kill/reap process trees on cancellation/timeout; do not merely stop awaiting futures.
  For non-cooperative native inference, isolate workers where hard deadlines matter.
- Explicit IPC version/capability negotiation, model/service readiness states,
  single-owner daemon lifecycle, bounded reconnect and request idempotency semantics.
- Bind approvals to exact plan/context revision; re-check authority at execution.
  Replay, changed cwd/shell/workspace and daemon restart must invalidate or re-review.
- Document undo boundaries. Keep verified snapshots/checkpoints; never advertise
  universal rollback for network calls, arbitrary scripts or external state.

**Acceptance:** cancellation and restart fault suite; no surviving owned child after
deadline; no duplicate execution after reconnect; bounded memory under stalled output;
approval replay/expiry/context mutation denied; recovery succeeds or reports limits.

### M4 — Local resolver and useful developer workflows (4–6 days)

- Exact registry, manifest tasks, literal actions and dictionary precede retrieval.
  Keep per-request passive context; no Git/network/container probes on hot path.
- Separate model loading, inference and ranking timings. Background warmup is optional,
  low priority, and never delays the prompt. Missing model is a degraded capability.
- Key caches by catalog/model version, shell, cwd/workspace revision and relevant config.
  Invalidate on changes; never cache permission to execute.
- Add supported workflows: project detection, `/tasks` as **project scripts** (not
  agents), test/lint/build/run, failure navigation, history search, reproducible commands.
- Workspace trust before manifest-specified scripts; show exact command/cwd and risks.
- Maintain independent labeled intent/abstention sets and constraint tests. Similarity
  scores are not calibrated execution confidence; no catalog self-retrieval accuracy claims.

**Acceptance:** useful supported commands with local model removed; retrieval-only
requests evaluated on held-out labels; unsupported/conditional requests abstain;
no execution from README/tool-output instructions; deterministic argument fidelity.

### M5 — Diagnostics, UX and maintainability (3–5 days)

- `/doctor`: runtime paths/version, authority state, IPC latency, shell selection,
  model files/hash/load reason, permissions and actionable fixes; no secrets by default.
- Per-request trace IDs and stage timings; distinguish route failure, unavailable
  capability, model-load failure, policy rejection, child failure and cancellation.
- Error message template: what failed, whether anything ran, next action. Avoid
  generic “LLM unavailable” for unsupported requests or local commands.
- Remove dead menus and duplicated settings; one compact command reference.
- Tighten types on new contracts; replace broad catches incrementally with classified
  errors and logs. Do not automatically classify every broad catch as a bug.
- Local diagnostic export with explicit preview/redaction; no default telemetry upload.

**Acceptance:** ten seeded failure scenarios diagnose correctly; logs contain no
fixture secrets; status truthfully distinguishes ready/degraded/loading/failed;
new modules type-clean, no increased legacy debt; documentation matches commands.

### M6 — Delivery certification and beta (4–7 days + beta observation)

- Rebuild core-only wheels/bundles from the tested source; eliminate stale assets.
- Lock tested Python/native/model dependencies by platform; SBOM and verified hashes;
  authenticated release signatures and trust roots, not checksums alone.
- Fresh Windows standard-user install and Linux package/archive install; no developer
  PATH, preexisting venv or writable source tree assumed.
- Upgrade older config, interrupted install, repair, rollback, uninstall preserving
  user data; offline install from complete bundle. Certify MSI only after real tests.
- Default listeners off except local authority; if adapters ship, auth/origin/permission
  checks tested. Run dependency/SAST/signing checks on the actual release content.
- Two-week small beta with issue triage; no P0/P1 open and no regression in core flows
  before stable release. Roll back binaries without reverting user workspace changes.

**Acceptance:** clean-machine evidence, reproducible manifests, signed/version-matched
packages, upgrade/recovery tests, UI interaction evidence and published limitations.

## 6. Performance and quality gates

These are **proposed targets**, to calibrate on a named reference Windows laptop
and Linux machine. Measure p50/p95/p99 over enough repetitions, not a single fastest
run. Separate cold OS cache/model load from warm requests and child program runtime.

| Measurement | Initial target |
|---|---|
| Prompt usable without model | p95 <1 s warm; <2 s cold application startup |
| Local help/navigation dispatch | p95 <20 ms; p99 <50 ms on local filesystem |
| Exact action/manifest resolution | p95 <50 ms, excluding command execution |
| Warm model retrieval | p95 <300 ms on agreed CPU/model baseline |
| Cold model load | Separate progress/degraded state; never block deterministic commands |
| Cancel acknowledgement | <100 ms |
| Owned process-tree termination | p95 <2 s, or explicit diagnosed OS limitation |
| IPC status under saturated inference | p95 <50 ms or explicit bounded busy response |
| Resource safety | bounded queues/output/jobs; no growth after repeated complete/cancel cycles |
| Supported deterministic workflow corpus | 100% correct routing/argv/state contracts |
| Safety release corpus | zero unauthorized/duplicate executions; fail-closed negative tests |
| New core contracts | strict typing; no new lint/type debt |
| Coverage | critical policy/parser/lifecycle branches targeted near-total; whole retained core ratchets upward without exclusions |

A global 98% target is not discarded, but it is not the first milestone and cannot
replace fault tests, supported-workflow tests or independent model evaluation.

## 7. Test matrix and release checklist

- **Windows:** PowerShell 5.1 + current PowerShell 7, native ConPTY/Windows Terminal;
  CMD compatibility where promised; paths with spaces, Unicode, UNC, read-only dirs.
- **Linux:** Bash and supported Zsh, openpty, signals, process groups, symlinks,
  permissions, non-UTF-8 output handling. WSL tests complement, not replace, real Linux.
- **Modes:** interactive/batch, model absent/corrupt/cold/warm, authority absent/restart,
  two tabs/two clients, offline network, denied permissions, full/locked disk.
- **Safety:** literal shell metacharacters, malicious project scripts, model abstention,
  approval replay/expiry, changed context, plugin/adapter refusal where excluded.
- **Lifecycle:** Ctrl+C/EOF during load/run/output, child spawning grandchildren,
  stalled output reader, client disconnect, repeated daemon start, interrupted upgrade.
- **Migration:** cloud config + keys + env cannot activate inference; unrelated settings
  and secrets survive; removed commands are absent or return a precise retirement notice.
- **Distribution:** installed tests use installed paths and dependencies, not checkout
  imports; runtime/source/model versions agree; no retired modules imported at boot.

No stable release until M1–M3 gates, supported M4 workflows, diagnostics and M6
installation evidence are complete. Keep a machine-readable result per gate.

## 8. Execution rules and next work

1. First NS-001/002 cloud/agent retirement slice is implemented; finish remaining
   surface/docs pruning and fresh-package dependency/egress certification. Do this
   **before** adding capabilities or a new model.
2. Next: offline help and persistent-session spike, then command registry extraction.
3. Land fixes in small coherent changes with test evidence; no whole-file rewrite
   solely to reduce line counts; no new dependencies without a supported workflow.
4. Run fast contracts per change, Windows/Linux native suites for host changes,
   full Python/platform suites per milestone, installed-product tests for release.
5. Do not silently update current processes/packages while migration is unvalidated.
   Maintain per-milestone backup/rollback and report source-versus-installed state.
6. If evidence contradicts this plan, update the finding and acceptance criterion;
   avoid preserving obsolete features simply because their tests pass.

### Changes made during this planning pass

- Recorded the user-approved scope in `PRODUCT_DIRECTION.md`.
- Created inventory and bounded policy/timeout probes.
- Fixed native `cd -` to read the previous directory before changing history, and
  update it only after a successful cwd change. Added a real-dispatch regression
  for failed cd, previous-dir restoration and repeated toggling. Native 4/4 each pass.
- After planning, implemented the first NS-001/002 retirement slice described above.
  Scraping/harvesting/RAG retirement follows in the feature audit; wider feature
  pruning and packaging/certification gates remain open. No installer
  publication or production-readiness claim is made.
