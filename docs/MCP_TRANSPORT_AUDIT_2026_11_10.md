# MCP request admission and recovery — 10 November 2026

## Scope

Continues the [current production plan](PRODUCTION_PLAN_2026_11_10.md) after
[Python plugin retirement](PYTHON_PLUGIN_RETIREMENT_AUDIT_2026_11_10.md). This hardens
an existing explicitly launched local stdio adapter; no listener, cloud backend,
agent capability or automatic startup was added. MCP support qualification remains
open. Existing scope, RBAC, DLP and approval requirements remain unchanged.

## Findings and fixes

- The stdio loop used unbounded `readline()` and caught only `ValueError` during
  decoding. It now reads at most **262,145 bytes** to enforce a **262,144-byte**
  frame cap (including newline/CRLF). Oversize emits a fixed error and ends the
  session without draining untrusted input. Incomplete EOF frames never dispatch.
- Complete invalid frames emit a fixed parse error and allow the next frame. Input
  must be UTF-8 with no duplicate members, non-finite numbers or lone surrogates;
  nesting is capped at **32** and structure at **16,384 nodes**, including keys.
  The depth scan runs before `json.loads`; no request text is echoed on errors.
- Existing object/params checks remain. IDs reject arrays/objects/booleans/floats;
  explicit non-object tool arguments cannot fall through via falsy defaulting.
- Previously notification-only `tools/call` could invoke a tool without a response.
  Notifications now never execute tools or issue approval tickets. Initialized
  notification handling remains. Boolean timeouts no longer act as integer 1.
- Transport open/close resets approval tickets and initialized state. EOF, broken
  input/output and Ctrl+C restore protocol stdout. Owned initialized executor,
  history and model resources are cleaned independently, without loading new ones.
  Caller-injected engines retain caller ownership.
- Added the dependency-free decoder to strict type checks (now 12 files). No core
  command-policy, execution-scope, approval store, RBAC or DLP implementation changed.

## Evidence

Final gate results (local evidence: `build/mcp_transport_2026_11_10/`):

| Gate | Result |
| --- | --- |
| Focused MCP/scope/production tests | **155 passed** (47 new transport cases) |
| Full Windows Python suite | **2,530 passed / 34 skipped** |
| Full WSL/Linux Python suite | **2,533 passed / 17 skipped** |
| Native tests, Windows and Linux | **4/4 each** |
| Ruff | passed |
| Type contracts | **12 strict files clean**, legacy debt **93 / 112** |
| Fresh wheel | expected transport source hashes and retirement guard passed |
| Clean installed wheel | real stdio recovery, notification refusal, oversize and no state creation passed |

Wheel SHA-256: `4fb1a537bb6350ddefdc7081ed97cc5b685d24d47bb9c18b6229a62ea74ac993`.
The wheel was installed with `--no-index --no-deps` into a disposable build-local
venv, not the operator environment. This proves isolated import/protocol behavior,
not dependency-complete model or native-shell acceptance.

The unchanged native executable was relaunched in Windows Terminal with the updated
checkout worker. IPC status, existing local help/runner/current-directory translation,
retired interfaces, shared scope denials and operator preservation assertions pass.
Session/settings/configuration and legacy data hashes match baseline; exact plugin
and trust inventory matches. No visual or interactive keyboard acceptance performed.
`processes_after.json`, `runtime_after.json`, `installed_probe.log`,
`operator_plugins_after.json`, `validated_source_hashes.json` and
`validation_summary.json` record the results.

Early test attempts exposed Windows pytest's environment-size limit on enormous
parameter IDs and incorrect injected-engine cleanup fixtures. Short IDs and explicit
ownership fixed the harness; final transport, focused and full suites pass. The
first direct probe invocation lacked the checkout import path; the successful
`python -c`/`runpy.run_path` invocation used the intended checkout runtime.

## Explicit limitations and next work

The frame cap bounds memory for one admitted request, not the whole process or a
hostile client's lifetime. A slow sender can still hold a synchronous read; a tool
runs synchronously before another input frame can be processed. No idle deadline,
concurrent cancellation, audit-size cap or outbound queue/backpressure contract is
claimed here. Those and supported MCP/IDE/WASM scope are further qualification work.
The existing audit constructor reads its chain tail at startup; this slice does not
claim all MCP startup is free of file reads. No operator client config was changed.

A fresh wheel can prove packaging/source parity and a dependency-free protocol
probe, not clean installed native-model execution, no-egress behavior or MSI upgrade.
Standalone Linux and visual terminal acceptance remain open. No commit, publication
or production certification.
