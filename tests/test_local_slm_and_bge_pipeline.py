# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Contract & integration tests for BGE-Small INT8 ONNX + Qwen2.5-Coder-0.5B Multi-LoRA."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_zero_embeddinggemma_references_remain_in_repo():
    targets = [
        ROOT / "intelligence",
        ROOT / "core",
        ROOT / "llm",
        ROOT / "operations",
        ROOT / "extensions",
        ROOT / "ui",
        ROOT / "scripts",
        ROOT / "tests",
        ROOT / "cpp_engine",
        ROOT / "config.py",
        ROOT / "main.py",
        ROOT / "README.md",
        ROOT / "THIRD_PARTY_NOTICES.md",
        ROOT / "docs" / "MODEL_PROVENANCE.md",
        ROOT / "docs" / "MODEL_PROVENANCE.artifacts.json",
        ROOT / "docs" / "USER_GUIDE.md",
    ]
    self_path = Path(__file__).resolve()
    hits: list[str] = []
    for item in targets:
        files = [item] if item.is_file() else [p for p in item.rglob("*") if p.is_file()]
        for path in files:
            if path.resolve() == self_path or path.suffix.lower() in {".pyc", ".onnx", ".gguf", ".db"}:
                continue
            if "__pycache__" in path.parts:
                continue
            if "embeddinggemma" in path.read_text(encoding="utf-8", errors="ignore").lower():
                hits.append(str(path.relative_to(ROOT)))
    assert not hits, f"Unexpected embeddinggemma matches: {hits}"


def test_bge_manifest_and_slm_integrity_fail_closed(tmp_path):
    from intelligence.model_artifacts import REQUIRED, SLM_FILES, validate_manifest, write_manifest

    for name in REQUIRED | SLM_FILES:
        (tmp_path / name).write_bytes(name.encode("utf-8"))
    manifest = write_manifest(tmp_path, provenance="test-bge-coder05b")
    assert manifest["schema_version"] == 2
    assert manifest["encoding"]["dimension"] == 384
    assert manifest["encoding"]["encoder"] == "bge-small-en-v1.5-int8"
    validate_manifest(tmp_path, require_slm=True)

    (tmp_path / "neuroshell-fixer-lora.gguf").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="SLM artifact integrity check failed"):
        validate_manifest(tmp_path, require_slm=True)


def test_slm_command_validator_blocks_unsafe_and_cross_os_leaks():
    from intelligence.local_slm import validate_generated_command

    ok_ps, _ = validate_generated_command(
        "Get-NetIPAddress -AddressFamily IPv4 | Select-Object InterfaceAlias, IPAddress",
        "powershell",
    )
    assert ok_ps

    bad_nested, _ = validate_generated_command("powershell -Command 'Get-Process | Where {$_.CPU -gt 5}'", "powershell")
    assert not bad_nested

    bad_posix, _ = validate_generated_command("ps aux | head -n 10", "powershell")
    assert not bad_posix

    bad_chain, _ = validate_generated_command("git status && git log -5", "powershell")
    assert not bad_chain


def test_translator_wires_tier2_slm_with_rag_when_native_unresolved(monkeypatch):
    from intelligence.local_slm import SLMTranslation
    from intelligence.native_engine import NativeEngine
    from intelligence.translator import Translator

    monkeypatch.delenv("NEUROSHELL_DISABLE_SLM", raising=False)
    fake_slm = Mock()
    fake_slm.is_available.return_value = True
    fake_slm.translate_command.return_value = SLMTranslation(
        command="ffmpeg -i input.mp4 -vn -ab 192k output.mp3",
        shell="powershell",
        explanation="Extracts audio from input.mp4 to MP3 via ffmpeg.",
        needs_clarification=False,
        latency_ms=85.0,
    )
    monkeypatch.setattr("intelligence.local_slm.get_local_slm", lambda: fake_slm)

    ctx = SimpleNamespace(config=SimpleNamespace(default_shell="powershell"), working_directory=str(ROOT))
    hist = Mock()
    hist.search_commands.return_value = []
    tr = Translator(Mock(is_available=Mock(return_value=False)), ctx, hist)
    tr._native_engine = NativeEngine(ROOT / "models" / "native_ai")

    result = tr.translate("convert video input.mp4 to mp3 audio via ffmpeg")
    assert result.source == "local_slm"
    assert "ffmpeg -i input.mp4" in result.command
    assert fake_slm.translate_command.call_count == 1
    assert fake_slm.translate_command.call_args.kwargs["rag_examples"]


def test_error_fixer_and_ipc_pipe_fall_back_to_local_slm_loras(monkeypatch):
    from core.ipc_server import NamedPipeServer
    from intelligence.error_fixer import ErrorFixer
    from intelligence.local_slm import SLMFix

    monkeypatch.delenv("NEUROSHELL_DISABLE_SLM", raising=False)
    fake_slm = Mock()
    fake_slm.is_available.return_value = True
    fake_slm.fix_error.return_value = SLMFix(
        fix_command="git pull --rebase origin main",
        root_cause="git_non_fast_forward",
        explanation="Rebase before pushing.",
        latency_ms=70.0,
    )
    fake_slm.explain_command.return_value = ("Lists active TCP connections safely without changing state.", 65.0)
    monkeypatch.setattr("intelligence.local_slm.get_local_slm", lambda: fake_slm)

    fixer = ErrorFixer(
        Mock(is_available=Mock(return_value=False)),
        Mock(),
        SimpleNamespace(config=SimpleNamespace(default_shell="bash"), get_context_summary=lambda: "Linux"),
    )
    fix = fixer._llm_fix("error: failed to push some refs to origin (non-fast-forward)", "git push origin main")
    assert fix.fix_command == "git pull --rebase origin main"
    assert fix.provenance and fix.provenance.detail == "local_slm:fixer_lora"

    shell_obj = SimpleNamespace(config=SimpleNamespace(default_shell="powershell"), llm=Mock(is_available=Mock(return_value=False)))
    server = NamedPipeServer(shell_obj)
    try:
        resp_ai = server._handle_request({
            "jsonrpc": "2.0", "id": 1, "method": "ai_pipe",
            "params": {"directive": "@explain", "prompt": "Explain:", "input_text": "netstat -ano"},
        })["result"]
        assert "Lists active TCP connections" in resp_ai["response"]

        resp_fix = server._handle_request({
            "jsonrpc": "2.0", "id": 2, "method": "ai_pipe",
            "params": {"directive": "@fix", "prompt": "", "input_text": "failed to push non-fast-forward"},
        })["result"]
        assert "git pull --rebase origin main" in resp_fix["response"]
    finally:
        server.stop()


def test_live_bge_small_and_qwen_coder_slm_end_to_end():
    from intelligence.local_slm import LocalSLMEngine
    from intelligence.native_engine import NativeEngine

    models_dir = ROOT / "models" / "native_ai"
    if not (models_dir / "bge_small_int8.onnx").is_file():
        pytest.skip("BGE-Small ONNX artifact not yet present")

    native = NativeEngine(models_dir)
    assert native.get_status()["ready"]
    assert native.get_status()["artifacts_verified"]
    rag = native.retrieve_top_k("show mine device ip address", shell="powershell", k=3)
    assert rag and any("IPAddress" in cmd for _, cmd in rag)

    if not (models_dir / "neuroshell-coder-0.5b-q4_k_m.gguf").is_file():
        pytest.skip("Qwen2.5-Coder-0.5B GGUF not yet present")

    old_disable = os.environ.pop("NEUROSHELL_DISABLE_SLM", None)
    slm = LocalSLMEngine(models_dir=models_dir, backend="cpu", ctx_size=512, idle_timeout_s=180)
    try:
        assert slm.is_available()
        tr = slm.translate_command("show top 7 processes by ram", shell="powershell", os_name="Windows", rag_examples=rag)
        assert tr is not None and not tr.needs_clarification and "get-process" in tr.command.lower()
        if sys.platform == "win32" and slm._proc is not None:
            out = subprocess.run(
                [
                    "powershell", "-NoProfile", "-Command",
                    f"Get-Process -Id {slm._proc.pid} | Select-Object WorkingSet64,PrivateMemorySize64 | ConvertTo-Json",
                ],
                capture_output=True, text=True, timeout=5,
            ).stdout.strip()
            mem = json.loads(out)
            assert mem["WorkingSet64"] / (1024 * 1024) <= 525.0
            assert mem["PrivateMemorySize64"] / (1024 * 1024) <= 250.0
        fx = slm.fix_error("git push origin main", "error: failed to push some refs (non-fast-forward)", shell="bash")
        assert fx is not None and "git pull" in fx.fix_command.lower()
        ex, _ = slm.explain_command("Get-NetIPAddress -AddressFamily IPv4", shell="powershell")
        assert len(ex.split()) >= 5
    finally:
        slm.shutdown()
        if old_disable is not None:
            os.environ["NEUROSHELL_DISABLE_SLM"] = old_disable
        assert not slm.is_running()


def test_fix_error_suppresses_identical_noop_command(monkeypatch, tmp_path):
    from intelligence.local_slm import LocalSLMEngine

    slm = LocalSLMEngine(models_dir=tmp_path)
    monkeypatch.setattr(
        slm, "_complete_locked",
        lambda **kwargs: ('{"fix_command":"ps aux","root_cause":"noop","explanation":"unchanged"}', 5.0),
    )
    res = slm.fix_error("ps aux", "Cannot find a parameter", shell="powershell")
    assert res is not None and res.fix_command == ""


def test_slm_command_validator_enforces_5_ecosystems():
    from intelligence.local_slm import validate_generated_command

    # PowerShell rejects expanded POSIX utilities
    for bad in ("wc -l app.py", "du -sh src", "netstat -an | grep 8080", "cat /etc/passwd"):
        ok, _ = validate_generated_command(bad, "powershell")
        assert not ok, f"Expected powershell rejection for {bad!r}"

    # CMD rejects bare PowerShell cmdlets and POSIX tools
    ok_cmd, _ = validate_generated_command("netstat -ano | findstr :8080", "cmd")
    assert ok_cmd
    ok_bad_cmdlet, _ = validate_generated_command("Get-Process | Sort-Object CPU", "cmd")
    assert not ok_bad_cmdlet
    ok_wrapped_cmd, _ = validate_generated_command('powershell -NoProfile -Command "Get-Process"', "cmd")
    assert ok_wrapped_cmd

    # bash rejects PowerShell cmdlets and Windows CMD utilities
    ok_bash, _ = validate_generated_command("ss -tulpn", "bash")
    assert ok_bash
    for bad in ("Get-Process", "ipconfig /all", "taskkill /PID 123 /F"):
        ok, _ = validate_generated_command(bad, "bash")
        assert not ok, f"Expected bash rejection for {bad!r}"

    # zsh (macOS) rejects Linux-only, Windows-only, and PowerShell commands
    ok_zsh, _ = validate_generated_command("lsof -i -P -n | grep LISTEN", "zsh")
    assert ok_zsh
    for bad in ("ss -tulpn", "free -h", "lscpu", "ps aux --sort=-%cpu", "ipconfig", "Get-NetIPAddress"):
        ok, _ = validate_generated_command(bad, "zsh")
        assert not ok, f"Expected zsh rejection for {bad!r}"


def test_local_patterns_zero_cross_os_leaks_and_zsh_routing(tmp_path):
    from intelligence.native_engine import NativeEngine
    from intelligence.translator import Translator

    def make_tr(shell: str) -> Translator:
        ctx = SimpleNamespace(config=SimpleNamespace(default_shell=shell), working_directory=str(tmp_path))
        hist = Mock()
        hist.search_commands.return_value = []
        tr = Translator(Mock(is_available=Mock(return_value=False)), ctx, hist)
        tr._native_engine = NativeEngine(ROOT / "models" / "native_ai")
        return tr

    tr_ps = make_tr("powershell")
    win_expectations = {
        "show cpu info": "Win32_Processor",
        "show gpu info": "Win32_VideoController",
        "show usb devices": "Get-PnpDevice",
        "show block devices": "Get-Disk",
        "show hardware info": "Win32_ComputerSystem",
        "show listening ports": "Get-NetTCPConnection",
        "count lines in app.py": "Measure-Object -Line",
        "count words in README.md": "Measure-Object -Word",
        "show disk usage of src": "Measure-Object -Property Length",
        "show files modified in the last 30 minutes": "AddMinutes(-30)",
        "compress src": "Compress-Archive",
        "extract archive.zip": "Expand-Archive",
        "search for errors in app.log": "Select-String",
    }
    for query, token in win_expectations.items():
        res = tr_ps.translate(query)
        assert token in res.command, f"{query!r} -> {res.command!r}"
        for posix_leak in ("lscpu", "lspci", "lsusb", "lsblk", "ss -tulpn", "wc -", "du -sh", "find . -", "grep "):
            assert posix_leak not in res.command, f"Leaked {posix_leak!r} in {res.command!r}"

    tr_zsh = make_tr("zsh")
    zsh_expectations = {
        "show cpu info": "sysctl",
        "show listening ports": "lsof",
        "show my ip address": "ifconfig",
        "show block devices": "diskutil list",
        "sha256 of README.md": "shasum -a 256",
    }
    for query, token in zsh_expectations.items():
        res = tr_zsh.translate(query)
        assert token in res.command, f"zsh {query!r} -> {res.command!r}"


def test_llm_client_and_slm_lifecycle_controls(monkeypatch, tmp_path):
    from config import Config
    from intelligence.local_slm import LocalSLMEngine, shutdown_local_slm
    from llm.client import LLMClient

    cfg = Config()
    c1 = LLMClient(cfg)
    c2 = LLMClient(cfg.llm)
    assert c1.config is cfg.llm and c2.config is cfg.llm
    assert not c1.health_status()["capabilities"]["generation"]

    engine = LocalSLMEngine(models_dir=tmp_path)
    engine._artifacts_ok = True
    monkeypatch.delenv("NEUROSHELL_DISABLE_SLM", raising=False)
    assert engine.is_available()
    monkeypatch.setenv("NEUROSHELL_DISABLE_SLM", "1")
    assert not engine.is_available()

    shutdown_local_slm()


def test_safety_checker_accepts_exact_cmd_touch_and_rejects_tampered():
    from config import Config
    from intelligence.safety import RiskLevel, SafetyChecker

    checker = SafetyChecker(Config())
    assert checker.check('if not exist "Quarter Two.txt" type nul > "Quarter Two.txt"').risk_level == RiskLevel.SAFE
    assert checker.check('if not exist "a.txt" type nul > "b.txt"').risk_level == RiskLevel.CAUTION
    assert checker.check('if not exist "a.txt" type nul > "a.txt" & del x').risk_level == RiskLevel.CAUTION
    assert checker.check("(Get-Content -LiteralPath app.py | Measure-Object -Line).Lines").risk_level == RiskLevel.SAFE


def test_config_migrates_retired_legacy_model_names(tmp_path):
    from config import Config

    retired = "embedding" + "gemma-2-270m"
    toml_path = tmp_path / "config.toml"
    toml_path.write_text(
        f'[llm]\nprovider = "native"\nmodel = "{retired}"\n'
        f'[nlp]\nspacy_model = "{retired}"\nembedding_model = "{retired}"\n',
        encoding="utf-8",
    )
    cfg = Config()
    cfg._load_toml(toml_path)
    cfg._validate()
    assert cfg.llm.model == "neuroshell-coder-0.5b"
    assert cfg.nlp.spacy_model == "en_core_web_sm"
    assert cfg.nlp.embedding_model == "bge-small-en-v1.5"


def test_ipc_server_runtime_fingerprint_and_client_count():
    from core.ipc_server import NamedPipeServer, _runtime_fingerprint

    fp = _runtime_fingerprint()
    assert len(fp) >= 5
    assert all(len(item) == 3 and item[2] > 0 for item in fp)
    server = NamedPipeServer(SimpleNamespace(config=SimpleNamespace(default_shell="powershell")))
    assert server.active_client_count() == 0


def test_argument_fidelity_guard_catches_number_port_size_and_extension_mismatches():
    from intelligence.local_slm import _deterministic_count_repair, verify_argument_fidelity

    assert not verify_argument_fidelity("show git commit history for the last 5 commits", "git log --oneline -n 10")[0]
    assert _deterministic_count_repair("show git commit history for the last 5 commits", "git log --oneline -n 10") == "git log --oneline -n 5"
    assert verify_argument_fidelity("show git commit history for the last 5 commits", "git log --oneline -n 5")[0]
    assert not verify_argument_fidelity("find pdf files larger than 25 mb", "Get-ChildItem -Filter '*.txt' | Where {$_.Length -gt 25MB}")[0]
    assert not verify_argument_fidelity("find pdf files larger than 25 mb", "Get-ChildItem -Filter '*.pdf' | Where {$_.Length -gt 10MB}")[0]
    assert verify_argument_fidelity("show files changed in the last 3 hours", "find . -type f -mmin -180")[0]
    assert not verify_argument_fidelity("check if port 5432 is open", "Test-NetConnection -ComputerName localhost -Port 8080")[0]
    assert verify_argument_fidelity("check if port 5432 is open", "Test-NetConnection -ComputerName localhost -Port 5432")[0]


def test_workspace_context_snapshot_fast_and_excludes_secrets(tmp_path):
    from intelligence.workspace_snapshot import build_workspace_context

    (tmp_path / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("ref: refs/heads/feat/v2\n", encoding="utf-8")
    (tmp_path / ".env.local").write_text("API_KEY=secret\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    summary = build_workspace_context(tmp_path, last_command="pytest tests/", last_exit_code=1)
    assert "stack=python" in summary
    assert "branch=feat/v2" in summary
    assert "src/" in summary
    assert ".env" not in summary
    assert "last_fail=pytest tests/ (exit 1)" in summary
    assert len(summary) <= 240


def test_personal_semantic_cache_exact_semantic_and_number_guard(tmp_path):
    from intelligence.native_engine import NativeEngine
    from intelligence.personal_cache import PersonalSemanticCache

    models_dir = ROOT / "models" / "native_ai"
    if not (models_dir / "bge_small_int8.onnx").is_file():
        pytest.skip("BGE-Small ONNX artifact not present")

    native = NativeEngine(models_dir)
    cache = PersonalSemanticCache(tmp_path / "history.db")
    ok = cache.record(
        "find pdf files larger than 25 mb",
        "powershell",
        "Get-ChildItem -Recurse -Filter '*.pdf' | Where-Object {$_.Length -gt 25MB}",
        embed_fn=native.embed_text,
    )
    assert ok
    assert not cache.record("delete notes.txt", "powershell", "Remove-Item notes.txt", embed_fn=native.embed_text)

    exact = cache.lookup("find pdf files larger than 25 mb", "powershell", embed_fn=native.embed_text)
    assert exact is not None and "25MB" in exact[0]
    assert cache.lookup("find pdf files larger than 10 mb", "powershell", embed_fn=native.embed_text) is None
    assert cache.lookup("find png files larger than 25 mb", "powershell", embed_fn=native.embed_text) is None
    assert cache.lookup("do not find pdf files larger than 25 mb", "powershell", embed_fn=native.embed_text) is None


def test_ipc_explain_assess_and_record_translation_rpcs(tmp_path, monkeypatch):
    from config import Config
    from core.context import ContextManager
    from core.history import HistoryStore
    from core.ipc_server import NamedPipeServer
    from intelligence.safety import SafetyChecker
    from intelligence.translator import Translator
    from llm.client import LLMClient

    monkeypatch.setenv("NEUROSHELL_DISABLE_SLM", "1")
    cfg = Config()
    cfg.default_shell = "powershell"
    hist = HistoryStore(tmp_path / "history.db")
    tr = Translator(LLMClient(cfg), ContextManager(cfg), hist)
    shell_obj = SimpleNamespace(config=cfg, safety=SafetyChecker(cfg), translator=tr, edition="standard")
    server = NamedPipeServer(shell_obj)
    try:
        t_resp = server._handle_request({
            "jsonrpc": "2.0", "id": 2, "method": "translate",
            "params": {"query": "list files", "cwd": str(tmp_path), "shell": "powershell"},
        })["result"]
        assert t_resp["source"] == "local" and "latency_ms" in t_resp

        exp_resp = server._handle_request({
            "jsonrpc": "2.0", "id": 18, "method": "explain_command",
            "params": {"command": "Get-Process", "shell": "powershell"},
        })["result"]
        assert exp_resp["source"] in {"explainer:offline", "heuristic"}
        assert "process" in exp_resp["explanation"].lower() or "powershell" in exp_resp["explanation"].lower()

        exp_unk = server._handle_request({
            "jsonrpc": "2.0", "id": 181, "method": "explain_command",
            "params": {"command": "custombinary_xyz --dry-run", "shell": "powershell"},
        })["result"]
        assert exp_unk["source"] == "heuristic" and "powershell" in exp_unk["explanation"].lower()

        assess_bad = server._handle_request({
            "jsonrpc": "2.0", "id": 20, "method": "assess_command",
            "params": {"command": "format C: /q", "cwd": str(tmp_path), "shell": "powershell"},
        })["result"]
        assert assess_bad["risk_level"] == "BLOCKED" and not assess_bad["allowed"]

        rec = server._handle_request({
            "jsonrpc": "2.0", "id": 19, "method": "record_translation",
            "params": {"query": "show pdf files over 25 mb", "command": "Get-ChildItem -Filter '*.pdf'", "cwd": str(tmp_path), "shell": "powershell", "exit_code": 0},
        })["result"]
        assert rec["recorded"] is True
        cached = tr._try_personal_cache("show pdf files over 25 mb")
        assert cached is not None and cached.source == "personal_cache"
    finally:
        server.stop()


def test_multistep_planner_validation_translator_and_ipc_fail_closed(tmp_path, monkeypatch):
    from config import Config
    from core.context import ContextManager
    from core.history import HistoryStore
    from core.ipc_server import NamedPipeServer
    from intelligence.local_slm import LocalSLMEngine, SLMPlan, SLMPlanStep
    from intelligence.safety import SafetyChecker
    from intelligence.translator import Translator
    from llm.client import LLMClient

    slm = LocalSLMEngine(models_dir=tmp_path)
    # Invalid cross-OS command in any step fails closed
    monkeypatch.setattr(
        slm,
        "_complete_locked",
        lambda **kwargs: ('{"steps":[{"command":"mkdir -p work","explanation":"mk"},{"command":"ps aux","explanation":"ps"}],"needs_clarification":false}', 5.0),
    )
    assert slm.plan_steps("create folder work and then show processes", shell="powershell", os_name="Windows") is None

    # Valid PowerShell steps succeed
    monkeypatch.setattr(
        slm,
        "_complete_locked",
        lambda **kwargs: ('{"steps":[{"command":"New-Item -ItemType Directory -Path work -Force","explanation":"Create folder"},{"command":"New-Item -ItemType File -Path work/notes.txt -Force","explanation":"Create file"}],"needs_clarification":false}', 12.0),
    )
    plan = slm.plan_steps("create folder work and then create notes.txt", shell="powershell", os_name="Windows")
    assert plan is not None and not plan.needs_clarification and len(plan.steps) == 2

    # Translator respects NEUROSHELL_DISABLE_SLM=1 abstention contract
    cfg = Config()
    cfg.default_shell = "powershell"
    tr = Translator(LLMClient(cfg), ContextManager(cfg), HistoryStore(tmp_path / "h.db"))
    monkeypatch.setenv("NEUROSHELL_DISABLE_SLM", "1")
    abstained = tr.translate("create a folder called work and then create a file called notes.txt inside it")
    assert not abstained.command and abstained.needs_disambiguation

    # When enabled, Translator builds verified multi-step plan & IPC assesses every step
    monkeypatch.delenv("NEUROSHELL_DISABLE_SLM", raising=False)
    fake_slm = Mock()
    fake_slm.is_available.return_value = True
    fake_slm.plan_steps.return_value = SLMPlan(
        steps=[
            SLMPlanStep("New-Item -ItemType Directory -Path work -Force", "Create folder work"),
            SLMPlanStep("New-Item -ItemType File -Path work/notes.txt -Force", "Create notes.txt"),
        ],
        needs_clarification=False,
        explanation="Multi-step plan (2 steps)",
        latency_ms=42.0,
    )
    monkeypatch.setattr("intelligence.local_slm.get_local_slm", lambda: fake_slm)
    server = NamedPipeServer(SimpleNamespace(config=cfg, safety=SafetyChecker(cfg), translator=tr, edition="standard"))
    try:
        resp = server._handle_request({
            "jsonrpc": "2.0", "id": 2, "method": "translate",
            "params": {
                "query": "create a folder called work and then create a file called notes.txt inside it",
                "cwd": str(tmp_path), "shell": "powershell",
            },
        })["result"]
        assert resp["is_multi_step"] is True
        assert resp["needs_confirmation"] is True
        assert resp["source"] == "local_slm_multi"
        assert len(resp["steps"]) == 2
        assert all(st["risk_level"] in {"SAFE", "CAUTION", "DANGER"} for st in resp["steps"])

        # Any BLOCKED step rejects the entire multi-step plan
        fake_slm.plan_steps.return_value = SLMPlan(
            steps=[
                SLMPlanStep("New-Item -ItemType Directory -Path work -Force", "Create folder"),
                SLMPlanStep("format C: /q", "Format drive"),
            ],
            needs_clarification=False,
        )
        blocked_resp = server._handle_request({
            "jsonrpc": "2.0", "id": 2, "method": "translate",
            "params": {"query": "create work and then format disk", "cwd": str(tmp_path), "shell": "powershell"},
        })["result"]
        assert blocked_resp["risk_level"] == "BLOCKED" and not blocked_resp["command"]
    finally:
        server.stop()
