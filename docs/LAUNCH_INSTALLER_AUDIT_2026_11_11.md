# Launch installer / release audit — 2026-11-11

## Scope and conclusion
Audited install_runtime.py, prepare_release.py, build_release.py,
archive_release.py, their tests, and earlier release/qualification notes.
This is candidate preparation, not global-launch certification. Supported
bundle targets: 64-bit Python 3.12, Windows x64 and Linux x64. Nothing was
published, installed, signed, uploaded or restarted. No core/updater.py or
equivalent updater implementation was found in the owned source paths.

## Concrete fixes
1. Offline dependency references: pip --no-index does not forbid PEP 508 direct
   URLs. Every wheel now has METADATA inspected, including folded Requires-Dist.
   URL/file/VCS references are rejected before installer subprocesses, including
   extra-gated references. Dependency wheels receive the same checks as the
   project wheel. Assembly rechecks downloaded transitives before offline
   resolution. The online build phase is not an air-gapped operation.
2. Wheel paths and identity: reject noncanonical/absolute/traversing paths,
   Windows aliases, control characters, links, ZIP names normalized by Python,
   duplicate/case-colliding entries, oversized entry counts/expanded sizes and
   oversized metadata. Exactly one bounded top-level METADATA must match wheel
   distribution/version/dist-info identity. Duplicate distributions are refused.
   Existing inert web/plugin payload and retired-dependency checks remain.
3. Bundle version must match the unique project wheel. Build, assembly and
   install now refuse unsupported Python/platform/architecture combinations.
4. Installed-origin smoke: isolated Python must import config, native extension
   and native_engine within the installed prefix, load the installed model
   directory and report verified artifacts plus readiness. The installed model
   override already existed; this change does not claim that was previously
   broken.
5. Archive publication now uses atomic no-replace hard-link creation, avoiding
   POSIX rename replacement of a concurrent winner and preserving broken
   output symlinks. Filesystems without hard-link support fail closed; there
   is intentionally no overwrite fallback.

## Actual evidence
- 42 tests/test_release_wheel_contract.py tests PASS using --noconftest --no-cov.
  These are in-memory/synthetic packaging unit tests, not policy-service,
  process-launch, host, clean-install or Linux integration evidence.
- 54 tests/test_release_integrity.py filesystem tests collect (96 combined).
  Four new regressions cover version mismatch, transitive direct URLs,
  concurrent archive output and broken output symlink preservation. Existing
  synthetic dependency wheel fixture was corrected to valid ZIP metadata.
- Filesystem fixture execution is BLOCKED by WinError 5 while enumerating
  pytest temporary roots, both default and a fresh workspace-local basetemp.
  No ACL, ownership or policy workaround was applied.
- Ruff passes all four scripts and the new unit module; existing integrity
  module passes with only its pre-existing E701 single-line style ignored.
- Existing build/wheels/neuroshell-5.18.0-cp312-cp312-win_amd64.whl is STALE:
  metadata still includes FastAPI/Uvicorn legacy extras. Validator correctly
  refuses it. This is rejection evidence, not fresh-wheel qualification.

## Trust and lifecycle boundaries
- bundle-files.json is an internal integrity inventory, NOT an authenticated
  publisher signature. Installer verifies its own listed bytes only after it
  starts. Verify the outer archive with a separately trusted publisher key/hash
  before executing it; an attacker replacing all bundled files can replace the
  inventory too. No invented publisher identity, key or production pin was used.
- HTTPS model download requires operator-supplied SHA256; local --model-dir
  assumes trusted input and checks manifest/content consistency. Checksums do
  not establish publisher identity.
- Direct dependency versions are bounded/pinned but online wheel building and
  transitive resolution remain upstream inputs, not reproducible trust proofs.
  Validated offline wheelhouses and authenticated final archives are needed.
- Ordinary installer exceptions remove only the newly created virtualenv and
  release the lock; existing runtimes are preserved. Process kill/power loss may
  leave a partial .venv or lock; no crash-atomic repair is promised.
- Updates remain side-by-side: extract/verify a new directory; retain the old
  bundle for manual rollback. No automatic upgrade, migration or uninstall
  transaction was added. Removing a bundle does not delete external user data;
  shared-state rollback is not guaranteed.
- Re-running installation checks inventory and smoke readiness, not every byte
  of every installed dependency. A user-writable runtime is not authenticated
  against a same-user attacker.

## Remaining launch gates
Fresh source-built artifacts; authenticated model provenance; vetted dependency
wheelhouse; full filesystem tests in a permitted runner; clean-machine Windows
and Linux x64 install, re-run, failure, side-by-side upgrade, rollback and manual
uninstall checks. Exercise no-network operation and installed import/model
origins outside the source tree. Validate signed final archives and host/extension
ABI parity. Document state retention and rollback limits. Never publish stale
build output.
