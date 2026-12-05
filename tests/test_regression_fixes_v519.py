"""Regression tests covering v5.19 bug fixes across translation, IPC, safety, explainer, error fixer, and pager."""
from __future__ import annotations

import io
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from core.ipc_server import NamedPipeServer
from intelligence.action_contract import render_slots
from intelligence.error_fixer import ErrorFixer
from intelligence.explainer import Explainer
from intelligence.local_slm import validate_generated_command, verify_argument_fidelity
from intelligence.native_engine import NativeEngine
from intelligence.smart_open import SmartOpenEngine
from intelligence.translator import Translator
from operations.pager import TerminalPager


def _make_translator(tmp_path: Path, shell: str = "powershell") -> Translator:
    ctx = SimpleNamespace(config=SimpleNamespace(default_shell=shell), working_directory=str(tmp_path))
    hist = Mock()
    hist.search_commands.return_value = []
    hist.get_recent.return_value = []
    t = Translator(None, ctx, hist)
    t._native_engine = Mock(translate=Mock(return_value=None), get_status=Mock(return_value={"ready": True}))
    return t


def test_smart_open_respects_shell_dialect_on_archive_and_github(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "mydir").mkdir()
    (tmp_path / "archive.zip").write_bytes(b"PK")
    monkeypatch.setattr("platform.system", lambda: "Windows")

    eng_ps = SmartOpenEngine(shell="powershell")
    eng_ps.working_directory = str(tmp_path)
    assert "Compress-Archive" in eng_ps.try_resolve("compress mydir into zip").command
    assert "Expand-Archive" in eng_ps.try_resolve("extract archive.zip").command

    eng_cmd = SmartOpenEngine(shell="cmd")
    eng_cmd.working_directory = str(tmp_path)
    assert 'powershell -NoProfile -Command "Compress-Archive' in eng_cmd.try_resolve("compress mydir into zip").command

    monkeypatch.setattr(SmartOpenEngine, "_has_posix_archive_tool", classmethod(lambda cls, tool, is_win: True))
    eng_bash = SmartOpenEngine(shell="bash")
    eng_bash.working_directory = str(tmp_path)
    zip_res = eng_bash.try_resolve("compress mydir into zip")
    unzip_res = eng_bash.try_resolve("extract archive.zip")
    assert zip_res is not None and zip_res.command.startswith("zip -r ")
    assert unzip_res is not None and unzip_res.command.startswith("unzip ")

    open_gh = eng_ps.try_resolve("open github repo torvalds/linux")
    assert open_gh is not None and "https://github.com/torvalds/linux" in open_gh.command

    clone_poss = eng_ps.try_resolve("clone someone's repo torvalds/linux")
    assert clone_poss is not None and clone_poss.command == "git clone -- https://github.com/torvalds/linux.git"


def test_translator_local_actions_and_code_runner(tmp_path: Path) -> None:
    t = _make_translator(tmp_path, shell="powershell")

    assert t.translate("what is the current directory").command == "Get-Location"
    assert t.translate("read Cargo.toml").command == "Get-Content -LiteralPath Cargo.toml"
    assert t.translate("kill process 1234").command == "taskkill /PID 1234 /F"
    assert t.translate("kill process chrome").command == "taskkill /IM chrome.exe /F"

    quoted = t.translate('run "my script.py"')
    assert "operations.code_runner" in quoted.command
    assert "my script.py" in quoted.command

    # Bare "help" must never synthesize fake python telemetry commands
    help_res = t.translate("help")
    assert "telemetr" not in (help_res.command or "").lower()


def test_slm_validation_and_argument_fidelity_boundaries() -> None:
    assert not validate_generated_command("Get-ChildItem && echo ok", "powershell")[0]
    assert not validate_generated_command("which python", "powershell")[0]
    assert not validate_generated_command("echo a; sort -u b.txt", "powershell")[0]
    assert not validate_generated_command("mkdir -p foo/bar", "powershell")[0]
    assert validate_generated_command("dir /s /b *.py", "cmd")[0]
    assert not validate_generated_command("dir /s /b *.py", "powershell")[0]

    # Extension fidelity uses boundaries: .rs != powershell, .md != cmd
    assert not verify_argument_fidelity("open .rs files", "powershell -Command Get-ChildItem")[0]
    assert not verify_argument_fidelity("open .md files", "cmd /c dir")[0]
    assert verify_argument_fidelity("read main.c", "Get-Content main.c")[0]
    assert verify_argument_fidelity("open my notes.txt", 'Get-Content "my notes.txt"')[0]


def test_render_slots_and_native_slot_extraction() -> None:
    rendered = render_slots("{out}.exe", {"out": "my app"}, windows=True, shell="powershell")
    assert rendered == "'my app.exe'"

    ne = NativeEngine()
    assert "port" not in ne._extract_slots("at 12:30 show disk usage")
    assert "host" not in ne._extract_slots("put logs into app")
    assert ne._extract_slots("inspect main.dart").get("file") == "main.dart"


def test_explainer_and_error_fixer_diagnostics() -> None:
    exp = Explainer()
    assert "PowerShell" in exp.explain("Get-ChildItem -Force").summary
    assert "ZIP" in exp.explain("Compress-Archive -Path a -DestinationPath a.zip").summary
    assert "processes" in exp.explain("taskkill /PID 1234 /F").summary
    assert "GitHub" in exp.explain("gh pr status").summary

    hist = Mock(find_fix=Mock(return_value=None))
    fixer = ErrorFixer(None, hist, Mock())
    unk = fixer.fix("completely unrecognized failure xyz123", "weirdcmd", shell="powershell")
    assert unk.fix_command == ""
    assert unk.confidence == 0.0


def test_ipc_msys_wsl_cwd_and_offline_explain_diagnose(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NEUROSHELL_DISABLE_SLM", "1")
    # Normal POSIX path works cleanly when shell is bash (WSL container path fallback)
    norm_host, logical = NamedPipeServer._normalize_ipc_cwd("/home/dev/project", "bash")
    assert Path(norm_host).resolve() == tmp_path.resolve()
    assert logical == "/home/dev/project"

    # Relative path is still rejected on slash endpoint
    translator = _make_translator(tmp_path, shell="powershell")
    app = SimpleNamespace(
        config=SimpleNamespace(default_shell="powershell"),
        translator=translator,
        safety=None,
        _handle_slash_command=Mock(return_value=True),
    )
    server = NamedPipeServer(app)
    bad_slash = server._handle_request({
        "jsonrpc": "2.0",
        "method": "slash",
        "params": {"command": "/help", "cwd": "relative_dir"},
        "id": 1,
    })
    assert bad_slash["result"]["handled"] is False

    # Offline explainer fallback
    expl = server._handle_request({
        "jsonrpc": "2.0",
        "method": "explain_command",
        "params": {"command": "Get-ChildItem -Force", "shell": "powershell"},
        "id": 2,
    })
    assert "PowerShell" in expl["result"]["explanation"]

    # Unknown error returns low/zero confidence and empty auto_fix
    app.fixer = ErrorFixer(None, Mock(find_fix=Mock(return_value=None)), Mock())
    diag = server._handle_request({
        "jsonrpc": "2.0",
        "method": "diagnose_error",
        "params": {"command": "weirdcmd", "output": "totally unknown xyz999", "exit_code": 1, "shell": "powershell"},
        "id": 3,
    })
    assert diag["result"]["auto_fix"] == ""
    assert diag["result"]["confidence"] == 0.0


def test_pager_handles_empty_input_and_conpty_escape_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    empty_pager = TerminalPager("")
    empty_pager._move_cursor(5, 10)
    assert empty_pager.selected_line == 0
    assert empty_pager.top_line == 0

    pager = TerminalPager("line0\nline1\nline2")
    # Down arrow ConPTY escape sequence followed by 'q'
    keys = iter([b"\x1b", b"[", b"B", b"q"])
    kbhits = iter([True, True, False])
    fake_msvcrt = SimpleNamespace(
        getch=lambda: next(keys),
        kbhit=lambda: next(kbhits, False),
    )
    monkeypatch.setitem(sys.modules, "msvcrt", fake_msvcrt)
    monkeypatch.setattr(pager, "_render", lambda cols, rows: None)
    monkeypatch.setattr(sys, "stdout", io.StringIO())
    pager._run_windows_loop()
    assert pager.selected_line == 1
    assert pager.is_running is False
