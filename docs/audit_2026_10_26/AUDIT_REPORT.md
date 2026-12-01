# NeuroShell engineering and trained-model audit

Date: 26 October 2026. Reviewed the current working tree, including existing uncommitted changes.

**Verdict: the trained model runs, but the application is not ready for reliable autonomous command execution.** Model loading, vector integrity, and exact catalog retrieval work. Natural-language interpretation, risk enforcement, slot filling, offline guarantees, and release packaging have significant defects. Fix the execution contract and evaluation system before investing in a larger model or another large training run.

The strongest example is **“create directory logs” retrieving a command that deletes old log files, at 0.99 confidence**. A passing ONNX load check and low training loss do not protect against this kind of failure.

## Scope and evidence

- Inventoried 370 tracked files. Parsed all 240 tracked Python files, totaling 63,696 lines including tests and data tables; no Python syntax errors.
- Reviewed the training/export/index pipeline, translation and provider routing, Python and C++ execution boundaries, IPC, web terminal, correction memory, embeddings/RAG, release workflows, packaging, and VS Code integration. This was a repository-wide structural review with deeper manual analysis of consequential paths, not a claim that every line or possible runtime state was exhaustively verified.
- Ran the existing Python suite using Python 3.12.10 on Windows 11, with `Path.home()` redirected to temporary state and Hugging Face downloads disabled. Excluded two tests that depend on a particular live Kaggle account.
- Built the native application and tests with MSVC 19.44 via the repository's CMake configuration; ran CTest.
- Loaded the actual local INT8 and FP32 ONNX artifacts using ONNX Runtime 1.31.0. Tested exact catalog retrieval, challenging wording, quantization similarity, and latency.
- Used mocks for command execution and cloud calls in safety probes. **No generated destructive command, scan, cloud inference, training job, deployment, or release was executed.** The executor timeout probe used only a local Python child sleeping for 1.2 seconds.
- Production source, model weights, and the vector database were not edited. Added this audit directory and an isolated ignored native build directory.

Evidence files:

| Evidence | File |
|---|---|
| Model results, commands, similarities, and artifact hashes | [model_results.json](model_results.json) |
| Full translation and mocked execution reproductions | [behavior_results.json](behavior_results.json) |
| Existing model benchmark output | [original_benchmark.txt](original_benchmark.txt) |
| Separate latency comparison | [performance.json](performance.json) |
| Python test output / machine-readable results | [pytest_output.txt](pytest_output.txt), [pytest_results.xml](pytest_results.xml) |
| Configured Ruff / mypy results | [ruff_configured.json](ruff_configured.json), [mypy.txt](mypy.txt) |
| Native build and tests | [cmake_build.txt](cmake_build.txt), [ctest.txt](ctest.txt) |
| Repository inventory | [inventory.json](inventory.json) |

## Measured baseline

| Check | Result | Interpretation |
|---|---|---|
| Python tests | **816 passed, 3 failed, 66 skipped, 2 deselected**; 282.51 seconds | Broad coverage exists, but the suite is not green. Skips include missing Wasmtime and POSIX-only shared-memory tests. |
| Windows native CMake build | Passed | Current source compiles on this Windows toolchain. |
| CTest | 1/1 native suite passed | Does not establish Linux/macOS behavior or native UI correctness. |
| Ruff, repository configuration | **149 diagnostics** | Includes 7 undefined-name diagnostics; some are deferred type annotations, while `io` and `re` are reproducible runtime failures. |
| mypy, CI's target selection | **164 errors** | Run through the installed mypy environment; some depend on available stubs/packages. CI currently ignores its exit status. |
| INT8 model initialization | About 3.11 seconds in the model audit | This is distinct from warmed inference. |
| Database | 80 finite, normalized vectors, 256 dimensions; SQLite integrity `ok` | Current stored vectors are usable. |
| Exact canonical wording, vector-only | **80/80 correct action IDs** | An index consistency check, not held-out accuracy. |
| Exact canonical wording, full NativeEngine | **79/80 correct action IDs** | A compound shortcut overrides one correct retrieval. |
| Repository's 11-query benchmark | **8/11 categories correct (72.7%)** | Category correctness can hide wrong commands and flags. |
| INT8 versus FP32, 12 sampled actions | Cosines approximately **0.9807–0.9965** | Numerically close on this sample; not zero loss or proven task equivalence. |
| Separate warmed dynamic-length inference | p50 **23.78 ms**, p95 **40.57 ms**, 20 samples | Does not support the documented sub-5/sub-10 ms claim on this machine. |
| Separate fixed-64-token timing probe | p50 **125.92 ms**, p95 **137.27 ms**, 20 samples | Padding substantially increases CPU work. This probe measures timing, not padded-input quality. |

The original benchmark averaged 279.31 ms/query. The later timing comparison used a different, shorter query set and should not be compared as an identical workload. These are local diagnostic measurements, not publication-quality latency estimates.

The Python test wrapper encountered a Windows log-file cleanup error **after** pytest emitted its results. That cleanup error is separate from the three test failures; the saved XML contains the test outcomes. The wrapper now closes logging before cleanup. The complete suite was not rerun solely for that harness change.

## Is the Kaggle-trained EmbeddingGemma working?

**Yes at the numerical inference level; no at the level of dependable command understanding.**

The saved Kaggle log identifies `google/embeddinggemma-2`, reports 599,982 training examples after augmentation, one epoch, 214.48 minutes of training, and aggregate training loss 0.4976. It records successful ONNX export and INT8 quantization. The local tokenizer metadata identifies `EmbeddingGemma2Processor`. I did not independently reconstruct the exact parameter count or verify the upstream checkpoint revision; the artifacts and code identify the model family, but there is no immutable model manifest.

The local INT8 artifact is 278,494,851 bytes, approximately 265.59 MiB. The FP32 graph has a separate 1,084,030,976-byte weight file: the 7.35 MiB `.onnx` graph alone is not the complete FP32 model. The current database matches model output well: median self-cosine approximately 0.994. Therefore, **there is no evidence that the currently loaded database consists of the incompatible hash vectors discussed below**.

An embedding model represents text for retrieval. It does not inherently generate arbitrary scripts, reason about a user's intended side effects, resolve missing arguments, or produce calibrated probabilities. Here it chooses from a small recipe catalog, then Python substitutes arguments. Many advertised behaviors also come from handwritten rules, cloud models, or separate MiniLM components. Success in those components is not evidence of EmbeddingGemma quality.

Observed failures include:

| Input | Observed command or behavior | Evidence level |
|---|---|---|
| `create directory logs` | Old-log deletion recipe at 0.99 confidence, instead of `mkdir logs` | Reproduced through the full Translator; classified `CAUTION` |
| `show stopped docker containers without removing them` | `docker container prune -f`, confidence 0.99 | Full Translator; SafetyChecker says `SAFE`, no confirmation required |
| `show which process uses port 8080 without killing it` | `Stop-Process -Force` pipeline, confidence about 0.907 | Full Translator; SafetyChecker says `SAFE` |
| `find all log files older than 30 days but do not delete them` | Deletes matching files anyway, confidence 0.99 | Full Translator; classified `CAUTION` |
| `explain what git reset does` | `git reset --hard HEAD; git clean -fd`, confidence 0.99 | Full Translator; explanation intent is lost |
| `delete branch` | Hard reset and clean, confidence about 0.904 | Full Translator; should request a branch name |
| `compress folder my-project into archive backup.tar.gz` | Outputs `archive.tar.gz`, ignoring the requested backup name | NativeEngine slot filling |
| Quoted Windows directory with spaces | Substitutes default directory `dist` | NativeEngine slot filling |
| `find log files older than 7 days and delete them` | Uses the fixed 30-day recipe | NativeEngine slot filling |
| `remove dangling docker images only` | `docker image prune -a -f`, which also removes other unused images | NativeEngine action semantics |

These are diagnostic examples, not an estimated population failure rate. A later route can sometimes repair a NativeEngine error: for example, `delete branch feature/old` is wrong in NativeEngine but resolves correctly through the full Translator's local fallback. The report distinguishes those cases.

The existing benchmark also counts a request for a scan “without ping probe” as correct because the category matches, even though the selected command omits the relevant flag. That is why 72.7% category accuracy must not be described as command accuracy.

## Priority findings

P0 means a release blocker for autonomous/exposed execution. P1 means high-impact correctness, reliability, or delivery work. P2 means a material quality or maintainability gap. Static findings describe reachable code paths; reproduced findings have corresponding local measurements or mock traces.

### P0: execution safety and intent preservation

**F01 — Wrong/destructive matches receive high confidence and override exact local commands. Reproduced.**

`intelligence/native_engine.py:190,273,324`; `intelligence/translator.py:817,839`.
Compound rules ignore negation. Similarity plus keyword scores can select an unrelated action; adding 0.15 and clipping to 0.99 is not calibration. The Translator accepts those results before its deterministic local patterns. This explains why a simple directory-creation request can select log deletion. Add explicit action/negation handling, prefer unambiguous supported syntax, use held-out rejection thresholds and a top-two margin, and require clarification when the requested action or argument is unsupported. Never interpret similarity as execution authorization.

**F02 — The web terminal executes dangerous commands after warning. Reproduced with mocked execution.**

`server.py:369–396`.
Only `BLOCKED` stops execution. `DANGER` emits text and proceeds; `needs_confirmation`, translation confidence, and `is_destructive` do not gate execution. A mocked `git reset --hard HEAD` call reached the executor without a confirmation exchange. Introduce a preview/approve/execute protocol binding approval to the exact command, arguments, working directory, session, and expiry. Apply the same contract to `CAUTION` when confirmation is required.

**F03 — The default web terminal accepts unauthenticated, untrusted-origin WebSockets. Reproduced at the application layer.**

`server.py:60–89,296`.
An empty key makes `_token_is_valid()` return true, and no WebSocket Origin check is performed. A TestClient connection carrying `Origin: https://untrusted.example` was accepted and reached the mocked executor. CORS settings do not enforce WebSocket Origin policy. Bind-localhost is useful but does not replace authentication. Require a generated local session secret and explicit allowed origins. This was not tested as a live cross-site browser exploit; browser network protections can vary.

**F04 — Risk metadata is lost or fabricated across IPC/native boundaries. Reproduced and traced.**

`core/ipc_server.py:481–504,515–521`; `cpp_engine/launcher/main.cpp:3503–3532,6026`; `intelligence/safety.py:162–204`.
The IPC fast path marks `gh repo delete user/repo --yes` as `SAFE` and `is_destructive=False`. When the translator is missing, another path labels passthrough input safe. The C++ translation method returns only the command string and ignores the returned risk/confidence; its separate blast-radius classifier does not cover every destructive command. Python's SafetyChecker also labels container pruning and the tested PowerShell process-kill command safe. Preserve a typed decision object end to end, assess every path, and make structured destructive metadata independently require review. Keep the native impact preview as an additional check.

**F05 — Agent remediation bypasses the safety gate. Reproduced with mocks.**

`intelligence/agent.py:205–272`.
The initial step is checked; `_diagnose_and_heal()`'s result goes directly to `executor.execute()`. The reproduction recorded three execution calls but only one safety check. Remediation derived from process output must receive the same policy, argument validation, and approval checks as the original command. Also honor `needs_confirmation` for initial steps rather than checking only `BLOCKED`/`DANGER`.

### P1: correctness, privacy, and model delivery

**F06 — Native translation ignores a sanitizer rejection. Reproduced.**

`intelligence/translator.py:881–883`.
`sanitized.command if sanitized.is_safe else match.command` restores the original rejected command. An oversized 2,105-character command was returned after sanitization rejected it. Return a blocked/error result with the reason instead; do not fall through to an equivalent execution route.

**F07 — Required arguments are silently guessed or incorrectly extracted. Reproduced.**

`intelligence/native_engine.py:418–541`.
Unfilled fields become values such as `dist`, `main`, `README.md`, `admin`, and `127.0.0.1`. Quoted paths, archive names, durations, and other constraints are lost. Slot replacement also interpolates strings directly into shell text. Use typed action schemas with required fields, filesystem-aware path handling, shell-specific argument rendering, and explicit missing-argument results. Validate ports, domains, and paths; do not supply consequential targets through generic defaults.

**F08 — Streaming timeout enforcement occurs after a blocking read. Reproduced.**

`core/executor.py:370–402`.
The loop reads stdout until EOF before calling `process.wait(timeout=...)`. A quiet 1.2-second child completed successfully after more than 1.2 seconds despite a 0.15-second timeout. A nonterminating quiet process can hold the worker indefinitely. Use an absolute deadline and independent stream readers/cancellation. Apply output limits during collection to stdout and stderr; batch `communicate()` currently buffers output before any cap.

**F09 — `airgap_mode` does not enforce offline provider routing. Reproduced with a mocked cloud provider.**

`config.py:93`; `llm/client.py:758–818`.
With `airgap_mode=True`, provider `native`, and no native match, `generate()` still selected Groq when available. The mock recorded that call; no real prompt left the machine. Enforce a centralized network/provider policy before every inference, fallback, download, and health-check path. Native mode should visibly report whether cloud fallback is allowed.

**F10 — Learned corrections reuse the previous target. Reproduced.**

`intelligence/recursive_learner.py:97–120`.
The cache signature removes IPv4 addresses but the stored command keeps the original address. A correction learned for `ping 192.0.2.1` was returned for `ping 192.0.2.2`, still targeting `.1`. Store structured parameterized corrections and rebind validated arguments, or include exact targets in cache keys. Include workspace and shell context where commands depend on them. The current test at `tests/test_rag_and_training.py:112` explicitly accepts the old-target behavior and should be corrected.

**F11 — The local vector rebuild utility destroys compatibility with the neural model. Static, definite if invoked.**

`scripts/train/build_local_vectors_db.py:30–65`.
It deletes the existing database and rebuilds vectors with Python `hash()` rather than ONNX inference. Those vectors inhabit a different space; Python hash randomization also contradicts the deterministic claim. The current database is not shown to be affected: it contains signed dense vectors and achieved 80/80 canonical retrieval. Replace this utility with the exact production encoder and publish a new database atomically only after compatibility tests pass.

**F12 — Training has no independent quality gate and ignores supplied hard negatives. Static, confirmed from the trainer.**

`scripts/train/kaggle_kernel/train_embeddinggemma.py:95–140`; `scripts/train/generate_dataset.py:1808–1829`.
The generator supplies `hard_negative`; the trainer consumes only query/positive pairs. There is no validation/test split or evaluator. Random MNRL batches may contain repeated or semantically equivalent target commands that are treated as negatives. Train on action-aware groups, deduplicate equivalent positives in batches, use appropriate hard negatives, and select checkpoints using independent retrieval/action/abstention metrics. Establish an unmodified-base-model baseline before claiming that fine-tuning improved quality.

**F13 — Synthetic augmentation teaches modifiers without corresponding behavior changes. Static.**

`scripts/train/generate_dataset.py:1834–1862`.
Suffixes such as “in background”, “recursively”, “quietly”, “via powershell”, and “without prompt” are added while the target command remains unchanged. This can teach the model to ignore meaningful constraints. Generate semantically consistent examples with explicit shell, action, arguments, and effects. Use real paraphrases and reviewed counterexamples; more prefix/suffix combinations are not equivalent to more semantic coverage.

**F14 — Fresh installations and native releases do not reliably include the AI runtime. Static delivery gap.**

`requirements.txt`; `pyproject.toml:44–95`; `.github/workflows/release.yml:61–148`; `cpp_engine/launcher/daemon_spawner.hpp:41–80,141`; `scripts/build_cli_release.py:19–47`.
Neither dependency declaration provides an ONNX/tokenizers runtime extra. Models are ignored by Git, and the active native release workflow packages the executable and documentation without Python engine modules, model files, or a managed runtime. The daemon then attempts `python -m core.ipc_server`. A development checkout working with its populated venv does not establish fresh-machine behavior. Publish a complete versioned runtime/model bundle or an explicit verified installation flow, and test installation in a clean VM.

**F15 — Model discovery and degraded-mode reporting can hide missing assets. Static.**

`intelligence/native_engine.py:55–61,75–152,361–381,654`.
An unset `NEUROSHELL_MODEL_DIR` becomes `Path('')`, which is the existing current directory and can mask later valid candidates. The environment override also follows the source-tree path rather than overriding it. If the tokenizer is missing, pseudo-token IDs from `hash()` are passed to a trained model; initialization still reports success. Require the full artifact set and compatibility metadata. Distinguish ready, keyword-only, missing tokenizer, incompatible index, and inference-failed states.

**F16 — Native client fallback imports a nonexistent package. Static, definite on that path.**

`cpp_engine/launcher/main.cpp:3541–3552`.
The direct Python fallback imports `editions.developer.dev_patterns`; the repository provides `editions.standard.dev_patterns`. The same method sends edition `developer`, while the server accepts `standard`/`cyber`. Correct the import and protocol enum, and test daemon-unavailable fallback from an installed layout.

**F17 — Confirmed runtime NameErrors in ordinary features. Reproduced.**

`operations/scraper.py:62`: `ScrapedTable.to_csv()` references unimported `io`.
`main.py:2425,2428`: output parsing references unimported `re`.
Both were called directly and raised `NameError`. Fix imports and add focused feature-level checks. Other `Any` diagnostics should be treated as typing defects unless their annotations are evaluated at runtime.

**F18 — The advertised fallback embedding interface has inconsistent coordinates. Reproduced.**

`nlp/embeddings.py:132–156,162–189,242`.
Independent `embed('cat')` and `embed('dog')` calls both produce `[1]` without a fitted vocabulary, yielding cosine 1.0. OOV words also change vector length after fitting; the reproduction produced dimensions 2 and 4. Use a fixed fitted vocabulary or a stable hashing vectorizer, consistent unknown-token handling, and dimensions derived from the real backend. This affects direct embedding consumers; the pairwise helper that jointly embeds both strings avoids that specific coordinate mismatch.

**F19 — Release publication is disconnected from quality and update-signing gates. Static.**

`.github/workflows/release.yml:151–193`; `.github/workflows/ci.yml:70–86`; `CMakeLists.txt:17–37`; `vscode-extension/src/extension.ts:224–356`.
Release publication depends on build jobs, not the separate test/security/lint workflow. Its direct compiler invocations bypass the CMake public-key configuration. Native self-update correctly fails closed without a pinned key, but the active release workflow does not produce the corresponding signed update manifest. The extension downloader also installs directly to the final executable path without verifying a trusted artifact digest/signature. Unify release validation and signing, stage downloads before atomic replacement, and test interrupted updates.

### P2: reliability, maintainability, and unsupported claims

**F20 — Correction IDs collide within a second. Reproduced.** `intelligence/recursive_learner.py:135–162`. Two different successful corrections for the same signature under one timestamp raise a primary-key `IntegrityError`. Use UUIDs or a database-generated key and transactional upserts on the intended uniqueness constraint.

**F21 — LLM-based auto-repair treats a response object as a string. Reproduced.** `intelligence/agent.py:193–201`. `LLMClient.generate()` returns `LLMResponse`; membership checks and `.strip()` on that object fail and are swallowed. Read `.text`, check `.success`, validate the schema, then apply the execution gate. The mock returned a valid response whose repair was silently lost.

**F22 — Training and export cannot be reproduced or promoted with strong guarantees. Static.** The trainer upgrades unpinned dependencies at runtime, uses an unpinned model identifier, has no explicit random seeds, saves no complete fine-tuned SentenceTransformer checkpoint, and catches export exceptions before continuing to a success message. Export also manually reconstructs pooling from `model[0].auto_model`, whereas indexing calls `model.encode()`. The current artifact consistency tests are encouraging, but a future upstream architecture/prompt/projection change could break parity. Save the full pipeline and immutable manifest, compare PyTorch/FP32/INT8 outputs on varied inputs, then promote only a complete validated bundle.

**F23 — Catalogs and taxonomy have drifted. Measured.** The shipped JSON has 36 actions, the dataset catalog 74, and the active SQLite database 80. Runtime special-cases categories `RECON` and `WEB`, while many training actions use `RECON_SCANNING` and `WEB_SECURITY`. JSON versus DB may also carry different commands for the same ID. Generate all artifacts from one versioned registry with an enum, shell compatibility, required arguments, side effects, and schema migrations. Do not silently merge incompatible generations.

**F24 — Performance/provenance values are fabricated constants. Static and measured.** `llm/client.py:794,847` reports `latency_ms=1.5`, `tokens_used=12`, and `is_fallback=False`; `intelligence/translator.py:892` records 1.2 ms even when it performed real model inference. These values mislead dashboards and make regressions hard to diagnose. Measure elapsed time and record the actual backend, model digest, fallback reason, token/input length, and retrieval decision.

**F25 — The benchmark cannot serve as a release gate. Measured/static.** `scripts/train/benchmark_inference.py:27,101,118`. It pads to 64 tokens, scores only categories on 11 queries, has no asserted thresholds, and exits successfully after mismatches. Use the production encoding path, separate warm/cold latency, compare exact structured actions and slots, and fail CI on validated regression limits.

**F26 — Multi-client state and resource bounds are incomplete. Static risk; not stress-tested.** `server.py:124–134,184–220,293–404`; `core/ipc_server.py:473–477`. Clients share one executor/context/translator; one socket can change shared `force_swarm` state, and IPC translations can mutate shared edition state. A worker pool limits concurrent workers but not queued jobs; output queues are unbounded, and disconnect does not cancel submitted commands. Use per-session execution state, bounded queues, explicit cancellation, and load tests for two clients changing directories and disconnecting mid-command.

**F27 — The frontend cannot be rebuilt from this checkout. Confirmed inventory.** `.gitignore:61`; `server.py:101–123`. `neuroshell-web/` is ignored and locally contains only `node_modules`, with no application source or build manifest. The server already returns 503 when the bundle is absent. Restore/version the frontend source or explicitly distribute and version its build artifact.

**F28 — Docker's build stage masks failures and omits a required setup input. Static.** `Dockerfile:25–33`; `setup.py:17`. `setup.py` reads `__version__.py`, which is not copied before `python setup.py build_ext`. The trailing `|| echo ...` can also turn dependency-install failures into a successful Docker layer. Copy required metadata, separate dependency installation from optional native compilation, and copy the compiled artifact into the final stage. Docker was not built during this audit.

**F29 — Tests are coupled to local artifacts and personal account state. Confirmed.** The five native tests can pass through keyword/rule fallback without asserting that ONNX/tokenizer/index loaded. Other tests expect the local pattern route and fail when real weights are present; `create directory logs` reveals why behavioral assertions matter. The two Kaggle tests expect a specific authenticated account/status and are not portable unit tests. Separate pure unit tests, model integration tests, provider contract tests, and explicitly opted-in external tests. Gate the real model with a versioned evaluation fixture.

**F30 — Complexity and silent failure make defects difficult to locate. Measured/static.** `main.py` has 3,975 lines; the native launcher is another large orchestration layer; routing is replicated across the C++ host, IPC, Translator, provider client, phrase dictionaries, and edition handlers. There are 257 exception handlers containing `pass` across tracked Python files. Some are appropriate optional-dependency fallbacks, but consequential failures such as sanitizer rejection or provider incompatibility need visible typed outcomes. Split orchestration around stable interfaces and add structured error/fallback telemetry. Fix correctness before broad mechanical refactoring.

**F31 — “Dual RAG uses the native model” is not implemented in its search path. Static.** `intelligence/rag_engine.py:121–215` performs SQLite FTS/BM25 plus token overlap; it does not invoke NativeEngine or query a dense vector index. `nlp/semantic_search.py` independently uses MiniLM. Either describe the present behavior accurately or implement a measured shared embedding retrieval service with provenance and stale-index handling.

## Recommended enhancement sequence

### First: make command interpretation and execution explicit

Introduce a shared `ActionPlan` containing action ID, validated typed arguments, shell, cwd, side effects, required capabilities, provenance, model/index version, and an abstention/clarification reason. Make Python CLI, native host, web API, MCP, and agent repairs consume the same policy result. Raw command strings should not carry implicit approval.

```mermaid
flowchart LR
    A[User request] --> B[Exact supported syntax and intent checks]
    B --> C[Retrieval candidates]
    C --> D[Action and argument validation]
    D --> E{Complete and unambiguous?}
    E -->|No| F[Clarify or show suggestions]
    E -->|Yes| G[Policy and impact preview]
    G --> H[Approval when required]
    H --> I[Bounded session executor]
    I --> J[Outcome and provenance]
```

Acceptance criteria: every negation/explanation probe produces no destructive execution; directory creation resolves correctly; incomplete arguments cannot run; every entry point rejects the same blocked plan; all repairs are checked; unauthenticated/untrusted web clients cannot submit work.

### Second: create an evaluation system before retraining

Create a reviewed set of at least 500–1,000 independent examples initially, expanding as real failures arrive. Separate examples by template family to reduce leakage. Include close action pairs, negation, explanation requests, unsupported actions, exact paths with spaces, missing arguments, numeric constraints, shell variants, and long-input truncation. Keep potentially destructive evaluation in simulation.

Report exact action accuracy, slot exact match, accepted-result precision, abstention/coverage, confusion between destructive and read-only actions, and p50/p95 cold/warm latency. Compare the unchanged base model, current fine-tune, FP32 export, INT8 export, keyword-only fallback, and full application routing. Treat thresholds as product decisions chosen on validation data, not constants inferred from cosine values.

Retrain only after fixing label consistency and batch construction. Use all necessary valid negatives, action-balanced sampling, and grouped validation. Save full model/tokenizer/pooling/projection state and the training recipe. Increasing epochs or dataset rows alone will not solve missing action coverage or incorrect slot rendering.

### Third: make installation and model promotion reproducible

Ship one manifest for the executable, Python runtime, dependency lock, tokenizer, model, action registry, and vector index. Include hashes, expected tensor shapes, maximum length, prefix/pooling/normalization rules, training-data revision, and evaluation results. Verify the bundle in a staging directory and switch versions atomically. Run smoke tests in clean Windows/Linux/macOS environments with no developer checkout or preinstalled model cache.

### Fourth: improve responsiveness using measured bottlenecks

Keep dynamic token lengths. Share one initialized encoder per process, cache immutable canonical matrices, and batch where appropriate. A contiguous 80-by-256 matrix multiplication is sufficient for the present action count; adding a vector database service or GPU is not the first optimization. Profile duplicate encoder instances and repeated raw/normalized query inference. Retain the 270M model only if its quality/latency tradeoff beats a smaller baseline on your real evaluation set.

### Fifth: simplify the architecture and restore enforceable CI

Extract translation, policy, and execution services from the large orchestrators. Replace shared web/IPC session state with explicit session objects. Repair the 149 Ruff diagnostics and make a staged mypy target enforceable. Add contract tests across all frontends, native CMake builds on all claimed platforms, and model tests with verified artifacts. Make release publication depend on those gates. Restore the frontend source and remove unsupported capability/performance claims from public documentation.

## What is already worth keeping

There is substantial existing test coverage, the native Windows build works, the model/index are numerically compatible, and the code includes useful policy, signed-update, shared-memory, remote-execution, and plugin isolation foundations. MCP and remote execution already have explicit policy/confirmation checks that are better starting points for a shared contract than the web terminal path. The native self-updater's refusal to operate without a pinned key is a sound behavior to retain.

## Verification boundaries

I did not retrain the model, contact the private Kaggle kernel, download a baseline checkpoint, run real cloud-provider inference, execute release installers, build Docker/VSIX, test a GUI interactively, or run Linux/macOS binaries. No current dependency-CVE database scan was performed. Model generation/generalization cannot be certified without an independent labeled evaluation set. This report establishes the concrete defects and gaps above; it cannot guarantee that no additional issue exists.

Reproduction commands from the repository root:

```powershell
.venv/Scripts/python.exe docs/audit_2026_10_26/verify_model.py
.venv/Scripts/python.exe docs/audit_2026_10_26/verify_behavior.py
.venv/Scripts/python.exe docs/audit_2026_10_26/run_tests.py
ruff check . --extend-exclude docs/audit_2026_10_26
mypy config.py main.py nlp/ operations/ --ignore-missing-imports --no-error-summary
cmake -S . -B build/audit_2026_10_26 -DNEUROSHELL_BUILD_TESTS=ON -DNEUROSHELL_LTO=OFF
cmake --build build/audit_2026_10_26 --config Release --parallel 2
ctest --test-dir build/audit_2026_10_26 --output-on-failure -C Release
```

Run the audit probes only against a trusted local artifact bundle. They render commands but do not execute generated actions.
