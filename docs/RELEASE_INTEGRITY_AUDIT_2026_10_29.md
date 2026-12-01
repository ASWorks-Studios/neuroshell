# Release and offline installation integrity — 29 October 2026

This continuation addresses the stale/incomplete packaging paths identified in
the codebase/scope audit. Application execution policy is unchanged in this pass.
The existing operator daemon and root executable were preserved. Installer tests
used isolated temporary directories; no MSI was installed and no release was
published.

## Repairs

- Four legacy build entry points now delegate to one platform-native C++ runtime
  builder. The old paths could compile a C# host, collect large unrelated Python
  stacks, claim unsupported graphical outputs, or package stale/incomplete files.
  The consolidated builder creates a fresh CMake directory, stops on any build or
  native-test error, and assembles a complete runtime. Importing build modules no
  longer starts packaging or changes `dist`.
- Bundle assembly validates the host version, model manifest and copied files,
  builds or accepts trusted wheels, and resolves all transitive dependencies
  offline before publication. Work takes place in a temporary sibling directory;
  failures leave no published partial bundle. Existing output is preserved, and
  cooperating builds are serialized with an exclusive lock.
- Offline installation requires a nonempty, duplicate-free manifest; canonical
  relative paths; all mandatory files; exactly one NeuroShell wheel; and matching
  hashes/platform/architecture. Unlisted files and links are rejected. Pip consumes
  only the verified wheel directory with network indexes disabled and caller pip
  configuration excluded. Fresh failed environments are cleaned; existing
  environments are preserved. Matching receipts are reverified without reinstalling.
- A real Windows install exposed an asynchronous `os.execv` bootstrap problem.
  The corrected bootstrap imports its launcher from the interpreter's standard
  library, waits for isolated Python, and propagates failure. Regression tests
  verify both failure status and resistance to import shadowing from the bundle.
- MSI generation enumerates exact verified files instead of harvesting an entire
  directory recursively. XML paths and Unicode RTF licenses are escaped correctly;
  version mismatches and output inside the input bundle are rejected. WiX works in
  a temporary directory and cannot report a stale preexisting MSI as success.
- Archive generation includes only inventoried payloads plus the manifest,
  excludes installed environments, preserves executable modes, hashes bytes as
  they are written, and preserves existing output. CI now uses these shared build
  and archive functions instead of independent shell/inline implementations.

## Validation boundaries

Real runtime smoke tests copy each bundle outside the checkout, install from
bundled wheels, repeat the installation, load ONNX and the native C++ extension,
launch a daemon at a unique endpoint, exercise shared settings/scope, and execute
benign native read/runner features. An unlisted wheel must be rejected without
damaging the healthy runtime. Only test-owned daemon processes are stopped.

Windows uses Python 3.12.10. A separate Python 3.12.16 environment was prepared
under WSL `/tmp` for Linux release assembly and offline installation; the existing
Linux application test environment remains Python 3.13.12. This distinguishes
Python 3.12 release evidence from the broader source-suite compatibility check.

Local MSI compilation validates the container, not an interactive installation
or upgrade. It stages the bundle and still requires Python 3.12 plus runtime
bootstrap. MSI bootstrap/upgrade UX, macOS/DMG, Docker/AppImage, live providers,
independent intent accuracy, and common scope enforcement across batch/web/MCP
entry points remain open. Signed publishing requires the existing provisioned
release keys; generated local artifacts are unsigned validation artifacts.

The 60% CI gate, source/exclusion configuration, and branch collection are
unchanged. The above-98% objective is not complete.

## Final evidence

All artifacts/logs below are under `build/release_integrity_2026_10_29/`.

| Check | Result | Evidence |
|---|---|---|
| Windows full suite | 1,874 passed / 32 skipped | `full_windows.txt` |
| Linux full suite | 1,876 passed / 16 skipped | `full_linux.txt` |
| Final Windows packaging suites | 63 passed / 1 skipped | `targeted_release.txt` |
| Final Linux packaging suites | 64 passed | `targeted_linux_release.txt` |
| Fresh Windows native build and tests | 4/4 native suites passed | `build_bundle_windows.txt` |
| Existing Linux native host, retested | 4/4 passed | `ctest_linux.txt` |
| Final Windows/Linux offline installation and native runtime | Passed | `offline_windows_release.json`, `offline_linux_release.json` |
| Final MSI compilation and file-table comparison | 54/54 expected files, no installation | `msi_release.txt`, `msi_validation_release.json` |
| Ruff | Passed | `ruff_release.txt` |
| Expanded type gate | Eight contract/release files clean; 105 legacy diagnostics against unchanged 112 budget | `types_final.txt` |

The final XML directory-key lookup and expanded type-gate arguments followed the
full suites. Both platforms reran the affected packaging suites. Stale coverage
records for `scripts/build_windows_msi.py` and `scripts/check_types.py` were
discarded before collecting the final Windows packaging coverage; unchanged
records were retained. This deliberately does not credit the old type-gate line
records or add duplicate test counts. See `coverage_refresh.txt` and the saved
`coverage_before_type_fix.sqlite`.

Final coverage is **64.479531841%** (**23,359 / 36,227** statement-plus-branch
outcomes), with **12,144 additional outcomes** required to exceed 98%. Statement
coverage is 67.8885%; branch coverage is 54.5317%. See `coverage_release.json`
and `coverage_analysis_release.json`. The earlier full-run 64.532% result is a
pre-final-fix checkpoint, not the final figure.

Final archives and MSI are in `validated_release/`, alongside `SHA256SUMS.txt`:

| Artifact | SHA256 |
|---|---|
| `NeuroShell-windows-x86_64.zip` | `4081d7f5057b3463b7b99bab6d8410a87733841857e7da9106b5ee7b98f0bc11` |
| `NeuroShell-linux-x86_64.zip` | `0f2b5a51fa1ed8380d7dc15a8820495324cdea7d5d03326614f238053e1b454c` |
| `NeuroShell-windows-user-5.18.0.msi` | `41595dc93d8297dceb1278148ef3e9529af8fb1c046a8b4b767e432d0b2b6e20` |

The standalone installer and all ten changed build/type scripts inside both
archived wheels match the final working tree byte-for-byte. Wheel hashes and
artifact sizes are in `artifact_hashes_release.json`; the final wheels are under
`wheels_release/`. The Windows wheel SHA256 is
`b919246a087766821e663976888b16b759cf444be83a51946885ae0f405d7077`;
the Linux wheel SHA256 is
`fe7507bb8d19e953b8e799a92ebf8ada8295bc22e69c29a7c0e6127cdc6c2017`.

The final Linux assembly directory is `/tmp/neuroshell-bundle-final-20261029` in
Kali WSL. The portable Linux ZIP in `validated_release/` is retained in the Windows
workspace. Old candidate bundles and logs remain separate from final artifacts.
No root executable replacement was needed: application/C++ runtime source was
unchanged in this pass. The operator daemon remains untouched and still needs a
restart to load the earlier settings/scope changes.

Next priority is a common execution-policy contract across native batch, Python
feature, web and MCP paths, followed by meaningful coverage, independent intent
evaluation and real provider/macOS/installer-upgrade validation. These are still
production gates, not completion claims.
