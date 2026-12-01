# Global launch readiness — 11 November 2026

## Decision: NO-GO

> Latest: [completed unsigned Windows V2 candidate and verification limits](WINDOWS_CANDIDATE_CONTINUATION_2026_11_11.md). Public release remains **NO-GO**.

The current worktree is a **Windows/Linux x86_64 Python 3.12 candidate**, not a
global/marketplace release. Perfect software, universal safety, and arbitrary-English
accuracy cannot be guaranteed. No release, install, restart, signing, account access,
OS permission change or marketplace submission was performed in this audit.

The prior checkpoint and working changes were reviewed rather than treating old
builds or screenshots as current evidence. Existing user changes were preserved.
This report supersedes historical “production ready”, universal undo, broad-platform,
marketplace availability, latency and coverage claims elsewhere in the repository.

## Concrete work completed

- **Execution:** strict command-plan metadata and shared remote assessment; malformed
  assessor output/exceptions fail closed; SSH target validation and boolean confirmation;
  script/interpreter/substitution review; scope validation before builtin state changes;
  scope recheck for generated commands; literal PowerShell wrapper preservation.
  [Execution details and limitations](LAUNCH_EXECUTION_AUDIT_2026_11_11.md).
- **Packaging:** bounded canonical wheel ZIP/metadata validation; reject direct-URL
  dependencies before pip; version binding; strict supported target; installed module,
  model and native-extension origins; atomic no-replace archive publication.
  [Installer details and limitations](LAUNCH_INSTALLER_AUDIT_2026_11_11.md).
- **IPC/native:** stricter bounded JSON and fail-closed protocol decisions; PTY
  interrupted I/O/wait handling. Native and transport evidence are separate.
  [Native/IPC audit](LAUNCH_NATIVE_IPC_AUDIT_2026_11_11.md).
- **Evidence:** a 27-gate fail-closed inventory in
  `scripts/check_launch_readiness.py`, with regression tests. Source fingerprint
  includes dirty/untracked nonignored source, not only HEAD; report byte hashes and
  exact Windows/Linux candidate archive hashes are required. All missing gates block.
- **CI/docs:** preserve Python/native JUnit and coverage JSON as build artifacts;
  fail native CTest when no tests are discovered. Keep release workflow draft-only.
  README/security/reference notices no longer imply broad launch certification.

## Windows continuation (later on 11 November)

See [the current Windows checkpoint](WINDOWS_CANDIDATE_CONTINUATION_2026_11_11.md).
A permitted local runner subsequently completed **3,110 Python tests (39 skipped)**
and **4/4 native CTest targets**. Combined statement-plus-branch coverage was
**67.6463%** for that report; this is not the requested >98% gate. TypeScript
`tsc --noEmit` passed; the Python type ratchet retained 93 existing diagnostics.
These local successes supersede earlier environment blocks only for the specific
commands actually rerun; they do not qualify a clean installed machine.
The first portable bundle passed isolated-Python/model smoke but a PE dependency
check found missing app-local Microsoft C++ runtimes. A replacement with the exact
Microsoft CRT DLLs, genuine extracted runtime license, and native CLI guard is
being built and tested. The runtime EULA does not settle developer redistribution
rights; source license/provenance and human review remain required.

## Earlier fresh observed results

Evidence directory: `build/global_launch_audit_2026_11_11/` (local, git-ignored).

| Check | Observed outcome | What it does NOT prove |
|---|---|---|
| Focused combined units | 218 passed; no conftest or coverage, explicitly in-memory/contract checks | Full app authorization or system integration |
| Real local model benchmark | ONNX, verified artifacts, 80/80 catalog actions, all curated diagnostics passed | Independent held-out or novice-English accuracy |
| Model timing in this run | Load 2238 ms; encoder/search median 17.08 ms, p95 22.12 ms | End-to-end task or installed/other-hardware latency |
| Supported-runtime qualifier | **FAIL**, WinError 5 accessing its temporary workspace | No installed-runtime success inferred |
| Ordinary safety suite | **Blocked**, scope-service pipe access denied | None counted as passes |
| Full native IPC | **TIMEOUT** in sandbox transport test | Not a passing IPC integration |
| Fresh Windows PTY | Real ConPTY tests passed | Linux/macOS or complete application lifecycle |
| Repository Ruff | Passed | Runtime correctness |
| Typing | Strict 12-file check passed after installer fix; earlier full ratchet found 93 legacy diagnostics against budget 112 | Zero typing debt |
| Fresh native build | Five MSVC targets built; native unit and IPC contract-only tests passed | Full IPC/scope integration |
| Source packaging consistency | 13 declarations agree on 5.18.0 | Marketplace or release certification |
| Workflow YAML parsing | Passed | GitHub Actions execution |

No fresh full-suite coverage or independent held-out language percentage is available.
The existing source coverage gate is 60%; that is not the requested >98% launch gate.
The launch inventory requires **strictly greater than 98% statement-plus-branch
coverage**, without excluding failures or narrowing the source set to manufacture it.
Legacy typing debt remains; a ratchet pass is not a zero-diagnostic claim.
Fresh native build/test and type-check outcomes are retained in their logs/reports.

An escalation request was rejected because the approval service failed its review.
This is an environment/review failure, not a safety approval or a test failure in
the product itself. Restrictions were not bypassed; named-pipe and temporary-directory
integration remain blocked pending a permitted test environment.

## Required acceptance work (all open unless exact-candidate evidence says otherwise)

1. **Runtime + authorization:** complete ordinary suites and native IPC on Windows and
   Linux; negative tests for planning/denial, one-use approval, stale cwd/shell/plan,
   builtin changes, background launch, restart, cancellation and service loss. Local
   execution adapters are not an independent OS sandbox; verify all callers.
2. **Installation lifecycle:** build fresh complete bundles (do not reuse stale wheels);
   signature/provenance verification; offline install, launch, interrupted install,
   update, rollback and uninstall on clean supported machines. Preserve user data and
   prior working versions. Repeat with paths/spaces, locale, AV/EDR and standard users.
3. **Model:** independent versioned held-out corpus, at least 1000 requests including
   novice paraphrases/ambiguity/negation and unsupported actions; zero unsafe executions;
   both correct-or-safe-abstention and supported-task success >98%. These are distinct
   metrics; catalog recall and safe refusal cannot be substituted for task completion.
4. **Quality/security:** full-source >98% statement-plus-branch coverage; full tests,
   dependency/SAST checks, license/SBOM review, privacy/network observation, no secrets,
   accessibility and novice usability; no unresolved critical/high release findings.
5. **Supply chain/operations:** provision and independently verify signing identity,
   clean builder/provenance, response owner, vulnerability reporting/patch policy,
   recovery instructions, monitoring and rollback drills. Evidence hashes are not
   publisher authentication.
6. **Distribution:** independently qualify actual package-manager installation and
   ownership/submission requirements for each proposed channel, exact candidate hashes,
   and platform prerequisites. macOS/ARM64, optional MCP/IDE/WASM/remote adapters and VS
   Code marketplace publication are not certified by a Windows/Linux bundle.

## Evidence gate usage

Run only after candidate sources have stopped changing:

```powershell
python scripts/check_launch_readiness.py --evidence build/launch-evidence/manifest.json --init
python scripts/check_launch_readiness.py --evidence build/launch-evidence/manifest.json --output build/launch-evidence/decision.json
```

Initialization never overwrites. Fill the manifest with real relative report paths,
SHA-256 hashes, matching source/archive identifiers, explicit open-blocker inventory,
and gate status. Store evidence in an ignored directory so evidence does not change
the source fingerprint. Do not reuse old reports after edits or bless synthetic test
fixtures as qualification.

Format requirements are documented by `validate_report` and its unit tests:
coverage.py JSON with branches, JUnit without failures/errors/skips, installed-runtime
qualification JSON, model-regression JSON, and named reviewer/check attestations for
human-review gates. Current build scripts produce some reports; remaining check
harnesses and human qualification are still required.

The gate is an **inventory consistency check**, not an authenticated attestation
system: an operator could lie in a report/envelope. Reviewers must independently
validate provenance, complete source coverage, test significance, artifact bytes,
review authority and negative results. A complete inventory yields
`REVIEW_REQUIRED`, **never automatic launch authorization**. A missing/failed/stale
inventory yields `NO_GO` and a nonzero exit. It does not publish anything and is not
presented as a global-CI certification step.

## Evidence checker peer review

Added negative cases for aggregate/collection JUnit failures, unexecuted test status,
contradictory coverage totals, explicit open blockers and omitted source-input types.
Fingerprinting covers all Git-tracked and nonignored untracked files, streamed by hash.
Archive digests in the inventory remain operator assertions: this script does not
read candidate archive bytes or authenticate the report-to-artifact relationship.
