# Native/IPC launch audit - 2026-11-11

Status: **source hardening completed; transport/execution integration qualification blocked**.
This is fresh checkout evidence, not installed-bundle certification or production readiness.
No installed app, OS ACL, privilege, signing key, release artifact, or policy fixture was changed.

## Changes in this pass

- Added one strict Python IPC decoder shared by the server and remote scope client.
  Reject duplicate members (including nested policy decisions), NaN/Infinity and overflowed
  float constants, invalid UTF-8, and nesting beyond 64 levels. Escaped/bracket text inside
  strings does not consume structural depth.
- Retained the existing bounded 128-request batch and valid JSON-RPC ID checks; empty method
  names now fail validation instead of reaching dispatch. The pure tests verify that malformed
  envelopes, duplicate methods and oversized batches cannot dispatch. Ordinary finite numeric,
  string and null request IDs remain accepted.
- Python and C++ scope clients reject contradictory `planning=true, allowed=true` decisions.
  Python also rejects empty/non-string scope targets, matching the native decoder.
- PTY input on Windows handles short writes; POSIX input retries EINTR. POSIX waitpid retries
  EINTR and does not fabricate success on a failed wait; Windows wait/status failures also
  report failure. Spawn rejects invalid dimensions, embedded NULs, empty argv and an already
  running host. Failed ConPTY setup invalidates/releases its owned pipe handles, avoiding a
  later duplicate CloseHandle; the destructor cleans partial resources consistently.
- Added strict protocol tests and native positive/negative scope contract tests plus PTY
  argument validation checks. `neuroshell_ipc_tests --contracts-only` is an explicit no-transport
  unit mode; normal CTest still exercises transport, with its original failure/timeout behavior.

## Fresh evidence

Build tree: `build/launch_native_2026_11_11`, generated with VS 2022/MSVC and checkout Python 3.12.

| Check | Result | Evidence |
| --- | --- | --- |
| Fresh NeuroShell/native/execution/IPC build | PASS, existing warnings retained | `full_native_build.log` |
| Fresh PTY build | PASS | `focused_build.log` |
| `native_unit_tests` CTest | PASS | `unit_tests.log` |
| `native_pty_tests` CTest | PASS: real ConPTY/argv/input/exit test | `pty_tests_final.log` |
| IPC response contracts only | PASS, 0 failures | `ipc_contracts.log` |
| 26 new protocol + 6 existing handler unit checks | PASS 32/32 | `protocol_tests_final.log` |
| Ruff touched Python and tests | PASS | command output |
| `native_ipc_tests` full transport | TIMEOUT after 15 seconds | `native_tests.log` |
| `native_execution_tests` unchanged scope runner | BLOCKED: WinError 5 connecting scope service (also temp cleanup) | `execution_tests.log` |
| `test_shared_execution_scope.py` unchanged fixture | BLOCKED: WinError 5 connecting scope service | `integration_attempt.log` |

Pure Python checks use `--noconftest` **only** for unit tests that create no listener and execute
no commands. This is not a replacement for shared-service integration. Scope/transport tests
were attempted through the unchanged real fixtures and remain red/blocked. A successful build,
PTY check or response-decoder test does not establish IPC authorization, cross-platform behavior,
installed lifecycle behavior, >98% coverage, or a production launch gate.

## Required continuation

Run original Python shared-scope/IPC suites and all four native CTests in an approved environment
where local named-pipe access and fixture temporary directories work. Keep failures visible; do
not weaken the service ACL or remove scope checks to obtain green tests. Run the same freshly
built checks on Linux/macOS to exercise the POSIX EINTR paths. Repeat installed-bundle qualification
and lifecycle/held-out/coverage gates separately. Do not publish or label production-ready.
