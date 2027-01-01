# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""
Audio Capture
Records microphone buffers natively using OS commands like sox or sounddevice.
"""

import subprocess
import threading
import wave


class AudioCapture:
    MAX_BUFFER_BYTES = 50 * 1024 * 1024  # 50 MiB cap (~26 min @ 16kHz mono PCM)

    def __init__(self, sample_rate=16000, max_buffer_bytes: int = MAX_BUFFER_BYTES):
        self.sample_rate = sample_rate
        self.max_buffer_bytes = max(1024, int(max_buffer_bytes))
        self.process = None
        self.is_recording = False
        self._buffer = bytearray()
        self._lock = threading.Lock()
        self._reader_thread = None

    def start_recording(self):
        """Starts recording audio from default mic using SoX/rec."""
        if self.is_recording:
            return

        self.is_recording = True
        with self._lock:
            self._buffer.clear()

        args = [
            'rec', '-q', '-t', 'raw', '-r', str(self.sample_rate),
            '-e', 'signed', '-b', '16', '-c', '1', '-'
        ]

        try:
            import sys
            kwargs = {}
            if sys.platform == "win32":
                kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
            self.process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **kwargs)
            self._reader_thread = threading.Thread(target=self._read_loop, daemon=True)
            self._reader_thread.start()
        except FileNotFoundError as e:
            self.is_recording = False
            raise RuntimeError("SoX (rec) not installed. Please install SoX to enable voice input.") from e

    def _read_loop(self):
        proc = self.process
        stdout = proc.stdout if proc else None
        if stdout is None:
            return
        try:
            while self.is_recording and proc:
                chunk = stdout.read(1024)
                if not chunk:
                    break
                with self._lock:
                    remaining = self.max_buffer_bytes - len(self._buffer)
                    if remaining <= 0:
                        self.is_recording = False
                        break
                    self._buffer.extend(chunk[:remaining])
        except Exception:
            pass

    def stop_recording(self) -> bytes:
        """Stops recording, reaps the subprocess, and returns the raw PCM data."""
        self.is_recording = False
        proc = self.process
        self.process = None
        if proc is not None:
            try:
                proc.terminate()
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2.0)
            except OSError:
                pass
            finally:
                if proc.stdout is not None:
                    try:
                        proc.stdout.close()
                    except OSError:
                        pass
        if self._reader_thread is not None and self._reader_thread.is_alive():
            self._reader_thread.join(timeout=1.0)
        self._reader_thread = None

        with self._lock:
            data = bytes(self._buffer)

        return data

    def save_wav(self, pcm_data: bytes, path: str):
        """Helper to dump PCM buffer into a WAV file for STT APIs."""
        with wave.open(path, 'wb') as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(self.sample_rate)
            wav.writeframes(pcm_data)
