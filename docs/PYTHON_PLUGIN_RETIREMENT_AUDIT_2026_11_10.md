# In-process Python plugin retirement — 10 November 2026

## Decision and evidence

Continues the [November production plan](PRODUCTION_PLAN_2026_11_10.md) after
[browser adapter retirement](WEB_ADAPTER_RETIREMENT_AUDIT_2026_11_10.md).

The legacy `extensions.plugin_system.PluginSystem` imported arbitrary Python into
NeuroShell's own process. It was created during startup and exposed through
`/plugins load`, reload and trust operations. Trust records and capability labels
existed, but module import ran before later capability checks; name-based trust and
an environment override also existed. Labels are not a Python sandbox. This audit
does not claim malicious operator plugins were observed or executed.

Retire this optional loader rather than expanding the core terminal's authority.
Preserve user plugin code, trust records and ordinary project commands. The separate
WASM runtime and MCP server are not retired by this decision.

## Implementation

- Removed startup construction and public extension export. Deleted dynamic import,
  discovery, trust mutation, hook and arbitrary command execution implementation.
- Kept inert compatibility classes. Every former loader operation raises the same
  retirement error, including when called on an object bypassing construction.
- `/plugin` and `/plugins` reject locally in native interactive/CLI, Python routing,
  slash IPC and translation, before model access or state/authority consultation.
- Plain `plugin`, `plugins`, `python plugin.py`, project package scripts and the
  distinct `neuroshell-plugin` WASM CLI remain ordinary commands.
- Core exports are lazy: an isolated regression caught eager `core.__init__` imports
  loading executor/context/history while importing a retirement module. Public
  class names remain available; inert imports do not load execution modules.
- Replaced obsolete load-success tests with negative loader/data-preservation,
  routing, offline-native and installed-wheel contracts. Updated help and docs.
- Bundle validation rejects a stale Python loader even when the outer inventory is
  rehashed. Existing browser guards remain; LF normalization preserves portability.

## Adapter inventory / next boundaries

- In-process Python plugins: retired; user code/trust data preserved.
- WASM/WASI `core.plugin_runtime`: unchanged; optional capability-based runtime.
  Never imply `/plugins` enables it. Production qualification remains open.
- Stdio `core.mcp_server`: unchanged; shared execution scope, approval tickets, RBAC
  and DLP already exist. The stdio loop still calls unbounded `readline()` and
  forwards decoded JSON to `handle_message`, which already rejects non-object
  requests. Bound line length and nested JSON decoding, then prove EOF/recovery and
  request-admission behavior. This is a source finding, not a remote-exploit claim.
- `intelligence/lsp/lsp_client`: unchanged project tooling. Do not equate LSP with
  a retired cloud agent. IDE shortcuts still invoke ordinary developer tools.
- `intelligence/mcp/mcp_client`: no production call site found in this bounded audit;
  optional and unqualified, not a reason to restore cloud agents.

## Validation

Evidence: `build/python_plugin_retirement_2026_11_10/`.

- Final full Windows: **2,483 passed / 34 skipped** (262.97 s).
- Final full Linux/WSL: **2,486 passed / 17 skipped** (257.68 s).
- Focused integration/plugin/MCP/WASM checks: **170 passed per platform**.
- **51** plugin-retirement contracts plus stale packaged-loader rejection.
- Native rebuild and CTest **4/4 on Windows, 4/4 on Linux**. Initial native test
  harness call-name error was corrected before the successful builds/tests.
- Ruff passes. Eleven strict files typecheck; existing legacy diagnostics are
  **93**, down from 94, under the unchanged budget of 112.
- Initial full suites each found one obsolete plugin-help expectation. Updated it
  to assert retirement rather than restoring loader behavior; final full reruns pass.

Fresh Windows wheel built from an isolated source snapshot, validated against
current endpoint/installer/routing sources, and installed only in a separate
no-dependency test environment. Import/construction cannot load execution modules,
start threads/network, create operator state, or revive plugins through the old
untrusted-plugin environment flag. Installed package validator passes. SHA-256:
`b1c5971e27713ecac035306e41c38676c52104213485e822546e3cf0729c5c81`.
This is not a fresh native-model or installer upgrade certification.

Activated the tested native binary with a verified backup, then restarted only
NeuroShell and its daemon. App PID **12028**, launcher **22508**, worker **21296**.
Live IPC is ready; `/plugins`, load and trust requests refuse locally; normal help,
runner usage and deterministic current-directory translation still work. Scope
checks continue denying the out-of-scope fixture without executing a command.
Session/settings/configuration and preserved legacy database hashes match baseline.
Exact plugin-tree/trust-file inventory also matches; no user plugin file was touched.
No visual UI or interactive keyboard acceptance was performed.

`validation_summary.json`, `runtime_after.json`, `operator_plugins_after.json`,
`processes_after.json`, `installed_probe.log` and `validated_source_hashes.json`
record the evidence. The fresh wheel is not published or installed into the user's
working Python environment; live Python runs the updated checkout.

## Remaining release gates

MCP/IDE/WASM support decisions and contract parity; complete fresh native-model
installation and dependency/egress qualification; approval replay/context-change,
recovery and soak testing; standalone Linux and interactive terminal acceptance.
No commit, push, publication, broad data cleanup or production certification.
