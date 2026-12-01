# Native/Python wiring audit — 29 October 2026

## Scope and recovered state

Continues `SESSION_RESUMPTION_2026_10_29.md` and the saved session
`../codex-session-01a1830d-ed5c-7241-b88d-99b0190502fe.md`. The original interrupted
download-integrity repair was completed in the preceding checkpoint. This audit
addresses the user's next priority: dependable Python features in the C++ app,
accurate failure reporting, and removal of redundant execution paths. Existing
uncommitted work remains intact. No commit, external publication, or release was
performed.

## Implemented changes

- A registered Python feature entrypoint supplies download, scrape, harvest,
  run, delete, uninstall, read, inspect, table, JSON, and arrange operations.
  Native `--feature` arguments are literal data and retain Python exit codes.
  Direct execution and interactive PTY execution both preserve Unicode, empty
  arguments, spaces, quotes, and shell metacharacters.
- Native runtime selection is shared by feature execution and daemon startup.
  It supports adjacent bundle virtual environments, verified source checkouts,
  explicit absolute runtime/root overrides, and absolute PATH entries. It no
  longer probes the caller's project for a virtual environment. Python runs
  with `-I -X utf8`, excluding the caller's cwd and PYTHONPATH from module lookup.
  Python-generated downloader/scraper/harvester commands also use the actual
  runtime and selected shell, so they work outside the checkout.
- Windows command lines convert UTF-8 to UTF-16. Interactive feature commands
  use direct process argv instead of another CMD interpretation. ConPTY explicitly
  selects console standard handles: without this, the Windows Python venv
  redirector bypassed the PTY, producing EOF on input and writing into the
  caller's pipes. A real ConPTY regression exercises input, Unicode, exact argv,
  and exit status. Keyboard forwarding now handles UTF-16 surrogate pairs,
  repeated keys, navigation keys, and AltGr text.
- Windows detached daemon creation whitelists only its NUL handle. The previous
  broad inheritance leaked captured output handles into a long-lived daemon;
  a real `--slash` auto-start test hung after the native host exited. The repaired
  test uses a private endpoint and cleans up only processes with that endpoint.
  Async startup owns its IPC client instead of retaining a caller's reference.
- Slash responses validate JSON-RPC version, response ID, handled/output/error
  types, and distinguish empty success from failure. UI error reporting records
  request-local errors. Unknown slash commands and failed Git status now return
  failure to the native CLI. The string `error` in ordinary output is harmless.
- Request context uses context variables for cwd, output, and errors. Concurrent
  request output and unrelated thread logs remain separate; nested captures and
  exceptions restore prior state. Search, Git, report output, backup paths,
  profile paths, and notebook export use the caller's directory without process
  `chdir`. Tests exercise actual filesystem search, Git, and report export.
- Scraper/harvester CLI errors retain nonzero status, including HTTP failures,
  empty discovery, unavailable requested CSV data, and export errors. Browser
  rendering requires `--render-js`. CSS selection affects displayed/exported
  text. Scrape/CSV exports stage complete content before atomic replacement;
  partial scrape failures preserve previous exports. Harvester batch-file
  support and whitespace-prefixed comments are preserved.
- Git status validates the process return code before parsing output; an invalid
  repository no longer appears as a clean tree on an `unknown` branch.
- Markdown and pager input no longer fabricate demonstration content for empty
  input. Their CLI parsers report missing files accurately. Downloader CLI help,
  checksum, destination, batch, and resume options reach the actual implementation.

## Removed redundant or misleading behavior

- Repeated native interpreter discovery and checkout-relative Python script paths.
- Inline Python fallbacks for opening targets, tool status, reports, targets, and
  knowledge search, including argument rewriting and string-based error guessing.
- Fixed shared `pipe_data.tmp` and `readme_view.tmp` files. OS-exclusive temporary
  files now retain ownership while writing and clean up after feature completion.
- Fake pager/Markdown sample output and automatic browser retries after HTTP errors.
- A sub-second test of standard-library subprocess timing. Its replacement tests
  NeuroShell background jobs with a real synchronization barrier, output/status
  collection, and child-process termination, without assuming a fast CPU.

Application aliases remain because the downloader uses them. No unrelated
features were removed solely because they are large or infrequently used.

## Verification

Evidence lives in ignored `build/native_wiring_2026_10_29/`.

| Check | Result |
| --- | --- |
| Full Windows Python suite | 1,629 passed, 31 skipped; 406.86 seconds |
| Full Linux Python suite | 1,630 passed, 16 skipped; 301.19 seconds |
| Linux final compiled-feature/background-job follow-up | 29 passed |
| Native C++ suites, including real PTY tests | 4/4 on Windows and Linux |
| Final native English execution diagnostics | 125/125 Windows; 101/101 Linux |
| Windows statement + branch coverage | 62.2316%; unchanged 60% gate passes |
| Statement coverage / branch coverage | 65.5967% / 52.2677% |
| Ruff and type budget | Passed; 108 diagnostics against unchanged 112 budget |
| Fresh wheel / installed ONNX / C++ extension | Passed |
| Native executable outside checkout with installed modules | Passed |
| Replaced root executable | Same SHA-256 as verified build; registry smoke passed |

Full logs are `full_windows_final.txt` and `full_linux.txt`. Current coverage
is `coverage_windows_final.json`; `gap_final.json` counts the remaining outcomes.
The final native logs are `ctest_windows_final.txt` and `ctest_linux_final.txt`.
`installed_final.json` records the installed-wheel and external-directory host
checks. `native_english_windows_final.json` and `native_english_linux_final.json`
record the final host execution diagnostics. The Linux full suite preceded the native PTY follow-up; the additional
29-test run used the final Linux host and replacement background-job tests.

The root `NeuroShell.exe` now matches `build/Release/NeuroShell.exe`:
SHA-256 `c93e3dd6108f1a404838fc84100b035c4f10e97021db4557c923c2e69a1a8842`.
Its predecessor is preserved as
`build/native_wiring_2026_10_29/NeuroShell.before-wiring.exe`, with SHA-256
`cab21798601070207a05f4118183bc5de73dce5ff2fa5e725369b9c5791bbdf2`.
The installed wheel is `wheels/neuroshell-5.18.0-cp312-cp312-win_amd64.whl` within
the artifact directory, SHA-256
`87501df34be1c162fca7d2fc10953c4785511ab22fa64f45face153bab2ef42a`.

Earlier intermediate results are deliberately retained: the first 23-feature
run had three genuine CLI failures; the initial auto-start run reproduced the
Windows pipe leak; the first full Windows run had 1,628 passes, 31 skips, and one
obsolete timing-test failure. Its 62.11% coverage is not the final passing run.
The Linux full run passed 1,630 tests with 16 platform skips, followed by the
replacement background-job tests.

The installed-wheel smoke removes checkout paths, copies the native host to a
temporary directory, and unsets `NEUROSHELL_ROOT`. It validates installed module
locations, ONNX readiness, the C++ extension, bundled web/training assets,
registered features, Unicode filenames, stdin, missing-file errors, and runner
exit status. The real terminal tests live in a separate native PTY suite.

## Remaining release gates

The user's **above-98% statement/branch coverage goal remains unfinished**. Keep
the source set, exclusions, branch measurement, and 60% CI gate unchanged.
Passing tests do not establish perfect behavior for every feature or request.
At this revision, 22,175 of 35,633 outcomes are covered. Exceeding 98% requires
12,746 additional covered outcomes; 9,164 statements and 4,294 branches remain
uncovered. Prioritize behavior in `main.py`, execution, smart-open, providers,
IPC, context, translation, and GitHub access using the fresh gap report.

The local model still retrieves from 80 recipes. The 125 Windows / 101 Linux
English execution diagnostics are curated regression checks, not independent
evidence of arbitrary English accuracy. No new model training occurred.

macOS execution, Docker runtime, graphical UI rendering, sustained multi-client
interactive use, full editor key bindings, third-party provider/application
integration, and GPU training/export remain unverified. The request-local cwd
repairs above do not establish that every manager and delegated slash handler
uses request-local state. Several native UI settings/edition/scope surfaces still
have their own state alongside the Python daemon; a complete state-ownership
audit remains necessary. Unchanged compiler warnings and the existing type-debt
budget are still visible. These are open work, not production-completeness claims.
The pre-existing operator Python daemon was preserved; it can retain old modules
until restarted. All daemon tests used isolated endpoints and fresh processes.

## Reproduction

From the repository root:

```text
cmake --build build --config Release --parallel 2
ctest --test-dir build -C Release --output-on-failure
.venv/Scripts/python.exe scripts/run_tests.py tests -q --tb=short --cov=. --cov-report=json:build/native_wiring_2026_10_29/coverage_windows_final.json
.venv/Scripts/python.exe -m ruff check .
.venv/Scripts/python.exe scripts/check_types.py
.venv/Scripts/python.exe scripts/verify_english_execution.py --host build/Release/NeuroShell.exe --output build/native_wiring_2026_10_29/native_english_windows.json
build/install-smoke/Scripts/python.exe scripts/smoke_installed.py --model-dir models/native_ai --host build/Release/NeuroShell.exe --output build/native_wiring_2026_10_29/installed.json
```

Linux uses Kali WSL, `/tmp/neuroshell-validation-clean-20261028/bin/python`, and
`/tmp/neuroshell-native-build-20261028/neuroshell`. Set `NEUROSHELL_TEST_HOST` to
that binary for compiled-host Python tests. Source modules remain on the shared
workspace; the Linux virtual environment and native build are outside it.
