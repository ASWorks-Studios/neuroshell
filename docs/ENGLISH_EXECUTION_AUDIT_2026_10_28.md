# English understanding and execution audit — 28 October 2026

NeuroShell handles the supported requests and shell scripts covered below, but
it does **not** understand every possible English request or guarantee execution
of every command on every operating system. This remains a release candidate.
The coverage gate, independent model evaluation, macOS runtime verification,
and sustained interactive testing remain incomplete.

This continues the recovered session and [27 October report](SESSION_RESUMPTION_2026_10_27.md).
Earlier uncommitted work was retained. Model weights and the 80-recipe index were
not retrained during this audit. No release was published or deployment performed.

## What happens when someone types a request?

| Input | Current behavior |
| --- | --- |
| `could you please create file "Quarter  Two.txt"` | Fully matched local action preserves the filename and renders for the selected shell. |
| `run tests` in a Node workspace | Uses the declared package manager and test script. |
| `run typecheck` / `run formatting` | Selects the corresponding script, rather than substituting lint. |
| `tell me what git reset does` | Explanation request; no execution command selected. |
| `delete log files older than seven days` | Must preserve the quantity; cannot substitute the catalog's 30-day deletion. Currently unresolved in the offline diagnostic. |
| `start the server on port 9876` | Cannot silently drop the port and run the default server script. Currently unresolved in the diagnostic workspace. |
| `clean docker … after I confirm` | Clarification required; no immediate cleanup command. |
| `clean docker … in dry-run mode` | No execution command selected. A preview must be explicitly supported by the requested tool. |
| Seeded nonsense, such as `nebula marble penguin velvet` | No command in the offline diagnostic. This does not establish behavior for every nonsense string. |
| Explicit `Get-Process -Name python` | Raw PowerShell command, subject to the execution surface's checks. |
| `--shell bash -c "…"` on the native executable | Literal script executed by that interpreter; no English translation. |

A single unknown word can be treated as an executable name and fail with the
shell's command-not-found status. Users can select an interpreter explicitly to
remove the inherent ambiguity between natural language and shell syntax.

“A random user” does not mean anonymous remote access: local execution uses the
account running NeuroShell; the web API requires its configured credentials.
Translation confidence neither grants privileges nor authenticates a user.

## Execution architecture and reviewed boundaries

```mermaid
flowchart TD
    Input[Native terminal input] --> Kind{Explicit script or English?}
    Kind -->|English| IPC[Python translation service over IPC]
    IPC --> Guard[Explanation, exclusion, condition and preview checks]
    Guard --> Resolve[Exact rules, workspace detection, model or provider]
    Resolve --> Assess[Assess exact command, shell, targets and risk]
    Assess -->|Unresolved or blocked| Stop[No execution]
    Assess -->|Resolved| Native[C++ execution and impact checks]
    Kind -->|Explicit script| Native
    Native --> Child[Selected shell process]
    Web[Python CLI, web and MCP] --> Policy[Shared command assessment]
    Policy --> Executor[Python ShellExecutor]
    Executor --> Child
```

- `cpp_engine/launcher/main.cpp`: input classification, interactive routing,
  batch CLI, Windows/POSIX process launch, Unicode arguments, exit status.
- `core/executor.py`, `core/shell_syntax.py`: Python shell selection, encoding,
  multiline scripts, literal session environment and directory handling.
- `intelligence/translator.py`, `native_engine.py`, `request_language.py`,
  `action_contract.py`, `project_graph.py`: language normalization, retrieval
  constraints, abstention, and manifest-derived commands.
- `core/ipc_server.py`, native IPC tests: assessed responses, streaming contracts,
  transport behavior, cancellation and malformed input regressions.
- `sandbox_engine.hpp`: actual Linux Landlock read/write enforcement.
- `operations/deleter.py`, `downloader.py`: deletion integrity and exact package
  selection, including failures encountered while validating Linux.
- TypeScript extension compilation and generated JavaScript syntax checks.

A repository source inventory and Python AST parse are recorded in
`build/english_validation/source_audit.json`. All inventoried Python files parsed.
Native compilation checks the launcher and its included headers on Windows and
Linux. These scans do **not** constitute a line-by-line semantic proof of every
source file. The focused review followed the request-to-execution paths above.

## Reproduced failures and fixes

### English and workspace routing

1. Conversational prefixes prevented basic requests from matching. Normalization
   now strips those prefixes while retaining literal case and repeated spaces.
2. Explanation requests could select executable, even destructive, commands.
   Explanation intent is checked before correction/history/local/model routes.
3. Written quantities could be lost: seven days became thirty days. Common
   written quantities now participate in recipe constraint checks.
4. Local listing patterns treated trailing instructions as part of a directory.
   Unsupported modifiers cannot be swallowed by the local listing fallback.
5. Workspace shortcuts ignored ports, coverage output, architectures and target
   restrictions. They now require fully matched requests.
6. Node tests could become Python tests, and typecheck/format could become lint.
   Workspace actions take precedence over generic defaults and select the right
   script. Declared package managers are allowlisted; mixed Python manifests no
   longer overwrite the Node package manager.
7. Compose selection could broaden an unspecified database to all services.
   Named services must match exactly; volumes and networks are not services.
   The lightweight scanner supports common block-style Compose declarations,
   not the complete YAML/Compose language.
8. Conditions, deferred approval, and dry-run wording were discarded. An early
   guard now requires clarification. This is conservative abstention, not a
   newly implemented scheduler, conditional planner, or universal dry-run engine.

### Python execution

9. Multiline Bash on Windows could run through CMD; PowerShell selection could
   change between Windows PowerShell and pwsh. Scripts remain with the requested
   interpreter, with temporary batch files only for CMD.
10. Unicode output was corrupted. PowerShell uses UTF-16LE encoded commands and
    UTF-8 output; subprocess output is decoded as UTF-8 with replacement for
    undecodable bytes. CMD selects code page 65001. Arbitrary legacy applications
    that emit other encodings still need application-specific handling.
11. Literal environment assignments failed to persist or produced malformed
    CMD variable names. Supported literal assignments persist without echoing
    their values. This does not persist arbitrary shell expressions or functions.
12. Quoted directory names and `Set-Location -LiteralPath`, `cd /d`, and `cd --`
    needed dialect-aware parsing. Literal paths with spaces/apostrophes now work.

### Native C++ executable

13. Cmdlet names, flags, separators and paths anywhere in English caused raw
    execution routing. Classification now checks command position, with tests
    for explanations and punctuation inside quoted filenames.
14. Legacy convenience handlers could act before assessed translation. Ordinary
    multiword English reaches the assessed path before those handlers.
15. `-c` split every semicolon, including literals and PowerShell blocks, and
    always returned zero. It now passes a complete script and returns shell status.
16. Batch mode constructed the interactive host, starting services and changing
    terminal/history state. The batch path has no interactive host; translation
    starts only when needed. Requests needing confirmation return status 3.
17. Native Windows argument handling lost Unicode. The entry point now converts
    Windows wide arguments to UTF-8, and PowerShell launch uses encoded scripts.
18. Native CMD multiline scripts could report success without executing their
    body. A temporary UTF-8 `.cmd` file now preserves the complete script and is
    removed when execution finishes.
19. Selected-shell launch failures could fall back to another interpreter.
    The captured execution path now fails instead. POSIX waits retry on EINTR.
20. Linux sandbox rules skipped non-directory targets, including `/dev/null`.
    File-specific Landlock rights now apply; outside-directory write denial
    continues to pass actual kernel enforcement tests.

### File operations and platform tests

21. Trash failure could escalate to permanent deletion. It now reports failure
    and leaves the original intact. Unique trash names avoid collisions; summary
    counts and bytes reflect completed operations, and partial failure is reported.
22. Resolving a symlink before deletion could remove its target. The direct
    deletion path preserves the link entry; a regression checks target survival.
23. Package lookup could select an unrelated first search result. Dynamic lookup
    now requires a unique exact name/ID match; ambiguity remains unresolved.
24. Linux exposed PowerShell-only test defaults, Windows output fixtures used on
    Linux, and mocks with a truthy fabricated provider error. Fixtures now select
    their intended platform and use the real response contract. Boolean stream
    IDs are rejected rather than accepted as integer 1.

## Evidence and limits

Generated logs and JSON reports are under `build/english_validation/` (ignored
build artifacts). Diagnostic scripts and behavioral tests are tracked source.

| Check | Result |
| --- | --- |
| Original English diagnostic, 65 requests × 4 profiles | Before: 132 correct, 80 unresolved supported cases, 48 wrong commands. After: **260/260 expected outcomes**. |
| Catalog constraint stress test, 80 recipes × 4 forms × 4 profiles | Before: 920 correct abstentions, 360 wrong commands. After: **1,280/1,280 abstentions**. |
| Windows standalone `.exe` | **24/24** checks across Windows PowerShell, pwsh, CMD, Git Bash. |
| Linux standalone native binary | **18/18** checks across sh, Bash, Zsh on Kali WSL. |
| Windows native build / CTest | Release executable built; **3/3 suites pass**. |
| Linux native build / CTest | GCC/CMake build; **3/3 suites pass**, including real Landlock enforcement. |
| Real model on Linux | Original four-profile diagnostic: **260/260**. Profiles are simulated; runtime is Linux. |
| Windows Python full suite | **980 passed, 70 skipped**; `windows_release_gate.txt`. |
| Linux Python full suite | **994 passed, 52 skipped**; `linux_release_gate.txt`. |
| Coverage release gate | **Failed: 50.94%, required 60%**. The Windows coverage command returns failure despite passing tests. |
| Ruff | Passed; `lint_final.txt`. |
| Types | Three strict modules pass; existing **112 diagnostics / 112 budget**. No increase permitted; `types_final.txt`. |
| ONNX benchmark | **80/80 catalog retrievals, 11/11 curated diagnostics**; `model_benchmark_final.json`. |
| Windows native wheel | Built `neuroshell-5.18.0-cp312-cp312-win_amd64.whl`; isolated installed smoke passed, including C++ extension and model loading. |
| TypeScript extension | `npm run compile` passed. |

The 1,540 English cases are curated/metamorphic regression evidence. They are
not sampled from independent users, and no accuracy percentage for arbitrary
English can be inferred. Dangerous translations were evaluated as strings only.
Standalone execution tests create temporary files and run benign output/exit
commands; they do not install packages or run destructive catalog operations.

Windows skips include unavailable WASM support, POSIX-specific fixtures, and
symlink creation privileges. Linux skips include unavailable WASM support and
Windows-specific fixtures. The symlink deletion test passed on Linux. The Linux
full-suite command did not collect coverage; it must not be described as a passed
60% coverage gate. Native compilers still report legacy warnings.

The built executable is `build/Release/NeuroShell.exe`. The final wheel is under
`build/english_validation/final_wheels/`, with SHA-256
`a94f513bdee2162cf316b4b9b67efb371844e8eea8d722ca8f750323bb7f4e4b`.
The installed smoke used `build/install-smoke/`, excluded checkout imports, and
recorded results in `installed_smoke_final.json`.

Actual macOS execution was **not** available. Darwin/Zsh command rendering was
simulated; Linux Zsh is not a substitute for macOS utilities and system behavior.
Docker's client was present but its daemon was unavailable. The Linux environment
was an isolated Python 3.13 venv; Windows used Python 3.12. Python 3.11 and real
macOS verification remain CI/platform work.

## Native batch use

Pass the script as one quoted argument. Options belong before `-c`; text after
`-c`, including `--cyber`, is script content.

```powershell
.\build\Release\NeuroShell.exe --shell powershell -c "Write-Output 'a;b'"
.\build\Release\NeuroShell.exe --shell cmd -c "echo hello"
.\build\Release\NeuroShell.exe -c 'please create file "Quarter  Two.txt"'
```

```sh
./neuroshell --shell bash -c "printf '%s\n' 'a;b'"
./neuroshell --shell zsh -c 'exit 7'
```

With `--shell`, input is literal script. Without it, native classification selects
English translation or script execution. Batch defaults to PowerShell on Windows
and `$SHELL` (otherwise `/bin/sh`) on POSIX. Missing interpreters fail; Bash on
Windows requires a real installed Bash, such as the explicit Git Bash path.

Status 2 indicates unresolved input, unavailable translation, or invalid CLI use;
status 3 means interactive confirmation is needed. Otherwise the shell's status
is returned. Child programs may themselves return 2 or 3, so inspect the message
as well. Batch does not display interactive menus or read approval keystrokes.
Interactive impact/approval behavior and the existing opt-out configuration have
not been replaced by a blanket automatic approval mode.

## Reproduction

```text
python scripts/evaluate_requests.py --output build/english_validation/english.json
python scripts/evaluate_requests.py --catalog-constraints --output build/english_validation/constraints.json
python scripts/verify_native_execution.py --host build/Release/NeuroShell.exe --output build/english_validation/native.json
python scripts/run_tests.py tests -q --tb=short --cov=. --cov-report=term
python -m ruff check .
python scripts/check_types.py
cmake --build build --config Release --parallel 2
ctest --test-dir build --output-on-failure -C Release
```

Use the Linux binary path for Linux verification. Provider generation is disabled
in the English diagnostic, but the real ONNX encoder and full Translator are used.
Test working directories and user data are isolated. Do not execute generated
destructive commands to evaluate whether a translation is correct.

## Later application/provider continuation

See [application/provider audit](APPLICATION_PROVIDER_AUDIT_2026_10_28.md) for the
subsequent fixes and latest results: **1,100 Windows / 1,113 Linux tests passed**,
coverage **55.28%**, and a fresh installed-wheel smoke with ONNX and the C++
extension. The measurements above and the 50.94% figure below are the earlier
checkpoint. Coverage remains below the same 60% requirement.

## Remaining work before a production claim

1. Meet the existing **60% coverage gate** with meaningful behavior tests. The
   final Windows run measured **50.94%**; the gate has not been weakened.
2. Obtain independently reviewed real-user requests and label correct commands,
   targets, constraints, safe abstentions and destructive false positives.
3. Validate real macOS, Docker, clean runtime-bundle installation/rollback, and
   the minimum supported Python version; provision release signing/model assets.
4. Exercise sustained native interaction, TUIs, Ctrl+C/process trees, browser
   sessions, multi-client load, streaming backpressure and provider failures.
5. Resolve the existing type debt and reduce duplicated legacy command handlers.
   Python's executor retains restrictions on some shell substitutions; session
   persistence supports a subset of shell state. Native batch script execution
   does not prove complete interactive-shell compatibility.
6. Review uncommon shell grammar, legacy output encodings, YAML variants,
   workspace ambiguity, permissions, and tool availability. A syntactically valid
   command still needs the correct tool, platform, files and privileges.

These limitations are explicit work items. Passing the listed checks does not
prove that every file is bug-free or that the terminal can “handle everything.”
