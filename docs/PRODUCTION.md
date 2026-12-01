# Production operation and validation

> **Candidate guidance, not a production certification.** Public launch remains
> [NO-GO](GLOBAL_LAUNCH_READINESS_2026_11_11.md). Package-manager templates and
> build output must not be advertised as certified installations.

The supported direction is a local-first Windows/Linux developer terminal with
Dual-Engine v2 on-device command assistance (`Tier-1 BGE-Small INT8 ONNX` + lazy
`Tier-2 Qwen2.5-Coder-0.5B Q4_K_M` Multi-LoRA), not a cloud or autonomous agent. See the
[current product scope](PRODUCT_DIRECTION.md), [production roadmap](PRODUCTION_PLAN_2026_11_10.md),
[cloud retirement audit](LOCAL_ONLY_RETIREMENT_AUDIT_2026_11_10.md),
and [feature retirement audit](FEATURE_RETIREMENT_AUDIT_2026_11_10.md).
This checkout is undergoing hardening; it is not production-certified. Passing
catalog diagnostics does not prove arbitrary natural-language understanding.

Earlier [Python authority](PYTHON_AUTHORITY_AUDIT_2026_10_29.md),
[release integrity](RELEASE_INTEGRITY_AUDIT_2026_10_29.md), and
[execution](ENGLISH_EXECUTION_AUDIT_2026_10_28.md) audits are historical evidence,
not proof that old installers contain current changes. Regenerate and validate
packages before distribution; do not deploy historical bundles as this release.

## Offline diagnostics

`NeuroShell --help`, `--slash /`, and bare `run` usage are native, read-only
information paths: no model, Python service, session-policy RPC, or daemon launch.
`--status` / `--doctor` (also `/status`, `/doctor`, `/health` in the prompt)
perform one bounded, read-only status RPC. A healthy response exits 0; missing,
stalled, malformed, or loading service exits 1 in CLI mode. Status reports the
configured model, **not** successful inference; it never loads a model.

The interactive host starts its daemon asynchronously instead of waiting up to a
minute before showing help. `[POLICY PENDING]` means current shared policy has not
been retrieved. Execution and navigation still require live shared policy; an
unavailable authority is not permission to execute. Session reads have a 1-second
transport deadline. Diagnosing an outage does not modify scope or disable safety.
These bounds exclude OS scheduling and process startup overhead.

## Local configuration transfer

The Python prompt supports `sync export [new-file]` and `sync import "file"`.
Export includes command text/history and may contain secrets: keep the file private.
Exports do not overwrite an existing destination. Import validates before writing,
shows a masked before/after review, requires confirmation, rechecks scope and file
hashes, and retains backups under `transfer_backups`. Restart to reload imported
in-memory settings. Unsupported policy/credential/workspace files are skipped.
This is not cloud sync, automatic execution, or a cross-file crash-atomic transaction.
See [transfer guarantees and limits](CONFIG_TRANSFER_AUDIT_2026_11_10.md).

## Installation

Python 3.11 is the minimum supported version; the patched Pillow dependency
requires it. Use Python 3.12 for the tested native runtime:

```text
python -m pip install ".[native]"
```

Historical wheels include Python modules, the C++ extension, web UI, and action
catalog. The optional web surface is not part of the target native-only release;
its packaging cleanup remains a roadmap item.
Model weights are separate. Set `NEUROSHELL_MODEL_DIR` to a trusted bundle
containing the 5 Tier-1 core files (`bge_small_int8.onnx`, `vocab.txt`,
`canonical_recipes.json`, `action_vectors.db`, and `manifest.json`), optionally
paired with the 3 Tier-2 SLM GGUF artifacts (`neuroshell-coder-0.5b-q4_k_m.gguf`,
`neuroshell-fixer-lora.gguf`, `neuroshell-explain-lora.gguf`) and `bin/llama/`.
Runtime verifies artifact hashes (`validate_manifest(..., require_slm=True)` when
Tier-2 assets are present) and the `384-d` `slots-v2` encoding contract.
Missing or corrupt assets are reported as keyword-only mode. Checksums detect
corruption and mismatches; they do not authenticate a publisher.

Restart an existing Python daemon after upgrading its modules, then review its
edition and targets. Native batch, interactive pipelines, web/MCP
execution, and network/program feature modules now require the live scope service.
The native host starts it when needed. For standalone Python features, web or MCP,
start `python -m core.ipc_server` in a separate terminal first. All clients must use
the same `NEUROSHELL_IPC_ENDPOINT` (or the default local endpoint).

A second Python console attaches to the existing authority and refreshes edition,
scope, and planning state. `/plan start` disables new execution through native
batch, Python execution, network checks, and mutating feature operations;
`/plan finish` restores execution under the current scope. Plan mode does not stop
already-running processes. Existing daemons must restart for the required
`planning` field; older responses are rejected, without fallback authorization.

Swarm produces a command proposal and static review. It does not run a trial or
merge workspace changes. Execution still requires normal confirmation and policy
checks; an LLM's `SAFE` verdict does not establish correctness. Placeholder teammate
and queued-task execution now report unavailable instead of fabricated completion.
Unused coordinator, task, MCP-client, and LSP-client startup wiring was removed.

Edition and engagement scope are temporary and reset when the daemon restarts.
`/scope clear` revokes all targets; `/scope reset` restores loopback defaults.
Web and MCP check scope again when an approval is submitted. Direct HTTP requests,
redirects and harvested downloads check each destination. Missing/incompatible
services fail closed; clients never replace a lost authority with local defaults.
Native `--cyber -c ...` additionally requires cyber scope without changing the
shared edition or downgrading an existing cyber session.

With cyber scope enabled, opaque program/compiler, browser, package, uninstall,
and repository-helper operations are refused because their internal connections
cannot be verified. Read, formatting and help features remain available. Automatic
Nmap reruns with `-Pn` were removed; retry decisions remain explicit.

Scope is an application preflight, not network isolation. Arbitrary shell scripts,
tool configuration, plugins, DNS resolution and proxy behavior can exceed what
command inspection establishes. Checks do not terminate already-running work or
make authorization and process/network startup atomic. Use OS network restrictions
when containment is required. See [the shared-policy audit](EXECUTION_SCOPE_AUDIT_2026_10_29.md).

The experimental Tk terminal has been retired. Its old module entry point now
launches the console; the native C++ host remains and the browser terminal is retired.

## Retired browser terminal

The browser HTTP/WebSocket terminal and dashboard are retired. Do not start
`uvicorn server:app`, restore the old server dependencies, or expose a browser
execution endpoint. The remaining module is a compatibility retirement boundary,
not an alternate supported deployment. See the [browser retirement audit](WEB_ADAPTER_RETIREMENT_AUDIT_2026_11_10.md).

## MCP execution approvals

Commands needing confirmation return an `approval_ticket`, valid for 120 seconds.
After review, submit the same command and cwd with `confirm: true` and that ticket.
Tickets are single-use and bound to the command, cwd and shell. A bare
`confirm: true` no longer authorizes execution. Scope, role policy and command
safety are rechecked on submission; read-only MCP tools do not require a daemon.

## Model maintenance

`scripts/train/action_catalog.json` (expanded via `scripts/train/expand_5ecosystem_catalog_v2.py` to `314` actions / `1,152` English templates across PowerShell 5.1/7, CMD, Bash, Zsh, and Git + `gh`) is the source catalog. Generate training data cleanly for both engines:

```text
python -m scripts.train.generate_dataset --samples 10000
python -m scripts.train.build_bge_dataset
python -m scripts.train.build_coder_dataset
```

Install `scripts/train/requirements-training.txt` in a dedicated training/Kaggle environment (`kaggle_trainer.py`). Tier-1 trains `BAAI/bge-small-en-v1.5` (MIT) and exports/dynamically quantizes `bge_small_int8.onnx` (checking FP32-vs-INT8 cosine fidelity before manifest emission); Tier-2 fine-tunes `Qwen/Qwen2.5-Coder-0.5B-Instruct` (Apache-2.0) using SFT + `978` reference-cached DPO pairs plus compact `r=8` Fixer and Explainer LoRA adapters (`Q4_K_M` + LoRA GGUFs). Synthetic holdout metrics are Kaggle training checks, not independent production accuracy.

```text
python -m scripts.train.build_local_vectors_db --model-dir models/native_ai --output build/candidate/action_vectors.db
python -m scripts.train.benchmark_inference --model-dir models/native_ai --output build/model-results.json
python scripts/evaluate_requests.py --catalog-constraints
python scripts/evaluate_slm_5ecosystems.py
python scripts/qualify_supported_runtime.py
```

Build into staging. Assemble the matching `vocab.txt`, `bge_small_int8.onnx`, `canonical_recipes.json`, `action_vectors.db`, and optional Tier-2 GGUFs (`neuroshell-coder-0.5b-q4_k_m.gguf`, `neuroshell-fixer-lora.gguf`, `neuroshell-explain-lora.gguf`), then write and validate `manifest.json` with `intelligence.model_artifacts` (`validate_manifest(..., require_slm=True)` for the full 8-file bundle) before activation. Kaggle pulls retain failed candidates for inspection. Activate a validated directory using `NEUROSHELL_MODEL_DIR`, restart to refresh the cached engine, and retain the previous bundle for rollback.

The benchmark and evaluation suites fail on catalog (`314`), request (`260`), catalog constraint (`5,024`), 5-ecosystem SLM (`15/15` translations, `3/3` fixer, `2/2` explain, `0 ms` LoRA hot-swap PID parity, active RAM, `0` orphan processes), and abstention regressions. Establish an independent human-reviewed test set of real requests, unsupported intents, and destructive-action confusion before broad distribution.

## Release artifacts

Release builds depend on lint, native builds, isolated Python tests, type checks,
and security checks. They bundle platform-specific Python 3.12 wheels and verified
model assets. `install_runtime.py` and `build_windows_bundle.py` currently verify the
exact five-file Tier-1 core inventory (`bge_small_int8.onnx`, `vocab.txt`,
`canonical_recipes.json`, `action_vectors.db`, `manifest.json`), while Tier-2 SLM
GGUF packaging + `bin/llama/` binaries require explicit bundle-size qualification.
Repository variables `NEUROSHELL_MODEL_BUNDLE_URL` and
`NEUROSHELL_MODEL_BUNDLE_SHA256` must identify a reviewed ZIP containing the
verified runtime files at its root. Configure `NEUROSHELL_RELEASE_PUBLIC_KEY` and the
matching `NEUROSHELL_RELEASE_SIGNING_KEY` secret as Ed25519 hex keys. The workflow
does not generate keys implicitly. Successful jobs create a draft release.

Extract a verified platform ZIP and run `python -I install_runtime.py` using Python
3.12. The installer checks the exact inventory, file hashes, platform and architecture,
then installs the bundled wheel dependencies offline into `.venv` and checks actual
model and C++ extension loading. Extra/unlisted files and linked entries are rejected.
A matching installed runtime is verified and reused. A different existing runtime
is preserved; extract the replacement bundle into a new directory. Start `NeuroShell.exe` on Windows or
`./neuroshell` on Linux/macOS. The matrix targets Windows/Linux x86_64 and macOS arm64.
Other platforms need additional build and installation validation.

For local builds with trusted model files:

```text
python scripts/build_release.py --model-dir models/native_ai --output release-bundle
python scripts/archive_release.py --bundle release-bundle --output NeuroShell-platform.zip
```

Use a new output path. The builder uses a fresh CMake directory, runs native tests,
resolves all dependencies, and publishes the bundle only after validation. For an
already built and tested host, `scripts/prepare_release.py --host PATH` performs
assembly; its version check does not replace the build/test gate. `--wheelhouse`
accepts a trusted, complete set of prebuilt wheels for offline assembly. Reuse the
same wheelhouse and verified model inputs when reproducing a dependency set.
Checksums establish integrity; the release signature/publisher establishes trust.

The old `build_all_graphical_installers.py`, `build_full_native_package.py`,
`build_cli_release.py`, and `build_native_host.py` paths delegate to this builder.
They no longer generate incomplete source-only, C#, or PyInstaller distributions.

Windows MSI generation is available with WiX v4+:

```text
python scripts/build_windows_msi.py --exe release-bundle/NeuroShell.exe --output installers --scope perUser
```

This MSI stages the verified bundle. Python 3.12 and running `install_runtime.py`
in the installed directory are still required; MSI bootstrap and upgrade UX have
not been certified. Use an output directory outside the input bundle. MSI/ZIP
generation never installs software on the build machine. DMG/AppImage generation
is not supported by the consolidated builder.

The extension downloads a platform ZIP using an immutable asset URL and GitHub's
SHA-256 digest. It installs into a new directory and switches configuration after
validation. Python 3.12 must already be installed. HTTPS/GitHub digests are its
current trust boundary; independent verification of the detached bundle signature
remains an enhancement. Native executable-only self-update is disabled without a
provisioned key and is not a runtime-bundle upgrade mechanism.

Docker builds the wheel and C++ extension with failures surfaced. Mount a verified
model read-only at `/models/native_ai` and persist `/data`. The image runs as a
non-root user. Linux native builds and shell execution were verified under WSL;
Docker runtime and real macOS validation are still pending.

## Quality checks and remaining debt

The [29 October resumption report](SESSION_RESUMPTION_2026_10_29.md) records the
download integrity repairs, PowerShell output verification, and current evidence.

```text
python scripts/run_tests.py tests -q
ruff check .
python scripts/check_types.py
```

Install development dependencies first. Tests use temporary home/data directories
and disable Hugging Face downloads. Kaggle account operations are mocked. The real
model has a separate explicit benchmark gate.

The type checker enforces existing per-module/error budgets in
`scripts/type_debt.json`, rejects increases, and checks the new execution/artifact
contracts without that budget. This acknowledges typing debt; it does not claim
the entire repository typechecks cleanly. Large orchestration modules, broad
exception handling, sustained multi-client load, platform coverage, and independent
model evaluation remain work before production certification.

## File download integrity

Direct downloads stage data alongside their destination, check the response
length, and atomically replace the final file only after successful validation.
Supply an expected digest through the Python API when a publisher provides one:

```python
from operations.downloader import UniversalDownloader

result = UniversalDownloader().download(url, expected_sha256=published_sha256)
if not result.success:
    raise RuntimeError(result.error_message)
```

Retrying a download resumes only verified partial data for the same resolved
resource and strong ETag. Servers without usable validators restart the transfer.
Unknown-length bodies require an expected digest for independent completeness
verification. Partial files and persistent lock sidecars use the
`.neuroshell-download-` prefix next to the destination. An in-progress download
owns its destination; another process attempting that destination receives an
error. Server filenames cannot select a different directory.

Latest cleanup checkpoint: [cyber retirement and shared scope](CYBER_RETIREMENT_AUDIT_2026_11_10.md).
