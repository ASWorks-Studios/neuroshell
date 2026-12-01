# Native model provenance and release requirements

**Updated:** 2026-11-27. **Scope:** NeuroShell Standard `v5.18.0` Dual-Engine v2 offline
AI artifacts (`Tier-1 BGE-Small INT8 ONNX` + `Tier-2 Qwen2.5-Coder-0.5B Q4_K_M SFT+DPO + r=8 Multi-LoRA`).

## Exact local artifact observation

[Machine-readable artifact inventory](MODEL_PROVENANCE.artifacts.json) records exact
SHA-256 digests, byte sizes, and repository-relative paths for all eight validated
runtime files under `models/native_ai/` bound by `models/native_ai/manifest.json`.

## Recorded model lineage

- **Tier-1 Vector Router (`BAAI/bge-small-en-v1.5`, MIT):**
  Fine-tuned via Kaggle kernel `abneeshsingh/neuroshell-bge-small-train` on strictly
  English command pairs across 314 actions spanning PowerShell 5.1/7, Windows CMD,
  Linux Bash, macOS Zsh, and Git + `gh` (`abneeshsingh/neuroshell-bge-english-v1`), exported
  to ONNX and dynamically quantized to `QUInt8` (`bge_small_int8.onnx`, 33,802,239 bytes) with
  `384-d` L2-normalized embeddings, 128-token context, `slots-v2` normalization, and
  WordPiece `vocab.txt`.
- **Tier-2 Generative SLM (`Qwen/Qwen2.5-Coder-0.5B-Instruct`, Apache-2.0):**
  SFT + reference-cached DPO + `r=8` 0 ms hot-swap Multi-LoRA fine-tuned via Kaggle kernel
  `abneeshsingh/neuroshell-coder-05b-train` on strictly English 5-ecosystem single-step and
  multi-step command pairs, `westenfelder/NL2SH-ALFA` Bash replay (MIT), error-repair pairs,
  and exact-number command explanations (`abneeshsingh/neuroshell-coder-english-v1`).
  Exported to `Q4_K_M` GGUF (`neuroshell-coder-0.5b-q4_k_m.gguf`) with compact `r=8`
  Error Fixer (`neuroshell-fixer-lora.gguf`, 2,176,416 bytes) and Explainer
  (`neuroshell-explain-lora.gguf`, 2,176,416 bytes) adapters hot-swapped via
  `llama.cpp` (`b12785`, CPU x86_64) `--lora-init-without-apply` + `POST /lora-adapters`.

## Production model artifacts (`models/native_ai/`)

| Tier | File | Size (bytes) | SHA-256 |
| --- | --- | ---: | --- |
| Tier-1 | `action_vectors.db` | 3,125,248 | `c788cd14f173fbcc6284a27069c598d1f495a969835a0e6ad462ee6a67286876` |
| Tier-1 | `bge_small_int8.onnx` | 33,802,239 | `7907358b4675aa4b6aa5148bc1fb09631b3ad97cea034eb26604c96f1f119380` |
| Tier-1 | `canonical_recipes.json` | 159,033 | `4ce8abdc4d31fd1ed6fa6e7b94e954f6add80aad376739796fa0873f782c373a` |
| Tier-1 | `vocab.txt` | 231,508 | `07eced375cec144d27c900241f3e339478dec958f92fddbc551f295c992038a3` |
| Tier-2 | `neuroshell-coder-0.5b-q4_k_m.gguf` | 397,807,616 | `a0794280484aba98416eee7d7b2c182fc0bbfa9e62ba4443573ffc22e26d1eb2` |
| Tier-2 | `neuroshell-fixer-lora.gguf` | 2,176,416 | `db8f869c8dbaed574644c8c395089a3918cd4c6433595aa845a4d75cb6585c80` |
| Tier-2 | `neuroshell-explain-lora.gguf` | 2,176,416 | `2b592718a925da7727f775c6b3178851c20bd11e6e4dc2f3ae3ccce2ef752cef` |
| Manifest | `manifest.json` | 1,043 | `910bf8cc42afec4b4700fc7fbb1d397dc2fe102da9a1da71fad0fcb1da6f37c8` |

Total: **439,479,519 bytes** across all 8 files (`37,318,028` bytes for the 4 core Tier-1 artifacts).
Legacy neural embedding artifacts are retired and completely removed.

For runtime dependency notices, see [Third-party notices](../THIRD_PARTY_NOTICES.md).
