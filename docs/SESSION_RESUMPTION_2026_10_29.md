# Session resumption — 29 October 2026

## Recovered scope and exact cutoff

Source: `../codex-session-01a1830d-ed5c-7241-b88d-99b0190502fe.md`.
The saved session continues the production-hardening effort, meaningful statement
and branch coverage above 98%, native C++ builds, and English-to-execution/model
verification. Extensive uncommitted work predates this continuation and remains
in place. No commit or release has been made.

The 28 October resumption report describes an earlier checkpoint: 1,445 Windows
tests, 1,456 Linux tests, and 60.7109% combined coverage. Work after that report
replaced PowerShell `-EncodedCommand` with correctly quoted `-Command` in Python
and C++, preserved single-quoted substitution literals, and repaired deletion and
package-selection behavior. Its native suites and 149 targeted Python tests had
passed, but those changes had not received a final full-suite/type check.

The actual cutoff was `tests/test_download_integrity.py`: **17 failures and six
passes**, with the downloader implementation still unrepaired. A fresh run
reproduced exactly that result. The absolute-backslash filename test also had a
fixture bug: it compared an already-replaced path to the original case label.
That test now exercises both separator conventions entirely inside its temp
directory.

## Changes in this continuation

- Downloads write to separate partial files. Length validation, optional expected
  SHA-256 verification, flushing, and successful atomic replacement precede a
  success result. A matching file size is never treated as proof of identity.
  Failed transfers and replacement errors preserve the previous destination.
- Resume uses downloader-owned metadata and a freshly checked digest of the
  partial bytes. The original URL, resolved resource URL, strong ETag, length,
  and partial-file size must match. Requests send `Range` with `If-Range`.
  A full 200 response restarts the transfer; inconsistent 206 ranges or validators
  are rejected. Missing/weak validators and corrupt metadata cause a fresh GET.
- Redirect identity is checked separately from ETags. A new regression reproduced
  a falsely successful mixed file when two different redirect targets shared an
  ETag and length; redirected resources now cannot share partial content.
- HEAD requests replace the previous unnecessary preliminary GET. Servers that
  return 405/501 use one GET, including its Content-Disposition filename. That
  fallback also has a reproduced-before/fixed-after regression.
- Server-suggested filenames are confined to one portable basename. Explicit
  filenames reject traversal, separators, device names, alternate data streams,
  and control characters. RFC 5987 UTF-8 names and quoted semicolons are supported.
- Per-destination OS locks prevent concurrent processes from sharing transfer
  state. State files reject symbolic and hard links. OS locks release on process
  exit; their small persistent lock files are deliberately retained to preserve
  cross-process locking identity.
- `download(..., expected_sha256=...)` accepts a 64-character hexadecimal digest
  for direct file URLs. Invalid digests and attempts to apply this option to an
  application/repository operation fail before dispatch.
- The interrupted executor changes had introduced a type error for an optional
  default shell. The call now normalizes the dialect with the existing helper,
  preserving the platform default. Platform-specific lock branches use guards
  understood by the type checker. The unchanged type budget is not increased.
- An older download mock lacked HTTP status and resolved-URL values. It now uses
  standard-library HTTP response objects for separate HEAD/GET responses; the
  behavioral download regressions use an actual local HTTP server.
- The full Windows run exposed a separate pipe rejection race. Windows discards
  unread output on `DisconnectNamedPipe`, so a successful error write followed
  immediately by disconnect could lose the reply. Actual delayed readers
  reproduced this for both invalid UTF-8 and excessive payloads. Rejected
  connections now retain the reply until peer closure or a fixed client deadline,
  discard further input without dispatch, and remain cancellable on shutdown.
  The deadline is checked even when reads complete immediately. A capacity-test
  helper also now accepts connection rejection during handle setup, which is a
  legitimate scheduling outcome of exceeding the connection limit.

## Verification

Artifacts are in `build/resumption_2026_10_29/`, excluded from version control.

| Check | Result |
| --- | --- |
| Reproduced interrupted download failures | 17 failed, six passed |
| Final Windows download suite | 62 passed, three symlink tests skipped |
| Earlier combined targeted Windows run | 161 passed, four skipped |
| Earlier combined targeted Linux run | 154 passed |
| Native C++ build and suites | 3/3 passed on both Windows and Linux |
| Windows native English execution | 125/125 passed |
| Linux native English execution | 101/101 passed |
| Full Windows suite | 1,570 passed, 31 skipped in 265.02 seconds |
| Full Linux suite | 1,570 passed, 13 skipped in 185.31 seconds |
| Windows statement + branch coverage | 61.0954%, passes unchanged 60% gate |
| Windows statement / branch coverage | 64.5034% / 51.0379% |
| Final IPC checks | Windows: 42 passed, one skipped; Linux: 33 passed, 10 skipped |
| Ruff and type gate | Passed; 108 legacy diagnostics against the unchanged 112 budget |
| Rebuilt wheel / installed-package smoke | Passed, including actual ONNX and C++ extension |

The final full-suite logs are `full_windows_final.txt` and `full_linux_final.txt`.
Fresh coverage is in `coverage_windows_final.json`, with `gap_final.json` counting
the remaining outcomes. The first full Windows run had 1,565 passes and two
failures: the HTTP mock and the real IPC
race above. Its initial 61.0778% coverage describes that failing run. The first
Linux run had 1,569 passes and only the mock failure; the corrected full run
passed. The later pipe fix changes Windows-only behavior; its final Linux IPC
check collects three new Windows-only regressions as additional skips.

The wheel is
`build/resumption_2026_10_29/wheels/neuroshell-5.18.0-cp312-cp312-win_amd64.whl`,
SHA-256 `a399e055458969e021d96c3e1b8a46cce4ea1050a33867ab0da8bb2c92ec0732`.
`installed.json` confirms imports from the isolated installation, packaged assets,
the compiled extension, and verified ONNX readiness with the 80-action index.

The tested native executables are `build/Release/NeuroShell.exe` and
`/tmp/neuroshell-native-build-20261028/neuroshell`. The repository-root
`NeuroShell.exe` is an older artifact and has not been replaced or installed.

## Remaining work and practical limits

The **above-98% coverage objective remains open**. At this revision, 21,629 of
35,402 statement/branch outcomes are covered. Exceeding 98% requires **13,065
additional covered outcomes**; 9,386 statements and 4,387 branch outcomes are
uncovered. Keep the source set, exclusions, branch measurement, and 60% CI gate
unchanged. Use fresh coverage data after code changes; coverage is separate from
English accuracy. No new training was run.

Continue with behavior and failure-path testing in `main.py` (1,994 missing
outcomes), execution (343), smart-open (290), providers (285), scraping (262),
IPC (257), context (253), and translation/download routes (246 each). These
figures describe this revision and do not replace a fresh measurement after edits.

The PowerShell CLIXML issue listed in the previous report is repaired and covered
by actual interpreter tests. macOS, Docker runtime, graphical rendering, sustained
interactive native usage, independent English evaluation, and GPU training/export
validation remain unverified. The installed encoder retrieves from 80 recipes;
curated successes do not establish arbitrary English comprehension.

Unknown-length HTTP bodies can only be checked against a caller-provided digest;
normal EOF alone cannot prove that a server intended to send more bytes. Strong
ETags establish HTTP representation identity, not publisher authenticity. Legacy
final files are never resumed because their origin is unproven. Failed partial
files and small lock sidecars remain next to the destination for safe retries.
Concurrent destinations are supported; concurrent attempts at the same destination
return a clear failure. Real FTP-server behavior has not been exercised here.

Reproduction commands, from the repository root:

```text
.venv/Scripts/python.exe scripts/run_tests.py tests/test_download_integrity.py -q --tb=short
.venv/Scripts/python.exe scripts/run_tests.py tests -q --tb=short --cov=. --cov-report=term --cov-report=json:build/resumption_2026_10_29/coverage_windows_final.json
.venv/Scripts/python.exe scripts/analyze_coverage.py build/resumption_2026_10_29/coverage_windows_final.json --output build/resumption_2026_10_29/gap_final.json
.venv/Scripts/python.exe -m ruff check .
.venv/Scripts/python.exe scripts/check_types.py
cmake --build build --config Release --parallel 2
ctest --test-dir build -C Release --output-on-failure
.venv/Scripts/python.exe scripts/verify_english_execution.py --host build/Release/NeuroShell.exe --output build/resumption_2026_10_29/native_english_windows.json
```

The Linux environment remains `/tmp/neuroshell-validation-clean-20261028/` in
Kali WSL. Use the lowercase `neuroshell` binary in the Linux build directory.
