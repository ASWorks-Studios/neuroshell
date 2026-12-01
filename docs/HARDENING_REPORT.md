> **Historical/design reference — not current release certification.**
> Consult [the current documentation index](README.md),
> [product scope](PRODUCT_DIRECTION.md), and
> [launch assessment](GLOBAL_LAUNCH_READINESS_2026_11_11.md) first. Earlier
> capability, performance, installation and availability claims below may be
> superseded. Do not use retired browser, cloud or agent setup instructions.

# Engineering hardening report

For the subsequent session recovery, additional fixes, and latest verification,
see [27 October session continuation](SESSION_RESUMPTION_2026_10_27.md).

This work continues the [31-finding audit](audit_2026_10_26/AUDIT_REPORT.md).
Changes are implemented locally and preserve the pre-existing working-tree edits.
Backups of the original changed files and model index/catalog are under
`build/before_hardening_2026_10_27/`. No release, deployment, or Kaggle training job
has been published or launched.

**The application is a hardened release candidate, not a certified production
deployment. The existing model runs, but its unseen-request accuracy is not
established.** The original audit demonstrated dangerous interpretation errors;
passing exact catalog checks must not be used to claim that the model is perfect.

## Implemented behavior

- Web commands require an authenticated preview and a single-use, expiring approval
  bound to command, shell, working directory, and session. Execution reassesses the
  plan. Missing credentials or assessment services fail closed.
- IPC/native translation retains risk and confidence. Unchecked native translation
  fallbacks were removed. Remediation commands pass through the same assessment
  and confirmation gate as initial agent steps.
- Negations, missing consequential arguments, and unsupported constraints trigger
  clarification. Exact supported commands precede approximate retrieval. Required
  slots are validated and shell-quoted; targets are no longer silently invented.
- Shell execution drains both streams with a deadline and bounded capture. Web work
  has bounded admission, per-session cancellation and cwd, and cannot launch detached
  background jobs. Cancellation before worker startup is retained.
- Native/airgap inference avoids implicit cloud fallback. Cached corrections retain
  target spelling, shell, and directory. Failed history embeddings no longer shift
  commands out of alignment with their vectors.
- A versioned 80-action source catalog replaces divergent registries. Index rebuilds
  use the actual ONNX encoder, stage writes, and preserve the previous index on
  failure. Model manifests bind tokenizer, model, catalog, and index. Readiness
  checks the tensor contract and runs a real encoder/index probe.
- Training now retains template provenance, groups equivalent-command aliases for
  holdout, uses explicit negative examples, saves full checkpoints, and includes
  baseline, export-parity, and quantized-retrieval gates. This new training/export
  path has not yet completed a GPU run.
- Wheels include the C++ extension, application modules, web UI, and training
  catalog. Releases assemble offline wheel/model bundles, depend on quality checks,
  require a reviewed model checksum and signing key, and produce drafts.
- The VS Code extension verifies downloads before replacement, installs into a new
  directory, and stops executing raw queries when translation fails. Generated
  commands are inserted for review rather than immediately executed in an arbitrary
  active terminal.
- Additional runtime fixes cover Unicode/concurrent LSP framing, bounded pending
  LSP requests, missing scan persistence/formatting APIs, code-runner argument names,
  background-capacity results, uninstaller result filtering, and token-statistics
  lock re-entry.

## Original finding disposition

“Implemented” means the identified path changed and has local checks. It does not
imply exhaustive correctness over every shell, deployment, or natural-language input.

| Finding | Disposition |
|---|---|
| F01 interpretation/confidence | Guards and exact-routing precedence implemented; independent threshold calibration remains. |
| F02 dangerous web execution | Preview/approval/reassessment protocol implemented and exercised with mocked execution. |
| F03 web authentication/origin | Missing-key denial, constant-time key comparison, and Origin checks implemented. |
| F04 IPC/native risk loss | Main translation path preserves and enforces risk; Windows host builds and tests. |
| F05 remediation bypass | Initial commands and repairs use the shared gate. |
| F06 sanitizer rejection | Rejection no longer restores the unsafe original command. |
| F07 guessed/lost slots | Required-field validation, quoting, and conservative constraint handling implemented; catalog coverage remains limited. |
| F08 streaming timeout | Concurrent bounded readers, deadlines, and cancellation implemented and tested with real benign child processes. |
| F09 offline routing | Provider inference gates and local-only semantic model loading implemented; explicitly requested network commands are still network operations. |
| F10 stale correction target | Exact target/case keys implemented; Translator caches also bind shell and directory. |
| F11 incompatible rebuild | Hash-vector rebuild removed; actual production encoder and atomic index replacement used. |
| F12 training evaluation | Template holdout, base-model comparison, explicit negatives, and quality gates implemented; real training validation pending. |
| F13 misleading augmentation | Behavior-changing suffixes removed; rows deduplicated and template provenance retained. Existing weights were not retrained. |
| F14 runtime packaging | Wheel smoke test passes; complete release-bundle path implemented, pending actual platform release runs and package-manager alignment. |
| F15 discovery/readiness | Override precedence, manifest validation, load errors, backend status, and actual inference probe implemented. |
| F16 nonexistent fallback import | Unchecked shell-built native fallback removed. |
| F17 runtime NameErrors | Missing imports fixed; further missing API calls found by type review also repaired. |
| F18 fallback coordinates | Deterministic shared coordinates and explicit dense-backend failure handling implemented. |
| F19 release gates/signing | CI dependency and signing requirements wired; secrets and reviewed model archive still need provisioning. |
| F20 correction ID collision | UUID identifiers and transactional consolidation implemented. |
| F21 response object/string | Repair path reads response success/text and gates the resulting command. |
| F22 reproducibility/export | Direct dependency pins, model revision requirement, seeds, checkpoints, complete-stack export, and parity gates added; GPU/export validation remains. |
| F23 catalog drift | Source catalog, runtime JSON, and database aligned to 80 actions; a richer formal action schema remains an enhancement. |
| F24 invented telemetry | Native inference latency/backend reporting corrected; some legacy local-route timing constants remain. |
| F25 ineffective benchmark | Production encoder, exact actions/arguments, abstentions, latency statistics, and nonzero failure exit implemented. |
| F26 shared state/resources | Isolated web state, caller-directory translation, bounded terminal workers/queues, and disconnect cancellation implemented; sustained load testing remains. |
| F27 missing frontend | Versioned static web application added and packaged; JavaScript syntax checked, interactive browser validation remains. |
| F28 Docker build | Wheel-based multi-stage build replaces missing inputs and masked failures; local Docker daemon unavailable, so image build not verified. |
| F29 environment-dependent tests | Isolated runner, mocked Kaggle tests, installed-wheel smoke, and explicit real-model diagnostics added. Platform/optional tests still skip locally. |
| F30 complexity/silent failures | Shared contracts and visible critical errors reduce duplication; large orchestration modules and remaining type debt still need work. |
| F31 misleading dense-RAG claim | Documentation now describes actual BM25/token-overlap behavior; dense RAG integration is not claimed. |

## Verification evidence

Earlier outputs are retained under `build/`; the subsequent continuation records
its exact evidence paths in [the session report](SESSION_RESUMPTION_2026_10_27.md).
The original audit evidence remains separate. The full-suite, coverage,
dependency-audit, and installed-wheel results
must be read together; a passing unit suite alone is not a release approval.

The real local INT8 model currently passes **80/80 catalog retrieval checks** and
**11/11 curated action/argument/abstention diagnostics**. A measured run reported
26.2 ms median and 32.7 ms p95 encoding/search latency, with 3.77 s initialization.
These are machine-specific diagnostics, not held-out accuracy or a latency SLA.

Ruff and the three new execution/artifact contract type checks pass. Remaining
mypy findings are explicitly budgeted by module/error in `scripts/type_debt.json`;
the budget is reduced as issues are fixed and rejects increases. Its legacy
baseline targets `win32` for reproducibility across CI hosts. It must not be
described as a fully clean repository type check.

## Remaining production gates

The [28 October English/execution audit](ENGLISH_EXECUTION_AUDIT_2026_10_28.md)
adds actual Linux native and Python validation, native batch fixes, and broader
constraint diagnostics. It supersedes earlier platform-status statements here;
real macOS and Docker execution are still pending.

1. Run the updated training/export pipeline on a pinned GPU environment and compare
   against the unchanged base model using a human-reviewed, independent test set.
   Review destructive false positives, unsupported requests, exact target retention,
   and abstention rates separately. Do not optimize for training loss alone.
2. Run Docker and fresh Linux/macOS installation tests, then exercise signed bundle
   installation and rollback. Existing external package-manager recipes need review
   against the new runtime ZIP layout before publication.
3. Provision the reviewed model archive and release signing keys. The extension
   currently trusts GitHub HTTPS and asset digests; independent detached-signature
   verification remains to be integrated into that client.
4. Complete interactive browser and sustained multi-client tests, including slow
   consumers, provider failures, cancellation, and process-tree teardown.
5. Resolve remaining typing/interface debt and any failing coverage or dependency
   security gate. Preserve the gates rather than suppressing failures to publish.

See [production operation instructions](PRODUCTION.md) for installation,
authentication, model staging, test commands, and release configuration.
