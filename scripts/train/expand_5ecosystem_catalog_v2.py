# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Expand NeuroShell's Standard action catalog from 134 to 300+ actions across all 5 ecosystems.

Ecosystems covered:
  1. Windows PowerShell 5.1 / 7
  2. Windows CMD (cmd.exe + System32 CLI tools)
  3. Linux Terminal (GNU Coreutils, POSIX, systemd, iproute2, DevOps)
  4. macOS Terminal (Zsh, BSD flags, Apple CLI utilities)
  5. Git + GitHub CLI (gh) + Developer Toolchains

Validates slot parity, ALLOWED_SLOTS, cross-OS syntax via ``validate_generated_command``,
Windows PowerShell 5.1 AST parsing, template uniqueness, and SafetyChecker rules before saving.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import Config  # noqa: E402
from intelligence.local_slm import validate_generated_command  # noqa: E402
from intelligence.safety import RiskLevel, SafetyChecker  # noqa: E402

CATALOG_PATH = Path(__file__).with_name("action_catalog.json")
RECIPES_PATH = ROOT / "models" / "native_ai" / "canonical_recipes.json"

ALLOWED_SLOTS = frozenset({
    "url", "subnet", "ip", "domain", "port", "branch", "ext", "dir", "out",
    "file", "container", "host", "user", "ns", "deploy", "pod", "svc",
    "service", "msg", "count", "hash", "name", "password", "repo", "size",
    "pkg", "pattern",
})


def _a(
    action_id: str,
    category: str,
    canonical_nl: str,
    default_cmd: str,
    powershell_cmd: str,
    cmd_exe: str,
    macos_cmd: str,
    explanation: str,
    nl_templates: list[str],
    *,
    parameters: dict[str, list[str]] | None = None,
    hard_negatives: list[str] | None = None,
    is_destructive: bool = False,
) -> dict:
    return {
        "action_id": action_id,
        "category": category,
        "canonical_nl": canonical_nl,
        "default_cmd": default_cmd,
        "powershell_cmd": powershell_cmd,
        "cmd_exe": cmd_exe,
        "macos_cmd": macos_cmd,
        "is_destructive": is_destructive,
        "explanation": explanation,
        "parameters": parameters or {},
        "nl_templates": nl_templates,
        "hard_negatives": hard_negatives or [],
    }


V2_ACTIONS: list[dict] = [
    # ══════════════════════════════════════════════════════════════════════════
    # SYSTEM & HARDWARE (+26)
    # ══════════════════════════════════════════════════════════════════════════
    _a(
        "sys_list_block_disks", "SYSTEM",
        "list physical disks and storage partitions",
        "lsblk -o NAME,SIZE,TYPE,MOUNTPOINT",
        "Get-Disk | Select-Object Number, FriendlyName, @{N='Size(GB)';E={[math]::Round($_.Size/1GB,2)}}, OperationalStatus | Format-Table -AutoSize",
        "wmic diskdrive get Index,Model,Size,MediaType",
        "diskutil list",
        "Lists physical storage drives and partition tables.",
        [
            "list physical disks and storage partitions",
            "show attached hard drives and ssds",
            "display disk partition layout",
        ],
    ),
    _a(
        "sys_bios_motherboard_info", "SYSTEM",
        "show bios firmware version and motherboard manufacturer",
        "cat /sys/class/dmi/id/board_vendor /sys/class/dmi/id/board_name /sys/class/dmi/id/bios_version 2>/dev/null",
        "Get-CimInstance Win32_BIOS | Select-Object Manufacturer, SMBIOSBIOSVersion, ReleaseDate | Format-Table -AutoSize",
        "wmic bios get Manufacturer,SMBIOSBIOSVersion,ReleaseDate",
        "system_profiler SPHardwareDataType",
        "Displays system firmware, BIOS version, and hardware model.",
        [
            "show bios firmware version and motherboard manufacturer",
            "check computer model and bios version",
            "display hardware serial and bios info",
        ],
    ),
    _a(
        "sys_ram_modules_hardware", "SYSTEM",
        "show installed ram memory stick capacity and speed",
        "sudo dmidecode -t memory 2>/dev/null | grep -E 'Size:|Speed:' || cat /proc/meminfo | head -n 5",
        "Get-CimInstance Win32_PhysicalMemory | Select-Object Manufacturer, @{N='Capacity(GB)';E={[math]::Round($_.Capacity/1GB,2)}}, Speed | Format-Table -AutoSize",
        "wmic memorychip get Manufacturer,Capacity,Speed",
        "system_profiler SPMemoryDataType",
        "Lists physical RAM DIMM modules, capacities, and clock speeds.",
        [
            "show installed ram memory stick capacity and speed",
            "check ram slots and memory frequency",
            "inspect physical memory dimm modules",
        ],
    ),
    _a(
        "sys_last_boot_time", "SYSTEM",
        "show last system boot timestamp and reboot history",
        "who -b && last reboot -n 5",
        "(Get-CimInstance Win32_OperatingSystem).LastBootUpTime",
        "systeminfo | findstr /B /C:\"System Boot Time\"",
        "who -b && last reboot | head -n 5",
        "Displays when the operating system was last booted.",
        [
            "show last system boot timestamp and reboot history",
            "when was this computer last restarted",
            "check last boot time of machine",
        ],
    ),
    _a(
        "sys_usb_devices_list", "SYSTEM",
        "list connected usb devices and peripherals",
        "lsusb",
        "Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -match '^USB' } | Select-Object FriendlyName, Status | Format-Table -AutoSize",
        "wmic path Win32_USBControllerDevice get Dependent",
        "system_profiler SPUSBDataType",
        "Lists currently attached USB peripherals and hubs.",
        [
            "list connected usb devices and peripherals",
            "show plugged in usb devices",
            "check usb controllers and attached hardware",
        ],
    ),
    _a(
        "sys_pci_devices_list", "SYSTEM",
        "list pci hardware buses and expansion controllers",
        "lspci",
        "Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -match '^PCI' } | Select-Object Class, FriendlyName, Status | Format-Table -AutoSize",
        "wmic path Win32_PnPEntity where \"PNPDeviceID like 'PCI%'\" get Name,Status",
        "ioreg -l | grep -i pci | head -n 40",
        "Lists internal PCI hardware controllers and adapters.",
        [
            "list pci hardware buses and expansion controllers",
            "show pci devices on system",
            "inspect hardware pci peripherals",
        ],
    ),
    _a(
        "sys_audio_devices_list", "SYSTEM",
        "list audio output and microphone devices",
        "aplay -l 2>/dev/null || pactl list short sinks",
        "Get-CimInstance Win32_SoundDevice | Select-Object Name, Manufacturer, Status | Format-Table -AutoSize",
        "wmic sounddev get Name,Manufacturer,Status",
        "system_profiler SPAudioDataType",
        "Lists installed audio playback and capture hardware devices.",
        [
            "list audio output and microphone devices",
            "show sound cards and speakers",
            "check installed audio hardware",
        ],
    ),
    _a(
        "sys_display_resolution", "SYSTEM",
        "show connected monitor screens and display resolution",
        "xrandr --current 2>/dev/null | grep -E 'connected|\\*'",
        "Get-CimInstance Win32_VideoController | Select-Object Name, CurrentHorizontalResolution, CurrentVerticalResolution, CurrentRefreshRate | Format-Table -AutoSize",
        "wmic path Win32_VideoController get Name,CurrentHorizontalResolution,CurrentVerticalResolution",
        "system_profiler SPDisplaysDataType | grep -E 'Resolution:|Display Type:'",
        "Shows attached display monitors, resolution, and refresh rate.",
        [
            "show connected monitor screens and display resolution",
            "check screen resolution and monitor refresh rate",
            "display connected monitor details",
        ],
    ),
    _a(
        "sys_power_plan_settings", "SYSTEM",
        "show active system power plan and sleep settings",
        "cat /sys/power/state && powerprofilesctl list 2>/dev/null || true",
        "powercfg /list",
        "powercfg /list",
        "pmset -g",
        "Displays current OS power scheme and sleep configuration.",
        [
            "show active system power plan and sleep settings",
            "check power mode and sleep timeout settings",
            "list power schemes configured on computer",
        ],
    ),
    _a(
        "sys_scheduled_tasks_list", "SYSTEM",
        "list enabled scheduled background tasks and cron jobs",
        "crontab -l 2>/dev/null; ls -la /etc/cron* 2>/dev/null",
        "Get-ScheduledTask | Where-Object { $_.State -ne 'Disabled' } | Select-Object TaskName, TaskPath, State -First 30 | Format-Table -AutoSize",
        "schtasks /query /fo TABLE",
        "launchctl list | head -n 40",
        "Lists active scheduled tasks or cron automation jobs.",
        [
            "list enabled scheduled background tasks and cron jobs",
            "show windows task scheduler jobs or cron entries",
            "inspect configured periodic tasks",
        ],
    ),
    _a(
        "sys_startup_programs_list", "SYSTEM",
        "list startup programs configured to launch at login",
        "ls -la ~/.config/autostart /etc/xdg/autostart 2>/dev/null",
        "Get-CimInstance Win32_StartupCommand | Select-Object Name, Command, Location | Format-Table -AutoSize",
        "wmic startup get Caption,Command,Location",
        "osascript -e 'tell application \"System Events\" to get the name of every login item'",
        "Lists applications registered to auto-start on user login.",
        [
            "list startup programs configured to launch at login",
            "show auto start applications on boot",
            "check what apps run on startup",
        ],
    ),
    _a(
        "sys_installed_apps_list", "SYSTEM",
        "list installed desktop applications and packages",
        "dpkg-query -W -f='${Package}\\t${Version}\\n' 2>/dev/null | head -n 40 || rpm -qa | head -n 40",
        "winget list | Select-Object -First 40",
        "winget list",
        "ls -1 /Applications && brew list --formula | head -n 30",
        "Lists software packages and applications installed on this computer.",
        [
            "list installed desktop applications and packages",
            "show software installed via winget or brew",
            "display installed programs on system",
        ],
    ),
    _a(
        "sys_firewall_status_readonly", "SYSTEM",
        "check system firewall enabled status across profiles",
        "sudo ufw status 2>/dev/null || firewall-cmd --state 2>/dev/null || iptables -L -n | head -n 20",
        "Get-NetFirewallProfile | Select-Object Name, Enabled, DefaultInboundAction | Format-Table -AutoSize",
        "netsh advfirewall show allprofiles state",
        "/usr/libexec/ApplicationFirewall/socketfilterfw --getglobalstate",
        "Displays current OS firewall status without modifying rules.",
        [
            "check system firewall enabled status across profiles",
            "is firewall turned on",
            "show firewall profile state",
        ],
    ),
    _a(
        "sys_security_protection_status", "SYSTEM",
        "check defender antivirus or gatekeeper security protection status",
        "systemctl status apparmor 2>/dev/null || sestatus 2>/dev/null || echo 'Check distro LSM status'",
        "Get-MpComputerStatus | Select-Object AntivirusEnabled, RealTimeProtectionEnabled, AntivirusSignatureLastUpdated | Format-List",
        "sc query WinDefend",
        "csrutil status && spctl --status",
        "Inspects real-time endpoint protection and SIP security status.",
        [
            "check defender antivirus or gatekeeper security protection status",
            "show windows defender protection status",
            "is antivirus and sip enabled",
        ],
    ),
    _a(
        "sys_loaded_drivers_modules", "SYSTEM",
        "list loaded kernel modules and system drivers",
        "lsmod | head -n 35",
        "Get-CimInstance Win32_SystemDriver | Where-Object { $_.State -eq 'Running' } | Select-Object Name, DisplayName, StartMode -First 35 | Format-Table -AutoSize",
        "driverquery /fo TABLE",
        "kextstat | head -n 35",
        "Lists active kernel drivers and loaded modules.",
        [
            "list loaded kernel modules and system drivers",
            "show running device drivers",
            "inspect active kernel extensions",
        ],
    ),
    _a(
        "sys_logged_in_sessions", "SYSTEM",
        "show currently logged in users and active terminal sessions",
        "who -a && w",
        "quser 2>$null; Get-CimInstance Win32_LogonSession | Select-Object LogonId, LogonType, StartTime -First 20 | Format-Table -AutoSize",
        "query user",
        "who && w",
        "Shows active interactive user login sessions and TTYs.",
        [
            "show currently logged in users and active terminal sessions",
            "list active user login sessions",
            "who is currently signed into this computer",
        ],
    ),
    _a(
        "sys_user_groups_privileges", "SYSTEM",
        "show current user security groups and privileges",
        "id && groups",
        "whoami /groups",
        "whoami /groups",
        "id && groups",
        "Displays group memberships and privilege tokens for current user.",
        [
            "show current user security groups and privileges",
            "check user groups and admin rights",
            "list security groups for my account",
        ],
    ),
    _a(
        "sys_locale_encoding_info", "SYSTEM",
        "show active system language locale and console encoding",
        "locale",
        "Get-WinSystemLocale; [Console]::OutputEncoding.EncodingName",
        "chcp && reg query \"HKCU\\Control Panel\\International\" /v LocaleName",
        "locale",
        "Displays active system locale and character encoding.",
        [
            "show active system language locale and console encoding",
            "check terminal utf8 codepage and locale",
            "display current locale configuration",
        ],
    ),
    _a(
        "sys_mounted_filesystems", "SYSTEM",
        "list all mounted filesystems volumes and mount paths",
        "mount | column -t | head -n 35",
        "Get-Volume | Select-Object DriveLetter, FriendlyName, FileSystemType, HealthStatus, @{N='Free(GB)';E={[math]::Round($_.SizeRemaining/1GB,2)}} | Format-Table -AutoSize",
        "mountvol",
        "mount | head -n 35",
        "Lists mounted storage volumes, drive letters, and filesystem types.",
        [
            "list all mounted filesystems volumes and mount paths",
            "show mounted drives and filesystems",
            "display attached volume mount points",
        ],
    ),
    _a(
        "sys_clipboard_paste", "SYSTEM",
        "print current text contents from system clipboard",
        "xclip -o -selection clipboard 2>/dev/null || xsel -ob",
        "Get-Clipboard",
        "powershell -NoProfile -Command \"Get-Clipboard\"",
        "pbpaste",
        "Outputs current plain text stored in the OS clipboard.",
        [
            "print current text contents from system clipboard",
            "show what is inside clipboard",
            "paste clipboard text into terminal",
        ],
    ),
    _a(
        "sys_open_cwd_gui", "SYSTEM",
        "open current directory in graphical file explorer window",
        "xdg-open .",
        "Invoke-Item .",
        "explorer .",
        "open .",
        "Opens the current folder in the desktop file manager.",
        [
            "open current directory in graphical file explorer window",
            "launch file explorer or finder here",
            "open current folder in gui",
        ],
    ),
    _a(
        "sys_system_overview_specs", "SYSTEM",
        "show full computer system specifications summary",
        "hostnamectl 2>/dev/null; lscpu | grep -E 'Model name|CPU\\(s\\)'; free -h",
        "Get-ComputerInfo | Select-Object CsManufacturer, CsModel, OsName, OsVersion, CsNumberOfLogicalProcessors | Format-List",
        "systeminfo",
        "system_profiler SPHardwareDataType SPSoftwareDataType",
        "Prints complete OS build, hardware model, and system overview.",
        [
            "show full computer system specifications summary",
            "display full hardware and os specs",
            "print detailed computer systeminfo summary",
        ],
    ),
    _a(
        "sys_swap_pagefile_usage", "SYSTEM",
        "show virtual memory swap or pagefile allocation usage",
        "swapon --show && free -h",
        "Get-CimInstance Win32_PageFileUsage | Select-Object Name, AllocatedBaseSize, CurrentUsage, PeakUsage | Format-Table -AutoSize",
        "wmic pagefile list /format:list",
        "sysctl vm.swapusage",
        "Displays configured swap / virtual memory pagefile usage.",
        [
            "show virtual memory swap or pagefile allocation usage",
            "check swap memory and pagefile size",
            "inspect virtual memory usage",
        ],
    ),
    _a(
        "sys_os_updates_pending", "SYSTEM",
        "check available operating system software updates",
        "sudo apt update -qq && apt list --upgradable 2>/dev/null || checkupdates 2>/dev/null",
        "Get-WindowsUpdateLog -ErrorAction SilentlyContinue; winget upgrade",
        "winget upgrade",
        "softwareupdate -l",
        "Checks OS update channels for pending system or package updates.",
        [
            "check available operating system software updates",
            "are there pending os updates",
            "list pending system software updates",
        ],
    ),
    _a(
        "sys_brew_services_or_units", "SYSTEM",
        "list failed systemd service units across host",
        "systemctl --failed --no-pager",
        "Get-Service | Where-Object { $_.StartType -eq 'Automatic' -and $_.Status -ne 'Running' } | Select-Object Name, DisplayName, Status | Format-Table -AutoSize",
        "sc query state= inactive | findstr SERVICE_NAME",
        "brew services list",
        "Lists failed background services or managed service statuses.",
        [
            "list failed systemd service units across host",
            "check auto start services that are stopped",
            "show failed or stopped background services",
        ],
    ),
    _a(
        "sys_thermal_sensors_check", "SYSTEM",
        "show system cpu and motherboard temperature sensors",
        "sensors 2>/dev/null || cat /sys/class/thermal/thermal_zone*/temp",
        "Get-CimInstance MSAcpi_ThermalZoneTemperature -Namespace root/wmi -ErrorAction SilentlyContinue | Select-Object InstanceName, @{N='Temp(C)';E={[math]::Round(($_.CurrentTemperature-2732)/10,1)}} | Format-Table -AutoSize",
        "wmic /namespace:\\\\root\\wmi PATH MSAcpi_ThermalZoneTemperature get CurrentTemperature",
        "pmset -g thermlog",
        "Reads available thermal zone and CPU temperature telemetry.",
        [
            "show system cpu and motherboard temperature sensors",
            "check laptop cpu temperature",
            "read thermal sensors in terminal",
        ],
    ),

    # ══════════════════════════════════════════════════════════════════════════
    # FILESYSTEM & ARCHIVES & STRUCTURED DATA (+30)
    # ══════════════════════════════════════════════════════════════════════════
    _a(
        "fs_head_first_20_lines", "FILESYSTEM",
        "show first 20 lines of file {file}",
        "head -n 20 -- {file}",
        "Get-Content -LiteralPath {file} -TotalCount 20",
        "powershell -NoProfile -Command \"Get-Content -LiteralPath '{file}' -TotalCount 20\"",
        "head -n 20 -- {file}",
        "Prints the opening 20 lines of a text file.",
        [
            "show first 20 lines of file {file}",
            "read top 20 lines of {file}",
            "preview beginning of file {file}",
        ],
        parameters={"file": ["README.md", "app.log", "main.py"]},
    ),
    _a(
        "fs_count_lines_in_file", "FILESYSTEM",
        "count total lines inside single file {file}",
        "wc -l -- {file}",
        "(Get-Content -LiteralPath {file} | Measure-Object -Line).Lines",
        "find /c /v \"\" {file}",
        "wc -l -- {file}",
        "Counts the total line count inside a specified file.",
        [
            "count total lines inside single file {file}",
            "how many lines are in file {file}",
            "check line count of {file}",
        ],
        parameters={"file": ["app.py", "README.md", "server.log"]},
    ),
    _a(
        "fs_count_words_in_file", "FILESYSTEM",
        "count words and characters inside file {file}",
        "wc -wc -- {file}",
        "Get-Content -LiteralPath {file} | Measure-Object -Word -Character",
        "powershell -NoProfile -Command \"Get-Content -LiteralPath '{file}' | Measure-Object -Word -Character\"",
        "wc -wc -- {file}",
        "Counts total words and characters in the target file.",
        [
            "count words and characters inside file {file}",
            "how many words are in {file}",
            "get word count for file {file}",
        ],
        parameters={"file": ["README.md", "notes.txt", "report.md"]},
    ),
    _a(
        "fs_list_hidden_dotfiles", "FILESYSTEM",
        "list all files including hidden dotfiles in current directory",
        "ls -la",
        "Get-ChildItem -Force | Select-Object Mode, Length, LastWriteTime, Name | Format-Table -AutoSize",
        "dir /a",
        "ls -la",
        "Lists every item including hidden dotfiles and metadata.",
        [
            "list all files including hidden dotfiles in current directory",
            "show hidden files and folders here",
            "display directory listing with hidden entries",
        ],
    ),
    _a(
        "fs_list_subdirs_only", "FILESYSTEM",
        "list only immediate subdirectories in current folder",
        "ls -d */",
        "Get-ChildItem -Directory | Select-Object Name, LastWriteTime | Format-Table -AutoSize",
        "dir /ad /b",
        "ls -d */",
        "Lists immediate child folders without listing regular files.",
        [
            "list only immediate subdirectories in current folder",
            "show folders only in current directory",
            "list child directories here",
        ],
    ),
    _a(
        "fs_list_newest_files", "FILESYSTEM",
        "list top 15 most recently modified files in current directory",
        "ls -lt | head -n 16",
        "Get-ChildItem -File | Sort-Object LastWriteTime -Descending | Select-Object -First 15 Name, Length, LastWriteTime | Format-Table -AutoSize",
        "dir /a-d /o-d",
        "ls -lt | head -n 16",
        "Lists the 15 most recently modified files newest first.",
        [
            "list top 15 most recently modified files in current directory",
            "show newest files sorted by modified time",
            "display latest changed files here",
        ],
    ),
    _a(
        "fs_list_largest_15_files", "FILESYSTEM",
        "list top 15 largest files recursively in current directory",
        "find . -type f -exec du -h {} + 2>/dev/null | sort -hr | head -n 15",
        "Get-ChildItem -Recurse -File -ErrorAction SilentlyContinue | Sort-Object Length -Descending | Select-Object -First 15 Name, @{N='Size(MB)';E={[math]::Round($_.Length/1MB,2)}}, DirectoryName | Format-Table -AutoSize",
        "powershell -NoProfile -Command \"Get-ChildItem -Recurse -File -ErrorAction SilentlyContinue | Sort-Object Length -Descending | Select-Object -First 15 Name, Length\"",
        "find . -type f -exec du -h {} + 2>/dev/null | sort -hr | head -n 15",
        "Finds the 15 biggest files under the current directory.",
        [
            "list top 15 largest files recursively in current directory",
            "what are the 15 biggest files here",
            "show top 15 heaviest files in this folder",
        ],
    ),
    _a(
        "fs_file_metadata_stat", "FILESYSTEM",
        "show detailed metadata size timestamps and permissions of file {file}",
        "stat -- {file}",
        "Get-Item -LiteralPath {file} | Select-Object FullName, Length, CreationTime, LastWriteTime, Attributes | Format-List",
        "for %i in ({file}) do @echo Size=%~zi Date=%~ti Attr=%~ai Path=%~fi",
        "stat -- {file}",
        "Displays byte size, timestamps, and attributes for a file.",
        [
            "show detailed metadata size timestamps and permissions of file {file}",
            "inspect stat details for file {file}",
            "check creation and modified date of {file}",
        ],
        parameters={"file": ["README.md", "app.py", "archive.zip"]},
    ),
    _a(
        "fs_file_acl_permissions", "FILESYSTEM",
        "show access control permissions and owner of {file}",
        "ls -l -- {file}",
        "Get-Acl -LiteralPath {file} | Format-List Path, Owner, AccessToString",
        "icacls {file}",
        "ls -le -- {file}",
        "Displays filesystem ownership and ACL permission entries.",
        [
            "show access control permissions and owner of {file}",
            "check file acl permissions on {file}",
            "inspect who owns and can edit {file}",
        ],
        parameters={"file": ["README.md", "deploy.sh", "config.toml"]},
    ),
    _a(
        "fs_make_executable", "FILESYSTEM",
        "grant executable run permission on script {file}",
        "chmod +x -- {file}",
        "Unblock-File -LiteralPath {file}",
        "icacls {file} /grant \"%USERNAME%:RX\"",
        "chmod +x -- {file}",
        "Marks a script file as executable or unblocked locally.",
        [
            "grant executable run permission on script {file}",
            "make script {file} executable",
            "chmod plus x on {file}",
        ],
        parameters={"file": ["run.sh", "deploy.sh", "build.ps1"]},
    ),
    _a(
        "fs_list_by_extension", "FILESYSTEM",
        "find all {ext} files recursively in current directory",
        "find . -type f -iname '*.{ext}' 2>/dev/null",
        "Get-ChildItem -Recurse -Filter '*.{ext}' -File -ErrorAction SilentlyContinue | Select-Object FullName, Length | Format-Table -AutoSize",
        "dir /s /b *.{ext}",
        "find . -type f -iname '*.{ext}' 2>/dev/null",
        "Lists all files matching the requested extension recursively.",
        [
            "find all {ext} files recursively in current directory",
            "list every {ext} file under current folder",
            "search for all {ext} files here",
        ],
        parameters={"ext": ["py", "pdf", "json", "log", "md"]},
    ),
    _a(
        "fs_count_by_extension", "FILESYSTEM",
        "count number of files grouped by file extension",
        "find . -type f | sed 's/.*\\.//' | sort | uniq -c | sort -nr | head -n 20",
        "Get-ChildItem -Recurse -File -ErrorAction SilentlyContinue | Group-Object Extension | Sort-Object Count -Descending | Select-Object -First 20 Name, Count | Format-Table -AutoSize",
        "powershell -NoProfile -Command \"Get-ChildItem -Recurse -File -ErrorAction SilentlyContinue | Group-Object Extension | Sort-Object Count -Descending | Select-Object -First 20 Name, Count\"",
        "find . -type f | sed 's/.*\\.//' | sort | uniq -c | sort -nr | head -n 20",
        "Aggregates and ranks file counts grouped by filename extension.",
        [
            "count number of files grouped by file extension",
            "show file breakdown by extension in project",
            "how many files of each file type exist here",
        ],
    ),
    _a(
        "fs_list_zip_contents", "FILESYSTEM",
        "list files inside zip archive {file} without extracting",
        "unzip -l -- {file}",
        "tar -tf {file}",
        "tar -tf {file}",
        "unzip -l -- {file}",
        "Previews archive members inside a .zip file without unpacking.",
        [
            "list files inside zip archive {file} without extracting",
            "peek contents of zip file {file}",
            "what files are inside {file}",
        ],
        parameters={"file": ["release.zip", "archive.zip", "bundle.zip"]},
    ),
    _a(
        "fs_list_targz_contents", "FILESYSTEM",
        "list files inside tar archive {file} without extracting",
        "tar -tzf -- {file}",
        "tar -tzf {file}",
        "tar -tzf {file}",
        "tar -tzf -- {file}",
        "Lists member paths contained inside a gzipped tar archive.",
        [
            "list files inside tar archive {file} without extracting",
            "peek contents of tar gz archive {file}",
            "inspect files inside tarball {file}",
        ],
        parameters={"file": ["backup.tar.gz", "release.tar.gz", "logs.tgz"]},
    ),
    _a(
        "fs_watch_tail_log", "FILESYSTEM",
        "watch and stream live appended lines of log file {file}",
        "tail -f -- {file}",
        "Get-Content -LiteralPath {file} -Wait -Tail 25",
        "powershell -NoProfile -Command \"Get-Content -LiteralPath '{file}' -Wait -Tail 25\"",
        "tail -f -- {file}",
        "Follows live writes to a log file in real time.",
        [
            "watch and stream live appended lines of log file {file}",
            "follow live log output of {file}",
            "tail minus f stream file {file}",
        ],
        parameters={"file": ["app.log", "server.log", "error.log"]},
    ),
    _a(
        "fs_md5_checksum_file", "FILESYSTEM",
        "compute md5 hash checksum of file {file}",
        "md5sum -- {file}",
        "(Get-FileHash -LiteralPath {file} -Algorithm MD5).Hash",
        "certutil -hashfile {file} MD5",
        "md5 -- {file}",
        "Computes the MD5 cryptographic digest of a file.",
        [
            "compute md5 hash checksum of file {file}",
            "calculate md5sum of {file}",
            "verify md5 hash for file {file}",
        ],
        parameters={"file": ["installer.exe", "archive.zip", "data.csv"]},
    ),
    _a(
        "fs_sha1_checksum_file", "FILESYSTEM",
        "compute sha1 hash checksum of file {file}",
        "sha1sum -- {file}",
        "(Get-FileHash -LiteralPath {file} -Algorithm SHA1).Hash",
        "certutil -hashfile {file} SHA1",
        "shasum -a 1 -- {file}",
        "Computes the SHA-1 digest of a file.",
        [
            "compute sha1 hash checksum of file {file}",
            "calculate sha1sum of {file}",
            "get sha1 hash for file {file}",
        ],
        parameters={"file": ["installer.exe", "archive.zip", "README.md"]},
    ),
    _a(
        "fs_find_symlinks", "FILESYSTEM",
        "find all symbolic links and junctions in current directory",
        "find . -type l -ls 2>/dev/null",
        "Get-ChildItem -Recurse -Force -ErrorAction SilentlyContinue | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint } | Select-Object FullName, Target | Format-Table -AutoSize",
        "dir /s /al",
        "find . -type l -ls 2>/dev/null",
        "Locates symbolic links and junctions with their link targets.",
        [
            "find all symbolic links and junctions in current directory",
            "list symlinks recursively here",
            "check shortcut links and symbolic links",
        ],
    ),
    _a(
        "fs_pretty_print_json", "FILESYSTEM",
        "pretty print and validate json file {file}",
        "python3 -m json.tool -- {file}",
        "Get-Content -Raw -LiteralPath {file} | ConvertFrom-Json | ConvertTo-Json -Depth 10",
        "python -m json.tool {file}",
        "python3 -m json.tool -- {file}",
        "Validates syntax and formats a JSON file cleanly.",
        [
            "pretty print and validate json file {file}",
            "format and lint json inside {file}",
            "inspect structured json file {file}",
        ],
        parameters={"file": ["package.json", "manifest.json", "config.json"]},
    ),
    _a(
        "fs_preview_csv_table", "FILESYSTEM",
        "preview first 20 rows of csv file {file} formatted as table",
        "head -n 20 -- {file} | column -s, -t",
        "Import-Csv -LiteralPath {file} | Select-Object -First 20 | Format-Table -AutoSize",
        "powershell -NoProfile -Command \"Import-Csv -LiteralPath '{file}' | Select-Object -First 20 | Format-Table -AutoSize\"",
        "head -n 20 -- {file} | column -s, -t",
        "Displays the top 20 CSV rows aligned in columns.",
        [
            "preview first 20 rows of csv file {file} formatted as table",
            "inspect top rows of csv spreadsheet {file}",
            "view table preview of {file}",
        ],
        parameters={"file": ["data.csv", "metrics.csv", "users.csv"]},
    ),
    _a(
        "fs_dir_total_size", "FILESYSTEM",
        "measure total disk size of folder {dir}",
        "du -sh -- {dir}",
        "$s=(Get-ChildItem -LiteralPath {dir} -Recurse -File -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum; \"{0:N2} MB\" -f ($s/1MB)",
        "dir /s {dir} | findstr \"File(s)\"",
        "du -sh -- {dir}",
        "Calculates total recursive size of the specified folder.",
        [
            "measure total disk size of folder {dir}",
            "how much disk space does directory {dir} take",
            "check size of folder {dir}",
        ],
        parameters={"dir": ["src", "docs", "logs", "dist"]},
    ),
    _a(
        "fs_modified_last_1h", "FILESYSTEM",
        "find files modified in the last 1 hour",
        "find . -type f -mmin -60 2>/dev/null",
        "Get-ChildItem -Recurse -File -ErrorAction SilentlyContinue | Where-Object { $_.LastWriteTime -gt (Get-Date).AddHours(-1) } | Select-Object FullName, LastWriteTime | Format-Table -AutoSize",
        "powershell -NoProfile -Command \"Get-ChildItem -Recurse -File -ErrorAction SilentlyContinue | Where-Object LastWriteTime -gt (Get-Date).AddHours(-1) | Select-Object FullName, LastWriteTime\"",
        "find . -type f -mmin -60 2>/dev/null",
        "Lists files edited within the past 60 minutes.",
        [
            "find files modified in the last 1 hour",
            "show files changed in past 60 minutes",
            "list recently edited files from the last hour",
        ],
    ),
    _a(
        "fs_modified_last_7d", "FILESYSTEM",
        "find files modified in the last 7 days",
        "find . -type f -mtime -7 2>/dev/null",
        "Get-ChildItem -Recurse -File -ErrorAction SilentlyContinue | Where-Object { $_.LastWriteTime -gt (Get-Date).AddDays(-7) } | Select-Object FullName, LastWriteTime | Format-Table -AutoSize",
        "forfiles /s /d -7 /c \"cmd /c echo @path @fdate\"",
        "find . -type f -mtime -7 2>/dev/null",
        "Lists files modified within the last 7 days.",
        [
            "find files modified in the last 7 days",
            "show files updated this past week",
            "list files changed during last 7 days",
        ],
    ),
    _a(
        "fs_search_text_in_single_file", "FILESYSTEM",
        "search for text pattern {pattern} inside file {file}",
        "grep -n -- {pattern} {file}",
        "Select-String -LiteralPath {file} -Pattern {pattern} -SimpleMatch | Select-Object LineNumber, Line | Format-Table -AutoSize",
        "findstr /n /i {pattern} {file}",
        "grep -n -- {pattern} {file}",
        "Searches a single file for lines matching the pattern.",
        [
            "search for text pattern {pattern} inside file {file}",
            "grep for {pattern} inside {file}",
            "find matching lines for {pattern} in file {file}",
        ],
        parameters={"pattern": ["ERROR", "TODO", "timeout"], "file": ["app.log", "main.py", "README.md"]},
    ),
    _a(
        "fs_compare_two_backups", "FILESYSTEM",
        "create a timestamped backup copy of file {file}",
        "cp -- {file} {file}.bak",
        "Copy-Item -LiteralPath {file} -Destination \"{file}.bak\" -Force",
        "copy /Y {file} {file}.bak",
        "cp -- {file} {file}.bak",
        "Creates a quick .bak safety backup copy alongside the file.",
        [
            "create a timestamped backup copy of file {file}",
            "make a bak backup of {file}",
            "duplicate file {file} as backup",
        ],
        parameters={"file": ["config.toml", "app.py", "notes.txt"]},
    ),
    _a(
        "fs_list_files_in_dir_recursive", "FILESYSTEM",
        "list all file paths recursively inside folder {dir}",
        "find {dir} -type f 2>/dev/null",
        "Get-ChildItem -LiteralPath {dir} -Recurse -File -ErrorAction SilentlyContinue | Select-Object -ExpandProperty FullName",
        "dir /s /b /a-d {dir}",
        "find {dir} -type f 2>/dev/null",
        "Prints full relative/absolute paths of every file inside the directory.",
        [
            "list all file paths recursively inside folder {dir}",
            "show every file path under {dir}",
            "walk directory tree {dir} and list files",
        ],
        parameters={"dir": ["src", "tests", "docs"]},
    ),
    _a(
        "fs_search_case_insensitive_ext", "FILESYSTEM",
        "search text {pattern} inside {ext} files recursively",
        "grep -rn --include='*.{ext}' -- {pattern} .",
        "Get-ChildItem -Recurse -Filter '*.{ext}' -File -ErrorAction SilentlyContinue | Select-String -SimpleMatch {pattern} | Select-Object Path, LineNumber, Line | Format-Table -AutoSize",
        "findstr /s /n /i {pattern} *.{ext}",
        "grep -rn --include='*.{ext}' -- {pattern} .",
        "Searches text pattern scoped specifically to files of one extension.",
        [
            "search text {pattern} inside {ext} files recursively",
            "grep {pattern} across {ext} source files",
            "find {pattern} inside all {ext} files",
        ],
        parameters={"pattern": ["TODO", "import", "SELECT"], "ext": ["py", "ts", "sql"]},
    ),
    _a(
        "fs_check_file_encoding", "FILESYSTEM",
        "inspect file type and character encoding of {file}",
        "file -i -- {file}",
        "python -c \"p=open('{file}','rb').read(4096); print('UTF-8-BOM' if p.startswith(b'\\xef\\xbb\\xbf') else 'UTF-8' if not b'\\x00' in p else 'Binary', len(p), 'bytes')\"",
        "python -c \"p=open('{file}','rb').read(4096); print('Text' if b'\\x00' not in p else 'Binary', len(p))\"",
        "file -I -- {file}",
        "Detects MIME type, binary vs text classification, and encoding.",
        [
            "inspect file type and character encoding of {file}",
            "check whether {file} is utf8 or binary",
            "detect file encoding and mime type of {file}",
        ],
        parameters={"file": ["README.md", "data.csv", "main.py"]},
    ),
    _a(
        "fs_open_ports_and_pid_table", "FILESYSTEM",
        "count non empty non comment lines in file {file}",
        "grep -cve '^\\s*$' -e '^\\s*#' -- {file}",
        "(Get-Content -LiteralPath {file} | Where-Object { $_.Trim() -and -not $_.Trim().StartsWith('#') } | Measure-Object).Count",
        "findstr /v /r \"^$\" {file} | find /c /v \"\"",
        "grep -cve '^\\s*$' -e '^\\s*#' -- {file}",
        "Counts effective code or config lines excluding blank lines.",
        [
            "count non empty non comment lines in file {file}",
            "how many non blank lines are in {file}",
            "count effective lines of code in {file}",
        ],
        parameters={"file": ["app.py", "main.py", "config.py"]},
    ),
    _a(
        "fs_find_files_smaller_than_1mb", "FILESYSTEM",
        "list files in current folder sorted by ascending size",
        "ls -lhSr | head -n 25",
        "Get-ChildItem -File | Sort-Object Length | Select-Object -First 25 Name, Length | Format-Table -AutoSize",
        "dir /a-d /os",
        "ls -lhSr | head -n 25",
        "Lists smallest files first in the current working directory.",
        [
            "list files in current folder sorted by ascending size",
            "show smallest files first here",
            "sort files in folder smallest to largest",
        ],
    ),

    # ══════════════════════════════════════════════════════════════════════════
    # NETWORKING & SSH & HTTP & DNS (+22)
    # ══════════════════════════════════════════════════════════════════════════
    _a(
        "net_adapters_mac_addresses", "NETWORK",
        "list network interface adapters and mac hardware addresses",
        "ip -brief link show",
        "Get-NetAdapter | Select-Object Name, InterfaceDescription, Status, MacAddress, LinkSpeed | Format-Table -AutoSize",
        "getmac /v /fo TABLE",
        "networksetup -listallhardwareports",
        "Shows network NICs, link status, speed, and MAC addresses.",
        [
            "list network interface adapters and mac hardware addresses",
            "show mac address of my network cards",
            "display ethernet and wifi adapter hardware info",
        ],
    ),
    _a(
        "net_dns_servers_configured", "NETWORK",
        "show configured dns server addresses on network adapters",
        "resolvectl status 2>/dev/null || cat /etc/resolv.conf",
        "Get-DnsClientServerAddress -AddressFamily IPv4 | Where-Object { $_.ServerAddresses } | Select-Object InterfaceAlias, ServerAddresses | Format-Table -AutoSize",
        "netsh interface ip show dns",
        "scutil --dns | grep 'nameserver\\['",
        "Displays active IPv4 DNS resolver servers configured on this host.",
        [
            "show configured dns server addresses on network adapters",
            "what dns servers am i using",
            "check current dns resolver ips",
        ],
    ),
    _a(
        "net_reverse_dns_ip", "NETWORK",
        "perform reverse dns hostname lookup for ip address {ip}",
        "dig -x {ip} +short",
        "[System.Net.Dns]::GetHostEntry({ip}).HostName",
        "nslookup {ip}",
        "dig -x {ip} +short",
        "Resolves an IP address back to its PTR domain hostname.",
        [
            "perform reverse dns hostname lookup for ip address {ip}",
            "reverse dns lookup for {ip}",
            "find hostname for ip {ip}",
        ],
        parameters={"ip": ["8.8.8.8", "1.1.1.1"]},
    ),
    _a(
        "net_dns_mx_records", "NETWORK",
        "query dns mx mail server records for domain {domain}",
        "dig +short MX {domain}",
        "Resolve-DnsName -Name {domain} -Type MX | Format-Table -AutoSize",
        "nslookup -type=mx {domain}",
        "dig +short MX {domain}",
        "Fetches DNS MX mail exchanger records for the domain.",
        [
            "query dns mx mail server records for domain {domain}",
            "check mx records of {domain}",
            "lookup mail servers for {domain}",
        ],
        parameters={"domain": ["github.com", "google.com"]},
    ),
    _a(
        "net_dns_txt_records", "NETWORK",
        "query dns txt records for domain {domain}",
        "dig +short TXT {domain}",
        "Resolve-DnsName -Name {domain} -Type TXT | Format-Table -AutoSize",
        "nslookup -type=txt {domain}",
        "dig +short TXT {domain}",
        "Queries DNS TXT verification/SPF records for a domain.",
        [
            "query dns txt records for domain {domain}",
            "check txt spf records for {domain}",
            "lookup dns txt entry of {domain}",
        ],
        parameters={"domain": ["github.com", "example.com"]},
    ),
    _a(
        "net_tls_cert_expiry", "NETWORK",
        "inspect tls ssl certificate issuer and expiration date for {domain}",
        "echo | openssl s_client -servername {domain} -connect {domain}:443 2>/dev/null | openssl x509 -noout -issuer -dates",
        "\"\" | openssl s_client -servername {domain} -connect {domain}:443 2>$null | openssl x509 -noout -issuer -dates",
        "curl.exe -vI https://{domain} 2>&1 | findstr /i \"subject issuer expire\"",
        "echo | openssl s_client -servername {domain} -connect {domain}:443 2>/dev/null | openssl x509 -noout -issuer -dates",
        "Inspects remote HTTPS TLS certificate dates and issuer.",
        [
            "inspect tls ssl certificate issuer and expiration date for {domain}",
            "check ssl certificate expiry for {domain}",
            "verify https cert validity on {domain}",
        ],
        parameters={"domain": ["github.com", "example.com"]},
    ),
    _a(
        "net_download_url_file", "NETWORK",
        "download remote file from url {url} into local file {out}",
        "curl -fsSL -o {out} {url}",
        "Invoke-WebRequest -Uri {url} -OutFile {out}",
        "curl.exe -fsSL -o {out} {url}",
        "curl -fsSL -o {out} {url}",
        "Downloads content from a URL directly into a local file.",
        [
            "download remote file from url {url} into local file {out}",
            "save download from {url} as {out}",
            "fetch file from {url} into {out}",
        ],
        parameters={"url": ["https://example.com/data.json"], "out": ["data.json"]},
    ),
    _a(
        "net_http_get_body", "NETWORK",
        "send http get request to {url} and print response body",
        "curl -fsSL {url}",
        "(Invoke-WebRequest -Uri {url}).Content",
        "curl.exe -fsSL {url}",
        "curl -fsSL {url}",
        "Executes an HTTP GET request and prints the returned response.",
        [
            "send http get request to {url} and print response body",
            "curl get url {url}",
            "fetch http response content from {url}",
        ],
        parameters={"url": ["https://httpbin.org/get", "https://api.github.com/zen"]},
    ),
    _a(
        "net_http_latency_timing", "NETWORK",
        "measure http dns connect and total response timing to {url}",
        "curl -s -o /dev/null -D - {url} | head -n 10",
        "Measure-Command { Invoke-WebRequest -Uri {url} -Method Head | Out-Null } | Select-Object TotalMilliseconds",
        "powershell -NoProfile -Command \"(Measure-Command { Invoke-WebRequest -Uri '{url}' -Method Head }).TotalMilliseconds\"",
        "curl -s -o /dev/null -D - {url} | head -n 10",
        "Benchmarks HTTP request handshake and total response latency.",
        [
            "measure http dns connect and total response timing to {url}",
            "check website response latency for {url}",
            "benchmark curl timing to {url}",
        ],
        parameters={"url": ["https://github.com", "https://example.com"]},
    ),
    _a(
        "net_listening_udp_ports", "NETWORK",
        "list all open listening udp network sockets",
        "ss -ulnp",
        "Get-NetUDPEndpoint | Select-Object LocalAddress, LocalPort, OwningProcess | Format-Table -AutoSize",
        "netstat -ano -p UDP",
        "lsof -nP -iUDP",
        "Displays local UDP sockets and their owning process IDs.",
        [
            "list all open listening udp network sockets",
            "show active udp ports on this host",
            "check open udp endpoints",
        ],
    ),
    _a(
        "net_wifi_scan_nearby", "NETWORK",
        "scan and list nearby available wifi access points",
        "nmcli device wifi list --rescan yes",
        "netsh wlan show networks mode=bssid",
        "netsh wlan show networks mode=bssid",
        "system_profiler SPAirPortDataType | grep -A 30 'Other Local Wi-Fi Networks:'",
        "Scans nearby wireless networks, BSSIDs, and channels.",
        [
            "scan and list nearby available wifi access points",
            "show nearby wifi ssids in range",
            "find available wireless networks around me",
        ],
    ),
    _a(
        "net_interface_traffic_stats", "NETWORK",
        "show network interface bytes sent received and packet errors",
        "ip -s link show",
        "Get-NetAdapterStatistics | Select-Object Name, ReceivedBytes, SentBytes, ReceivedDiscards, OutboundDiscards | Format-Table -AutoSize",
        "netstat -e",
        "netstat -ib | head -n 20",
        "Displays interface packet counters, traffic totals, and errors.",
        [
            "show network interface bytes sent received and packet errors",
            "check network bandwidth counters and packet drops",
            "display ethernet wifi byte statistics",
        ],
    ),
    _a(
        "net_view_hosts_file", "NETWORK",
        "display local system hosts file dns overrides",
        "cat /etc/hosts",
        "Get-Content -LiteralPath \"$env:SystemRoot\\System32\\drivers\\etc\\hosts\"",
        "type %SystemRoot%\\System32\\drivers\\etc\\hosts",
        "cat /etc/hosts",
        "Prints static hostname-to-IP mappings in the system hosts file.",
        [
            "display local system hosts file dns overrides",
            "read etc hosts file mappings",
            "check local static hosts entries",
        ],
    ),
    _a(
        "net_proxy_env_check", "NETWORK",
        "show http https proxy configuration variables",
        "env | grep -i proxy || true",
        "Get-ChildItem Env:*PROXY*; netsh winhttp show proxy",
        "netsh winhttp show proxy && set HTTP_PROXY 2>nul && set HTTPS_PROXY 2>nul",
        "env | grep -i proxy; scutil --proxy",
        "Displays system and shell HTTP/HTTPS proxy settings.",
        [
            "show http https proxy configuration variables",
            "check if http proxy is set",
            "inspect winhttp and shell proxy settings",
        ],
    ),
    _a(
        "net_ssh_public_keys_list", "NETWORK",
        "list ssh public key files in user ssh folder",
        "ls -la ~/.ssh/*.pub 2>/dev/null",
        "Get-ChildItem -Path \"$HOME\\.ssh\\*.pub\" -ErrorAction SilentlyContinue | Select-Object Name, Length, LastWriteTime | Format-Table -AutoSize",
        "dir \"%USERPROFILE%\\.ssh\\*.pub\"",
        "ls -la ~/.ssh/*.pub 2>/dev/null",
        "Lists SSH public keys present in ~/.ssh.",
        [
            "list ssh public key files in user ssh folder",
            "show my local ssh public keys",
            "check what ssh keys exist on this pc",
        ],
    ),
    _a(
        "net_ssh_config_view", "NETWORK",
        "display configured ssh client host aliases from ssh config",
        "cat ~/.ssh/config 2>/dev/null || echo 'No ~/.ssh/config found'",
        "Get-Content -LiteralPath \"$HOME\\.ssh\\config\" -ErrorAction SilentlyContinue",
        "type \"%USERPROFILE%\\.ssh\\config\"",
        "cat ~/.ssh/config 2>/dev/null || echo 'No ~/.ssh/config found'",
        "Displays host definitions stored in ~/.ssh/config.",
        [
            "display configured ssh client host aliases from ssh config",
            "show my ssh config file",
            "list saved ssh host shortcuts",
        ],
    ),
    _a(
        "net_test_https_443_domain", "NETWORK",
        "test tcp port 443 https reachability to domain {domain}",
        "nc -zv -w 3 {domain} 443",
        "Test-NetConnection -ComputerName {domain} -Port 443 | Select-Object ComputerName, RemoteAddress, TcpTestSucceeded | Format-Table -AutoSize",
        "powershell -NoProfile -Command \"Test-NetConnection -ComputerName '{domain}' -Port 443\"",
        "nc -zv -G 3 {domain} 443",
        "Checks TCP port 443 reachability to a domain.",
        [
            "test tcp port 443 https reachability to domain {domain}",
            "check if port 443 is reachable on {domain}",
            "verify https tcp connection to {domain}",
        ],
        parameters={"domain": ["github.com", "google.com"]},
    ),
    _a(
        "net_ipv6_addresses_show", "NETWORK",
        "show local ipv6 network addresses assigned to interfaces",
        "ip -6 addr show scope global",
        "Get-NetIPAddress -AddressFamily IPv6 | Where-Object { $_.IPAddress -ne '::1' } | Select-Object InterfaceAlias, IPAddress | Format-Table -AutoSize",
        "netsh interface ipv6 show addresses",
        "ifconfig | grep 'inet6 ' | grep -v '::1'",
        "Lists non-loopback IPv6 addresses bound to local interfaces.",
        [
            "show local ipv6 network addresses assigned to interfaces",
            "check my ipv6 ip addresses",
            "display interface ipv6 addresses",
        ],
    ),
    _a(
        "net_default_gateway_only", "NETWORK",
        "show default network gateway router ip address",
        "ip route show default",
        "(Get-NetRoute -DestinationPrefix '0.0.0.0/0' | Sort-Object RouteMetric | Select-Object -First 1).NextHop",
        "ipconfig | findstr /i \"Default Gateway\"",
        "route -n get default | grep gateway",
        "Displays the IP address of the active default router gateway.",
        [
            "show default network gateway router ip address",
            "what is my router gateway ip",
            "check default gateway address",
        ],
    ),
    _a(
        "net_dns_cache_dump", "NETWORK",
        "inspect recently cached dns resolver entries",
        "resolvectl statistics 2>/dev/null || nscd -g 2>/dev/null || echo 'Check systemd-resolved'",
        "Get-DnsClientCache | Select-Object -First 30 Entry, RecordName, Data | Format-Table -AutoSize",
        "ipconfig /displaydns | findstr /i \"Record Name\"",
        "sudo killall -INFO mDNSResponder && log show --last 2m --predicate 'process == \"mDNSResponder\"' | tail -n 25",
        "Displays entries stored in the local DNS resolver cache.",
        [
            "inspect recently cached dns resolver entries",
            "show dns client cache entries",
            "display cached dns lookups",
        ],
    ),
    _a(
        "net_curl_check_external_https", "NETWORK",
        "verify outbound internet connectivity via https check",
        "curl -sI --max-time 5 https://www.google.com | head -n 1",
        "Invoke-WebRequest -Uri https://www.google.com -Method Head -TimeoutSec 5 | Select-Object StatusCode, StatusDescription",
        "curl.exe -sI --max-time 5 https://www.google.com",
        "curl -sI --max-time 5 https://www.google.com | head -n 1",
        "Tests outbound HTTPS connectivity and checks HTTP status code.",
        [
            "verify outbound internet connectivity via https check",
            "test whether internet access is working",
            "check external https connectivity",
        ],
    ),
    _a(
        "net_listening_port_count", "NETWORK",
        "count how many tcp sockets are currently listening",
        "ss -tlnH | wc -l",
        "(Get-NetTCPConnection -State Listen | Measure-Object).Count",
        "powershell -NoProfile -Command \"(Get-NetTCPConnection -State Listen | Measure-Object).Count\"",
        "lsof -nP -iTCP -sTCP:LISTEN | tail -n +2 | wc -l",
        "Counts total locally bound TCP listening sockets.",
        [
            "count how many tcp sockets are currently listening",
            "how many ports are listening on this host",
            "count active listening tcp ports",
        ],
    ),

    # ══════════════════════════════════════════════════════════════════════════
    # PROCESSES & SYSADMIN SERVICES (+18)
    # ══════════════════════════════════════════════════════════════════════════
    _a(
        "proc_count_running", "PROCESS",
        "count total number of running processes",
        "ps -e --no-headers | wc -l",
        "(Get-Process | Measure-Object).Count",
        "tasklist /NH | find /c /v \"\"",
        "ps -e | tail -n +2 | wc -l",
        "Counts active processes currently running on the system.",
        [
            "count total number of running processes",
            "how many processes are running right now",
            "get running process count",
        ],
    ),
    _a(
        "proc_command_line_args", "PROCESS",
        "show full command line arguments of process {name}",
        "pgrep -af {name}",
        "Get-CimInstance Win32_Process -Filter \"Name LIKE '%{name}%'\" | Select-Object ProcessId, Name, CommandLine | Format-Table -Wrap",
        "wmic process where \"name like '%{name}%'\" get ProcessId,Name,CommandLine",
        "pgrep -lf {name}",
        "Inspects PID and full launch command line of matching processes.",
        [
            "show full command line arguments of process {name}",
            "inspect startup arguments of running process {name}",
            "what command started process {name}",
        ],
        parameters={"name": ["python", "node", "java"]},
    ),
    _a(
        "proc_memory_of_name", "PROCESS",
        "show total ram memory used by processes named {name}",
        "ps -eo comm,rss | awk -v n=\"{name}\" '$1 ~ n {sum+=$2} END {printf \"%.2f MB\\n\", sum/1024}'",
        "\"{0:N2} MB\" -f (((Get-Process | Where-Object { $_.ProcessName -like '*{name}*' } | Measure-Object WorkingSet64 -Sum).Sum) / 1MB)",
        "tasklist /FI \"IMAGENAME eq {name}.exe\"",
        "ps -Ao comm,rss | awk -v n=\"{name}\" '$1 ~ n {sum+=$2} END {printf \"%.2f MB\\n\", sum/1024}'",
        "Calculates memory footprint of matching processes.",
        [
            "show total ram memory used by processes named {name}",
            "how much memory is {name} using",
            "check ram consumption of process {name}",
        ],
        parameters={"name": ["chrome", "python", "node"]},
    ),
    _a(
        "proc_tree_hierarchy", "PROCESS",
        "display parent child process tree hierarchy",
        "pstree -p | head -n 45",
        "Get-CimInstance Win32_Process | Select-Object ProcessId, ParentProcessId, Name -First 40 | Format-Table -AutoSize",
        "wmic process get ProcessId,ParentProcessId,Name",
        "ps -ejH | head -n 45",
        "Shows processes alongside parent process relationships.",
        [
            "display parent child process tree hierarchy",
            "show process tree with parent pids",
            "inspect process hierarchy tree",
        ],
    ),
    _a(
        "proc_kill_by_pid_exact", "PROCESS",
        "kill terminate process with exact id {count}",
        "kill -9 {count}",
        "Stop-Process -Id {count} -Force",
        "taskkill /PID {count} /F",
        "kill -9 {count}",
        "Terminates a specific process immediately by numeric PID.",
        [
            "kill terminate process with exact id {count}",
            "force kill process pid {count}",
            "terminate pid {count}",
        ],
        parameters={"count": ["1234", "5678"]},
        is_destructive=True,
    ),
    _a(
        "sysadmin_service_status_one", "SYSADMIN_CORE",
        "check running status and startup mode of service {svc}",
        "systemctl status {svc} --no-pager",
        "Get-Service -Name {svc} | Select-Object Name, DisplayName, Status, StartType | Format-Table -AutoSize",
        "sc query {svc}",
        "launchctl list | grep -i {svc}",
        "Inspects status and startup configuration of a named OS service.",
        [
            "check running status and startup mode of service {svc}",
            "is service {svc} currently running",
            "show status of background service {svc}",
        ],
        parameters={"svc": ["docker", "ssh", "Spooler", "wuauserv"]},
    ),
    _a(
        "sysadmin_service_start_one", "SYSADMIN_CORE",
        "start system service {svc}",
        "sudo systemctl start {svc}",
        "Start-Service -Name {svc}",
        "net start {svc}",
        "sudo launchctl start {svc}",
        "Starts the named system service daemon.",
        [
            "start system service {svc}",
            "turn on service {svc}",
            "launch background service {svc}",
        ],
        parameters={"svc": ["docker", "Spooler"]},
    ),
    _a(
        "sysadmin_service_stop_one", "SYSADMIN_CORE",
        "stop running system service {svc}",
        "sudo systemctl stop {svc}",
        "Stop-Service -Name {svc}",
        "net stop {svc}",
        "sudo launchctl stop {svc}",
        "Stops the specified running background service.",
        [
            "stop running system service {svc}",
            "halt background service {svc}",
            "turn off service {svc}",
        ],
        parameters={"svc": ["docker", "Spooler"]},
        is_destructive=True,
    ),
    _a(
        "sysadmin_service_logs_one", "SYSADMIN_CORE",
        "view recent log entries for service {svc}",
        "journalctl -u {svc} -n 30 --no-pager",
        "Get-EventLog -LogName System -Newest 30 | Where-Object { $_.Source -like '*{svc}*' -or $_.Message -like '*{svc}*' } | Select-Object TimeGenerated, EntryType, Source, Message | Format-Table -AutoSize",
        "wevtutil qe System /c:30 /rd:true /f:text | findstr /i {svc}",
        "log show --predicate 'process CONTAINS[c] \"{svc}\"' --last 1h | tail -n 30",
        "Displays recent OS log events filtered to the specified service.",
        [
            "view recent log entries for service {svc}",
            "show recent logs for system service {svc}",
            "check journal or event logs of service {svc}",
        ],
        parameters={"svc": ["docker", "ssh", "sshd"]},
    ),
    _a(
        "sysadmin_stopped_services_list", "SYSADMIN_CORE",
        "list stopped background services on system",
        "systemctl list-units --type=service --state=inactive --no-pager | head -n 35",
        "Get-Service | Where-Object { $_.Status -eq 'Stopped' } | Select-Object -First 35 Name, DisplayName, StartType | Format-Table -AutoSize",
        "sc query state= inactive | findstr SERVICE_NAME",
        "launchctl list | awk '$1 == \"-\" {print $3}' | head -n 35",
        "Lists registered OS services that are currently stopped.",
        [
            "list stopped background services on system",
            "show inactive system services",
            "which services are currently stopped",
        ],
    ),
    _a(
        "sysadmin_env_filter_pattern", "SYSADMIN_CORE",
        "find environment variables whose name matches {pattern}",
        "env | grep -i -- {pattern}",
        "Get-ChildItem Env: | Where-Object { $_.Name -like '*{pattern}*' } | Select-Object Name, Value | Format-Table -AutoSize",
        "set {pattern}",
        "env | grep -i -- {pattern}",
        "Filters environment variables matching the provided pattern.",
        [
            "find environment variables whose name matches {pattern}",
            "search env vars containing {pattern}",
            "check environment variable matching {pattern}",
        ],
        parameters={"pattern": ["PYTHON", "PATH", "JAVA", "HOME"]},
    ),
    _a(
        "sysadmin_top_thread_processes", "PROCESS",
        "show top 15 processes by thread count",
        "ps -eo pid,nlwp,comm --sort=-nlwp | head -n 16",
        "Get-Process | Sort-Object { $_.Threads.Count } -Descending | Select-Object -First 15 Name, Id, @{N='Threads';E={$_.Threads.Count}}, Handles | Format-Table -AutoSize",
        "wmic process get Name,ProcessId,ThreadCount,HandleCount | more",
        "ps -M | head -n 25",
        "Ranks running processes with the highest OS thread counts.",
        [
            "show top 15 processes by thread count",
            "which processes have the most threads and handles",
            "find high thread count apps",
        ],
    ),
    _a(
        "sysadmin_app_crash_logs", "SYSADMIN_CORE",
        "show recent application crash and fault logs",
        "journalctl -p crit -n 20 --no-pager; ls -lt /var/crash 2>/dev/null | head -n 10",
        "Get-EventLog -LogName Application -EntryType Error -Newest 15 | Select-Object TimeGenerated, Source, Message | Format-Table -AutoSize",
        "wevtutil qe Application /q:\"*[System[(Level=2)]]\" /c:15 /rd:true /f:text",
        "ls -lt ~/Library/Logs/DiagnosticReports 2>/dev/null | head -n 15",
        "Displays recent critical application error and crash entries.",
        [
            "show recent application crash and fault logs",
            "check recent app errors in event log",
            "inspect diagnostic crash reports",
        ],
    ),
    _a(
        "sysadmin_open_fds_limits", "SYSADMIN_CORE",
        "show system open file descriptor and process limits",
        "ulimit -a",
        "Get-Process | Measure-Object Handles -Sum | Select-Object Count, Sum",
        "powershell -NoProfile -Command \"(Get-Process | Measure-Object Handles -Sum).Sum\"",
        "ulimit -a",
        "Shows shell resource limits or total open handle count.",
        [
            "show system open file descriptor and process limits",
            "check ulimit file handle limits",
            "inspect open handle counts and ulimit",
        ],
    ),
    _a(
        "sysadmin_port_pid_process_info", "PROCESS",
        "show full executable path of process using port {port}",
        "lsof -nP -i :{port}",
        "Get-NetTCPConnection -LocalPort {port} -ErrorAction SilentlyContinue | ForEach-Object { $p = Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue; [PSCustomObject]@{Port=$_.LocalPort; PID=$_.OwningProcess; Name=$p.Name; Path=$p.Path} } | Format-Table -AutoSize",
        "powershell -NoProfile -Command \"Get-NetTCPConnection -LocalPort {port} -ErrorAction SilentlyContinue | Select-Object LocalPort,State,OwningProcess\"",
        "lsof -nP -i :{port}",
        "Maps a port number to its PID and binary executable path.",
        [
            "show full executable path of process using port {port}",
            "which binary is bound to port {port}",
            "inspect executable path listening on port {port}",
        ],
        parameters={"port": ["8080", "3000", "5432"]},
    ),
    _a(
        "sysadmin_check_binary_path", "SYSADMIN_CORE",
        "locate full filesystem path of command executable {name}",
        "command -v {name} && which -a {name}",
        "Get-Command {name} -All | Select-Object Name, CommandType, Source | Format-Table -AutoSize",
        "where {name}",
        "which -a {name}",
        "Finds the resolved executable location(s) on system PATH.",
        [
            "locate full filesystem path of command executable {name}",
            "where is command {name} installed",
            "which executable path is used for {name}",
        ],
        parameters={"name": ["python", "git", "node", "docker"]},
    ),
    _a(
        "sysadmin_recent_ps_bash_history", "SYSTEM",
        "show last 30 commands from current shell history file",
        "tail -n 30 ~/.bash_history 2>/dev/null || history 30",
        "Get-Content -LiteralPath (Get-PSReadLineOption).HistorySavePath -Tail 30",
        "doskey /history",
        "tail -n 30 ~/.zsh_history 2>/dev/null || history -30",
        "Prints the 30 most recent persisted shell history commands.",
        [
            "show last 30 commands from current shell history file",
            "print my recent terminal command history",
            "list last 30 commands executed in shell",
        ],
    ),
    _a(
        "sysadmin_terminal_session_uptime", "SYSADMIN_CORE",
        "list active system scheduled shutdowns or pending reboot flag",
        "cat /run/systemd/shutdown/scheduled 2>/dev/null || echo 'No shutdown scheduled'",
        "Test-Path 'HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\WindowsUpdate\\Auto Update\\RebootRequired'",
        "reg query \"HKLM\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\WindowsUpdate\\Auto Update\\RebootRequired\" 2>nul || echo No reboot pending",
        "fdesetup status && softwareupdate --history | head -n 10",
        "Checks whether an OS reboot is pending from updates or shutdown.",
        [
            "list active system scheduled shutdowns or pending reboot flag",
            "check if system reboot is pending",
            "is a restart required on this machine",
        ],
    ),

    # ══════════════════════════════════════════════════════════════════════════
    # GIT CORE (+24)
    # ══════════════════════════════════════════════════════════════════════════
    _a(
        "git_init_repo", "GIT",
        "initialize a new empty git repository in current directory",
        "git init", "git init", "git init", "git init",
        "Creates a new .git repository in the working directory.",
        [
            "initialize a new empty git repository in current directory",
            "create new git repo here",
            "run git init in current folder",
        ],
    ),
    _a(
        "git_fetch_all_prune", "GIT",
        "fetch all git remotes and prune deleted remote branches",
        "git fetch --all --prune",
        "git fetch --all --prune",
        "git fetch --all --prune",
        "git fetch --all --prune",
        "Updates remote tracking refs and removes stale remote-tracking branches.",
        [
            "fetch all git remotes and prune deleted remote branches",
            "sync remote git references and prune stale branches",
            "run git fetch all prune",
        ],
    ),
    _a(
        "git_pull_fast_forward_only", "GIT",
        "pull remote commits safely using fast forward only",
        "git pull --ff-only", "git pull --ff-only", "git pull --ff-only", "git pull --ff-only",
        "Pulls upstream changes only if fast-forward merge succeeds cleanly.",
        [
            "pull remote commits safely using fast forward only",
            "update branch with git pull fast forward",
            "git pull ff only",
        ],
    ),
    _a(
        "git_show_head_stat", "GIT",
        "show files changed and diff statistics of latest git commit",
        "git show --stat HEAD",
        "git show --stat HEAD",
        "git show --stat HEAD",
        "git show --stat HEAD",
        "Prints commit message and changed-file stats for HEAD.",
        [
            "show files changed and diff statistics of latest git commit",
            "inspect what changed in last commit",
            "git show stat head",
        ],
    ),
    _a(
        "git_diff_stat_summary", "GIT",
        "show short diff summary statistics of changed files",
        "git diff --stat", "git diff --stat", "git diff --stat", "git diff --stat",
        "Displays per-file insertion and deletion counts without full patch.",
        [
            "show short diff summary statistics of changed files",
            "git diff stat summary",
            "show which lines were added or removed per file in git",
        ],
    ),
    _a(
        "git_diff_against_main", "GIT",
        "compare current branch changes against main branch",
        "git diff main...HEAD",
        "git diff main...HEAD",
        "git diff main...HEAD",
        "git diff main...HEAD",
        "Shows diff introduced since branching off main.",
        [
            "compare current branch changes against main branch",
            "show git diff between main and head",
            "see what commits changed relative to main",
        ],
    ),
    _a(
        "git_shortlog_contributors", "GIT",
        "rank git contributors by total commit count",
        "git shortlog -sn --all",
        "git shortlog -sn --all",
        "git shortlog -sn --all",
        "git shortlog -sn --all",
        "Summarizes commits per author sorted from highest to lowest.",
        [
            "rank git contributors by total commit count",
            "show top git committers and contributor counts",
            "list repo authors by number of commits",
        ],
    ),
    _a(
        "git_current_branch_name", "GIT",
        "print name of the currently checked out git branch",
        "git branch --show-current",
        "git branch --show-current",
        "git branch --show-current",
        "git branch --show-current",
        "Outputs only the active Git branch name.",
        [
            "print name of the currently checked out git branch",
            "what git branch am i currently on",
            "show active git branch name",
        ],
    ),
    _a(
        "git_list_merged_branches", "GIT",
        "list local git branches already merged into current branch",
        "git branch --merged",
        "git branch --merged",
        "git branch --merged",
        "git branch --merged",
        "Lists branches whose commits are already merged into HEAD.",
        [
            "list local git branches already merged into current branch",
            "which git branches are already merged",
            "show merged git branches",
        ],
    ),
    _a(
        "git_list_remote_branches", "GIT",
        "list remote tracking git branches",
        "git branch -r", "git branch -r", "git branch -r", "git branch -r",
        "Displays branches tracked on configured Git remotes.",
        [
            "list remote tracking git branches",
            "show all remote branches in git",
            "view origin branches in git",
        ],
    ),
    _a(
        "git_create_tag_name", "GIT",
        "create lightweight git tag named {name}",
        "git tag {name}", "git tag {name}", "git tag {name}", "git tag {name}",
        "Tags the current HEAD commit with the specified version name.",
        [
            "create lightweight git tag named {name}",
            "tag current commit as {name}",
            "add git release tag {name}",
        ],
        parameters={"name": ["v1.0.0", "v2.0.0"]},
    ),
    _a(
        "git_push_all_tags", "GIT",
        "push all local git tags to remote origin",
        "git push --tags", "git push --tags", "git push --tags", "git push --tags",
        "Uploads local Git tags to the upstream repository.",
        [
            "push all local git tags to remote origin",
            "upload git tags to github remote",
            "git push tags to origin",
        ],
    ),
    _a(
        "git_cherry_pick_commit", "GIT",
        "cherry pick commit {hash} onto current branch",
        "git cherry-pick {hash}",
        "git cherry-pick {hash}",
        "git cherry-pick {hash}",
        "git cherry-pick {hash}",
        "Applies changes from a single commit hash onto the active branch.",
        [
            "cherry pick commit {hash} onto current branch",
            "apply single git commit {hash} here",
            "git cherry pick {hash}",
        ],
        parameters={"hash": ["abc1234", "def5678"]},
    ),
    _a(
        "git_show_commit_hash", "GIT",
        "inspect full diff and metadata for git commit {hash}",
        "git show {hash}", "git show {hash}", "git show {hash}", "git show {hash}",
        "Displays commit author, message, and full patch for a commit.",
        [
            "inspect full diff and metadata for git commit {hash}",
            "show changes inside commit {hash}",
            "git show commit {hash}",
        ],
        parameters={"hash": ["abc1234", "def5678"]},
    ),
    _a(
        "git_worktree_list", "GIT",
        "list linked git worktrees and their checked out branches",
        "git worktree list",
        "git worktree list",
        "git worktree list",
        "git worktree list",
        "Lists all working trees attached to the repository.",
        [
            "list linked git worktrees and their checked out branches",
            "show active git worktrees",
            "display git worktree list",
        ],
    ),
    _a(
        "git_repo_root_path", "GIT",
        "print top level root directory path of current git repository",
        "git rev-parse --show-toplevel",
        "git rev-parse --show-toplevel",
        "git rev-parse --show-toplevel",
        "git rev-parse --show-toplevel",
        "Prints the root directory containing .git.",
        [
            "print top level root directory path of current git repository",
            "find root folder of current git repo",
            "git rev parse show toplevel",
        ],
    ),
    _a(
        "git_config_show_origin", "GIT",
        "show all git configuration settings and config file origins",
        "git config --list --show-origin",
        "git config --list --show-origin",
        "git config --list --show-origin",
        "git config --list --show-origin",
        "Lists effective Git settings alongside the config file defining each.",
        [
            "show all git configuration settings and config file origins",
            "view my git user name email and global config",
            "display git config list",
        ],
    ),
    _a(
        "git_list_untracked_files", "GIT",
        "list untracked files in git working directory",
        "git ls-files --others --exclude-standard",
        "git ls-files --others --exclude-standard",
        "git ls-files --others --exclude-standard",
        "git ls-files --others --exclude-standard",
        "Lists new files not yet staged or ignored by .gitignore.",
        [
            "list untracked files in git working directory",
            "show untracked git files",
            "which new files are untracked by git",
        ],
    ),
    _a(
        "git_status_with_ignored", "GIT",
        "show git status including ignored build artifacts and files",
        "git status --ignored -s",
        "git status --ignored -s",
        "git status --ignored -s",
        "git status --ignored -s",
        "Displays short Git status plus files ignored by .gitignore.",
        [
            "show git status including ignored build artifacts and files",
            "list gitignored files in repo",
            "check which files git is ignoring",
        ],
    ),
    _a(
        "git_submodule_status", "GIT",
        "show status of configured git submodules",
        "git submodule status",
        "git submodule status",
        "git submodule status",
        "git submodule status",
        "Displays checked-out commits and status for Git submodules.",
        [
            "show status of configured git submodules",
            "check git submodule revisions",
            "list git submodules in repository",
        ],
    ),
    _a(
        "git_log_single_file", "GIT",
        "show last 10 commits touching file {file}",
        "git log -n 10 --oneline -- {file}",
        "git log -n 10 --oneline -- {file}",
        "git log -n 10 --oneline -- {file}",
        "git log -n 10 --oneline -- {file}",
        "Lists the 10 latest commits modifying a specific file.",
        [
            "show last 10 commits touching file {file}",
            "view git commit history of {file}",
            "check who updated {file} in git log",
        ],
        parameters={"file": ["main.py", "README.md", "config.py"]},
    ),
    _a(
        "git_log_search_grep", "GIT",
        "search git commit messages containing keyword {pattern}",
        "git log --grep={pattern} --oneline -n 20",
        "git log --grep={pattern} --oneline -n 20",
        "git log --grep={pattern} --oneline -n 20",
        "git log --grep={pattern} --oneline -n 20",
        "Searches commit history messages for a matching substring.",
        [
            "search git commit messages containing keyword {pattern}",
            "find git commits mentioning {pattern}",
            "grep git log messages for {pattern}",
        ],
        parameters={"pattern": ["fix", "auth", "refactor"]},
    ),
    _a(
        "git_commit_count_head", "GIT",
        "count total number of commits on current git branch",
        "git rev-list --count HEAD",
        "git rev-list --count HEAD",
        "git rev-list --count HEAD",
        "git rev-list --count HEAD",
        "Counts total commits reachable from HEAD.",
        [
            "count total number of commits on current git branch",
            "how many git commits are in this repo",
            "get total commit count on branch",
        ],
    ),
    _a(
        "git_diff_names_only", "GIT",
        "list filenames modified in working tree or compared to head",
        "git diff --name-only",
        "git diff --name-only",
        "git diff --name-only",
        "git diff --name-only",
        "Prints only changed filenames without full line diffs.",
        [
            "list filenames modified in working tree or compared to head",
            "show changed file names only in git diff",
            "which files have unstaged modifications",
        ],
    ),

    # ══════════════════════════════════════════════════════════════════════════
    # GITHUB CLI (gh) ECOSYSTEM (+19)
    # ══════════════════════════════════════════════════════════════════════════
    _a(
        "gh_pr_view_current", "GIT",
        "view details of current branch github pull request",
        "gh pr view", "gh pr view", "gh pr view", "gh pr view",
        "Displays title, status, reviewers, and body of current PR.",
        [
            "view details of current branch github pull request",
            "inspect current github pr details",
            "show gh pr description for this branch",
        ],
    ),
    _a(
        "gh_pr_diff_current", "GIT",
        "view code diff of current github pull request",
        "gh pr diff", "gh pr diff", "gh pr diff", "gh pr diff",
        "Prints the full patch diff of the current branch pull request.",
        [
            "view code diff of current github pull request",
            "show changes inside current github pr",
            "run gh pr diff",
        ],
    ),
    _a(
        "gh_pr_list_merged", "GIT",
        "list recently merged github pull requests",
        "gh pr list --state merged --limit 20",
        "gh pr list --state merged --limit 20",
        "gh pr list --state merged --limit 20",
        "gh pr list --state merged --limit 20",
        "Lists the 20 most recently merged pull requests.",
        [
            "list recently merged github pull requests",
            "show merged prs on github",
            "check closed merged pull requests via gh",
        ],
    ),
    _a(
        "gh_pr_list_mine", "GIT",
        "list pull requests authored by me on github",
        "gh pr list --author @me",
        "gh pr list --author @me",
        "gh pr list --author @me",
        "gh pr list --author @me",
        "Lists open pull requests created by the signed-in user.",
        [
            "list pull requests authored by me on github",
            "show my open github prs",
            "find pull requests created by me via gh",
        ],
    ),
    _a(
        "gh_pr_view_browser", "GIT",
        "open current pull request or repository in web browser",
        "gh pr view --web", "gh pr view --web", "gh pr view --web", "gh pr view --web",
        "Opens the active branch pull request in the default browser.",
        [
            "open current pull request or repository in web browser",
            "launch current github pr on web",
            "view pr in browser with gh",
        ],
    ),
    _a(
        "gh_issue_status_mine", "GIT",
        "show github issues assigned to me or mentioning me",
        "gh issue status", "gh issue status", "gh issue status", "gh issue status",
        "Summarizes GitHub issues relevant to the authenticated user.",
        [
            "show github issues assigned to me or mentioning me",
            "check my github issue status",
            "list github issues needing my attention",
        ],
    ),
    _a(
        "gh_issue_list_closed", "GIT",
        "list recently closed github issues in repository",
        "gh issue list --state closed --limit 20",
        "gh issue list --state closed --limit 20",
        "gh issue list --state closed --limit 20",
        "gh issue list --state closed --limit 20",
        "Lists recently closed or resolved issues via gh CLI.",
        [
            "list recently closed github issues in repository",
            "show resolved closed github issues",
            "check closed issues with gh cli",
        ],
    ),
    _a(
        "gh_workflow_list", "GIT",
        "list github actions workflows configured in repository",
        "gh workflow list", "gh workflow list", "gh workflow list", "gh workflow list",
        "Lists .github/workflows definitions and enabled state.",
        [
            "list github actions workflows configured in repository",
            "show github ci workflow files via gh",
            "check configured gh workflows",
        ],
    ),
    _a(
        "gh_run_view_failed_logs", "GIT",
        "view failed job logs from latest github actions workflow run",
        "gh run view --log-failed",
        "gh run view --log-failed",
        "gh run view --log-failed",
        "gh run view --log-failed",
        "Prints error logs from failing steps in a workflow run.",
        [
            "view failed job logs from latest github actions workflow run",
            "show failed ci logs on github via gh",
            "debug failed github action logs",
        ],
    ),
    _a(
        "gh_run_rerun_failed", "GIT",
        "rerun failed jobs in workflow run id {count}",
        "gh run rerun {count} --failed",
        "gh run rerun {count} --failed",
        "gh run rerun {count} --failed",
        "gh run rerun {count} --failed",
        "Re-triggers failed jobs of a GitHub Actions workflow run.",
        [
            "rerun failed jobs in workflow run id {count}",
            "retry failed github action run {count}",
            "gh rerun failed jobs for run {count}",
        ],
        parameters={"count": ["123456", "987654"]},
    ),
    _a(
        "gh_release_view_latest", "GIT",
        "view latest github release notes and download assets",
        "gh release view", "gh release view", "gh release view", "gh release view",
        "Shows release notes and uploaded assets for the latest tag.",
        [
            "view latest github release notes and download assets",
            "inspect newest release details with gh",
            "show changelog of latest github release",
        ],
    ),
    _a(
        "gh_ssh_keys_github", "GIT",
        "list ssh keys registered on my github account",
        "gh ssh-key list", "gh ssh-key list", "gh ssh-key list", "gh ssh-key list",
        "Lists SSH authentication/signing keys attached to GitHub account.",
        [
            "list ssh keys registered on my github account",
            "show ssh keys uploaded to github",
            "check github account ssh keys via gh",
        ],
    ),
    _a(
        "gh_secret_list_repo", "GIT",
        "list github actions secret names in current repository",
        "gh secret list", "gh secret list", "gh secret list", "gh secret list",
        "Lists repository Actions secret names and update timestamps.",
        [
            "list github actions secret names in current repository",
            "show configured repository secrets via gh",
            "check github secrets names",
        ],
    ),
    _a(
        "gh_variable_list_repo", "GIT",
        "list github actions variable names in current repository",
        "gh variable list", "gh variable list", "gh variable list", "gh variable list",
        "Lists plain Actions environment variables in the repo.",
        [
            "list github actions variable names in current repository",
            "show configured github repo variables via gh",
            "check gh variable list",
        ],
    ),
    _a(
        "gh_cross_repo_status", "GIT",
        "show github notifications prs issues across all repositories",
        "gh status", "gh status", "gh status", "gh status",
        "Displays assigned issues, PRs, and mentions across GitHub.",
        [
            "show github notifications prs issues across all repositories",
            "check my overall github status dashboard",
            "run gh status across repos",
        ],
    ),
    _a(
        "gh_actions_cache_list", "GIT",
        "list github actions dependency caches stored for repo",
        "gh cache list", "gh cache list", "gh cache list", "gh cache list",
        "Lists GitHub Actions cache entries and disk sizes.",
        [
            "list github actions dependency caches stored for repo",
            "show github ci caches via gh",
            "check actions cache storage",
        ],
    ),
    _a(
        "gh_repo_open_browser", "GIT",
        "open current github repository homepage in web browser",
        "gh repo view --web",
        "gh repo view --web",
        "gh repo view --web",
        "gh repo view --web",
        "Opens the repository page on GitHub in your browser.",
        [
            "open current github repository homepage in web browser",
            "open this repo on github web",
            "launch github repository in browser",
        ],
    ),
    _a(
        "gh_pr_checkout_num", "GIT",
        "checkout github pull request number {count} locally",
        "gh pr checkout {count}",
        "gh pr checkout {count}",
        "gh pr checkout {count}",
        "gh pr checkout {count}",
        "Fetches and switches to the specified GitHub pull request.",
        [
            "checkout github pull request number {count} locally",
            "switch to github pr {count}",
            "pull and test github pr number {count}",
        ],
        parameters={"count": ["42", "105"]},
    ),
    _a(
        "gh_pr_view_num", "GIT",
        "view details of github pull request number {count}",
        "gh pr view {count}",
        "gh pr view {count}",
        "gh pr view {count}",
        "gh pr view {count}",
        "Displays details and comments for pull request number.",
        [
            "view details of github pull request number {count}",
            "inspect github pr {count}",
            "show description of pr {count}",
        ],
        parameters={"count": ["42", "105"]},
    ),

    # ══════════════════════════════════════════════════════════════════════════
    # DOCKER & KUBERNETES (+19)
    # ══════════════════════════════════════════════════════════════════════════
    _a(
        "docker_system_disk_usage", "DOCKER",
        "show docker disk space usage across images containers and volumes",
        "docker system df", "docker system df", "docker system df", "docker system df",
        "Displays reclaimable and active disk usage inside Docker.",
        [
            "show docker disk space usage across images containers and volumes",
            "how much disk space is docker using",
            "check docker system df",
        ],
    ),
    _a(
        "docker_version_check", "DOCKER",
        "show installed docker client and engine server versions",
        "docker version", "docker version", "docker version", "docker version",
        "Prints Docker CLI and daemon API versions.",
        [
            "show installed docker client and engine server versions",
            "check docker version and daemon connectivity",
            "display docker engine version",
        ],
    ),
    _a(
        "docker_system_info", "DOCKER",
        "show docker runtime info drivers storage and cpus",
        "docker info", "docker info", "docker info", "docker info",
        "Displays full Docker daemon configuration and runtime stats.",
        [
            "show docker runtime info drivers storage and cpus",
            "inspect docker engine system info",
            "check docker daemon details",
        ],
    ),
    _a(
        "docker_build_image_tag", "DOCKER",
        "build docker image tagged {name} from current dockerfile",
        "docker build -t {name} .",
        "docker build -t {name} .",
        "docker build -t {name} .",
        "docker build -t {name} .",
        "Builds a container image from Dockerfile in current directory.",
        [
            "build docker image tagged {name} from current dockerfile",
            "build container image named {name}",
            "run docker build tag {name}",
        ],
        parameters={"name": ["myapp:latest", "api:dev"]},
    ),
    _a(
        "docker_compose_pull", "DOCKER",
        "pull latest images defined in docker compose file",
        "docker compose pull", "docker compose pull", "docker compose pull", "docker compose pull",
        "Downloads updated container images for Compose services.",
        [
            "pull latest images defined in docker compose file",
            "update docker compose service images",
            "run docker compose pull",
        ],
    ),
    _a(
        "docker_compose_build", "DOCKER",
        "build or rebuild all docker compose service images",
        "docker compose build", "docker compose build", "docker compose build", "docker compose build",
        "Builds Dockerfiles declared inside docker compose.",
        [
            "build or rebuild all docker compose service images",
            "rebuild docker compose services",
            "run docker compose build",
        ],
    ),
    _a(
        "docker_compose_restart", "DOCKER",
        "restart all running docker compose containers",
        "docker compose restart",
        "docker compose restart",
        "docker compose restart",
        "docker compose restart",
        "Restarts services managed by Docker Compose.",
        [
            "restart all running docker compose containers",
            "bounce docker compose services",
            "run docker compose restart",
        ],
    ),
    _a(
        "docker_compose_stop", "DOCKER",
        "stop running docker compose services without removing containers",
        "docker compose stop",
        "docker compose stop",
        "docker compose stop",
        "docker compose stop",
        "Stops Compose services while preserving container state.",
        [
            "stop running docker compose services without removing containers",
            "pause and stop docker compose stack",
            "run docker compose stop",
        ],
        is_destructive=True,
    ),
    _a(
        "docker_inspect_container", "DOCKER",
        "inspect json configuration networks and mounts of container {container}",
        "docker inspect {container}",
        "docker inspect {container}",
        "docker inspect {container}",
        "docker inspect {container}",
        "Dumps low-level JSON config and network details of a container.",
        [
            "inspect json configuration networks and mounts of container {container}",
            "show metadata and ip of docker container {container}",
            "docker inspect container {container}",
        ],
        parameters={"container": ["web", "api", "redis"]},
    ),
    _a(
        "docker_top_processes", "DOCKER",
        "show processes running inside docker container {container}",
        "docker top {container}",
        "docker top {container}",
        "docker top {container}",
        "docker top {container}",
        "Lists OS processes active inside the running container.",
        [
            "show processes running inside docker container {container}",
            "check top processes in container {container}",
            "docker top container {container}",
        ],
        parameters={"container": ["web", "api", "postgres"]},
    ),
    _a(
        "docker_port_mappings", "DOCKER",
        "show host to container port mappings for container {container}",
        "docker port {container}",
        "docker port {container}",
        "docker port {container}",
        "docker port {container}",
        "Displays published port bindings on a container.",
        [
            "show host to container port mappings for container {container}",
            "which ports are mapped on container {container}",
            "check docker port forwarding for {container}",
        ],
        parameters={"container": ["web", "api", "postgres"]},
    ),
    _a(
        "k8s_get_all_resources", "K8S",
        "list all kubernetes pods services deployments in current namespace",
        "kubectl get all", "kubectl get all", "kubectl get all", "kubectl get all",
        "Lists core workload, service, and controller resources in namespace.",
        [
            "list all kubernetes pods services deployments in current namespace",
            "show kubectl get all resources",
            "display all k8s workloads in current namespace",
        ],
    ),
    _a(
        "k8s_get_namespaces", "K8S",
        "list all kubernetes namespaces in cluster",
        "kubectl get namespaces",
        "kubectl get namespaces",
        "kubectl get namespaces",
        "kubectl get namespaces",
        "Lists all namespaces configured in the Kubernetes cluster.",
        [
            "list all kubernetes namespaces in cluster",
            "show kubectl namespaces",
            "what k8s namespaces exist",
        ],
    ),
    _a(
        "k8s_get_pods_all_ns", "K8S",
        "list kubernetes pods across every namespace",
        "kubectl get pods -A",
        "kubectl get pods -A",
        "kubectl get pods -A",
        "kubectl get pods -A",
        "Lists every pod across all cluster namespaces.",
        [
            "list kubernetes pods across every namespace",
            "show all k8s pods across all namespaces",
            "kubectl get pods all namespaces",
        ],
    ),
    _a(
        "k8s_get_events_sorted", "K8S",
        "show recent kubernetes cluster events sorted chronologically",
        "kubectl get events --sort-by=.lastTimestamp",
        "kubectl get events --sort-by=.lastTimestamp",
        "kubectl get events --sort-by=.lastTimestamp",
        "kubectl get events --sort-by=.lastTimestamp",
        "Displays recent scheduling and runtime events sorted by time.",
        [
            "show recent kubernetes cluster events sorted chronologically",
            "inspect recent k8s warning events",
            "check kubectl events timeline",
        ],
    ),
    _a(
        "k8s_top_pods_metrics", "K8S",
        "show live cpu and memory consumption of kubernetes pods",
        "kubectl top pods",
        "kubectl top pods",
        "kubectl top pods",
        "kubectl top pods",
        "Queries metrics-server for pod CPU and RAM utilization.",
        [
            "show live cpu and memory consumption of kubernetes pods",
            "check kubectl top pods resource metrics",
            "which k8s pods use most cpu and ram",
        ],
    ),
    _a(
        "k8s_top_nodes_metrics", "K8S",
        "show live cpu and memory usage of kubernetes nodes",
        "kubectl top nodes",
        "kubectl top nodes",
        "kubectl top nodes",
        "kubectl top nodes",
        "Displays node-level CPU and memory resource utilization.",
        [
            "show live cpu and memory usage of kubernetes nodes",
            "check k8s node cpu memory utilization",
            "run kubectl top nodes",
        ],
    ),
    _a(
        "k8s_get_ingress_all", "K8S",
        "list kubernetes ingress routes across all namespaces",
        "kubectl get ingress -A",
        "kubectl get ingress -A",
        "kubectl get ingress -A",
        "kubectl get ingress -A",
        "Lists HTTP/HTTPS ingress hosts and routing rules.",
        [
            "list kubernetes ingress routes across all namespaces",
            "show kubectl ingress endpoints",
            "inspect k8s ingress rules",
        ],
    ),
    _a(
        "k8s_cluster_info", "K8S",
        "display kubernetes cluster control plane endpoints and services",
        "kubectl cluster-info",
        "kubectl cluster-info",
        "kubectl cluster-info",
        "kubectl cluster-info",
        "Prints Kubernetes API control plane and CoreDNS endpoints.",
        [
            "display kubernetes cluster control plane endpoints and services",
            "show k8s cluster info and api url",
            "verify kubectl cluster connection",
        ],
    ),

    # ══════════════════════════════════════════════════════════════════════════
    # POLYGLOT DEV TOOLCHAINS (+22)
    # ══════════════════════════════════════════════════════════════════════════
    _a(
        "dev_python_version", "POLYGLOT_DEV",
        "check installed python interpreter version and path",
        "python3 --version && which python3",
        "python --version; (Get-Command python).Source",
        "python --version && where python",
        "python3 --version && which python3",
        "Displays active Python version and executable path.",
        [
            "check installed python interpreter version and path",
            "what python version is active here",
            "show python executable location and version",
        ],
    ),
    _a(
        "dev_pip_list_installed", "POLYGLOT_DEV",
        "list installed python packages and versions in environment",
        "python3 -m pip list",
        "python -m pip list",
        "python -m pip list",
        "python3 -m pip list",
        "Lists Python distributions installed in the active environment.",
        [
            "list installed python packages and versions in environment",
            "show pip installed packages",
            "check installed python libraries",
        ],
    ),
    _a(
        "dev_pip_check_conflicts", "POLYGLOT_DEV",
        "verify installed python dependencies for broken version conflicts",
        "python3 -m pip check",
        "python -m pip check",
        "python -m pip check",
        "python3 -m pip check",
        "Checks whether installed Python packages have compatible versions.",
        [
            "verify installed python dependencies for broken version conflicts",
            "check python pip dependency conflicts",
            "run pip check on environment",
        ],
    ),
    _a(
        "dev_mypy_typecheck", "POLYGLOT_DEV",
        "run python static type checker mypy on project",
        "python3 -m mypy .",
        "python -m mypy .",
        "python -m mypy .",
        "python3 -m mypy .",
        "Runs mypy static type analysis across Python files.",
        [
            "run python static type checker mypy on project",
            "check python types using mypy",
            "execute mypy type check",
        ],
    ),
    _a(
        "dev_ruff_format_check", "POLYGLOT_DEV",
        "check python code formatting style with ruff formatter",
        "python3 -m ruff format --check .",
        "python -m ruff format --check .",
        "python -m ruff format --check .",
        "python3 -m ruff format --check .",
        "Checks whether Python code matches Ruff formatting without writing.",
        [
            "check python code formatting style with ruff formatter",
            "verify python formatting with ruff",
            "run ruff format check",
        ],
    ),
    _a(
        "dev_python_unittest_run", "POLYGLOT_DEV",
        "run python standard library unittest test discovery",
        "python3 -m unittest discover -v",
        "python -m unittest discover -v",
        "python -m unittest discover -v",
        "python3 -m unittest discover -v",
        "Runs tests using Python built-in unittest runner.",
        [
            "run python standard library unittest test discovery",
            "execute python unittest discover",
            "run standard unittest suite",
        ],
    ),
    _a(
        "dev_uv_version_check", "POLYGLOT_DEV",
        "check installed uv python package manager version",
        "uv --version", "uv --version", "uv --version", "uv --version",
        "Prints installed Astral uv CLI version.",
        [
            "check installed uv python package manager version",
            "show uv cli version",
            "verify uv installation",
        ],
    ),
    _a(
        "dev_node_npm_version", "POLYGLOT_DEV",
        "check installed nodejs and npm runtime versions",
        "node -v && npm -v",
        "node -v; npm -v",
        "node -v && npm -v",
        "node -v && npm -v",
        "Displays active Node.js and npm CLI version numbers.",
        [
            "check installed nodejs and npm runtime versions",
            "what node and npm version do i have",
            "show node js version",
        ],
    ),
    _a(
        "dev_npm_list_top_level", "POLYGLOT_DEV",
        "list top level installed npm dependencies in project",
        "npm list --depth=0",
        "npm list --depth=0",
        "npm list --depth=0",
        "npm list --depth=0",
        "Displays direct Node.js packages installed in node_modules.",
        [
            "list top level installed npm dependencies in project",
            "show npm installed packages depth 0",
            "check project node dependencies",
        ],
    ),
    _a(
        "dev_npm_audit_check", "POLYGLOT_DEV",
        "run npm security vulnerability audit on node dependencies",
        "npm audit", "npm audit", "npm audit", "npm audit",
        "Audits package-lock dependencies for known CVEs.",
        [
            "run npm security vulnerability audit on node dependencies",
            "check node packages with npm audit",
            "scan package lock for npm vulnerabilities",
        ],
    ),
    _a(
        "dev_cargo_test_rust", "POLYGLOT_DEV",
        "run rust cargo test suite across workspace",
        "cargo test", "cargo test", "cargo test", "cargo test",
        "Compiles and runs Rust unit and integration tests.",
        [
            "run rust cargo test suite across workspace",
            "execute cargo tests for rust project",
            "test rust crate with cargo",
        ],
    ),
    _a(
        "dev_cargo_clippy_lint", "POLYGLOT_DEV",
        "lint rust crate with cargo clippy static checks",
        "cargo clippy", "cargo clippy", "cargo clippy", "cargo clippy",
        "Runs Clippy lint diagnostics on Rust sources.",
        [
            "lint rust crate with cargo clippy static checks",
            "run cargo clippy on rust code",
            "check rust warnings with clippy",
        ],
    ),
    _a(
        "dev_cargo_check_rust", "POLYGLOT_DEV",
        "type check rust project quickly using cargo check",
        "cargo check", "cargo check", "cargo check", "cargo check",
        "Verifies Rust compilation and borrow checks without linking.",
        [
            "type check rust project quickly using cargo check",
            "verify rust compiles with cargo check",
            "run fast cargo check",
        ],
    ),
    _a(
        "dev_rust_toolchain_version", "POLYGLOT_DEV",
        "check installed rust compiler rustc and cargo versions",
        "rustc --version && cargo --version",
        "rustc --version; cargo --version",
        "rustc --version && cargo --version",
        "rustc --version && cargo --version",
        "Displays installed Rust compiler and Cargo versions.",
        [
            "check installed rust compiler rustc and cargo versions",
            "what rustc and cargo version is installed",
            "show rust toolchain version",
        ],
    ),
    _a(
        "dev_go_test_all", "POLYGLOT_DEV",
        "run go test suite across all module packages",
        "go test ./...", "go test ./...", "go test ./...", "go test ./...",
        "Runs unit tests recursively across Go module packages.",
        [
            "run go test suite across all module packages",
            "execute go tests across packages",
            "test golang project with go test",
        ],
    ),
    _a(
        "dev_go_vet_static", "POLYGLOT_DEV",
        "analyze golang code for suspicious constructs with go vet",
        "go vet ./...", "go vet ./...", "go vet ./...", "go vet ./...",
        "Runs Go static vet analyzer on package sources.",
        [
            "analyze golang code for suspicious constructs with go vet",
            "run go vet checks on go code",
            "lint golang project with go vet",
        ],
    ),
    _a(
        "dev_go_mod_tidy", "POLYGLOT_DEV",
        "synchronize and tidy go module go.mod dependencies",
        "go mod tidy", "go mod tidy", "go mod tidy", "go mod tidy",
        "Adds missing and removes unused Go module dependencies.",
        [
            "synchronize and tidy go module go.mod dependencies",
            "clean up go mod dependencies",
            "run go mod tidy",
        ],
    ),
    _a(
        "dev_go_version_check", "POLYGLOT_DEV",
        "check installed go compiler version",
        "go version", "go version", "go version", "go version",
        "Prints installed Go toolchain version and target architecture.",
        [
            "check installed go compiler version",
            "what golang version is installed",
            "show go runtime version",
        ],
    ),
    _a(
        "dev_cmake_version", "POLYGLOT_DEV",
        "check installed cmake and c compiler versions",
        "cmake --version && g++ --version | head -n 1",
        "cmake --version",
        "cmake --version",
        "cmake --version && clang++ --version | head -n 1",
        "Displays CMake build system and C++ compiler versions.",
        [
            "check installed cmake and c compiler versions",
            "what cmake version is installed",
            "verify cmake and cpp toolchain",
        ],
    ),
    _a(
        "dev_java_version_check", "POLYGLOT_DEV",
        "check installed java jdk runtime version",
        "java -version 2>&1",
        "java -version",
        "java -version",
        "java -version 2>&1",
        "Prints active JVM / JDK release version.",
        [
            "check installed java jdk runtime version",
            "what java version is installed",
            "show jdk runtime version",
        ],
    ),
    _a(
        "dev_dotnet_sdks_list", "POLYGLOT_DEV",
        "list installed dotnet sdk versions on system",
        "dotnet --list-sdks",
        "dotnet --list-sdks",
        "dotnet --list-sdks",
        "dotnet --list-sdks",
        "Displays .NET SDK versions available on host.",
        [
            "list installed dotnet sdk versions on system",
            "show dotnet sdk versions",
            "check installed csharp dotnet sdks",
        ],
    ),
    _a(
        "dev_pip_freeze_export", "POLYGLOT_DEV",
        "export pinned python package requirements via pip freeze",
        "python3 -m pip freeze",
        "python -m pip freeze",
        "python -m pip freeze",
        "python3 -m pip freeze",
        "Outputs pinned requirements format of installed Python packages.",
        [
            "export pinned python package requirements via pip freeze",
            "print pip freeze output",
            "dump installed python requirements versions",
        ],
    ),
]

# Slot samples when filling commands for syntax/AST validation
_DUMMY_SLOT_VALS: dict[str, str] = {
    "url": "https://example.com/data.json",
    "subnet": "192.168.1.0/24",
    "ip": "8.8.8.8",
    "domain": "example.com",
    "port": "8080",
    "branch": "feature-auth",
    "ext": "py",
    "dir": "src",
    "out": "data.json",
    "file": "README.md",
    "container": "web",
    "host": "example.com",
    "user": "alice",
    "ns": "default",
    "deploy": "api",
    "pod": "web-0",
    "svc": "docker",
    "service": "docker",
    "msg": "update",
    "count": "42",
    "hash": "abc1234",
    "name": "v1.0.0",
    "password": "demo",
    "repo": "cli/cli",
    "size": "10M",
    "pkg": "pytest",
    "pattern": "TODO",
}


def _fill_sample(template: str, *, shell: str = "bash") -> str:
    def _sub(m: re.Match[str]) -> str:
        key = m.group(1)
        if key == "size" and shell in {"powershell", "cmd"}:
            return "10MB"
        return _DUMMY_SLOT_VALS[key]

    return re.sub(r"\{([a-z][a-z0-9_]*)\}", _sub, template)


def _validate_ps_ast_batch(commands: list[tuple[str, str]]) -> list[str]:
    """Validate every PowerShell command using the real Windows PowerShell 5.1 AST parser."""
    if sys.platform != "win32":
        return []
    payload = json.dumps([{"id": aid, "cmd": cmd} for aid, cmd in commands], ensure_ascii=False)
    ps_script = (
        "$items = [Console]::In.ReadToEnd() | ConvertFrom-Json; "
        "$errs = @(); "
        "foreach ($it in $items) { "
        "$tokens = $null; $parseErrs = $null; "
        "[void][System.Management.Automation.Language.Parser]::ParseInput($it.cmd, [ref]$tokens, [ref]$parseErrs); "
        "if ($parseErrs -and $parseErrs.Count -gt 0) { "
        "$errs += ($it.id + ': ' + ($parseErrs[0].Message)) "
        "} }; "
        "$errs | ConvertTo-Json"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        input=payload,
        capture_output=True, text=True, timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"PowerShell AST batch check failed: {proc.stderr}")
    raw = proc.stdout.strip()
    if not raw or raw == "null":
        return []
    parsed = json.loads(raw)
    if isinstance(parsed, str):
        return [parsed]
    return list(parsed or [])


def expand_and_validate() -> int:
    existing = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    by_id = {r["action_id"]: r for r in existing}

    for new_entry in V2_ACTIONS:
        aid = new_entry["action_id"]
        if aid in by_id:
            by_id[aid].update(new_entry)
        else:
            existing.append(new_entry)
            by_id[aid] = new_entry

    slot_re = re.compile(r"\{([a-z][a-z0-9_]*)\}")
    seen_canon: dict[str, str] = {}
    seen_nl: dict[str, str] = {}
    ps_batch: list[tuple[str, str]] = []
    checker = SafetyChecker(Config())

    for entry in existing:
        aid = entry["action_id"]
        canon_norm = " ".join(entry["canonical_nl"].lower().split())
        if canon_norm in seen_canon and seen_canon[canon_norm] != aid:
            raise ValueError(f"Duplicate canonical_nl {canon_norm!r} between {seen_canon[canon_norm]} and {aid}")
        seen_canon[canon_norm] = aid

        unique_tpls: list[str] = []
        for t in entry.get("nl_templates", []):
            norm = " ".join(t.lower().split())
            if norm in seen_nl and seen_nl[norm] != aid:
                raise ValueError(f"Duplicate nl_template {norm!r} between {seen_nl[norm]} and {aid}")
            seen_nl[norm] = aid
            if t not in unique_tpls:
                unique_tpls.append(t)
        entry["nl_templates"] = unique_tpls

        def_slots = set(slot_re.findall(entry["default_cmd"]))
        unknown_slots = def_slots - ALLOWED_SLOTS
        if unknown_slots:
            raise ValueError(f"Unsupported slots in {aid}: {unknown_slots}")
        for k in ("powershell_cmd", "cmd_exe", "macos_cmd"):
            col_val = entry.get(k, "")
            if not col_val:
                raise ValueError(f"Missing {k} for {aid}")
            other_slots = set(slot_re.findall(col_val))
            if other_slots != def_slots:
                raise ValueError(f"Slot mismatch in {aid}.{k}: {other_slots} != {def_slots}")

        for s in def_slots:
            if not entry.get("parameters", {}).get(s):
                raise ValueError(f"Missing parameters[{s!r}] sample values in {aid}")

        for sh, col in (
            ("bash", "default_cmd"),
            ("powershell", "powershell_cmd"),
            ("cmd", "cmd_exe"),
            ("zsh", "macos_cmd"),
        ):
            filled = _fill_sample(entry[col], shell=sh)
            ok, reason = validate_generated_command(filled, sh)
            if not ok:
                raise ValueError(f"{aid}.{col} failed validate_generated_command({sh}): {reason} -> {filled!r}")
            if not entry.get("is_destructive"):
                if checker.check(filled).risk_level == RiskLevel.BLOCKED:
                    raise ValueError(f"Non-destructive {aid}.{col} blocked by SafetyChecker: {filled!r}")

        ps_batch.append((aid, _fill_sample(entry["powershell_cmd"], shell="powershell")))

    ps_errors = _validate_ps_ast_batch(ps_batch)
    if ps_errors:
        raise ValueError(f"PowerShell 5.1 AST syntax errors: {ps_errors}")

    if len(existing) < 300:
        raise ValueError(f"Expected >= 300 actions, got {len(existing)}")

    CATALOG_PATH.write_text(json.dumps(existing, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    recipe_keys = [
        "action_id", "category", "canonical_nl", "default_cmd",
        "powershell_cmd", "cmd_exe", "macos_cmd", "is_destructive", "explanation",
    ]
    recipes = [{k: entry[k] for k in recipe_keys} for entry in existing]
    RECIPES_PATH.write_text(json.dumps(recipes, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(json.dumps({
        "total_actions": len(existing),
        "new_v2_actions": len(V2_ACTIONS),
        "unique_nl_templates": len(seen_nl),
        "ps_ast_checked": len(ps_batch),
        "ps_ast_errors": 0,
    }, indent=2))
    return len(existing)


if __name__ == "__main__":
    expand_and_validate()
