# Contributing to NeuroShell

Thank you for helping improve NeuroShell, **Powered by ASWorks**.

## Start with the current scope

Read the [README](README.md), [product direction](docs/PRODUCT_DIRECTION.md) and
[launch assessment](docs/GLOBAL_LAUNCH_READINESS_2026_11_11.md). The supported
product is a local-first developer terminal with Dual-Engine v2 offline AI
command assistance (Tier-1 `BGE-Small INT8 ONNX` + lazy Tier-2
`Qwen2.5-Coder-0.5B Q4_K_M` Multi-LoRA), not an autonomous cloud agent. Discuss
substantial behavior or scope changes in the
[official issue tracker](https://github.com/ASWorks-Studios/neuroshell/issues)
before implementing them.

## Development and pull requests

1. Use a branch and keep changes focused. Preserve unrelated work and user data.
2. Follow the source-build instructions in the README and
   [production validation guide](docs/PRODUCTION.md); native candidate builds use
   Python 3.12 and a compatible C++20 toolchain.
3. Add regression tests for behavior and negative/security boundaries. Run the
   relevant checks (`ruff check .`, `scripts/check_types.py`,
   `scripts/check_packaging_consistency.py check`, `scripts/run_tests.py -q`,
   and when touching AI/catalog paths, `scripts/train/benchmark_inference.py` and
   `scripts/evaluate_slm_5ecosystems.py`) and report the exact command, platform,
   and any failures or skips.
4. Update affected documentation and the Unreleased changelog. Distinguish
   implemented behavior from proposals and unqualified production claims.
5. Open a pull request describing the problem, approach, compatibility impact,
   validation and outstanding limitations. Do not publish release artifacts or
   change version/tag/signing policy as an incidental code change.

## Security and privacy

Never commit credentials, private keys, user profiles, command history, local
configuration or training/model binaries. Sanitize logs and reports. Follow
[SECURITY.md](SECURITY.md) for vulnerabilities; do not put sensitive exploit
material or personal information in public issues.

Execution changes require special attention to shell quoting, approval scope,
working-directory binding, cancellation and process cleanup. Do not bypass a
failed safety or release gate to make a test or build appear successful.

## Licenses and assets

Contributions to application code are provided under the repository's
[Apache License 2.0](LICENSE), unless explicitly documented otherwise. Preserve
existing copyright and attribution. Before adding dependencies, models, datasets,
fonts, images or branding, record their origin and applicable redistribution
terms in [third-party notices](THIRD_PARTY_NOTICES.md) and, where relevant,
[model provenance](docs/MODEL_PROVENANCE.md). An available download is not evidence
of unrestricted redistribution rights.
