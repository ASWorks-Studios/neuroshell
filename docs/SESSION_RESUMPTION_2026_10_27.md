# Session recovery and continuation — 27 October 2026

## What the supplied session was doing

The supplied `codex-session-01a17cc8-3167-7d30-b08b-74c058c9c21a.md`
records an audit and implementation effort on NeuroShell's English-to-command
pipeline, local EmbeddingGemma integration, execution boundaries, and packaging.
The original request was much broader than a model-loading check: preserve the
user's targets and constraints, handle unsupported requests, enforce command
review consistently, and make installation and execution dependable.

The work had three distinct stages:

1. The [original audit](audit_2026_10_26/AUDIT_REPORT.md) identified 31 findings.
   It demonstrated that apparently high-confidence retrieval could select a
   destructive command for a read-only or directory-creation request.
2. The [hardening report](HARDENING_REPORT.md) records changes to approval,
   model manifests, index generation, training evaluation, delivery, and runtime
   defects. These changes were still uncommitted when this session resumed.
3. The unfinished [continuation plan](CONTINUATION_PLAN.md) addressed shell
   dialects, argument preservation, unsupported constraints, phrase retrieval,
   and multi-step validation. The supplied transcript ends immediately after
   another CMD quoting fix and Windows IPC edits. Those final edits had not
   been validated in the transcript. Its last regression log had two failures.

The work was interrupted repeatedly, with several `continue` messages and no
final verification/handoff. The existing source edits and model artifacts were
preserved. This continuation did not retrain or replace the model weights,
publish a release, or execute generated destructive commands outside controlled
test fixtures.

## Model interpretation

The bundled model is an embedding encoder used to retrieve from an 80-action
catalog. Python then validates and renders arguments; exact local routes and
configured generative providers provide other behavior. An embedding model does
not itself generate arbitrary correct shell programs. Catalog self-retrieval is
an integration check, not a measure of accuracy on unseen requests.

The live model again passed **80/80 catalog checks and 11/11 curated diagnostic
cases**, with verified artifacts and the ONNX backend. This run measured about
4.15 seconds initialization, 31.56 ms median encoder/search time, and 41.57 ms p95.
These are local measurements, not calibrated confidence or service guarantees.

## Additional defects repaired

### IPC transport and lifecycle

- Windows pipe I/O now uses explicit pointer-sized API declarations and
  cancellable overlapped operations. Idle clients and blocked response writes
  have deadlines; listener shutdown no longer needs a potentially blocking
  dummy client connection. Partial message byte counts come from the completion
  record, including immediate `ERROR_MORE_DATA` completions.
- Connection admission bounds active clients instead of queueing unlimited
  open handles. Private test endpoints exercise actual Windows pipes.
- Windows listeners request first-instance ownership and reject remote clients.
  A second local listener reports startup failure. POSIX cleanup only unlinks
  the socket owned by that server; the ownership test awaits a POSIX CI host.
- UTF-8 bytes remain intact across receive boundaries. Every newline-delimited
  Unix frame is size-checked, including later frames arriving in the same read.
  Malformed UTF-8 gets a protocol error. Invalid IDs are rejected and notifications
  with invalid parameters do not receive replies.
- Daemon startup creates one IPC listener. Failed module initialization no longer
  reports readiness. Tests no longer boot the entire application and bind its
  normal endpoint just to check translation.

### Planning and native client

- IPC agent plans validate every command through the shared assessment and
  sanitizer, retain risk/review requirements, and bind shell and directory.
  A blocked step invalidates the plan. Unresolved English is no longer returned
  as a raw command marked safe.
- AgentPlanner rejects malformed, unsupported, and overlong plans, uses the
  caller's context, and abstains when no plan can be generated. Execution checks
  the planned directory and uses the planned shell.
- AI pipe responses consume the actual `LLMResponse` object, including provider
  failures. The non-streaming fallback and stream-error paths retain errors.
- The C++ client bounds Windows reads and writes with cancellable operations,
  bounds POSIX socket I/O, discards partial/timed-out responses, and does not
  replay a request after a successful write and failed response.
- Native translation and plan responses use the existing JSON parser. Braces
  inside command strings no longer truncate steps; wrong response IDs, invalid
  confidence, missing review metadata, and blocked steps cannot become valid
  translations/plans.
- The native host supplies and uses the translation shell instead of guessing
  another interpreter from command text. Windows process creation uses Unicode
  APIs. Agent approval accepts explicit valid keys, applies the impact gate,
  masks output, and stops dependent steps on a skip or failure.

### Runtime interfaces and packaging

- Type checking exposed missing scope-status and learning-statistics APIs.
  These now report actual scope and persisted observations. `/scope clear`
  uses the existing reset API, invalid additions are reported, and `/status`
  no longer tries to iterate an `EngagementScope` object.
- Removed fabricated 100% correction accuracy and fixed-latency text from the
  learning-status display. Recorded successes are not called model accuracy.
- A build without `pybind11` previously succeeded while silently omitting the
  native extension. The build now requires its declared build dependency.
  The installed-wheel smoke test explicitly imports the compiled extension.

## Verification

Evidence is retained in `build/continuation_2026_10_27/` (ignored build artifacts).
The initial new IPC regressions reproduced 14 failing cases; those cases now pass.

| Check | Result / evidence |
|---|---|
| Final Python suite and coverage | **940 passed, 68 skipped; coverage 50.69%, below the required 60%**. Overall test command exits nonzero because of coverage. See `final_suite.txt`, `final_suite.xml`, and `final_coverage.xml`. |
| Focused final regressions | 170 passed, 2 skipped; `final_regressions.txt`. |
| Windows native build | Passed; `native_build.txt`. Output: `build/Release/NeuroShell.exe`. |
| Native tests | 2/2 suites passed, including new protocol and real transport tests; `native_tests.txt`. |
| Ruff | Passed; `final_ruff.txt`. |
| Type gate | Passed: 112 existing diagnostics within the 112 budget; three contract modules clean. `final_types.txt`. This is not a completely clean repository typecheck. |
| Real model | 80/80 catalog, 11/11 diagnostics; `resumed_model.json`. |
| Actual application startup | Ready in 10.53 s, no loading error, IPC disabled for isolation, directory-creation translation correct; `startup.json`. |
| Native wheel | `neuroshell-5.18.0-cp312-cp312-win_amd64.whl`; `wheel_build.txt`. |
| Installed-wheel smoke | Passed outside checkout imports; compiled extension, ONNX, web assets, catalog; `installed_smoke.json`. |
| Installed dependency consistency | Passed; `installed_dependencies.txt`. |

The final full run passed 940 tests with 68 skipped in 124.50 seconds,
but **failed the coverage gate: 50.69%, required 60%**. Coverage was not lowered
or excluded to make the gate pass. The native build still emits pre-existing
warnings; a successful build is not a warning-free build.

## Remaining work and next steps

1. Raise meaningful coverage of execution/orchestration, delivery, provider
   failures, and cancellation to the existing 60% gate. Resolve remaining
   interface/type debt rather than increasing its budget.
2. Validate the native interactive terminal with real commands and Unicode
   paths. The native transport tests are real, but do not exercise every UI,
   PTY, sandbox, or shell-routing branch. Exercise sustained mixed-client load
   and providers that stall during generation.
3. Run the POSIX-specific tests, Docker build, fresh Linux/macOS installations,
   browser interaction tests, and extension build in their required environments.
   Windows success does not certify those platforms.
4. Assemble a human-reviewed independent request set with expected actions,
   exact arguments, unsupported constraints, and abstentions. Evaluate both the
   retrieval component and complete Translator, separating harmful false matches
   from conservative rejections. The current curated cases are regression tests.
5. Validate the rewritten GPU training/export pipeline, compare against the
   pinned base model, review release dependencies/security checks, and provision
   model checksums/signing before a release. No GPU run or release was launched.

The rebuilt native executable and wheel are development artifacts. They have not
replaced the user's installed application or existing root executable. The
application is still a release candidate with explicit outstanding gates.

## Reproduce the checks on this Windows checkout

```powershell
./.venv/Scripts/python.exe scripts/run_tests.py tests -q --cov=. --cov-report=term
./.venv/Scripts/python.exe -m ruff check .
./.venv/Scripts/python.exe scripts/check_types.py
cmake --build build --config Release --parallel 2
ctest --test-dir build --output-on-failure -C Release
./.venv/Scripts/python.exe -m scripts.train.benchmark_inference --model-dir models/native_ai
./.venv/Scripts/python.exe -m pip wheel . --no-deps --wheel-dir build/candidate_wheels
```

The first command is expected to fail the coverage threshold until that work is
completed. Do not interpret its 940 passing tests as a passing release gate.
