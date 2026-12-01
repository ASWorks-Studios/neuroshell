"""Regressions for UX quoting, false safety flags, SmartOpen, and plain-English routing."""
from __future__ import annotations

import os
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from config import Config
from core.ipc_server import NamedPipeServer
from core.session_state import SessionState
from intelligence.action_contract import clarification_reason
from intelligence.native_engine import NativeEngine
from intelligence.request_language import normalize_request
from intelligence.safety import RiskLevel, SafetyChecker
from intelligence.smart_open import SmartOpenEngine
from intelligence.translator import WINDOWS_OVERRIDES, Translator


def _make_translator(tmp_path: Path, shell: str = "powershell") -> Translator:
    context = SimpleNamespace(
        config=SimpleNamespace(default_shell=shell),
        working_directory=str(tmp_path),
    )
    history = Mock()
    history.search_commands.return_value = []
    llm = SimpleNamespace(is_available=lambda: False)
    instance = Translator(llm, context, history)
    instance._try_smart_open = Mock(return_value=None)
    instance._try_phrase_dictionary = Mock(return_value=None)
    return instance


@pytest.mark.parametrize(
    "command",
    [
        (
            "Get-Process | Sort-Object WorkingSet64 -Descending | "
            "Select-Object -First 5 Name, Id, "
            "@{N='Memory(MB)';E={[math]::Round($_.WorkingSet64/1MB, 2)}}, "
            "@{N='CPU(s)';E={[math]::Round($_.CPU, 2)}} | Format-Table -AutoSize"
        ),
        (
            "Get-CimInstance Win32_OperatingSystem | "
            "Select-Object @{Name='TotalGB';Expression={[math]::Round($_.TotalVisibleMemorySize/1MB,2)}},"
            "@{Name='FreeGB';Expression={[math]::Round($_.FreePhysicalMemory/1MB,2)}}"
        ),
        "netsh wlan show profiles",
        "find . -maxdepth 1 -type f -exec wc -l {} +",
        "(Get-ChildItem -Recurse -Filter *.py | Get-Content | Measure-Object -Line).Lines",
        "Get-Process | Sort-Object CPU -Descending | Select-Object -First 5 | Format-Table -AutoSize",
    ],
)
def test_readonly_commands_and_format_table_are_safe_offline(command: str) -> None:
    cfg = Config()
    checker = SafetyChecker(cfg, llm_client=SimpleNamespace(is_available=lambda: False))
    result = checker.check(command)
    assert result.risk_level == RiskLevel.SAFE, f"{command} -> {result.risk_level}: {result.reason}"


@pytest.mark.parametrize(
    "command,expected_risk",
    [
        ("format C: /fs:NTFS", RiskLevel.BLOCKED),
        ("(python task.py)", RiskLevel.CAUTION),
        ("find . -exec rm -rf {} +", RiskLevel.DANGER),
        ("netsh advfirewall set allprofiles state off", RiskLevel.CAUTION),
    ],
)
def test_destructive_or_mutating_variants_remain_flagged(command: str, expected_risk: RiskLevel) -> None:
    checker = SafetyChecker(Config(), llm_client=SimpleNamespace(is_available=lambda: False))
    result = checker.check(command)
    assert result.risk_level == expected_risk


def test_ipc_diagnose_error_strips_blocked_autofix() -> None:
    cfg = Config()
    safety = SafetyChecker(cfg)
    stub_fixer = SimpleNamespace(
        fix=lambda output, cmd: SimpleNamespace(
            fix_command="format C: /q",
            explanation="destructive suggestion",
            root_cause="syntax",
            confidence=0.9,
        )
    )
    shell = SimpleNamespace(config=cfg, safety=safety, fixer=stub_fixer, llm=None, history=None, context=None, edition="standard")
    shell.session_state = SessionState(shell)
    server = NamedPipeServer(shell)
    parsed = server._process_raw_json(
        '{"jsonrpc":"2.0","id":1,"method":"diagnose_error","params":{"command":"bad","output":"err","exit_code":1}}'
    )
    assert isinstance(parsed, dict)
    assert parsed["result"]["auto_fix"] == ""


def test_windows_overrides_have_no_nested_ps_or_deleted_quotes() -> None:
    for pattern, template in WINDOWS_OVERRIDES.items():
        lower = template.lower()
        assert not (lower.startswith("powershell -noprofile -command") and "$_." in template), (
            f"Nested $_ inside powershell -Command in pattern {pattern!r}: {template!r}"
        )
        assert "''" not in template, f"Empty doubled quote artifact in pattern {pattern!r}: {template!r}"


def test_top_memory_vs_cpu_sorting_and_content_search_precedence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("platform.system", lambda: "Windows")
    t = _make_translator(tmp_path, shell="powershell")
    t._native_engine = Mock(translate=Mock(return_value=None), get_status=Mock(return_value={"ready": True}))

    mem = t.translate("show top 5 memory consuming processes")
    assert "Sort-Object WorkingSet64 -Descending" in mem.command
    assert "Format-Table -AutoSize" in mem.command
    assert not mem.command.lower().startswith("powershell -noprofile -command")

    cpu = t.translate("show top 5 cpu consuming processes")
    assert "Sort-Object CPU -Descending" in cpu.command
    assert not cpu.command.lower().startswith("powershell -noprofile -command")

    large = t.translate("find large files")
    assert "Select-String" not in (large.command or "")
    assert "findstr" not in (large.command or "")


def test_smart_open_tar_gz_routes_to_tar(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    archive = tmp_path / "release.tar.gz"
    archive.write_bytes(b"")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("platform.system", lambda: "Windows")
    engine = SmartOpenEngine()
    res = engine.try_resolve("extract release.tar.gz")
    assert res is not None
    assert "tar -xz" in res.command
    assert "Expand-Archive" not in res.command


def test_request_language_and_contract_accept_casual_queries() -> None:
    assert normalize_request("hey show me my public ip") == "show my public ip"
    assert normalize_request("could you please check free disk space") == "check free disk space"
    assert not clarification_reason("what is my public ip")
    assert not clarification_reason("what is memory usage")
    assert not clarification_reason("check if port 8000 is open on localhost")
    assert not clarification_reason("what is hogging my cpu")
    assert not clarification_reason("what is eating my memory")
    assert bool(clarification_reason("what is docker"))


def test_native_engine_slot_extraction_and_casual_queries() -> None:
    models_dir = Path(__file__).resolve().parents[1] / "models" / "native_ai"
    engine = NativeEngine(models_dir=str(models_dir))
    slots_py = engine._extract_slots("count lines of python files")
    assert slots_py.get("ext") == "py"

    slots_large = engine._extract_slots("find large files")
    assert "ext" not in slots_large

    slots_svc = engine._extract_slots("restart service nginx")
    assert slots_svc.get("svc") == "nginx" and slots_svc.get("service") == "nginx"

    slots_file = engine._extract_slots("compute sha256 hash of README.md")
    assert slots_file.get("file") == "README.md"

    status = engine.get_status()
    if status.get("ready"):
        expected = {
            "what is my ram usage": "sys_memory_usage",
            "which processes are eating my memory": "proc_top_memory",
            "what is hogging my cpu": "proc_top_cpu",
            "what is eating my memory": "proc_top_memory",
            "which processes use the most cpu": "proc_top_cpu",
            "display top ram consuming processes": "proc_top_memory",
            "how much hard drive space do i have left": "sys_free_disk_space",
            "check available ram on my machine": "sys_memory_usage",
            "how much disk space is left": "sys_free_disk_space",
            "what is my public ip": "net_get_public_ip",
        }
        for query, action_id in expected.items():
            res = engine.translate(query, shell="powershell")
            assert res is not None and res.action_id == action_id, f"{query!r} -> {res}"


def test_live_native_host_executes_ps_scriptblocks_cleanly(tmp_path: Path) -> None:
    host_env = os.environ.get("NEUROSHELL_TEST_HOST")
    host = Path(host_env) if host_env else Path("neuroshell/NeuroShell.exe")
    if not host.exists():
        pytest.skip("Built NeuroShell executable not available")

    t = _make_translator(tmp_path, shell="powershell")
    queries = [
        ("show top 5 memory consuming processes", "Memory(MB)"),
        ("show top 5 cpu consuming processes", "CPU(s)"),
        ("show current ram memory usage in human readable format", "TotalGB"),
        ("check free disk space on all mounted drives in human readable format", "Free(GB)"),
    ]

    with tempfile.TemporaryDirectory(prefix="nsh_ux_") as state:
        root = Path(state)
        data_dir = root / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        endpoint = rf"\\.\pipe\nsh_ux_{uuid.uuid4().hex}" if os.name == "nt" else str(root / "ipc.sock")
        old_data = os.environ.get("NEUROSHELL_DATA_DIR")
        os.environ["NEUROSHELL_DATA_DIR"] = str(data_dir)
        cfg = Config()
        stub = SimpleNamespace(config=cfg, safety=SafetyChecker(cfg), edition="standard")
        stub.session_state = SessionState(stub)
        server = NamedPipeServer(
            stub,
            pipe_name=endpoint if os.name == "nt" else None,
            socket_path=Path(endpoint) if os.name != "nt" else None,
        )
        env = dict(
            os.environ,
            NEUROSHELL_IPC_ENDPOINT=endpoint,
            NEUROSHELL_DATA_DIR=str(data_dir),
            HF_HUB_OFFLINE="1",
            TRANSFORMERS_OFFLINE="1",
        )
        try:
            server.start()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if os.name == "nt":
                    import ctypes
                    if ctypes.windll.kernel32.WaitNamedPipeW(endpoint, 50):
                        break
                elif Path(endpoint).exists():
                    break
                time.sleep(0.02)

            for query, header in queries:
                tr = t.translate(query)
                assert tr.command, f"No translation for {query!r}"
                proc = subprocess.run(
                    [str(host.resolve()), "--shell", "powershell", "-c", tr.command],
                    cwd=root,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=20,
                )
                assert proc.returncode == 0, f"{query!r} stderr={proc.stderr!r}"
                assert "ParserError" not in proc.stderr
                assert "MissingEndParenthesisInMethodCall" not in proc.stderr
                assert header in proc.stdout, f"Missing {header!r} in stdout={proc.stdout!r}"
        finally:
            server.stop()
            if old_data is None:
                os.environ.pop("NEUROSHELL_DATA_DIR", None)
            else:
                os.environ["NEUROSHELL_DATA_DIR"] = old_data
