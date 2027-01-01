# Unsigned Install & Verification Guide

NeuroShell Terminal (`v5.20.0`) is a **100% free, open-source project** distributed **without paid commercial code-signing certificates** (no Windows Authenticode certificate and no paid Apple Developer ID / notarization).

Instead of relying on paid vendor certificates, every release asset is published with a **SHA-256 digest** in `SHA256SUMS.txt` so you can verify exact binary integrity before running it. Only download from the official repository:

- Official Releases: https://github.com/ASWorks-Studios/neuroshell/releases/tag/v5.20.0

---

## Windows (x64)

Windows SmartScreen displays **"Windows protected your PC"** / **"Unknown publisher"** for unsigned installers. This is expected because the binary is unsigned.

### 1. Verify SHA-256 checksum (PowerShell)

```powershell
Get-FileHash .\NeuroShell-Terminal-Setup-5.20.0-x64.exe -Algorithm SHA256
```

Compare the printed hash (case-insensitive) with the matching line in `SHA256SUMS.txt` from the GitHub Release.

### 2. Install

- **Installer:** Double-click `NeuroShell-Terminal-Setup-5.20.0-x64.exe`. On the SmartScreen prompt, click **More info** → **Run anyway**.
- **Winget (free community catalog, once submitted):**
  ```powershell
  winget install ASWorksStudios.NeuroShellTerminal
  ```
- **Scoop (free bucket):**
  ```powershell
  scoop install neuroshell-terminal
  ```
- **Portable ZIP:** Extract `NeuroShellTerminal-5.20.0-win-x64-portable.zip` to any folder and run `NeuroShellTerminal.exe`.

> **Note:** If Windows reports a missing WebView2 Runtime on older Windows 10 systems, install the free Microsoft Edge WebView2 Evergreen Bootstrapper from Microsoft. Windows 11 includes WebView2 out of the box.

---

## macOS (Apple Silicon `arm64` & Intel `x64`)

macOS builds are **ad-hoc signed** (`signingIdentity: "-"`) and **not notarized** by Apple. On first launch, Gatekeeper reports *"cannot be opened because Apple cannot check it for malicious software"* or *"is damaged"* (quarantine flag).

> **Why not the Mac App Store?** The Mac App Store requires mandatory App Sandbox entitlements that block an interactive terminal from spawning `zsh`, `git`, `docker`, compilers, and arbitrary user filesystem tools.

### 1. Verify SHA-256 checksum (Terminal)

```bash
shasum -a 256 ~/Downloads/NeuroShell-Terminal-5.20.0-*.dmg
```

Compare against `SHA256SUMS.txt` on the GitHub Release.

### 2. Install via DMG (remove Gatekeeper quarantine)

1. Open the `.dmg` and drag **NeuroShell Terminal** into `/Applications`.
2. Remove the macOS download quarantine attribute once:
   ```bash
   xattr -cr "/Applications/NeuroShell Terminal.app"
   ```
3. Launch **NeuroShell Terminal** from Applications or Spotlight.

Alternatively, right-click the app → **Open** → confirm **Open** in System Settings → **Privacy & Security** → **Open Anyway** (macOS Sequoia / Sonoma).

### 3. Install via Homebrew Cask (free tap)

```bash
brew tap asworks-studios/neuroshell https://github.com/ASWorks-Studios/homebrew-neuroshell
brew install --cask --no-quarantine neuroshell-terminal
```

---

## Linux (`x64`)

Linux does **not** require a paid developer ID or code-signing certificate for AppImage, `.deb`, `.rpm`, AUR, Flatpak, or Snap packages.

### 1. Verify SHA-256 checksum

```bash
sha256sum NeuroShell*5.20.0*
```

### 2. Choose your package format

- **AppImage (universal, zero root):**
  ```bash
  chmod +x NeuroShell-Terminal-5.20.0-amd64.AppImage
  ./NeuroShell-Terminal-5.20.0-amd64.AppImage
  ```
- **Debian / Ubuntu (`.deb`):**
  ```bash
  sudo apt install ./NeuroShell-Terminal_5.20.0_amd64.deb
  ```
- **Fedora / RHEL / openSUSE (`.rpm`):**
  ```bash
  sudo dnf install ./NeuroShell-Terminal-5.20.0-1.x86_64.rpm
  ```
- **Arch Linux (AUR):**
  ```bash
  yay -S neuroshell-terminal-bin
  ```
- **Flatpak / Snap (classic confinement for full shell access):**
  Install from Flathub or Snap Store once published, or build locally from `packaging/desktop/flatpak/dev.neuroshell.terminal.yml` and `packaging/desktop/snap/snapcraft.yaml`.

> **Clipboard note on Linux:** Install `wl-clipboard` (Wayland) or `xclip` / `xsel` (X11) for native clipboard integration.
