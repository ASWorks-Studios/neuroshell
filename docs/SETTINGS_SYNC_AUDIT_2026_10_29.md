# Native/Python settings synchronization — 29 October 2026

This continues the native wiring checkpoint without discarding the existing
working tree. Provider settings, model switching, credential loading, and daemon
startup now have verified contracts across the native host and Python service.
This is a production-hardening checkpoint, not a claim that every feature or
arbitrary English request works perfectly.

## Changes

- **One live settings path.** Native provider/model menus, `--settings`, Python
  `/api-key`, `/model`, and editable LLM `/config` values use `RuntimeSettings`.
  Saving prepares a separate client, persists configuration, then publishes it.
  The native UI updates its displayed values only after a successful response.
  Settings snapshots include a revision, provider catalog, endpoint, and
  credential-presence flag, but never credential values.
- **Reliable reconfiguration.** `LLMRuntime` gives existing components a stable
  client reference. Bound calls retain their original client and configuration
  while subsequent calls use the replacement. Retired HTTP transports close
  after their last caller releases them. Assignments that previously shadowed
  nonexistent `model` or incorrect `config` attributes were removed.
- **Persistence and validation.** Configuration writes preserve unrelated and
  unknown extension sections. Invalid settings and stale revisions cannot
  partially update active state. External config edits are detected before
  saving; conflicting environment overrides produce an actionable error.
  New credentials require Fernet. Failed saves restore the prior encrypted
  secret file and backup where storage permits, with an explicit recovery error
  if rollback itself fails. Invalid boolean text cannot silently become false.
- **Provider and model consistency.** Provider changes reset model and endpoint
  defaults. Known default models from another provider and unsupported native
  models are rejected. Cloud model selection stays with its provider; choosing
  the bundled model switches back to native. Ollama inventory uses the configured
  host, a bounded timeout, and current SDK model/timestamp fields. Configuration
  success does not claim that a remote model exists or that credentials work.
- **Credentials and cancellation.** Native keys travel through the local IPC
  request, rather than shell arguments or TOML. Escape/Ctrl+C in the masked
  provider prompt cancels the update. Uppercase encrypted keys written by the
  GUI now reach all corresponding Python HTTP transports; legacy lowercase keys
  remain supported. GUI and terminal provider metadata share one catalog,
  including Gemini's OpenAI-compatible endpoint.
- **Startup readiness.** A daemon can answer `ping` while its modules are still
  loading. A separate nonblocking `readiness` response now distinguishes loading,
  ready, and failed initialization. Native settings/startup callers wait for
  readiness within a bounded deadline. An incompatible older daemon is reported
  explicitly instead of being treated as ready.
- **Removed duplication.** The native settings TOML parser/rewriter, disconnected
  vault fallback, hardcoded native provider/model menus, and ModelManager's
  unconditional Ollama warm-up were removed. Unsupported performance and
  native-active labels were corrected. Unrelated features were retained.

## Final verification

Evidence is under ignored `build/settings_sync_2026_10_29/`.

| Check | Result |
| --- | --- |
| Full Windows Python suite | **1,690 passed, 31 skipped**, 513.86 seconds |
| Full Linux Python suite | **1,691 passed, 16 skipped**, 316.05 seconds |
| Native C++ suites, including actual PTYs | **4/4 on each platform** |
| Focused Windows settings and slash routes | **80 passed** |
| Compiled Windows feature/daemon tests | **28 passed** |
| Ruff | Passed |
| Type gate | Passed, **106 diagnostics / unchanged 112 budget** |
| Statement + branch coverage | **62.5681%**, unchanged 60% gate passes |
| Installed wheel, ONNX, C++ extension, external-directory host | Passed |
| Installed native daemon provider/model persistence | Passed |
| Root executable hash and feature-registry smoke | Passed |

The new cases verify rollback, credential secrecy, provider-specific credential
loading, concurrent stale saves, external changes, environment overrides,
in-flight client lifetime, invalid values, Ollama inventory, Python handlers,
and native JSON contracts. The real-host tests verify changes across successive
processes, saved TOML, invalid-setting exit codes, and a daemon deliberately held
in the loading state after it begins answering pings.

The final full logs are `full_windows_final.txt` and `full_linux_final.txt`.
`coverage_windows_final.json` and `gap_final.json` contain the final coverage
measurement. Native results are `ctest_windows_final.txt` and
`ctest_linux_final.txt`. Installed checks are `installed_release.json`,
`installed_settings.json`, and the release packaging logs. Tests used private
IPC endpoints and disposable state; cleanup terminated only test-owned daemons.

The first full results are preserved for diagnosis. Linux exposed a test that
incorrectly required the optional Ollama SDK; the inventory test now provides
its transport fixture explicitly. Windows exposed the genuine startup readiness
race and an API-key test inheriting an environment credential. The readiness
contract and explicit credential isolation resolved those failures before the
final full runs. The only subsequent Python change removes an empty EOF line.

The root `NeuroShell.exe` matches the verified build:
`aaea75a59ec6c77b4927e88a012c9424374d8454ded588a029f9cb6a044189a1`.
The preceding executable is retained as
`build/settings_sync_2026_10_29/NeuroShell.before-settings.exe`, hash
`c93e3dd6108f1a404838fc84100b035c4f10e97021db4557c923c2e69a1a8842`.
No commits or releases were published.

The final installed wheel is
`build/settings_sync_2026_10_29/wheels_release/neuroshell-5.18.0-cp312-cp312-win_amd64.whl`,
SHA-256 `4a8f5a1a8658bda54203572fba192721ae43af913daf9f7a4ccce73e295798eb`.
The installed smoke and private-daemon settings check passed after this final
wheel was installed; their logs end in `_release.txt`.

## Remaining work

The user's **above-98% coverage target remains open**. The measurement covers
22,512 of 35,980 statement/branch outcomes; **12,749 additional outcomes** are
needed to exceed 98% at this revision. Source selection, exclusions, branch
measurement, and the 60% CI threshold were not weakened. Coverage does not
measure independent natural-language accuracy.

Native edition and scope controls still have separate state from Python. In
particular, native scope defaults include private LAN ranges while Python starts
with loopback. Unifying state ownership and fail-closed scope validation is the
next integration priority. Standalone GUI/web settings are not fully routed
through this daemon service; external file edits currently require a service
restart. Metadata sharing does not establish full UI synchronization.

Secret rollback handles tested write failures, but separate secret/config files
are not a crash-atomic database transaction. Revision checks serialize this
service's clients; external processes do not yet share a filesystem transaction
lock. Live cloud/model availability, graphical rendering and all editor key
bindings, sustained interactive load, macOS/Docker execution, and GPU training
remain unverified. Earlier independent-intent evaluation limitations still apply.

The pre-existing operator daemon was preserved and still holds older Python
modules. **Restart that daemon to activate this checkpoint in existing sessions.**
The new host reports an incompatible daemon explicitly. All reported daemon
checks used fresh isolated processes, including the installed wheel.

## Reproduction

```text
cmake --build build --config Release --parallel 2
ctest --test-dir build -C Release --output-on-failure
.venv/Scripts/python.exe scripts/run_tests.py tests -q --tb=short --cov=. --cov-report=json:build/settings_sync_2026_10_29/coverage_windows_final.json
.venv/Scripts/python.exe -m ruff check .
.venv/Scripts/python.exe scripts/check_types.py
build/install-smoke/Scripts/python.exe scripts/smoke_installed.py --model-dir models/native_ai --host NeuroShell.exe --output build/settings_sync_2026_10_29/installed_release.json
build/install-smoke/Scripts/python.exe -I build/settings_sync_2026_10_29/verify_installed_settings.py
```

Linux validation uses Kali WSL, `/tmp/neuroshell-validation-clean-20261028/bin/`,
and `/tmp/neuroshell-native-build-20261028/neuroshell`. Set `NEUROSHELL_TEST_HOST`
to that binary when running compiled-host Python tests. Native nonsecret settings
can be inspected with `NeuroShell.exe --settings`, or changed with
`NeuroShell.exe --settings <provider> <model>`; enter keys through the masked menu.
