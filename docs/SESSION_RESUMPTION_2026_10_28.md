# Session resumption — 28 October 2026

## Recovered objective and cutoff

Source: `../codex-session-01a18032-5a52-71b2-8afa-ed16bb97dba5.md`.
The continuing request is to harden NeuroShell, raise meaningful statement and
branch coverage **above 98%**, rebuild the C++ app, and verify English requests
through model integration and actual execution. Coverage and English accuracy
are separate measurements. No finite curated corpus establishes that arbitrary
English commands will be understood correctly.

The transcript stopped after argument-preserving code-runner changes and a
131-test targeted run. Its last full Windows result was 1,295 passed, 28 skipped,
with 58.3999% coverage. The earlier audit's 1,100 tests and 55.28% describe an older
checkpoint. At resumption, the working tree contained additional settings,
output-inspection, and runner changes not recorded in the transcript; these were
preserved. The recovered native and type logs contained failures that had not
been rerun after later fixes.

The fresh baseline measured **60.6131%**, with **1,410 passed, one failed, 28
skipped**. It passed the unchanged 60% coverage gate, but the test suite failed.
The failure assumed that a long command appeared intact in a dashboard panel
which intentionally abbreviates and wraps text. The corrected regression uses
short literal markup tokens and checks the panel's text separately from layout.

## Work completed in this resumption

- Configuration and profile writes now serialize before touching an existing
  file, write and flush a temporary file, and atomically replace the destination.
  Failed serialization or replacement preserves the previous file and cleans up
  the temporary file. Unicode uses explicit UTF-8. Missing TOML support raises an
  error instead of returning as though saving succeeded.
- Profile names must be single portable filenames. Separators, traversal, drive
  prefixes, control characters, Windows reserved names, and trailing dots are
  rejected for both loading and saving profiles.
- Secret storage errors propagate to callers, with the prior in-memory secret
  restored on failure. The encrypted secrets file also uses atomic replacement.
- Master-key initialization publishes a complete key without replacing an
  existing one. Four synchronized first-use callers reproduced four different
  keys before the fix; they now share the same stored key. Unreadable keys are
  preserved and errors propagate. Corrupt keys cannot encrypt new credentials.
  Publication uses an atomic hard link; filesystems lacking hard-link support
  report an error rather than proceeding with an unpersisted key.
- Settings are prepared separately and applied to the live configuration only
  after persistence succeeds. Existing section objects retain their identity.
  Settings and onboarding show storage failures, keep the window open, and avoid
  success callbacks. The credential file and configuration file are separate
  transactions: a credential saved before a later configuration-write failure
  remains stored, allowing retry; this is not a crash-atomic two-file transaction.
- Code execution rejects invalid argument containers before starting a compiler.
  Python environment discovery selects the host's executable layout. C/C++ use
  the executable path resolved by tool discovery. Zig's `--` separates program
  arguments from compiler options. Real C and C++ programs verify that spaces and
  shell characters arrive as one literal argument on Windows and Linux.
- Pager platform guards and explicit clipboard types remove four new/existing
  Windows type diagnostics. The clipboard regression now checks the actual
  platform encoding, instead of decoding Linux UTF-8 output as UTF-16.

The prior session's confirmation, history, project-audit, native-routing, and
argument-literal changes are retained and included in the full verification.

## Verification evidence

Artifacts are under `build/resumption_2026_10_28/` (ignored build output).

- `windows_baseline.txt`, `coverage_windows.json`, `gap_baseline.json`: fresh
  baseline and exact uncovered-outcome count.
- `persistence_before.txt`, `master_key_before.txt`, `runner_before.txt`: reproduced
  failures before the corresponding fixes.
- `targeted_windows.txt`: **151 passed**.
- `targeted_linux.txt`: **150 passed, one Windows-only test skipped**.
- `native_build_windows.txt`, `native_tests_windows.txt`: rebuilt host; **3/3
  native suites passed**.
- `native_build_linux.txt`, `native_tests_linux.txt`: rebuilt Linux host; **3/3
  native suites passed**.
- `native_english_windows.json`: **125/125** actual native execution outcomes.
- `native_english_linux.json`: **101/101** actual native execution outcomes.
  These exercise the compiled host, isolated IPC, verified local ONNX model,
  literal filenames, and abstention for unsupported constraints. The reports
  distinguish native English routing from translated commands executed under
  each available shell.
- `lint.txt`, `types.txt`: Ruff passed; **108 legacy diagnostics against the
  unchanged 112 budget**, and three strict contract modules clean.

Final verification:

| Check | Result |
| --- | --- |
| Full Windows suite | **1,445 passed, 28 skipped** in 248.62 seconds |
| Full Linux suite | **1,456 passed, 13 skipped** in 165.30 seconds |
| Windows statement + branch coverage | **60.7109%**, passes the unchanged 60% CI gate |
| Windows statement coverage | **64.1489%** |
| Windows branch coverage | **50.5619%** |
| Curated translation diagnostics | **260/260** expected outcomes |
| Catalog constraint diagnostics | **1,280/1,280** expected abstentions |
| Native suites | **3/3 on Windows; 3/3 on Linux** |
| Native English execution diagnostics | **125/125 on Windows; 101/101 on Linux** |
| Lint and type budget | Passed; 108 diagnostics against 112 budget |
| Packaging consistency | 13 version declarations agree on 5.18.0 |
| Windows wheel and installed smoke | Passed, including ONNX and compiled C++ extension |

The full-suite logs are `windows_final.txt` and `linux_final.txt`. Fresh coverage
is in `coverage_windows_final.json`, with `gap_final.json` explaining uncovered
outcomes. `english_diagnostics.json` and `english_constraints.json` are curated
diagnostics, not an independent accuracy estimate. The actual model status is
verified and ready, using ONNX INT8, the 80-action index, and the manifest's
256-dimensional output contract.

The wheel is
`build/resumption_2026_10_28/wheels/neuroshell-5.18.0-cp312-cp312-win_amd64.whl`,
SHA-256 `019c6a4d33fee2bb9a3d3fed62660f7f49c0b22e56c5786887690ab276cad598`.
The normal isolated PEP 517 build installs the declared build dependencies. An
initial `--no-build-isolation` attempt failed because the runtime venv lacks
`pybind11`; the isolated build succeeded without changing runtime dependencies.
`installed.json` confirms imports from the isolated environment's `site-packages`,
compiled extension, packaged assets, and the actual verified ONNX model. Model
weights remain external to the wheel.

## Outstanding work

The **above-98% target is not met**. The final measurement needs **13,113 additional
statement/branch outcomes** above that target at its source revision: 21,349 of
35,165 outcomes are covered, with 9,417 statements and 4,399 branch outcomes still
uncovered. The current
analysis tool reports the exact count for each fresh revision; do not append
coverage data collected before source changes. The source set, exclusions, branch
measurement, and 60% CI gate remain unchanged.

Prioritize the gaps recorded in the latest coverage JSON: application routes in
`main.py`, command execution, downloads, smart-open, providers, IPC, context, and
translation. Exercise real behavior and failure outcomes; do not write assertions
that merely mirror implementation or count catalog self-retrieval as independent
intent accuracy. Desktop widget callbacks are tested headlessly; actual graphical
rendering, macOS, Docker-dependent delivery, sustained native interaction, and
independently reviewed English requests still require validation.

Review of the passing native-execution reports also exposed a remaining Windows
PowerShell display defect: `-EncodedCommand` serializes redirected progress and
error records as CLIXML. The host displays that XML. The disposable
`probe_powershell_output.py` reproduces it with synthetic progress and an error.
Adding `-OutputFormat Text` or `-InputFormat Text` does not fix it on this runtime.
Invoking a decoded script block through `-Command` gives plain error output, but
also changes the tested failure's exit status from 1 to 0. That alternative was
not applied. The next native fix should decode these streams, or preserve exact
exit and script semantics under a proven alternative launch method. These
diagnostics currently validate execution effects and exit codes, not clean
presentation of all PowerShell streams.

Reproduction commands, run from the repository root:

```text
.venv/Scripts/python.exe scripts/run_tests.py tests -q --tb=short --cov=. --cov-report=term --cov-report=json:build/resumption_2026_10_28/coverage_windows_final.json
.venv/Scripts/python.exe scripts/analyze_coverage.py build/resumption_2026_10_28/coverage_windows_final.json --output build/resumption_2026_10_28/gap_final.json
.venv/Scripts/python.exe -m ruff check .
.venv/Scripts/python.exe scripts/check_types.py
cmake --build build --config Release --parallel 2
ctest --test-dir build -C Release --output-on-failure
.venv/Scripts/python.exe scripts/verify_english_execution.py --host build/Release/NeuroShell.exe --output build/resumption_2026_10_28/native_english_windows.json
```

The Linux checks use Kali WSL and the existing isolated Python environment
`/tmp/neuroshell-validation-clean-20261028/`, with the native build under
`/tmp/neuroshell-native-build-20261028/`. These paths are local verification
environments, not installation requirements. No commit or release was made.
