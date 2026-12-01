"""Regression coverage for the consequential failures found in the production audit."""
import subprocess
import sys
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from config import Config
from core.command_policy import ApprovalStore, CommandPlan, assess_command
from intelligence.action_contract import render_slots
from intelligence.native_engine import NativeEngine
from intelligence.safety import SafetyChecker


@pytest.fixture
def fallback_engine(tmp_path):
    return NativeEngine(models_dir=tmp_path)


@pytest.mark.parametrize("query", [
    "create directory logs",
    "show stopped docker containers without removing them",
    "do not remove stopped docker containers and unused images",
    "show which process uses port 8080 without killing it",
    "explain what git reset does", "delete branch",
    "find log files older than 7 days and delete them",
    "remove dangling docker images only",
])
def test_unsupported_or_constrained_request_never_selects_destructive_action(fallback_engine, query):
    result = fallback_engine.translate(query)
    assert result is None or not result.is_destructive


def test_native_missing_tokenizer_fails_closed(fallback_engine):
    with pytest.raises(RuntimeError, match="tokenizer"):
        fallback_engine._tokenize("hello")
    assert fallback_engine.get_status()["backend"] == "keyword_only"
    assert not fallback_engine.get_status()["ready"]


def test_native_directory_override(monkeypatch, tmp_path):
    monkeypatch.setenv("NEUROSHELL_MODEL_DIR", str(tmp_path))
    assert NativeEngine().models_dir == tmp_path


def test_required_slots_and_shell_syntax():
    with pytest.raises(ValueError, match="Missing"):
        render_slots("git checkout {branch}", {})
    with pytest.raises(ValueError):
        render_slots("echo {file}", {"file": "a;echo injected"})
    with pytest.raises(ValueError):
        render_slots("listen {port}", {"port": "65536"})
    assert render_slots("tar -czf {out}.tar.gz {dir}", {"out": "backup", "dir": "my project"}) == "tar -czf backup.tar.gz 'my project'"


def test_archive_path_and_name_extraction(fallback_engine):
    slots = fallback_engine._extract_slots('compress folder "C:\\My Projects\\demo" into archive backup.tar.gz')
    assert slots["dir"] == r"C:\My Projects\demo"
    assert slots["out"] == "backup"


@pytest.mark.parametrize("command", ["docker container prune -f", "docker image prune -a -f",
                                     "gh repo delete user/repo --yes", "Stop-Process -Id 123 -Force"])
def test_destructive_commands_always_require_review(command):
    decision = assess_command(CommandPlan(command, ".", "powershell"), SafetyChecker(Config()))
    assert decision.needs_confirmation
    assert decision.risk_level != "SAFE"


def test_missing_safety_assessor_blocks():
    assert not assess_command(CommandPlan("echo hello", ".", "bash"), None).allowed


def test_approval_is_bound_to_immutable_plan_and_one_use(tmp_path):
    store = ApprovalStore()
    plan = CommandPlan("echo original", str(tmp_path), "bash")
    token = store.issue(plan)
    assert store.consume(token, str(tmp_path), "bash") is plan
    assert store.consume(token, str(tmp_path), "bash") is None
    token = store.issue(plan)
    assert store.consume(token, str(tmp_path), "powershell") is None
    expired = ApprovalStore(ttl=-1)
    assert expired.consume(expired.issue(plan), str(tmp_path), "bash") is None


def test_retired_correction_memory_does_not_create_state(tmp_path):
    from intelligence.recursive_learner import RecursiveLearner
    from core.retired_cyber import RetiredCyberError
    with pytest.raises(RetiredCyberError):
        RecursiveLearner(db_path=tmp_path / 'retired.db')
    assert not (tmp_path / 'retired.db').exists()


def test_streaming_deadline_for_silent_child():
    from core.executor import ResourceUsage, ShellExecutor
    executor = ShellExecutor(Config())
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    started = time.time()
    result = executor._execute_with_streaming(child, "audit sleep", "python", started, .2,
                                              lambda text: None, None, ResourceUsage())
    assert result.was_timeout
    assert time.time() - started < 3
    assert child.poll() is not None


def test_both_output_streams_are_bounded():
    from core.executor import ResourceUsage, ShellExecutor
    executor = ShellExecutor(Config())
    executor.MAX_OUTPUT_BUFFER = 1024
    child = subprocess.Popen([sys.executable, "-c", "import sys; print('x'*5000); print('y'*5000,file=sys.stderr)"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    result = executor._execute_with_streaming(child, "audit output", "python", time.time(), 5, None, None, ResourceUsage())
    assert result.exit_code == 0
    assert len(result.stdout) + len(result.stderr) < 1200
    assert "truncated" in result.stderr


def test_airgap_does_not_call_cloud(monkeypatch):
    from llm.client import LLMClient
    cfg = Config()
    cfg.llm.airgap_mode = True
    client = LLMClient(cfg)
    client._get_native_engine = lambda: SimpleNamespace(translate=lambda q: None)
    client._groq_available = True
    cloud = Mock(side_effect=AssertionError("Cloud must not run"))
    client._groq_generate = cloud
    assert not client.generate("unsupported request").success
    assert not client.generate_streaming("unsupported request").success
    cloud.assert_not_called()


def test_repairs_receive_safety_checks():
    from intelligence.agent import AgentPlan, AgentPlanner, AgentStep
    executor = Mock(cwd=".")
    executor.execute.return_value = SimpleNamespace(exit_code=1, stdout="", stderr="failure")
    planner = AgentPlanner(executor=executor, safety_checker=SafetyChecker(Config()))
    planner._capture_git_snapshot = lambda: ""
    planner._diagnose_and_heal = lambda *args: "gh repo delete user/repo --yes"
    with pytest.raises(RuntimeError, match="retired"):
        planner.execute_plan(AgentPlan("test", [AgentStep(1, "shell", "echo test")]))
    executor.execute.assert_not_called()


def test_csv_export_works():
    from ui.table_data import ScrapedTable
    assert "a\r\nb\r\n" == ScrapedTable(headers=["a"], rows=[["b"]]).to_csv()


def test_fallback_embeddings_keep_fixed_coordinates(monkeypatch):
    from nlp.embeddings import EmbeddingModel, cosine_similarity
    model = EmbeddingModel()
    model._loaded = True
    assert cosine_similarity(model.embed("cat"), model.embed("dog")) != 1.0
    model.fit_tfidf(["cat dog"])
    assert model.embed("cat").shape == model.embed("new words").shape




