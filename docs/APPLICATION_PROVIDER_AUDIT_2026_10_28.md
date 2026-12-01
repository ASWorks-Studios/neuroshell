# Application, provider, and plugin audit — 28 October 2026

This continues the [English execution audit](ENGLISH_EXECUTION_AUDIT_2026_10_28.md).
It records application behavior tested after that checkpoint; it does not certify
arbitrary English understanding or complete shell compatibility.

## What a plain-English request does

The C++ executable hosts native terminal/execution functionality and communicates
with Python services for intelligence. The Python application also has its own
interactive routing and execution paths. Testing the translator alone does not
test either complete application surface.

The default local encoder retrieves from an 80-recipe catalog. Deterministic
translation, literal argument binding, workspace resolution, and configured
language-model providers add other routes. None of those establishes that any
random English sentence can be accurately executed.

The new application tests use the real intent classifier, entity extractor, and
translator, replacing the final process boundary with a recorder. For example:

| Input with Bash selected | Observed application outcome |
| --- | --- |
| `could you please create file "Quarter  Two.txt"` | Offers `touch -- 'Quarter  Two.txt'`, preserving the two spaces. Execution requires acceptance. |
| `create file "before dry-run.txt"` | Preserves the quoted filename; its words are not interpreted as constraints. |
| `create file "Quarter  Two.txt" after I confirm` | Selects no execution command. |
| `list files in dry-run mode` | Selects no execution command. |
| `explain rm -rf /` | Routes to the explanation feature without executing the command. |
| `time rm -rf /` | Cannot bypass the shared execution assessment. |

These are behavioral regression cases, not a held-out accuracy estimate. Real
execution of literal filenames on available shells is covered by the earlier
English execution tests. Real-user intent evaluation remains a release task.

## Implemented corrections

### Application execution

- Timed commands, chain steps, agent steps, and scanner commands use the shared
  command assessment. Missing, failing, or invalid safety services cannot silently
  permit execution. A denied required step stops a chain or agent plan.
- Side-effect declarations and low confidence survive translation into execution.
  The execution method returns its actual result; history records the executor's
  cwd. Scan discovery and generated-script saving use that same session cwd.
- Conditional, exclusion, preview, and explanation requests are checked before
  English convenience handlers extract partial targets. Explicit explanation
  syntax remains available. This is a lexical guard, not a universal intent model.
- Request traces finish on both normal return and handler exceptions. Translation
  no longer temporarily replaces a shared provider method to animate a spinner.
- Application tests exposed and corrected an entity-extractor interface mismatch
  in the initial refactor. The final tests exercise the real component boundary.
- Generated script paths are quoted for the selected invoking shell. Offline
  template descriptions are literal text, including `$()` and backticks. Save
  rejects path components and preserves existing files instead of overwriting.

### Provider requests

- OpenAI, OpenRouter, and Gemini select their own credentials. Their default
  endpoints no longer inherit the Ollama localhost endpoint; custom endpoints
  remain supported. Configured Groq model names are retained.
- Recognized secrets are redacted from cloud message/system payloads at the
  transport boundary. Local literal command arguments and original conversation
  text remain intact. Redaction is pattern based, not a guarantee to detect every
  possible secret. Tests use synthetic tokens and mocked HTTP/SDK transports.
- Explicit temperature `0.0` and configured output limits are respected. An
  explicit zero retry limit makes one attempt without backoff. Cache keys include
  temperature and output limit. Configured cloud chat receives the conversation
  history and uses the selected provider.
- Stream cancellation and consumer errors propagate to the caller; partial
  output cannot trigger a replacement response from another provider. Stream
  handles close on success, failure, and cancellation. OpenAI-compatible and
  Anthropic streaming entry points still deliver one completed response; they
  do not yet implement incremental HTTP streaming.
- JSON parsing accepts complete objects without manufacturing a command,
  confidence, or side-effect flag from incomplete output. Native retrieval is
  still distinct from conversational generation.

### WASI plugins

- Valid WAT with Windows line endings, leading whitespace, or comments is accepted.
  Enabling the optional runtime exposed 12 failures hidden by earlier skips.
- Output capture uses bounded buffers during execution. Exceeding the per-stream
  byte limit produces a failed result. The fuel limit bounds a module which keeps
  writing after its captured output is full.
- WASI exit status zero is successful; nonzero exit status is reported. Corrupt
  manifests return a structured failure. Store resources are closed before
  temporary stdin files are removed.
- Relative filesystem grants bind to the manifest's installation directory while
  preserving guest paths. Tests run actual WASM modules: absent/read-only grants
  cannot create files; a write grant can, even after the host cwd changes. Legacy
  relative grants without a stored base require reinstall.
- The developer dependencies and CI test job install the optional WASI runtime so
  these tests are exercised instead of silently skipped.

### Test measurement

The installed pytest-cov 7 toolchain no longer automatically measures Python
subprocesses. Coverage's subprocess patch is now enabled, with compatible
developer/CI dependencies. Existing packaging CLI tests then cover **86.34%** of
their checker, previously measured as zero. Coverage exclusions and the **60%**
gate are unchanged. The same exclusions are also applied at report time because
subprocesses exiting from a different cwd otherwise add the test files themselves
to the denominator. Old measurements are not appended after source line changes.

## Verification

| Check | Result |
| --- | --- |
| Full Windows Python suite | **1,100 passed, 28 skipped** |
| Full Kali WSL/Linux Python suite | **1,113 passed, 11 skipped** |
| Final statement + branch coverage | **55.28%; FAIL against 60%** |
| Provider client coverage | **64.81%** |
| WASI runtime coverage | **85.43%** |
| Packaging checker coverage | **86.34%** |
| Ruff | Passed |
| Type gate | 3 strict modules clean; existing **112 diagnostics / 112 budget** |
| Windows wheel build | Passed, includes compiled C++ extension |
| Installed-wheel smoke | Passed with checkout imports excluded, actual ONNX backend ready, 80 actions, C++ extension and packaged assets present |

Evidence is under `build/english_validation/`:

- `providers_before.txt`: 25 provider-contract failures and 12 plugin failures
  reproduced before their fixes; 32 cases passed.
- `application_before.txt`: the initial 13 application-contract failures.
- `app_routes.txt`: 29 final application/script cases passing, including the real
  entity-extractor/translator boundary and actual script execution.
- `windows_final.txt`, `linux_final.txt`: full-suite execution results. The first
  Windows report included test files from subprocess discovery; its raw 44.88%
  figure is superseded by the corrected report of the same fresh measurement.
- `coverage_final.json`, `coverage_final_report.txt`: corrected report, same
  intended source set and unchanged 60% requirement; no stale coverage appended.
- `types_final.txt`, `wheel_final.txt`, `install_final.txt`, `installed_final.json`:
  type, delivery, and installed-runtime evidence.

The wheel is
`build/english_validation/hardened_wheels/neuroshell-5.18.0-cp312-cp312-win_amd64.whl`,
SHA-256 `80909147795bc7331046b5709d279428bf8a11850f8cf38908c4cf9583456b6b`.
The ONNX model is verified from the existing model directory, not embedded in
that wheel. The standalone C++ host was not changed in this continuation; its
earlier native suite and shell-execution results remain in the linked audit.

To reproduce the fresh coverage measurement:

```text
python scripts/run_tests.py tests -q --tb=short --cov=. --cov-report=term --cov-report=json
python -m ruff check .
python scripts/check_types.py
```

The coverage command is expected to return nonzero until the 60% gate is met.
Provider tests use mocks rather than paid network requests. macOS was not run.

## Remaining production gates

- Meet the unchanged coverage requirement through meaningful behavioral tests;
  **55.28%** remains below **60%**. Application/UI workflows still contain large
  gaps despite the new execution-contract coverage.
- Evaluate independently reviewed English requests, including unsupported and
  ambiguous cases. Curated diagnostics and catalog retrieval do not establish
  arbitrary-user accuracy.
- Run on actual macOS and validate Docker-dependent workflows, clean deployment,
  sustained native interaction, TUIs, process cancellation, and concurrent load.
- Continue reviewing legacy convenience routes, Windows/WSL forwarding and shell
  state semantics. These tests do not establish complete PowerShell, CMD, Bash,
  Zsh, or macOS utility compatibility.
- Remove the existing type debt. The budget gate prevents growth; passing it is
  not equivalent to a clean whole-project type check.

No release, deployment, publication, or commit is performed by this continuation.
