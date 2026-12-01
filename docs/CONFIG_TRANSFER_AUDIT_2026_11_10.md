# Local configuration transfer hardening — 10 November 2026

## Scope

Continues the [current production plan](PRODUCTION_PLAN_2026_11_10.md) after
[auxiliary API retirement](AUXILIARY_API_RETIREMENT_AUDIT_2026_11_10.md).
File-based transfer is retained as an explicit local utility, not cloud/fleet sync.
No user configuration import/export is performed during this implementation.

## Findings and changes

The old `MachineSync` wrote live files directly, accepted malformed structures,
used string-prefix confinement, silently skipped export failures, always reported
writes as merged, and exported memory under a path it could not import.

- Extracted `extensions.config_transfer`; old module imports re-export the same
  class. Other platform services need not load when requesting config transfer.
- Bounded 2 MiB UTF-8 JSON, duplicate-key/nonfinite rejection, supported schema,
  per-file consumer validation, canonical memory path with legacy-name migration.
  Unsupported fields/files such as credentials, scope and workspace hooks are
  reported as skipped and never written. Conflicting memory aliases are rejected.
- Round-trips validated with real alias/snippet/theme/session-memory readers.
  Legacy string aliases normalize to the current object format. Theme custom
  entries merge without dropping unrelated local entries. Invalid local files fail
  validation without being erased.
- Import requires a single-use, five-minute review token. The review includes
  proposed before/after objects, file hashes, create/merge decisions and skips.
  Source path/bytes, destination root/bytes are rechecked after confirmation.
  Cancel, expiry, wrong token, replay or stale context cannot apply changes.
- Existing Python `sync import` handler now parses quoted paths, uses request cwd,
  checks scope before review and again before mutation, shows JSON-escaped/redacted
  changes, warns about command-bearing settings and asks confirmation. It never
  executes imported command strings or initializes an imported service.
- Full preflight precedes writes. Exact originals and an existence manifest are
  retained in a private-file backup directory. Each file is staged/fsynced and
  atomically replaced; new files use no-clobber publication. On caught write
  failure, already-applied changes roll back, with explicit remaining changes and
  rollback errors if another writer interfered. Never overwrite concurrent edits
  during rollback. Successful import requests an app restart to reload settings.
- Export uses the same allowlist and validation, refuses overwrite and active-config
  destinations, reports corrupted files instead of silently omitting them, and
  warns that command/history data may contain secrets.
- Rejects symlinks, Windows reparse points and hard-linked files. Rechecks file
  identity and content around reads/publication; POSIX opens use O_NOFOLLOW.

## Safety limits

This is per-file atomicity with backups, not an all-files filesystem transaction.
A process/power crash can interrupt the group: retain the backup and consult its
manifest before manually recovering. The process-local lock serializes transfer
calls, not every settings writer. Concurrent same-user/administrator directory
replacement between OS calls is not proven impossible; clean install/ACL and
adversarial multiprocess certification remain open. These checks are not a sandbox.

The service preserves the existing local configuration root. Native/Python command
registry unification is still outstanding; this slice hardens existing Python
transfer routes, not a newly certified native sync UI. No user model, credential,
recording, database, scope grant or unrelated workspace file was deleted.

## Scheduled workflow follow-up

**Subsequent checkpoint:** [the scheduler was retired](SCHEDULER_RETIREMENT_AUDIT_2026_11_10.md).
The inventory below describes the pre-retirement finding, not current behavior.

Reviewed separately, not changed here. `WorkflowEngine` emits installation
instructions rather than running them: `_parse_time` wraps invalid values,
comma splitting can corrupt literal commands, and generated cron/schtasks quoting
is insufficiently tested. Decide whether to retire this optional scheduler or
retain a constrained reviewed contract. Do not claim scheduling is fixed.

## Evidence

Local artifacts: `build/config_transfer_2026_11_10/`. Final platform results and
runtime refresh are recorded below. No commit, push, package publication, or
production certification. Visual terminal acceptance and complete process-crash
recovery qualification remain open.

## Validation chronology

- Windows full suite: **2,327 passed, 34 skipped**, 259.73 s (`full_windows.log`).
  This precedes the final empty-import UI branch; its focused recheck then passed
  **112 tests, 1 skipped** (`final_focused_windows2.log`).
- Native Windows suite: **4/4 passed**; native executable was not changed.
- Repository lint passes. Strict type files pass; legacy debt is 94 diagnostics
  under the unchanged budget of 112.
- Actual legacy alias/snippet/theme/memory readers round-trip the exported data.
  Tests cover stale source/destination/root/expiry, replay/cancel, control strings,
  malformed files, partial-write rollback, concurrent-writer rollback refusal,
  no-clobber exports, hardlinks and POSIX symlinks, and rechecked request scope.
  Windows symlink case is skipped where the account cannot create symlinks.

Linux final suite and refreshed runtime evidence follow below.

## Final Linux and refreshed runtime

- Linux full suite: **2,331 passed, 17 skipped**, 186.17 s (`full_linux.log`).
  This includes the final empty-import fix and all symlink/hardlink cases.
- Native suites: **4/4 each platform**, using unchanged native builds against the
  updated Python source. Repository Ruff passes. Strict type files: 11 pass;
  existing legacy debt 94 under unchanged budget 112 (not fully type-clean).
- New configuration transfer file: 37 tests, plus a real-application routing test
  and the updated existing traversal contract. Final Windows focused group:
  112 passed / 1 skipped. Windows full suite predates only the empty-import guard.

Restarted the identified native app/daemon pair only. New native PID 1768,
launcher 22500, worker 23548. Private IPC and installed CLI report ready. A local
current-directory request resolves to `Get-Location` in 16 ms without executing
it. Retired API/agent/voice routes remain unavailable and out-of-scope validation
remains denied. Session/settings and legacy database hashes are unchanged.
Operator alias/snippet/theme/correction/memory file hashes and absence markers
also remain unchanged (`operator_config_before.json`, `runtime_after.json`).
The native executable was not replaced and still matches the previous validated
build. No user transfer was run; only isolated fixtures tested actual import/export.

Native interactive sync wiring, visual terminal confirmation, cross-process/crash
atomicity and remaining scheduler/adapter decisions are not certified by these tests.
