# Third-party notices and redistribution review

NeuroShell application source is offered under the Apache License, Version 2.0.
See [LICENSE](LICENSE) (also supplied as `LICENSE.txt`). Existing copyright and
attribution notices must be preserved. Third-party software and model assets are
not relicensed merely by being included in a NeuroShell package.

**Review date:** 2026-11-27. **Status:** release-candidate notice inventory, not a
legal clearance or a complete software bill of materials. A public binary release
must carry the actual license and notice texts for its exact bundled components.

## Application and branding

- Application copyright notice: Copyright 2024-2026 Abneesh Singh, as recorded in
  the existing application license. Repository organization:
  [ASWorks-Studios/neuroshell](https://github.com/ASWorks-Studios/neuroshell).
- The organization name is not evidence of a copyright transfer. This update does
  not replace the named copyright owner or invent an assignment of rights.
- Product presentation may use **Powered by ASWorks**. This is application branding,
  not a claim that ASWorks created the upstream third-party models
  (`BAAI/bge-small-en-v1.5`, `Qwen/Qwen2.5-Coder-0.5B-Instruct`) or owns
  third-party components. Upstream attributions remain required.
- Official repository artwork is identified by [the brand guide](assets/brand_guide.md):
  `assets/logo.svg`, `assets/logo.png`, and `assets/icon.ico`.
- No separate artwork provenance or trademark permission statement was found.
  The publisher must confirm ownership or permission for the bundled artwork.
  Apache-2.0 does not itself grant trademark rights (section 6).

First-party legacy "Proprietary and Confidential" headers were normalized to
`SPDX-License-Identifier: Apache-2.0` where the original Abneesh Singh copyright
header identifies them. Original copyrights and third-party headers are preserved.

## Native AI model, SLM, and runtime components

NeuroShell Standard `v5.18.0` ships a Dual-Engine v2 offline AI stack with zero
cloud dependencies (`models/native_ai/`, `439,479,519 bytes` total across 8 files):

- **Tier-1 Vector Router (`BAAI/bge-small-en-v1.5`, MIT License):** Fine-tuned
  on Kaggle against strictly English shell commands across 314 actions spanning
  PowerShell 5.1/7, Windows CMD, Linux Bash, macOS Zsh, and Git + `gh`, exported
  to `QUInt8` ONNX (`bge_small_int8.onnx`, 33,802,239 bytes / 32.24 MiB) with
  WordPiece `vocab.txt` (`384-d` L2-normalized embeddings, 128 tokens).
- **Tier-2 Generative SLM (`Qwen/Qwen2.5-Coder-0.5B-Instruct`, Apache-2.0 License):**
  SFT + DPO fine-tuned on Kaggle (`neuroshell-coder-0.5b-q4_k_m.gguf`,
  397,807,616 bytes / 379.38 MiB) with `r=8` `0 ms` hot-swappable Error Fixer
  (`neuroshell-fixer-lora.gguf`, 2,176,416 bytes / 2.08 MiB) and Command Explainer
  (`neuroshell-explain-lora.gguf`, 2,176,416 bytes / 2.08 MiB) adapters.
- **Training Replay Corpus (`westenfelder/NL2SH-ALFA`, MIT License):** Used as
  English Bash command translation replay during Tier-2 SFT training (training-time
  dataset only; not shipped in runtime bundles).
- **Local Inference Server (`ggml-org/llama.cpp`, `b12785`, MIT License):** Official
  standalone CPU x86_64 release binaries in `bin/llama/`.

See [Model provenance](docs/MODEL_PROVENANCE.md) for artifact digests,
contracts, and verification notes.

## Principal runtime dependencies

The entries below identify the production inference stack and common application
runtime components. They are not a promise that every listed package is bundled
or that no other dependency is bundled. The builder must enumerate the actual
resolved distributions, their versions, native libraries, and license files.

| Component | Observed version / scope | License information and notice requirements |
| --- | --- | --- |
| CPython | Private Windows runtime, if bundled | PSF/Python licenses and bundled third-party notices; copy the distribution's full `LICENSE.txt`. |
| NumPy | 2.4.3, native inference pin | Distribution metadata: BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0; include the complete distributed license tree and native-library notices. |
| ONNX Runtime | 1.31.0, native inference pin | MIT; include `onnxruntime/LICENSE` and `onnxruntime/ThirdPartyNotices.txt`, not only wheel metadata. |
| Hugging Face Tokenizers | 0.22.2, native inference pin | Apache-2.0. Upstream license text is included at `licenses/tokenizers-0.22.2-LICENSE`. |
| Rich | Application dependency | MIT; retain the license shipped with the resolved wheel. |
| psutil | Application dependency | BSD-3-Clause; retain its distributed license. |
| toml, pyperclip, Pydantic | Application dependencies where selected | MIT; retain each resolved package's own license and copyright notice. |
| cryptography | Application dependency where selected | Apache-2.0 OR BSD-3-Clause; inspect packaged native dependencies and accompanying notices too. |
| scikit-learn, joblib | NLP/application dependencies where selected | BSD-3-Clause; preserve bundled-library notices. |
| NLTK | NLP dependency where selected | Apache-2.0 for the package; separately downloaded corpora have their own terms. Do not automatically redistribute corpora under the package license. |
| PyInstaller | Build tool, if used | GPL-2.0-or-later with a distribution exception. Preserve the applicable exception/license and analyze the actual packaged bootloader; do not label the application GPL solely because this build tool is used. |

Use upstream package metadata and the exact distributed license texts as the
source of truth. Build-only training frameworks need not be shipped in the
production inference runtime. Conversely, transitive/native libraries do not
cease to require notices because they are embedded in another wheel or DLL.

## Private CPython runtime review boundary

The inspected Windows CPython 3.12 distribution's full `LICENSE.txt` contains
Python/PSF history and license grants, Windows Microsoft Distributable Code
conditions, and additional bzip2, MIT-style, Apache-2.0 and Tcl-related terms.
Those terms must be retained; the application Apache license does not replace
them. Its Tcl-related tail also refers to `docs/license.tcltk` and
`docs/license.html_lib`, which were not present in the inspected installed
runtime. Therefore this review does **not** certify complete notices for an
unmodified copy of that runtime.

The current candidate builder excludes unused Tcl/Tk trees, `Lib/tkinter`,
`_tkinter.pyd`, `tcl86t.dll` and `tk86t.dll`. It keeps the complete original Python
license, including terms for components no longer shipped. Remaining native
components (including the observed `libssl-3.dll`, `libcrypto-3.dll`, `libffi-8.dll`,
`sqlite3.dll`, `zlib1.dll`, and Microsoft runtime binaries) still require
exact-version/source and applicable license/NOTICE reconciliation against the
**final** inventory. The inspected combined license contains Apache-2.0 text but
does not identify OpenSSL by name; that alone is not an OpenSSL provenance or
notice audit. Public redistribution remains gated on this review, not approved
by merely copying `LICENSE.txt`.

## Included supplemental license source

`licenses/tokenizers-0.22.2-LICENSE` was retrieved unmodified from:

<https://raw.githubusercontent.com/huggingface/tokenizers/v0.22.2/LICENSE>

SHA-256: `c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4`.
This supplies a license missing from the inspected installed wheel's file list;
it does not replace the inventory of the final binary package.

## Microsoft Visual C++ runtime license evidence

The unmodified [Microsoft runtime license](licenses/visual-cpp-2015-2022-runtime-LICENSE.rtf)
was extracted as an inert resource with WiX `burn extract` from the installed
Microsoft-signed `vc_redist.x64.exe`; that installer was **not executed**.
[Machine-readable evidence](licenses/visual-cpp-2015-2022-runtime-PROVENANCE.json)
records the input executable, local Authenticode result, extraction tool, exact
license hash, and the ten source CRT DLL hashes/versions. Although its parent
folder is labelled `14.44.35112`, the executable and all ten DLLs report binary
version **14.44.35211.0**. The extracted default English RTF is 9,235 bytes with
SHA-256 `8099dc3cf9502c335da829e5c755948a12e3e6de490eb492a99deb673d883d8b`.

This is the runtime **end-user agreement**, not an invented or standalone
developer redistribution grant. Public distribution remains **NO-GO** until the
publisher verifies its applicable licensed Build Tools/Visual Studio agreement,
[official redistributable list](https://aka.ms/vs/17/redist.txt), and all relevant
conditions. The installed Visual Studio catalog points to the
[Build Tools agreement](https://go.microsoft.com/fwlink/?LinkId=2179911); recording
that link or copying the RTF does not establish compliance with that agreement.

## Desktop UI and Rust shell dependencies

NeuroShell Terminal (`desktop/`) bundles a native Tauri v2 host and React/xterm.js
frontend. Key third-party desktop components include:

| Component | Version / scope | License |
| --- | --- | --- |
| Tauri (`tauri`, `tauri-build`) | `^2.5.0` / `2` | Apache-2.0 OR MIT |
| xterm.js (`@xterm/xterm`, addons: fit, search, unicode11, web-links, webgl) | `^5.5.0` | MIT |
| React & ReactDOM (`react`, `react-dom`) | `^18.3.1` | MIT |
| Lucide Icons (`lucide-react`) | `^0.460.0` | ISC |
| `portable-pty` | `0.8` | MIT |
| `sysinfo` | `0.33` | MIT |
| `serde` / `serde_json` | `1` | Apache-2.0 OR MIT |
| `uuid` | `1` | Apache-2.0 OR MIT |
| `windows-sys` (Windows target only) | `0.59` | Apache-2.0 OR MIT |

## Unsigned distribution disclosure

Release builds of NeuroShell Terminal are published **unsigned** (no commercial
Windows Authenticode certificate and no paid Apple Developer ID / notarization;
macOS bundles use ad-hoc signing `-`). Release integrity is provided via
published `SHA256SUMS.txt` digests. See
[Unsigned Install & Verification Guide](docs/UNSIGNED_INSTALL_GUIDE.md) and
[Privacy Policy](PRIVACY.md).

## Binary release checklist

Before publishing any installer or model-containing archive:

1. Record the exact source commit, resolved dependency versions, build tools, model
   hashes and complete package inventory.
2. Include the application license, model attribution/provenance, supplemental
   `licenses/` directory, and full dependency/license/NOTICE files in the package.
3. Resolve model-weight lineage, training-data rights and artwork ownership.
4. Reconcile any stale "Proprietary and Confidential" headers with the repository's
   Apache license; this review does not silently rewrite third-party notices.
5. Review native redistribution requirements (including the Microsoft runtime,
   if selected) and marketplace-specific declarations.
6. Have the publisher approve the completed rights/notices inventory. An unsigned
   local test build is not a marketplace-certified or legally cleared release.
