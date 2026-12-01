# Legacy extension retirement audit — 10 November 2026

## Scope and findings

Continues M1/NS-001/002 of the [current production plan](PRODUCTION_PLAN_2026_11_10.md).
This is a bounded removal slice, not full optional-integration or release certification.

- `extensions.agent_mode.AutonomousAgent` still generated template projects,
  executed sequential shell commands and automatic fixes through arbitrary
  callbacks. The main agent had been retired but this callable implementation
  survived behind the extension package export.
- `TaskSystemTool` still forwarded create/list/status/stop requests to an injected
  worker manager, even though the default manager was inert.
- `VoiceCommandEngine` still initialized SpeechRecognition, captured microphone
  audio, called Google ASR, and offered a Whisper fallback. Default absence of the
  optional library was not an adequate retirement boundary. This corrects the
  earlier cloud-retirement audit's incomplete voice claim.

## Changes

1. Removed autonomous templates, execution/retry loops and callback paths. Legacy
   agent types remain as inert compatibility data; agent construction and methods
   explicitly reject before any execution, including on legacy/deserialized instances.
2. The worker tool refuses permission and returns one retirement error without
   contacting even an injected task manager.
3. Moved `SmartErrorRecovery` into `extensions/error_recovery.py`; main imports it
   directly. Its old import path is an alias to the same suggestion-only class.
   Incomplete suggestions containing unresolved placeholders now abstain. It never
   executes commands or calls a model. Broader suggestion safety remains separate
   from execution approval; do not treat the suggestion text as trusted authority.
4. Converted package-level extension exports to a lazy registry. Importing a small
   extension no longer eagerly imports desktop/enterprise/platform/plugin modules.
   Removed autonomous-agent and voice entries from public discovery; explicit
   legacy submodule imports remain inert. Other public extension exports are preserved.
5. Removed voice ASR imports/capture/transports/fallback and boot construction.
   Native Python prompt aliases `voice`, `listen`, `voice mode`, `/voice`, `/listen`
   report retirement without consulting even an injected legacy engine. Removed
   the slash-help advertisement and dependency-install instructions from the route.

Ordinary app launching, Git, package managers, project scripts, code running,
local history and diagnostic suggestions, scope/approval/DLP remain supported.
No user models, recordings, credentials, configuration or databases were deleted.
No dependency uninstall was performed.

## Verification

Artifacts: `build/extension_retirement_2026_11_10/`.
Initial agent/lazy-registry slice: Windows 2,217 passed / 33 skipped; Linux 2,219
passed / 17 skipped. These precede final voice retirement. Initial targeted 116
passed; voice + retirement follow-up 85 passed. Full final results follow below.

New regressions exercise injected executors/recovery callbacks, old agent instances,
all worker actions, lazy imports/public-export compatibility, retained local recovery,
voice constructor and microphone/recognizer injection, and real application aliases.
Existing ordinary application-management tests remain; obsolete `/voice` expectation
was replaced with retirement/no-execution assertions, not hidden by skipping.

## Next removal inventory (not completed)

| Surface | Current owner | Decision/evidence still needed |
|---|---|---|
| Auxiliary local API | `extensions.platform_features.NeuroShellAPI`, `main.py` `api start` | Duplicate of web/MCP adapters; default distribution/auth parity |
| Configuration import/export | `MachineSync`, `main.py` sync handlers | File-based utility, not fleet control; validate allowed keys and path safety |
| Scheduled workflows | `extensions.enterprise.WorkflowEngine` | Generates install instructions, unlike retired agent executor; scope/quoting/support decision |
| Optional boot objects | `main.py` extension construction block | Further lazy initialization; package export laziness alone is insufficient |
| Web/MCP/IDE/plugin/remote | corresponding core/adapters | Common execution contract or explicit exclusion from core release |
| Generative UI remnants | script/explanation handlers and historical guides | Actual availability labels and inert-route/help cleanup |

## Remaining scope

Web/MCP/IDE/plugin/remote adapters, the auxiliary local API, config import/export,
workflow scheduling, optional extension boot objects, generative UI residues and
historical package/help claims still require separate ownership and removal decisions.
Lazy package exports do not mean the main application has no optional boot objects.
Keep shared planning/scope controls: they are not autonomous agents.

Persistent shell semantics, unified capability registry, bounded cancellation/output,
held-out intent evaluation, full diagnostic UX, clean packages and interactive
Windows/Linux acceptance remain open. No production certification, commit, push or
publication. No native C++ behavior changed in this slice; executable stays unchanged.

## Final platform and runtime checkpoint

- Linux final full suite: **2,227 passed, 17 skipped** (`full_linux_final.log`).
- Native regression suites: **4/4 Windows and 4/4 Linux**; reused unchanged native
  builds and exercised them against the updated Python source.
- After voice removal, Windows full run had 2,224 passes, 33 skips and one obsolete
  source assertion demanding the removed voice import. Replaced it with an explicit
  no-import/no-install-guidance retirement check; **103 focused tests pass**.
  Final full Windows rerun: **2,225 passed, 33 skipped**, 211.43 s
  (`full_windows_final2.log`). No failures remain in the final platform runs.
- Repository Ruff passes. Strict type checks: 11 source files pass; existing debt
  remains 95 diagnostics under the unchanged budget of 112 (not fully type-clean).

Restarted only the identified native app and its daemon Python pair. New native
PID 7348, launcher 9272, worker 23656. Private IPC and installed CLI are ready;
`/voice` and `/listen` return retirement without capture; agent, scraping and
listener retirement remain in force. `show current directory` resolves locally
to `Get-Location` in 15 ms without executing it. Out-of-scope checking still denies.
Session/settings and legacy database hashes are unchanged (`runtime_after.json`).
The native executable hash remains
`4b246d5cd7e20f0d4ff76a0cedc169b7264762c8ae8e71d5db22ba9ad1103a0c`.

This is workspace-source/app verification, not a fresh packaged installation or
visual terminal acceptance. No cloud egress certification for every artifact is claimed.
