# Privacy Policy — NeuroShell Terminal

**Effective Date:** 2027-01-01  
**Publisher:** ASWorks Studios (`Abneesh Singh`)  
**Repository:** https://github.com/ASWorks-Studios/neuroshell  
**Contact:** singhabneesh250@gmail.com

NeuroShell Terminal is a local-first, open-source developer terminal licensed under the Apache License, Version 2.0. It is engineered to run AI command translation, error diagnosis, and command explanation **100% locally on your machine**.

## 1. Zero Telemetry and Zero Analytics

- NeuroShell Terminal collects **no telemetry**, **no analytics**, **no crash reporting beacons**, and **no usage metrics**.
- Your typed shell commands, terminal output, working directories, file contents, and environment variables are **never uploaded** to ASWorks Studios or any third party.
- There is no user account, sign-in requirement, or subscription tracking built into the desktop application.

## 2. Local Data Storage (`~/.neuroshell/`)

All state created by NeuroShell Terminal stays strictly on your own device under `~/.neuroshell/` (on Windows: `%USERPROFILE%\.neuroshell\`):

- **Navigation & bookmarks:** `~/.neuroshell/desktop_nav.json` (directory frecency scores, saved bookmarks, last directory).
- **Local AI models & runtime:** `~/.neuroshell/models/native_ai/` and `~/.neuroshell/bin/llama/`.
- **Optional logs:** `~/.neuroshell/logs/ipc_daemon.log` (local stderr diagnostics for the loopback IPC server).
- **Optional semantic cache & history:** local SQLite / JSON files created inside `~/.neuroshell/` when you run translations or configure local settings.
- **UI preferences & tabs:** stored locally inside your OS WebView's `localStorage` (`neuroshell_term_settings`, `neuroshell_term_session_v1`, `neuroshell_ai_bar_history_v1`).

## 3. Network Access

NeuroShell Terminal only makes outbound network requests in the following user-visible cases:

1. **One-time first-run model setup:** Downloads the local AI model weights (`neuroshell-models-tier1-v5.20.0.zip`, `neuroshell-models-tier2-v5.20.0.zip`) and the platform-matched `llama.cpp` runtime ZIP plus `SHA256SUMS.txt` from the pinned GitHub Release tag (`https://github.com/ASWorks-Studios/neuroshell/releases/download/v5.20.0`). Every downloaded file is SHA-256 verified before installation. You can disable automatic model setup at any time by setting `NEUROSHELL_DISABLE_MODEL_BOOTSTRAP=1`.
2. **User-initiated commands & links:** Commands you explicitly invoke (such as `download <url>`, `github ...`, `readme ...`, or clicking an `http://` / `https://` link in terminal output) connect directly from your machine to the destination you requested.
3. **Optional cloud provider fallback (off by default):** Only if you manually configure your own API key (for example in local config) do requests leave your device for that provider. Without an API key, inference remains strictly offline.

## 4. Deleting Your Data

You can remove all local NeuroShell data at any time:

- **Windows (PowerShell):** `Remove-Item -Recurse -Force "$env:USERPROFILE\.neuroshell"`
- **macOS / Linux:** `rm -rf ~/.neuroshell`
- Uninstall the application using your OS app list or package manager (Winget, Scoop, Homebrew, `apt`, `dnf`, Flatpak, Snap, or `pacman`).

## 5. Children's Privacy & Changes

NeuroShell Terminal does not knowingly collect personal information from anyone, including children. Updates to this policy are published alongside releases in this repository.

## 6. Contact

For privacy or security questions, email **singhabneesh250@gmail.com** or open an issue at https://github.com/ASWorks-Studios/neuroshell/issues.
