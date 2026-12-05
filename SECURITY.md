# Security Policy

NeuroShell 5.20.0 is a release candidate under qualification, not a certified
production release. Neither publication nor passing unit tests guarantees safety.

## Reporting a vulnerability

Do not publish exploit details in a public issue. Contact
**singhabneesh250@gmail.com** with affected version, platform, reproduction steps,
and impact. Never include live credentials or personal files.
A response-time SLA and supported-release/security-patch schedule have not yet
been established; these must be approved before broad launch.

## Current security boundaries

- Candidate scope: Windows/Linux x86_64 with the complete Python 3.12 runtime
  bundle. macOS, ARM64, marketplace channels and optional adapters are unqualified.
- Translation combines a bounded local Tier-1 `BGE-Small INT8 ONNX` retriever
  (`314` known actions) with an optional, lazy local Tier-2 `Qwen2.5-Coder-0.5B`
  SLM (`llama.cpp` with GBNF decoding, deterministic Argument Fidelity Guard,
  cross-OS command validation, and forced confirmation on `2–4` step plans); it
  makes zero external LLM network calls and ambiguous or unsafe requests fail closed.
- Local model artifacts (`models/native_ai/`) are integrity-verified against
  `manifest.json` SHA-256 digests (`validate_manifest(..., require_slm=True)` for
  Tier-2 GGUFs), and spawned `llama-server.exe` processes on Windows are bound to
  a Win32 Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) to prevent orphans.
- Command assessment and scope authorization fail closed at supported application
  boundaries. Raw shell, scripts and external tools can change files, access
  credentials or contact networks. Heuristic checks are not an OS sandbox.
- Command previews and confirmation reduce risk; they cannot prove arbitrary
  shell commands safe. Test only in disposable environments with least privilege.
- Undo covers recorded restorable file effects only. It does not reverse network
  requests, external service changes, credential exposure or every command.
- SHA-256 integrity checking detects changed bytes, not publisher identity.
  Signed manifests require independently trusted keys and verified exact archives.
- Offline installation uses bundled wheels and local model assets. Offline
  environment flags alone do not demonstrate network isolation. Explicit user
  shell actions may use the network.
- History/configuration are local; commands and output can contain secrets.
  Retention, redaction, export/deletion and diagnostic-bundle behavior require
  privacy acceptance testing. Do not share these files without reviewing them.
- Extension, remote execution and other optional integrations require separate
  authorization and qualification. They are not automatically certified by the
  core candidate test suite.

## Release security gates

Before broad publication: clean-machine Windows/Linux acceptance, full unskipped
Python/native suites, execution/scope adversarial testing, dependency and SAST
review, signed archive/provenance verification, SBOM/license review, installation
and rollback/uninstall tests, privacy/network checks, and independent held-out
language evaluation are required. The current report and evidence instructions
are in [global launch readiness](docs/GLOBAL_LAUNCH_READINESS_2026_11_11.md).

CI definitions express intended checks; only successful runs for the exact
candidate bytes provide evidence. No claim of perfect safety, zero vulnerabilities,
universal undo or universal platform compatibility is made.
