param(
    [string]$StartDir = (Get-Location).Path
)

$Root = Split-Path -Parent $PSScriptRoot
$ExeRoot = Join-Path $Root "NeuroShellTerminal.exe"
$ExeTarget = Join-Path $Root "desktop\src-tauri\target\release\neuroshell-terminal.exe"

$TargetExe = if (Test-Path $ExeRoot) { $ExeRoot } elseif (Test-Path $ExeTarget) { $ExeTarget } else { $null }
if (-not $TargetExe) {
    Write-Error "NeuroShellTerminal.exe is not built yet. Run desktop\build_desktop.bat build first."
    exit 1
}

$env:NEUROSHELL_HOME = $Root
$env:NEUROSHELL_START_CWD = $StartDir
Start-Process -FilePath $TargetExe -WorkingDirectory $StartDir
