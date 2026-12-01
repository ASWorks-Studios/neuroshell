# Natural-language scheduler retirement — 10 November 2026

## Scope and decision

Continues the [current production plan](PRODUCTION_PLAN_2026_11_10.md) after
[configuration transfer hardening](CONFIG_TRANSFER_AUDIT_2026_11_10.md).
The user requested a dependable local-first Windows/Linux developer terminal and
removal of unwanted optional features, not a replacement cloud or background agent.

The optional `WorkflowEngine` generated `schtasks`/cron installation strings from
natural language, including interpolated command text. The Python interactive
route printed installation commands rather than installing tasks; the native host
had no equivalent deterministic scheduling boundary. Configuration-transfer review
identified the unsafe generator and insufficiently tested installation contract.
Retiring it is narrower and safer than adding a new scheduling service or expanding
the approved product scope.

## Changes

- Removed scheduler construction and exports from extension startup/public exports.
- Removed cron/`schtasks` generation, parsing patterns, and interactive installation
  paths. Legacy `WorkflowEngine` methods are inert compatibility tombstones that
  raise a specific retirement error, including when construction is bypassed.
  `WorkflowTask` remains a passive compatibility record, not an executable service.
- Added `core.retired_scheduler` to the shared retirement boundary. Translator and
  slash handlers reject owned scheduler requests before model access or dispatch.
- Native interactive and `--slash` routes reject locally, even when both daemon and
  Python are unavailable. CLI rejection returns 2 and creates no runtime state.
- Reserved retirement tokens are `schedule`, `/schedule`, `/workflow`, and the
  previously owned `every <ASCII integer/day/weekday> ...` forms, case-insensitive.
  Other text is not broadly blacklisted. Ordinary `crontab`, `schtasks`, `systemctl`,
  `at`, Git/package commands, and scripts named `schedule.py` remain eligible for
  normal execution policy. These checks do not grant execution approval.
- Fixed a new class-scoped import typing error without increasing the debt budget.
- Updated current plan, product/continuation pointers and command/catalog notices.

No OS task was installed, removed or migrated. Existing operator tasks/configuration
were not imported or modified. This is feature retirement, not scheduler hardening.

## Verification

Evidence: `build/scheduler_retirement_2026_11_10/` (local, untracked build evidence).

| Gate | Result |
|---|---|
| Windows full Python suite | 2,389 passed / 34 skipped, 288.27 s |
| Final Windows focused suite | 157 passed, including 61 scheduler contracts |
| Linux full Python suite (Kali WSL, Python 3.13) | 2,392 passed / 17 skipped, 204.41 s |
| Native Windows CTest | 4/4 passed; rebuilt host |
| Native Linux CTest | 4/4 passed; rebuilt host |
| Ruff | passed |
| Strict type contracts | 11 files passed |
| Existing mypy debt | 94 diagnostics; unchanged budget 112 |

Windows full-suite execution started before the import-placement-only type fix;
the focused Windows suite and full Linux suite validate the final Python source.
Native source did not change after its recorded build/CTest gates. Platform skips
are listed in the logs. A first Linux attempt used an environment without pytest;
the successful full gate used the existing validation environment instead.

Contracts cover unavailable-model routing, exact-token negative boundaries,
legacy method rejection without subprocess/socket/thread activity, real Python
application dispatch, native dispatch with unavailable authority, and executable
CLI rejection with missing Python and isolated home/state directories. Existing
scheduler-generation tests now assert retirement rather than restoring the feature.

## Running application

After validation, backed up the previous root executable as
`build/scheduler_retirement_2026_11_10/NeuroShell.exe.before`, replaced it with the
hash-matching `build/Release/NeuroShell.exe`, and restarted only the identified
NeuroShell process/daemon pair. Native PID 14368; Python launcher 26212 and worker
18948. This updates the workspace application, not published installer artifacts.

Private IPC reports ready with the local native provider. Live probes verify:

- `/schedule` and `/workflow` report retirement over slash IPC and native CLI.
- Conversational scheduling returns a blocked, empty command through translation;
  native CLI rejects it locally. Passing non-slash text to slash IPC is correctly
  rejected by its input-validation contract, not processed as a slash command.
- Previously retired agent, scraping, listener, voice and auxiliary API requests
  remain unavailable. Offline native rejection is separately covered in tests.
- An out-of-scope test address is denied by `scope_check`; no command is executed.
- A read-only directory query resolves to `Get-Location` in 2.27 ms in one warm
  probe. Scheduler translation rejection took 0.26–0.35 ms; native CLI rejection
  16.16–20.94 ms including process startup. These are spot checks, not p95/cold-model
  benchmarks or a claim that overall translation latency is solved.
- Session, scope and settings match the immediate pre-restart baseline. Operator
  alias/snippet/theme/correction/memory/workspace hashes and absence markers match;
  preserved cyber/memory database hashes match their recorded baseline.

`runtime_before.json`, `runtime_after.json`, `processes_after.json`,
`installed_probe.log`, `validated_source_hashes.json`, and `validation_summary.json`
record these gates. The final probe asserts the results; no visual UI verification
was performed, and no user import/export or scheduled job was exercised.

## Still open in the production plan

This closes the optional scheduler decision, not the overall release gate.

1. Decide supported web/MCP/IDE/plugin adapter scope; audit remaining startup,
   authorization and documentation surfaces before adding capabilities.
2. Finish fresh-package dependency/egress certification and clean install/upgrade/
   uninstall verification; existing developer-environment passes are insufficient.
3. Complete safety-adversarial, approval replay/context-change, timeout/process-tree,
   multi-session/restart and model absent/corrupt/cold/warm latency gates.
4. Complete actual Windows Terminal/standalone Linux interaction and soak testing.
   WSL/native tests and process health do not replace interactive visual evidence.
5. Continue retained core-workflow hardening, documentation consolidation and typing
   debt reduction. Cross-file configuration-transfer crash atomicity remains open.

No commit, push, publication, cloud restoration, or production certification.
