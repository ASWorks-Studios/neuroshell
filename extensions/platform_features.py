# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""
Local notifications and file-based configuration transfer.
Voice and auxiliary HTTP API classes are inert compatibility boundaries.
"""

import logging
import platform
import subprocess

from core.retired_auxiliary import MESSAGE as RETIRED_API_MESSAGE
from core.retired_auxiliary import reject as reject_api

logger = logging.getLogger("neuroshell.platform")


# ═══════════════════════════════════════════════════════════
# Voice Command Mode
# ═══════════════════════════════════════════════════════════

class VoiceCommandEngine:
    """Compatibility facade: microphone capture and cloud/local ASR are retired."""
    available = False
    MESSAGE = "Voice transcription is retired. Type a command; no audio was captured or sent."

    def __init__(self):
        self._available = False
        self._recognizer = None
        self._microphone = None

    def _init_engine(self):
        return None

    def listen(self, timeout=5, phrase_time_limit=15):
        return None

    def listen_with_whisper(self, timeout=5):
        return None

    @staticmethod
    def install_hint() -> str:
        return VoiceCommandEngine.MESSAGE


# ═══════════════════════════════════════════════════════════
# Smart Desktop Notifications
# ═══════════════════════════════════════════════════════════

class SmartNotifications:
    """Tier 2 Desktop App: Send desktop notifications for long-running commands."""

    def __init__(self):
        self._system = platform.system()
        self._threshold_ms = 5000  # Notify if command takes > 5s

    def notify(self, title: str, message: str, urgency: str = "normal"):
        """Send cross-platform desktop notification."""
        try:
            if self._system == "Windows":
                self._notify_windows(title, message)
            elif self._system == "Darwin":
                self._notify_macos(title, message)
            else:
                self._notify_linux(title, message, urgency)
        except Exception as e:
            logger.debug("Notification failed: %s", e)

    def _notify_windows(self, title: str, message: str):
        try:
            from win10toast import ToastNotifier
            ToastNotifier().show_toast(title, message, duration=5, threaded=True)
        except ImportError:
            import base64
            # Escape & encode in Base64 UTF-16LE to prevent PowerShell injection
            b64_title = base64.b64encode(title.encode('utf-16le')).decode('ascii')
            b64_msg = base64.b64encode(message.encode('utf-16le')).decode('ascii')
            ps_script = f'''
            $t = [System.Text.Encoding]::Unicode.GetString([System.Convert]::FromBase64String('{b64_title}'))
            $m = [System.Text.Encoding]::Unicode.GetString([System.Convert]::FromBase64String('{b64_msg}'))
            [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
            $template = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
            $template.GetElementsByTagName("text")[0].AppendChild($template.CreateTextNode($t)) | Out-Null
            $template.GetElementsByTagName("text")[1].AppendChild($template.CreateTextNode($m)) | Out-Null
            [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("NeuroShell").Show($template)
            '''
            encoded = base64.b64encode(ps_script.encode('utf-16le')).decode('ascii')
            proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-EncodedCommand", encoded],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, 'CREATE_NO_WINDOW') else 0,
            )
            self._reap_async(proc)

    @staticmethod
    def _reap_async(proc: subprocess.Popen) -> None:
        import threading
        def _wait():
            try:
                proc.wait(timeout=15)
            except Exception:
                pass
        threading.Thread(target=_wait, daemon=True).start()

    def _notify_macos(self, title: str, message: str):
        safe_msg = message.replace('\\', '\\\\').replace('"', '\\"')
        safe_title = title.replace('\\', '\\\\').replace('"', '\\"')
        proc = subprocess.Popen(
            ["osascript", "-e", f'display notification "{safe_msg}" with title "{safe_title}"'],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        self._reap_async(proc)

    def _notify_linux(self, title: str, message: str, urgency: str = "normal"):
        safe_urgency = urgency if urgency in {"low", "normal", "critical"} else "normal"
        proc = subprocess.Popen(
            ["notify-send", f"--urgency={safe_urgency}", "--", title, message],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        self._reap_async(proc)

    def should_notify(self, duration_ms: float) -> bool:
        return duration_ms >= self._threshold_ms

    def on_command_complete(self, command: str, exit_code: int, duration_ms: float):
        """Auto-notify when long-running command finishes."""
        if not self.should_notify(duration_ms):
            return
        if exit_code == 0:
            self.notify("NeuroShell ✅", f"Command completed: {command[:50]}...")
        else:
            self.notify("NeuroShell ❌", f"Command failed (exit {exit_code}): {command[:50]}...")


# ═══════════════════════════════════════════════════════════
# Retired auxiliary HTTP API
# ═══════════════════════════════════════════════════════════

class NeuroShellAPI:
    """Compatibility tombstone; never binds a socket or calls a translator."""
    __init__ = reject_api
    start = reject_api

    @staticmethod
    def usage_hint() -> str:
        return RETIRED_API_MESSAGE


# ═══════════════════════════════════════════════════════════
# Multi-Machine Sync
# ═══════════════════════════════════════════════════════════

from extensions.config_transfer import MachineSync as MachineSync
