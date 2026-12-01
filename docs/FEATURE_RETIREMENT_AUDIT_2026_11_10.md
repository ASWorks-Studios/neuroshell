# Developer feature retirement audit — 10 November 2026

## Scope and implementation

Continues the [cloud retirement](LOCAL_ONLY_RETIREMENT_AUDIT_2026_11_10.md) and
[local-first product direction](PRODUCT_DIRECTION.md). This slice retires
NeuroShell scraping, bulk harvesting and RAG knowledge-base services. It does not
ban shell tools, Git, package managers, SSH, ordinary downloads, local search,
or generic table/CSV conversion.

- Replaced service implementations with inert compatibility modules. Constructors
  raise RetiredFeatureError; module CLIs return status 2. No fetches, browsers,
  processes, exports, directories or databases are created by these entry points.
- Removed RAG startup/lazy construction and package imports, scraper/harvester
  registry entries, and translation patterns. Retirement precedes feedback,
  context and model retrieval. Archive extraction and ordinary networking remain.
- Native retired commands reject before IPC; --feature rejects before daemon
  startup. Python slash dispatch records a command error, avoiding false success
  in IPC callers. Removed native help/README advertisements for these services.
- Moved pure CSV/table conversion to ui/table_data.py; retained ScrapedTable as a
  compatibility alias without networking.
- Replaced legacy positive service tests with negative retirement contracts.
  Kept downloader redirect-scope checks and executor/program scope protection.
- Isolated slash clipboard tests from the desktop clipboard: concurrent Windows
  and WSL tests otherwise overwrite each other's copy/paste payloads. Clipboard
  runtime semantics were not changed. This is not clipboard integration proof.

Implementation sizes, not a quality metric:

| File | Before | After |
|---|---:|---:|
| operations/scraper.py | 609 | 23 |
| operations/harvester.py | 286 | 10 |
| intelligence/rag_engine.py | 433 | 10 |

No new dependencies. Shims remain importable for explicit migration errors, not
for successful legacy operations. Old user databases/exports are not deleted.

## Validation

Evidence: build/feature_retirement_2026_11_10/ (ignored local artifacts).

| Gate | Result | Artifact |
|---|---|---|
| Full Windows suite | 2,158 passed / 33 skipped | full_windows2.log |
| Full Linux/WSL suite | 2,160 passed / 17 skipped | full_linux3.log |
| Final retirement/native integration | 60 passed per platform | final_boundaries_windows3.log, final_boundaries_linux.log |
| Final Windows scope/slash checks | 70 passed | final_scope_windows.log |
| Rebuilt native suites | 4/4 per platform | native_windows_tests.log, native_linux_tests.log |
| Ruff | Pass | ruff_final.log |
| Type gate | 11 clean files; legacy debt 96 / unchanged 112 budget | types_final.log |

Chronology: first broad runs found four old tests still requiring successful
scraping/help/export. They were replaced by retirement checks, including existing
export preservation. The second Linux run had one shared-clipboard test failure;
the final rerun isolates that fixture. The Windows full pass preceded the added
IPC-error regression and final test-only clipboard cleanup; focused reruns cover
those changes. One duplicate former-browser scope case was removed; retired
browser constructors instead have explicit no-process/no-network checks.

Contract tests cover preserved database bytes/exports, no state-directory creation,
no network/subprocess calls, no retrieval/context access for retired requests,
registry exclusion, native no-daemon rejection, and IPC failure reporting. WSL
results are not clean-machine Linux installer or manual GUI certification.

## Workspace restart and live checks

The rebuilt workspace executable matches the build hash:
AAC854486730445306A57EDE82A2A87667AAB03AEA799D0CD59981E8D1AC879B

At verification: app 8260, daemon launcher 3856, worker 24164, Windows Terminal
parent 18952. Only identity-checked prior app/daemon processes were stopped.
The launcher exited with its worker during restart; process absence was verified
before copying and relaunching. See processes_before/after.json, executable_hashes.json,
and runtime_restart.json. Previous executable and source files are backed up.

Live checks: ready, native / embeddinggemma-2-270m, standard edition; scope remains
enabled and strict. /scrape, /harvest, /rag, /kb and /cve report explicit errors.
The registry retains download, run, delete, uninstall, read, inspect, table, json
and arrange. Current-directory translation resolves to Get-Location; 27.53 ms is
one observation, not a latency percentile or SLA. No translated command executed.

The existing user RAG database SHA-256 stayed unchanged across restart. Manual
visible-window interaction was not verified. Historical wheels/installers remain
stale; the workspace restart is not refreshed release packaging.

## Later continuation

The [cyber retirement audit](CYBER_RETIREMENT_AUDIT_2026_11_10.md) supersedes the
cyber backlog and process identity below. This file is the previous checkpoint.

## Next work and limits

Cyber scans/payloads/staging/listeners, target graphs, recursive learning,
autonomous app-management extensions and optional UI/integration surfaces still
need separate pruning. No fleet implementation was found in the bounded Python
source search; this is not a complete absence proof across historical packages.

Next: separate shared safety/session policy from cyber-specific ownership before
removing cyber commands/modules. Preserve scope enforcement, approvals, DLP,
ordinary shell execution and session state. Then address offline diagnostics,
persistent-shell behavior, clean installers, cancellation/load and intent/coverage
release gates in the [production plan](PRODUCTION_PLAN_2026_11_10.md).

No commit, push, publication, installer generation, user dependency uninstall,
user-data deletion or production certification. The inherited working tree is
preserved. Backup implementations in ignored evidence are not runtime routes.
