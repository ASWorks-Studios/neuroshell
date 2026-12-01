# Launch execution re-audit — 11 November 2026

## Decision

**Not production-qualified.** This is a source-hardening and isolated unit-test
slice, not evidence that the installed application, SSH, Windows native terminal,
or Linux runtime passed an end-to-end launch gate. Existing dirty work was retained;
no reset, commit, installation, restart, publication, or OS ACL change was made.

## Concrete fixes in this slice

- `core/command_policy.py`: reject non-plan input and malformed destructive,
  cwd, shell, and source metadata before assessment. Preserve strict confidence,
  safety-result and policy-result validation, blocked precedence, and the existing
  one-use approval store.
- `intelligence/safety.py`: retain caution from single-ampersand chain segments;
  require review for command/process substitutions, dynamic variable invocation,
  additional interpreter/evaluation commands, bare interpreters consuming stdin,
  and uncertain timing/argument-dispatch wrappers. Literal occurrences can prompt
  too: this is deliberately conservative, not a complete shell-language parser.
- `core/remote_executor.py`: use shared fail-closed assessment rather than an
  unvalidated parallel implementation. Assessment exceptions return a denial.
  Truthy non-boolean confirmation values cannot authorize transport. Public direct
  `RemoteTarget(...)` construction now validates hosts/users/ports, preventing
  leading-dash SSH option injection that previously bypassed `parse()` validation.
- `core/executor.py`: invalid input returns a structured error; live scope is
  checked before persistent directory/environment builtins or background dispatch;
  changed auto-wrapped commands get another live scope check. Early wrapping,
  scope, and injection failures clean pending temporary scripts. CMD-to-PowerShell
  wrapping now transports exact UTF-16LE script bytes with EncodedCommand instead
  of treating backslash quote escaping as CMD/PowerShell quoting. Original command
  assessment precedes rendering; the rendered command is also scope-checked.
- New `tests/test_launch_execution_security.py`: 56 focused regression units,
  including deny-before-spawn checks and static PowerShell payload round trips.

## Fresh evidence

All commands below used the workspace `.venv/Scripts/python.exe`, without
elevation. `--noconftest` was used **only for isolated units** because the normal
autouse scope-service fixture cannot access its Windows named pipe in this sandbox.
No real shell commands, SSH transport, or dangerous probe strings were executed by
these focused units; process entry points in denial tests are mock assertions.

- `pytest tests/test_launch_execution_security.py tests/test_unassessed_code_safety.py
  --noconftest --no-cov -q --tb=short`: **96 passed**.
  Log: `build/production_qualification_2026_11_11/launch_execution_units.log`.
- Decision-only selection from `tests/test_execution_lifecycle_contracts.py`
  (`invalid_command_plan`, `invalid_confidence`, `extremely_large_confidence`,
  `safety_decision`, `malformed_role_policy`, `policy_denial`): **22 passed,
  12 deselected**. Log: `launch_existing_decision_units.log` in the same directory.
- Fresh normal-fixture attempt of the new test file: **1 setup error**, stopped
  immediately with `PermissionError: [WinError 5] Access is denied` followed by
  the scope-service unavailable denial. Log: `launch_execution_integrated_attempt.log`.
- An earlier broad isolated selection reached **62 passed, 12 setup errors** on
  the sandbox-inaccessible default pytest temp directory. No lifecycle conclusion
  is drawn from those setup failures; log: `launch_existing_execution.log`.
- Ruff on all four owned modules and the new tests: **passed**.
- `py_compile` on those files: **passed**.

## Important remaining launch gaps

1. Re-run normal fixture-backed suites on authorized Windows and Linux runners.
   Named-pipe authentication, live scope changes, real process cancellation,
   descendant cleanup, stdin/output pressure, native IPC, and actual PowerShell
   quoting require runtime evidence. No OS security policy was weakened to test.
2. Safety classification is heuristic. Nested language grammar, executable content,
   environment aliases, shell startup files and arbitrary unknown binaries are not
   sandboxed. Explicit dev preapproval and configured safety policy still apply.
3. The low-level `ShellExecutor` is an internal process adapter, not a separate
   approval-ticket authority. Caller boundaries must continue to assess the exact
   plan, consume context-bound tickets, and preserve declared destructive effects.
   Remote `confirmed=True` remains its legacy caller-supplied approval API; it is
   not a per-command remote ticket protocol. No remote scope/network execution was
   performed here. Remote functionality also remains outside the supported local
   production qualification scope described in the checkpoint.
4. The scope service must evaluate the original command and conservatively handle
   generated wrappers. New checks may deny a generated wrapper in a narrow scope;
   that is fail-closed, not justification to widen scope automatically.
5. Unsupported natural-language translation errors are owned by translation/caller
   surfaces, not these four modules. This slice does not certify English coverage,
   installed application behavior, model quality, or rollback completeness.
