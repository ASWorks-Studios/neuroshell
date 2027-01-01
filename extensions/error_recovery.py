"""Local error suggestions only; callers must assess and approve any execution."""
import logging
import os
import re
import shlex
import time

logger = logging.getLogger("neuroshell.recovery")

_SAFE_IDENT_RE = re.compile(r"^[A-Za-z0-9_.\-]+$")
_UNSAFE_SHELL_RE = re.compile(r'[\x00-\x1f;&|`$<>()"\'%!]')

ERROR_FIXES = {
    # Python
    r"ModuleNotFoundError: No module named '([A-Za-z0-9_.\-]+)'": "pip install {0}",
    r"command not found: ([A-Za-z0-9_.\-]+)": "which {0} || echo '{0} is not installed'",
    r"Permission denied": "sudo !!",
    r"EACCES: permission denied": "sudo !!",
    r"port\s+(\d{1,5})\b[^\n]{0,80}?already in use|(?:Address already in use)[^\n]{0,40}?:(\d{1,5})\b": "lsof -i :{port} | grep LISTEN",
    r"port[^\n]{0,80}?already in use|Address already in use": "lsof -i -P -n | grep LISTEN",
    r"No such file or directory: '([^'\r\n]{1,260})'": "mkdir -p {dirname0}",
    r"fatal: not a git repository": "git init",
    r"npm ERR! missing script: ([A-Za-z0-9_.:-]+)": "cat package.json | grep scripts",
    r"ENOENT[^\n]{0,80}?package\.json": "npm init -y",
    r"Could not find a version that satisfies": "pip install --upgrade pip",
    r"error: failed to push some refs": "git pull --rebase && git push",
    r"CONFLICT[^\n]{0,80}?Merge conflict": "git status",
    r"docker: Cannot connect to the Docker daemon": "sudo systemctl start docker",
    r"connection refused[^\n]{0,80}?5432": "sudo systemctl start postgresql",
    r"connection refused[^\n]{0,80}?3306": "sudo systemctl start mysql",
    r"connection refused[^\n]{0,80}?6379": "sudo systemctl start redis",
    r"error TS\d+": "npx tsc --noEmit 2>&1 | head -20",
    r'File "([^"\r\n]{1,260}\.py)"[^\n]*\n[^\n]*SyntaxError': "python -m py_compile {file}",
    r"ENOMEM|Cannot allocate memory": "free -h && echo 'System is out of memory'",
    r"disk[^\n]{0,80}?full|No space left on device": "df -h && du -sh /tmp/* | sort -rh | head",
}

# Windows-specific error fixes
WINDOWS_ERROR_FIXES = {
    r"'([^'\r\n]{1,128})'\s+is not recognized as an internal or external command": 'where {0} 2>nul || echo "{0} not found in PATH"',
    r"Access is denied": "runas /user:Administrator {quoted_cmd}",
    r"The process cannot access the file\s+'([^'\r\n]{1,260})'": "handle {file}",
    r"The process cannot access the file": "resmon",
    r"(?:port\s+(\d{1,5})\b[^\n]{0,80}?already in use|actively refused[^\n]{0,40}?:(\d{1,5})\b)": "netstat -ano | findstr :{port}",
    r"port[^\n]{0,80}?already in use|actively refused": "netstat -ano | findstr LISTENING",
    r"docker: error[^\n]{0,80}?Cannot connect": "net start com.docker.service",
}


class SmartErrorRecovery:
    """Return local suggestions without executing commands or calling a model."""

    def __init__(self, is_windows: bool = False):
        self.is_windows = is_windows
        self._error_history: list[dict] = []

    def diagnose(self, command: str, stderr: str, exit_code: int) -> str | None:
        """Analyze stderr and return a safe fix command, or None."""
        if exit_code == 0 or not stderr:
            return None

        bounded_err = stderr[-4096:] if len(stderr) > 4096 else stderr
        fixes = {**ERROR_FIXES, **(WINDOWS_ERROR_FIXES if self.is_windows else {})}

        for pattern, fix_template in fixes.items():
            match = re.search(pattern, bounded_err, re.IGNORECASE)
            if match:
                try:
                    fix = fix_template
                    if "{dirname0}" in fix:
                        raw_path = (match.group(1) or "").strip()
                        parent = os.path.dirname(raw_path)
                        if not parent or _UNSAFE_SHELL_RE.search(parent):
                            continue
                        quoted_parent = f'"{parent}"' if self.is_windows else shlex.quote(parent)
                        fix = fix.replace("{dirname0}", quoted_parent)
                    elif "{0}" in fix:
                        token = (match.group(1) or "").strip()
                        if not token or token.startswith("-") or not _SAFE_IDENT_RE.fullmatch(token):
                            continue
                        fix = fix.replace("{0}", token)
                    if "{port}" in fix:
                        port_val = next((g for g in match.groups() if g and g.isdigit()), "")
                        if not port_val or not (1 <= int(port_val) <= 65535):
                            continue
                        fix = fix.replace("{port}", port_val)
                    if "{file}" in fix:
                        raw_file = (match.group(1) or "").strip() if match.groups() else ""
                        if not raw_file or _UNSAFE_SHELL_RE.search(raw_file):
                            continue
                        quoted_file = f'"{raw_file}"' if self.is_windows else shlex.quote(raw_file)
                        fix = fix.replace("{file}", quoted_file)
                    if "{quoted_cmd}" in fix:
                        cleaned_cmd = (command or "").strip()
                        if not cleaned_cmd or _UNSAFE_SHELL_RE.search(cleaned_cmd):
                            continue
                        fix = fix.replace("{quoted_cmd}", f'"{cleaned_cmd}"')
                    elif "{cmd}" in fix:
                        cleaned_cmd = (command or "").strip()
                        if not cleaned_cmd or _UNSAFE_SHELL_RE.search(cleaned_cmd):
                            continue
                        fix = fix.replace("{cmd}", cleaned_cmd)
                    if re.search(r"\{(?:\d+|port|pid|package|file)\}", fix):
                        continue  # Incomplete templates are not actionable suggestions.
                    self._error_history.append({
                        "command": command, "error": bounded_err[:200],
                        "fix": fix, "time": time.time(),
                    })
                    logger.info("Auto-recovery: %s → %s", pattern, fix)
                    return fix
                except (IndexError, KeyError):
                    continue
        return None

    def get_recovery_stats(self) -> dict:
        return {
            "total_recoveries": len(self._error_history),
            "recent": self._error_history[-5:] if self._error_history else [],
        }

