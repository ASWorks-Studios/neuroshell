# Building a self-contained Windows candidate

NeuroShell — **Powered by ASWorks**.

This is an **unsigned local candidate**, not a signed, certified, or
publication-approved release. See [launch readiness](GLOBAL_LAUNCH_READINESS_2026_11_11.md),
[model provenance](MODEL_PROVENANCE.md), and root `THIRD_PARTY_NOTICES.md`.

## Build prerequisites (not end-user prerequisites)

Use Windows x64, a trusted full CPython 3.12 x64 base installation, the C++ build
toolchain, a newly compiled native host matching `__version__.py`, and the verified
Tier-1 core `models/native_ai` payload (`bge_small_int8.onnx`, `vocab.txt`,
`canonical_recipes.json`, `action_vectors.db`, and `manifest.json` — `37,319,071`
bytes total for the five-file Tier-1 core set required by `MODEL_FILES`). Note that
`scripts/build_windows_bundle.py` currently enforces the exact five-file Tier-1
core inventory in `runtime/share/neuroshell/models/native_ai/`; packaging the
optional Tier-2 SLM GGUFs (`neuroshell-coder-0.5b-q4_k_m.gguf`,
`neuroshell-fixer-lora.gguf`, `neuroshell-explain-lora.gguf`, `402,160,448` bytes)
and `bin/llama/` (`ggml-org/llama.cpp b12785`) into a self-contained installer
requires an explicit bundle-size and redistribution sign-off (see
[model provenance](MODEL_PROVENANCE.md)). Build dependencies are downloaded
into private build directories; this does not install into system Python.
The build environment also needs pefile for the build-only native import audit.
Supply the trusted official x64 Visual C++ redistributable directory and its
genuine applicable license file explicitly; the builder does not fetch or
fabricate license text. Merely supplying a file does not validate legal rights.

```powershell
.venv\Scripts\python.exe scripts\build_windows_bundle.py --host build\windows_release_2026_11_11\native\Release\NeuroShell.exe --model-dir models\native_ai --vc-redist-dir "C:\path\to\Microsoft.VC143.CRT" --vc-redist-license "C:\path\to\applicable-license.txt" --output build\windows_release_2026_11_11\NeuroShell-windows-x64-self-contained --zip build\windows_release_2026_11_11\NeuroShell-windows-x64-self-contained.zip
```

Both output paths must be new. An optional `--wheelhouse DIRECTORY` accepts only
regular wheels, with one current-version application wheel and all dependency
wheels; integrity/retired-artifact checks and an offline resolution run still apply.
A wheelhouse is a trust input: version matching is not proof of fresh source.

## Runtime layout

- `NeuroShell.exe`: native host, with original app icon.
- `runtime/python.exe`: private CPython; no external Python installation needed.
- `runtime/python312._pth`: isolated, relative module paths.
- `runtime/Lib/site-packages/`: application, native C++ extension, dependencies.
- `runtime/share/neuroshell/models/native_ai/`: one verified five-file model set.
- `assets/`, root licenses/notices, `licenses/`, `docs/MODEL_PROVENANCE.md`:
  original branding and attribution, including supplemental tokenizer license.
- `bundle-info.json`: layout/version/build metadata and input wheel hashes.
- `bundle-files.json`: exact shipped file SHA-256 inventory.

This is not an absolute-path virtual environment or a wheel-only bootstrap ZIP.
The builder smoke runs the private interpreter from an unrelated working directory
with source/Python/model overrides removed, uses isolated/no-bytecode flags, and
checks package origins, exact model discovery, artifact integrity, and ONNX readiness.
Inventory hashes detect corruption; they do not authenticate a publisher.

## Scoped Windows build-only workaround

Some restricted-token CPython 3.12 environments create unusable mode-0700 temp
ACLs. `scripts/windows_build_tools.py` is an explicit build-only pip process shim.
Its random temporary directories are confined to one owned build tree and inherit
its ACLs; install commands require `--target` (or dry-run). It never changes system
permissions, installed Python, or production runtime ACLs. PEP 517 uses explicitly
staged build dependencies with `--no-build-isolation`; only that build subprocess
receives the private build-tool import path. This does not bypass blocked networking.

A failed build is not an artifact pass. Fresh-machine installer/upgrade/uninstall
checks, exact dependency/model redistribution review, malware scanning, and optional
signing remain separate release gates.

## Reviewed native dependency constraints

The Windows candidate uses exactly NumPy 2.4.3, ONNX Runtime 1.31.0, and
Tokenizers 0.22.2. These independent runtime constraints live in
scripts/windows-runtime-constraints.txt and are checked against the builder's
reviewed pins. They apply to download, offline resolution, and installation;
an external wheelhouse must contain the exact three versions too. Other resolved
wheel versions and hashes are recorded in bundle-info.json. This pins the tested
native interface and existing notices without claiming all release gates passed.

## App-local native dependencies

The candidate includes the explicit Visual C++ CRT DLL set beside both the
native host and private Python executable. The build fails when a normal or
delay-load PE import names a VC runtime DLL absent from that app-local set.
The build-only audit records all parsed imports in docs/PE_IMPORT_AUDIT.json;
its runtime-closure enforcement is scoped to Visual C++ runtime imports, not
a proof that every other native dependency is present on a clean machine.
For the pinned NumPy **2.4.3** Windows CPython 3.12 wheel, the audit also
recognizes the distinct wheel-private binary
`runtime/Lib/site-packages/numpy.libs/msvcp140-a4c2229bdc2a2a630acdc095b4d86008.dll`,
SHA-256 `a4c2229bdc2a2a630acdc095b4d86008e5c3e3bc7773174354f3da4f5beb9cde`.
This is not a renamed copy of the installed redist. The exception accepts only
that exact basename/hash for importers under `numpy` or `numpy.libs`; it rejects
linked or escaping paths and duplicate matching basenames elsewhere in the
bundle. All shipped PE files, including this DLL, still undergo x64/import
parsing. Arbitrary Visual C++-prefixed imports are not skipped. This narrow
technical allowance is not a license clearance or complete native dependency
closure proof.

The actual CRT hashes and license hash are recorded in bundle-info.json and
all files enter the bundle integrity inventory. A fresh supported Windows
machine with no separately installed VC redistributable remains a release gate.
An earlier local V1 candidate without this DLL set is not usable as evidence
that the bundle is self-contained on a clean machine.

The current local VC runtime input came from the installed official redist
directory named 14.44.35112; the DLLs' actual file version is 14.44.35211.0.
The genuine runtime EULA was extracted, without executing the installer, from
the locally installed Microsoft-signed vc_redist.x64.exe of the same file
version. Its original RTF bytes are preserved unchanged in the bundle's
licenses/visual-cpp-runtime-LICENSE.txt (the .txt suffix is only a container
filename). This is the runtime EULA, not a substitute for validating the
developer's redistribution grant. Publication remains blocked pending that
separate legal review.
