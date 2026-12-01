# Shortcut routing and latency — 10 November 2026

## User-visible defect and cause

The native prompt sent `z desk` and other local conveniences through the early
English classifier before their handlers. In the running local-only daemon,
unmatched requests then retried the embedding engine as a generative LLM and
built expensive process/network context. The result was seconds of waiting and
the misleading “LLM unavailable” message.

## Changes

- Local shortcut recognition now precedes English routing. Whitespace and command
  case normalize without rewriting argument contents. `z`, `goto`, `f`,
  bookmarks, explicit slash commands, and real-file `run` forms bypass inference.
  Bare `run` shows runner help; `/` and `/?` show native command help.
- Exact `go to`, `jump to`, and `find dir` aliases route locally. Conditional
  English is not shortened to a target, even when Go is installed on PATH.
- `run tests with coverage…` remains an assessed request rather than becoming a
  file run because a `tests` directory happens to exist. `/run` is the explicit
  literal-argument form. Native integration actually executes a harmless script
  with a quoted filename, spaces, metacharacters, and an empty argument.
- Directory jumps preserve relative and quoted paths. Recursive fuzzy search has
  a 200 ms cooperative budget, traversal limits, and visited-directory reset.
  Extensionless runner discovery is also bounded. A slow filesystem syscall can
  still exceed a cooperative deadline.
- Exact offline phrases run before neural retrieval; their read-only index is
  shared. Native-only abstention does not retry JSON generation or repeat neural
  retrieval. Multi-step native-only requests select no partial plan and explain
  how to use separate commands or a generative provider.
- Generative translation uses passive cwd/project/file metadata instead of
  Docker, network, resource, and Git subprocess probes.
- Current-directory English requests have exact shell-aware local handling.
- Batch `-c` shortcuts return a clear usage error rather than leaking into a
  shell or translator. Use the interactive prompt, `--feature run <file>`, or
  `--slash <command>`. Explicit `--shell` retains literal script semantics.
- Native test output is explicitly piped so Windows `CREATE_NO_WINDOW` failures
  retain diagnostics. The earlier opaque Windows failure was the same Go/English
  classification regression; after correction both platforms pass.

## Evidence

Baseline: `build/shortcut_routing_2026_10_29/`.
Final checks: `build/shortcut_routing_2026_11_10/`.

- Windows and Linux native builds: pass; CTest **4/4 each**.
- Final full Python suites: **2,199 passed / 33 skipped Windows**, **2,201 passed /
  17 skipped Linux**; see `full_windows.log` and `full_linux.log`.
- Focused Windows suite: **200 passed** before the three additional cwd cases;
  final latency suite: **10 passed**.
- Ruff and type gate pass: **11 clean files**, **96 legacy diagnostics against
  unchanged 112 budget**; see final logs.
- Actual dispatcher against private authority with no translator/model:
  `z desk` **3.5133 ms Windows**, **1.43954 ms Linux**. The test asserts real cwd
  change, runner argv, bookmarks, help, and absence of translation output.
- Live IPC current-directory request: baseline **1,663.71 ms**, unresolved;
  final **35.43 ms first / 6.97 ms warm**, `Get-Location`. `show files`: **5.35 ms**.
- Final unsupported request: **3,945.87 ms first / 193.71 ms warm** under concurrent
  validation load. Earlier warm sample was **97.75 ms**. First neural model load
  is still costly; these are measurements, not a general latency guarantee.
- Local-only multi-step rejection: **94.88 ms**, no generated steps.

## Local deployment

Root `NeuroShell.exe` matches the rebuilt binary (SHA-256
`D6D8F0F9E68FB44AF9A0D0FD64EBB07F6A25A3A37BFB1CC936F6621A5D5FC06F`).
The previous executable is backed up in the final evidence directory.

Only verified task-owned processes were stopped. Final launch is hosted by
Windows Terminal: app PID **20592**, terminal PID **18952**, daemon launcher
**8580**, daemon worker **1304** at verification. Daemon reports ready with
`native` / `embeddinggemma-2-270m`; session scope remains enabled, standard
edition, planning off. See `runtime_restart.json` and `live_final.json`.

The UI tool did not enumerate the terminal window, so visible-window/manual
interaction is **not verified**. Functional shortcut checks exercised the real
native dispatcher and real private IPC authority, not a UI simulation.

No commit, publication, wheel, installer, or release archive was produced in this
task. Historical packaged releases do not contain these changes. The large
pre-existing working tree was preserved.

## Remaining limits

Built-ins bypass the LLM but still consult the daemon for session/planning/scope
authority. They are not promised to work with the daemon absent. The local model
retrieves supported actions; arbitrary requests and multi-step planning are not
made generative by this fix. Cold neural loading, real manual UI verification,
and refreshed release packaging remain separate work.
