#!/usr/bin/env bash
# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# NeuroShell Universal 1-Line Installer for macOS and Linux

set -euo pipefail

VERSION="5.20.0"
REPO="ASWorks-Studios/neuroshell"
GITHUB_RELEASE="https://github.com/${REPO}/releases/download/v${VERSION}"
INSTALL_DIR="/usr/local/bin"

# ANSI Colors
CYAN='\033[38;2;56;189;248m'
GREEN='\033[38;2;74;222;128m'
MAGENTA='\033[38;2;192;132;252m'
RED='\033[38;2;248;113;113m'
RESET='\033[0m'
BOLD='\033[1m'

printf "${CYAN}╭────────────────────────────────────────────────────────╮\n"
printf "│  ${BOLD}⌬ NeuroShell v%s${RESET}${CYAN} — Native Enterprise Terminal    │\n" "$VERSION"
printf "╰────────────────────────────────────────────────────────╯${RESET}\n\n"

# 1. Detect OS & CPU Architecture
OS="$(uname -s)"
ARCH="$(uname -m)"

case "${OS}" in
    Darwin*)
        PLATFORM="macos"
        ASSET="NeuroShell-macos-universal.tar.gz"
        ;;
    Linux*)
        PLATFORM="linux"
        if [ "$ARCH" = "x86_64" ]; then
            ASSET="NeuroShell-linux-x86_64.tar.gz"
        elif [ "$ARCH" = "aarch64" ] || [ "$ARCH" = "arm64" ]; then
            ASSET="NeuroShell-linux-aarch64.tar.gz"
        else
            echo "${RED}❌ Unsupported Linux CPU Architecture: ${ARCH}${RESET}"
            exit 1
        fi
        ;;
    *)
        echo "${RED}❌ Unsupported Operating System: ${OS}${RESET}"
        exit 1
        ;;
esac

echo "🔍 Detected Platform: ${BOLD}${PLATFORM} (${ARCH})${RESET}"

# 2. Download from GitHub Release
TMP_DIR=$(mktemp -d)
trap 'rm -rf "$TMP_DIR"' EXIT

echo "⬇️  Downloading ${ASSET} from GitHub Releases..."
DOWNLOAD_URL="${GITHUB_RELEASE}/${ASSET}"
CHECKSUMS_URL="${GITHUB_RELEASE}/SHA256SUMS.txt"
curl -fsSL --proto '=https' --proto-redir '=https' --tlsv1.2 "${DOWNLOAD_URL}" -o "${TMP_DIR}/${ASSET}" || {
    echo "${RED}❌ Failed to download from ${DOWNLOAD_URL}.${RESET}"
    exit 1
}

EXPECTED_SHA256="${NEUROSHELL_SHA256:-}"
if [ -z "${EXPECTED_SHA256}" ]; then
    echo "🔒 Fetching SHA256SUMS.txt for integrity verification..."
    curl -fsSL --proto '=https' --proto-redir '=https' --tlsv1.2 "${CHECKSUMS_URL}" -o "${TMP_DIR}/SHA256SUMS.txt" || {
        echo "${RED}❌ Failed to download SHA256SUMS.txt — refusing unverified install (set NEUROSHELL_SHA256 to verify out-of-band).${RESET}"
        exit 1
    }
    EXPECTED_SHA256="$(tr -d '\r' < "${TMP_DIR}/SHA256SUMS.txt" | awk -v asset="${ASSET}" '$2 == asset || $2 == ("*" asset) { print tolower($1); exit }')"
fi

if ! printf '%s' "${EXPECTED_SHA256}" | grep -Eq '^[a-fA-F0-9]{64}$'; then
    echo "${RED}❌ Missing or invalid SHA-256 digest for ${ASSET} — aborting.${RESET}"
    exit 1
fi

if command -v sha256sum >/dev/null 2>&1; then
    ACTUAL_SHA256="$(sha256sum "${TMP_DIR}/${ASSET}" | awk '{print tolower($1)}')"
elif command -v shasum >/dev/null 2>&1; then
    ACTUAL_SHA256="$(shasum -a 256 "${TMP_DIR}/${ASSET}" | awk '{print tolower($1)}')"
else
    echo "${RED}❌ Neither sha256sum nor shasum found — cannot verify integrity.${RESET}"
    exit 1
fi

if [ "${ACTUAL_SHA256}" != "$(printf '%s' "${EXPECTED_SHA256}" | tr '[:upper:]' '[:lower:]')" ]; then
    echo "${RED}❌ SHA-256 mismatch for ${ASSET}! Expected ${EXPECTED_SHA256}, got ${ACTUAL_SHA256}.${RESET}"
    exit 1
fi
echo "✔ SHA-256 verified: ${ACTUAL_SHA256}"

# 3. Extract & Install (verify archive contains no path traversal or absolute entries)
echo "📦 Extracting release archive..."
if tar -tzf "${TMP_DIR}/${ASSET}" | grep -Eq '(^/|^\.\./|/\.\./|/\.\.$)'; then
    echo "${RED}❌ Archive contains unsafe path traversal entries — aborting.${RESET}"
    exit 1
fi
EXTRACT_DIR="${TMP_DIR}/extracted"
mkdir -p "${EXTRACT_DIR}"
tar -xzf "${TMP_DIR}/${ASSET}" -C "${EXTRACT_DIR}"

APP_DIR="/usr/local/share/neuroshell"

if [ "${EUID:-$(id -u)}" -ne 0 ] && [ ! -w "${INSTALL_DIR}" ]; then
    SUDO="sudo"
else
    SUDO=""
fi

echo "🚀 Installing NeuroShell to ${INSTALL_DIR}/neuroshell..."
$SUDO mkdir -p "${APP_DIR}" "${INSTALL_DIR}"
$SUDO cp -R "${EXTRACT_DIR}"/* "${APP_DIR}/"
$SUDO chmod +x "${APP_DIR}/neuroshell"
if [ -f "${APP_DIR}/neuroshell.command" ]; then
    $SUDO chmod +x "${APP_DIR}/neuroshell.command"
fi
$SUDO ln -sf "${APP_DIR}/neuroshell" "${INSTALL_DIR}/neuroshell"

# 4. Success Banner
printf "\n${GREEN}✨ NeuroShell v%s successfully installed to %s/neuroshell!${RESET}\n\n" "$VERSION" "$INSTALL_DIR"
echo "  • Open Terminal: Run ${BOLD}neuroshell${RESET}"
echo "  • Command Palette: Press ${BOLD}[F1]${RESET} or ${BOLD}[Ctrl+P]${RESET}"
echo "  • Shell Hooks: Add ${BOLD}eval \"\$(neuroshell init zsh)\"${RESET} to ~/.zshrc"
echo ""
