# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
# NeuroShell Verified Installer for Windows
# Download and inspect this script before running; verifies SHA-256 against pinned release.

param(
    [string]$Version = "5.18.0",
    [string]$ExpectedSha256 = $env:NEUROSHELL_SHA256,
    [switch]$Launch
)

$ErrorActionPreference = "Stop"

$Repo = "ASWorks-Studios/neuroshell"
$AssetName = "NeuroShell.exe"
$ReleaseBase = "https://github.com/$Repo/releases/download/v$Version"
$DownloadUrl = "$ReleaseBase/$AssetName"
$ChecksumsUrl = "$ReleaseBase/SHA256SUMS.txt"

$InstallDir = "$env:LOCALAPPDATA\Programs\NeuroShell"
$ExeTarget = "$InstallDir\NeuroShell.exe"
$CliTarget = "$InstallDir\NeuroShell-CLI.exe"
$TempStage = Join-Path ([System.IO.Path]::GetTempPath()) ("NeuroShell-" + [guid]::NewGuid().ToString("N") + ".part")

Write-Host ""
Write-Host "╭────────────────────────────────────────────────────────╮" -ForegroundColor Cyan
Write-Host "│  ⌬ NeuroShell v$Version — Native Enterprise Terminal    │" -ForegroundColor White
Write-Host "╰────────────────────────────────────────────────────────╯" -ForegroundColor Cyan
Write-Host ""

[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

try {
    if (-not $ExpectedSha256) {
        Write-Host "🔒 Fetching release checksums from $ChecksumsUrl..." -ForegroundColor Cyan
        $sums = (Invoke-WebRequest -Uri $ChecksumsUrl -UseBasicParsing -TimeoutSec 30).Content
        $matchLine = ($sums -split "`r?`n") | Where-Object { $_ -match "^\s*([a-fA-F0-9]{64})\s+\*?$([regex]::Escape($AssetName))\s*$" } | Select-Object -First 1
        if (-not $matchLine) {
            throw "No SHA-256 entry for $AssetName found in SHA256SUMS.txt — refusing unverified install. Pass -ExpectedSha256 explicitly if verifying out-of-band."
        }
        $ExpectedSha256 = ([regex]::Match($matchLine, "([a-fA-F0-9]{64})")).Groups[1].Value.ToLowerInvariant()
    } else {
        if ($ExpectedSha256 -notmatch "^[a-fA-F0-9]{64}$") {
            throw "ExpectedSha256 must be a 64-character hexadecimal SHA-256 digest."
        }
        $ExpectedSha256 = $ExpectedSha256.ToLowerInvariant()
    }

    Write-Host "⬇️  Downloading $AssetName (v$Version)..." -ForegroundColor Cyan
    Invoke-WebRequest -Uri $DownloadUrl -OutFile $TempStage -UseBasicParsing -TimeoutSec 180

    $actualHash = (Get-FileHash -Path $TempStage -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actualHash -ne $ExpectedSha256) {
        throw "SHA-256 verification FAILED! Expected $ExpectedSha256, got $actualHash. Aborting install."
    }
    Write-Host "✔ SHA-256 verified: $actualHash" -ForegroundColor Green

    Write-Host "📦 Creating installation directory: $InstallDir..." -ForegroundColor DarkGray
    if (!(Test-Path -Path $InstallDir)) {
        New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
    }

    Move-Item -Path $TempStage -Destination $ExeTarget -Force
    Copy-Item -Path $ExeTarget -Destination $CliTarget -Force
} finally {
    if (Test-Path -Path $TempStage) {
        Remove-Item -Path $TempStage -Force -ErrorAction SilentlyContinue
    }
}

# Add to User PATH if not already present
$UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
if ($UserPath -notlike "*$InstallDir*") {
    Write-Host "🔧 Adding $InstallDir to User PATH environment variable..." -ForegroundColor DarkGray
    $newPath = if ($UserPath) { "$UserPath;$InstallDir" } else { $InstallDir }
    [Environment]::SetEnvironmentVariable("Path", $newPath, "User")
    $env:Path = "$env:Path;$InstallDir"
}

# Create Desktop Shortcut
$WshShell = New-Object -ComObject WScript.Shell
$DesktopDir = [Environment]::GetFolderPath("Desktop")
$ShortcutPath = "$DesktopDir\NeuroShell.lnk"
$Shortcut = $WshShell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $ExeTarget
$Shortcut.WorkingDirectory = "$env:USERPROFILE"
$Shortcut.Description = "NeuroShell Local Developer Terminal"
$Shortcut.Save()

Write-Host ""
Write-Host "✨ NeuroShell v$Version verified and installed!" -ForegroundColor Green
Write-Host "  • Desktop Shortcut: Created on Desktop" -ForegroundColor White
Write-Host "  • Terminal Command: Run 'NeuroShell' from any prompt" -ForegroundColor White
Write-Host ""

if ($Launch) {
    Start-Process -FilePath $ExeTarget
}
