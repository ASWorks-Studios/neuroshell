# Windows candidate continuation — 11 November 2026

## Status: local candidate work; public release NO-GO

This checkpoint continues the interrupted launch-readiness session. It does not
claim global readiness, universal command accuracy, a safe automatic interpreter,
or qualification on a machine without developer dependencies. Existing user edits
and prior generated releases are preserved. No system installation, signing or
publication has been performed in this continuation.

## Changes and observed evidence

- Literal-path and search translation regressions corrected; interpreter/script
  execution still requires review instead of being relabelled intrinsically safe.
- Native launcher selects its adjacent private Python and passes `-I -B -X utf8`;
  runtime imports cannot fall back through caller CWD/PYTHONPATH. `-B` avoids
  mutating the inventoried program directory with bytecode caches.
- Native signed-manifest tests now sign the changed repository-namespace fixture
  with the already documented deterministic public TEST seed. No production key
  was generated, accessed or installed. All four freshly built native tests pass.
- Application wheels build from owned clean source staging, never stale
  setuptools `build/lib`, retired browser files, or developer native extensions.
- Runtime candidate constrains NumPy 2.4.3, ONNX Runtime 1.31.0 and tokenizers
  0.22.2. These are observed/tested versions, not a redistribution-rights attestation.
- Wheel verifier permits only simple inactive optional-extra browser declarations,
  not a browser distribution wheel, active native dependency, compound marker or
  direct URL. Offline resolver remains required to validate the full closure.
- MSI checks the exact inventory before and after compilation and publishes
  without overwriting a concurrently produced destination. This is an accidental
  mutation/race check, not a hostile-filesystem snapshot guarantee.
- Five model artifacts have a validated SHA-256/size inventory in
  [model provenance](MODEL_PROVENANCE.artifacts.json); upstream revision,
  redistribution rights and independent accuracy remain unverified.

## Artifact history — do not confuse a build with qualification

The first local output is
`build/windows_release_2026_11_11/NeuroShell-windows-x64-self-contained`
and its ZIP. Its private-runtime smoke passed on this development machine, but
PE inspection found missing app-local Visual C++ runtime DLLs (including MSVCP140).
**That first candidate is incomplete and must not be shipped or used as clean-machine
acceptance evidence.** It is preserved rather than overwritten. The corrected V2 candidate below includes genuine app-local CRT inputs,
retained license text and normal/delay PE import inspection.

## Verification continuation

- First full Python run: **3,110 passed / 39 skipped**, 304.24 seconds.
  `coverage.json`: 17,615/24,931 statements and 5,150/8,722 branches;
  combined **67.646272%**, not >98%. Configured exclusions apply;
  this is not independent all-source coverage certification.
- Python strict subset: 12 files clean; type ratchet: 93 existing diagnostics
  versus budget 112. VS Code extension `tsc --noEmit`: exit 0.
- Final full Python run: **3,115 passed / 39 skipped**, 313.49 seconds.
  `coverage_v2.json`: 17,672/24,956 statements and 5,163/8,740 branches;
  combined **67.767688%**, not >98%. The final seven NumPy packaging tests
  were added after that run; the final targeted rerun covers them.
- Final focused packaging/wheel regression run: **102 passed**, 3.09 seconds.
  Full Ruff, packaging consistency and type checks passed (93 existing type
  diagnostics remain).
- Native CLI now rejects unknown/misplaced flags before host initialization;
  seven separate executable probes returned 2 with no state directory created.
  Native rebuild and CTest: **4/4 passed**, 13.21 seconds. Frozen host SHA-256:
  `211fb2755615eef55a0465c27bbe4010036f83290015aa8e29e5a93c27e6a61e`.
- Genuine Microsoft runtime EULA was extracted as inert WiX Burn data. Source
  EXE and all ten CRT DLLs are version **14.44.35211.0** (directory label
  `14.44.35112`). Exact license, hashes and signature observations are under
  `licenses/`; developer redistribution approval remains unresolved.
- V1 neutral-CWD probe verified private imports but found System32 MSVCP use.
  Inventory stayed unchanged (3,662 files). Unknown `--features` had entered
  interactive mode and left an owned daemon after timeout; that exact process
  was stopped. The new guard is tested; forced-kill interactive cleanup remains
  an unqualified lifecycle gate.
- First V2 attempt failed closed at native import auditing: the official NumPy
  wheel uses a renamed, vendored MSVCP DLL in `numpy.libs`. A narrowly pinned
  resolver was implemented and regression-tested; the audit was not bypassed.
  Unknown renamed CRT imports still fail closed.

## Evidence and next gates

Current logs live under `build/windows_release_2026_11_11/`. Earlier failed
attempts and the incomplete V1 remain preserved and are not final evidence.

### Completed unsigned V2 artifacts

- Portable folder: `NeuroShell-windows-x64-self-contained-v2/` in that build root.
- ZIP: `NeuroShell-windows-x64-self-contained-v2.zip` (256,587,151 bytes).
  SHA-256: `a4df43e8263787f79655a5a1c17aa0d2eaf18310b86e49fc98e96f1e886636ae`.
- MSI: `msi-v2/NeuroShell-windows-x64-5.18.0.msi` (237,941,296 bytes).
  SHA-256: `b526589f82a71356c5cc02f14ef929f75b8b81172e269b500f7877a1373f27a7`.
- Private Python/model builder smoke passed. All 3,684 inventoried ZIP payload
  files match the folder hashes. The extra manifest JSON is semantically identical
  but ZIP canonical LF versus folder CRLF; byte-for-byte archive/folder identity
  is not claimed.
- WiX MSI build, decompilation and standard ICE validation all exited 0.
  All 3,685 decompiled file paths match the bundle. MSI payload byte extraction,
  real installation/upgrade/rollback/uninstallation were not performed.
- Neutral-CWD V2 smoke with System32-only PATH and hostile Python environment
  overrides passed: help/version/feature list exit 0; unknown flags exit 2;
  doctor exit 1 correctly reports offline service. Private Python imports and
  observed MSVC140 DLLs resolve inside the candidate, including NumPy's pinned
  vendored DLL. Inventory remained unchanged; no state files or child processes
  survived. Report: `build/native_candidate_smoke_v2_2026_11_11/native_smoke.json`.
  This is development-host evidence, not clean-machine qualification.
- `candidate_v2_artifacts.json` records exact hashes and verification limits.
  Source fingerprint and conservative launch inventory are recorded separately
  after these documentation updates; no prior test is represented as independent
  exact-final-source certification.

Public release remains blocked by clean-machine install/upgrade/uninstall and
read-only install-root testing, full license/provenance review, requested coverage
threshold, independent model acceptance and the exact-artifact launch inventory.
Signing and publication have not been performed.
