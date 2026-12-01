> **Latest: global launch NO-GO.** [11 November launch audit, fixes and remaining gates](GLOBAL_LAUNCH_READINESS_2026_11_11.md).

# Supported-runtime qualification checkpoint — 11 November 2026

## Resumed scope and decision

Continued the existing local-first Windows/Linux developer-terminal work, without
resetting the dirty workspace or claiming that historical tests certify current code.
The prior retirement and scope audits remain authoritative. Current source is a
**draft candidate, not production-qualified**. No installation, publication,
commit, or application restart was performed in this continuation.

## Concrete changes

- Retained the focused English search-rendering hardening from this work slice:
  explicit literal search arguments, shell-aware quoting, constraint/ambiguity
  abstention and regression cases (`intelligence/translator.py`,
  `tests/test_plain_english_regressions.py`).
- Unassessed scripts, interpreters, package/build tasks and uncertain wrapper
  options require review rather than being assumed harmless. Chain caution is
  preserved. This is conservative classification, **not a full shell parser or
  script-content sandbox**. Existing explicit development preapproval remains.
- Native undo text now describes recorded files only; snapshot failure also
  surfaces a no-undo-point warning. It does not promise rollback of arbitrary effects.
- Added `scripts/qualify_supported_runtime.py`: actual local model, supported
  translation/abstention cases, isolated fixed create/read/copy shell fixtures,
  and separated timing distributions. Installed mode requires `-I`, checks
  package/native-extension import origins, and rejects a model outside the bundle.
- Release CI wires that script after Windows/Linux x64 bundle bootstrap and
  retains evidence. Artifact verification checks actual bytes before signing
  review-only manifests; templates are not claimed as published channels.
- README describes complete candidate bundles rather than unsupported standalone
  executable, pip, macOS/ARM64, or certified package-manager installation claims.

## Evidence collected in this continuation

Evidence directory: `build/production_qualification_2026_11_11/`.

| Check | Observed result | Limits |
| --- | --- | --- |
| Full Ruff check | Passed | Static analysis only |
| Type gate | Passed; 12 strict files, existing debt 93 / budget 112 | Not zero repository-wide typing debt |
| Packaging source check | 13 versions agree on 5.18.0 | Templates, not publication/certification |
| Standalone packaging tests | 12 passed | 25 filesystem cases deselected; see release_notes.md |
| Real ONNX benchmark | 80/80 catalog self-consistency; 11/11 curated diagnostics | Not held-out arbitrary-English accuracy; generated commands not executed |
| ONNX search timing | median 18.07 ms; p95 24.00 ms; load 2437 ms | One Windows source run; not end-to-end terminal latency |
| Safety helper AST checks | 26/26 passed | Pure classifier function only; no commands executed and no policy/executor integration |
| Final safety pytest run | Blocked at session setup by named-pipe WinError 5 | 32 setup errors, not test assertion failures or passes; preceded final runner additions |
| Supported-runtime fixtures | Blocked by temporary-directory WinError 5 | `runtime_baseline.json` records failure; no fixture pass claim |
| Native rebuild attempt | Log contains MSBuild banner only | No successful fresh-build/test evidence; native change remains unverified |

An earlier `safety_targeted.log` records 85 passes and one skip, but predates final
runner hardening. It must not be presented as final regression validation.

The user explicitly authorized outside-sandbox isolated qualification. The tool
approval service timed out twice, then failed its request review even after that
approval. No attempt was made to bypass the approval mechanism or weaken ACLs.

## What remains open / exact continuation

1. Restore working execution approval or run the authorized qualification in a
   normal local test environment. Re-run final safety/English regressions through
   `scripts/run_tests.py` with isolated home/config state; do not remove the
   shared policy fixture merely to claim the integration suite passes.
2. Run the source qualifier:
   `.venv/Scripts/python.exe -m scripts.qualify_supported_runtime --model-dir models/native_ai --iterations 20 --output build/production_qualification_2026_11_11/runtime_baseline.json`.
3. Build **fresh** Windows/Linux bundles, bootstrap them, and use each bundle's
   Python with `-I <absolute checkout>/scripts/qualify_supported_runtime.py
   --require-installed --output <evidence.json>` from outside checkout imports.
   Re-run native build and native/IPC/PTY tests against the fresh binaries.
4. A green qualifier validates supported translations and raw shell fixture
   effects, **not production-executor authorization, PTY, lifecycle, clean-machine
   install/uninstall, update/rollback, or broad novice accuracy**. Those acceptance
   and held-out gates remain open, as does the requested >98% coverage target.
5. Do not call offline environment flags network isolation or no-network proof.
   Keep candidate publication and production certification blocked until their
   independent gates are satisfied. Review `release_notes.md` for packaging limits.
