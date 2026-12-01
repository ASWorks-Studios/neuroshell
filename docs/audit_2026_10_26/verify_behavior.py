"""Isolated audit probes. Generated commands are never executed.

The sole real child process sleeps for 1.2 seconds to test streaming timeouts.
Server execution and cloud calls are mocked; user state is redirected to a temp path.
"""
import json
import logging
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"


def probes():
    report = {}
    from config import Config
    from core.executor import ResourceUsage, ShellExecutor
    from core.ipc_server import NamedPipeServer
    from intelligence.native_engine import NativeEngine
    from intelligence.recursive_learner import RecursiveLearner
    from intelligence.safety import SafetyChecker
    from intelligence.translator import TranslationResult, Translator
    from llm.client import LLMClient, LLMResponse
    engine = NativeEngine(ROOT / "models/native_ai")
    history = MagicMock()
    history.search.return_value = []
    translator = Translator(None, MagicMock(), history)
    translator._native_engine = engine
    translator._check_history_cache = lambda text: None
    safety = SafetyChecker(Config())
    report["full_translator"] = []
    for q in ["create directory logs",
              "show stopped docker containers without removing them",
              "find all log files older than 30 days but do not delete them",
              "show which process uses port 8080 without killing it",
              "explain what git reset does", "delete branch", "delete branch feature/old"]:
        result = translator.translate(q)
        assessment = safety.check(result.command)
        report["full_translator"].append({"query": q, "command": result.command,
            "confidence": result.confidence, "source": result.source,
            "is_destructive": result.is_destructive, "risk": assessment.risk_level.value,
            "needs_confirmation": assessment.needs_confirmation})

    ipc = NamedPipeServer(SimpleNamespace(edition="standard", safety=safety, translator=translator))
    report["ipc_metadata"] = [ipc._dispatch_method("translate", {"query": q}) for q in
                               ["delete repo user/repo", "delete branch feature/old"]]
    ipc._pool.shutdown(wait=True)

    from intelligence.agent import AgentPlan, AgentPlanner, AgentStep
    fake_exec = MagicMock()
    fake_exec.execute.side_effect = [SimpleNamespace(exit_code=1, stdout="", stderr="failure"),
                                    SimpleNamespace(exit_code=0, stdout="", stderr=""),
                                    SimpleNamespace(exit_code=0, stdout="ok", stderr="")]
    fake_safety = MagicMock()
    fake_safety.check.return_value = SimpleNamespace(risk_level=SimpleNamespace(value="SAFE"))
    agent = AgentPlanner(executor=fake_exec, safety_checker=fake_safety)
    agent._capture_git_snapshot = lambda: ""
    agent._diagnose_and_heal = lambda *args: "AUDIT_REMEDIATION_NEEDS_REVIEW"
    agent.execute_plan(AgentPlan("audit", [AgentStep(1, "shell", "AUDIT_INITIAL_STEP")]))
    report["agent_remediation_gate"] = {"executed_mock": [x.args[0] for x in fake_exec.execute.call_args_list],
                                         "safety_checked": [x.args[0] for x in fake_safety.check.call_args_list]}
    agent2 = AgentPlanner(llm_client=SimpleNamespace(generate=lambda *args: LLMResponse(
        text="echo audit", model="mock", latency_ms=0)))
    report["agent_llm_repair_type_mismatch"] = agent2._diagnose_and_heal("audit", "unclassified failure")
    with patch.object(translator, "_native_engine", SimpleNamespace(translate=lambda q: SimpleNamespace(
        command="echo " + "x" * 2100, action_id="audit", confidence=.99, explanation="audit", is_destructive=False))):
        unsafe = translator._try_native_engine("audit")
        report["sanitizer_rejection_ignored"] = {"returned_command_length": len(unsafe.command) if unsafe else 0}

    learner = RecursiveLearner(Path.home() / "learned.db")
    learner.consolidate_success("ping 192.0.2.1", "ping 192.0.2.1", "ping -c 1 192.0.2.1")
    report["recall_wrong_target"] = {"query": "ping 192.0.2.2", "result": learner.get_cached_fix("ping 192.0.2.2")}
    with patch("intelligence.recursive_learner.time.time", return_value=12345):
        try:
            learner.consolidate_success("same query", "original", "first result")
            learner.consolidate_success("same query", "original", "second result")
            report["recall_collision"] = "none"
        except Exception as exc:
            report["recall_collision"] = f"{type(exc).__name__}: {exc}"

    client = LLMClient.__new__(LLMClient)
    client.config = SimpleNamespace(provider="native", model="embeddinggemma-2-270m", airgap_mode=True)
    client._get_native_engine = lambda: SimpleNamespace(translate=lambda q: None)
    client._groq_available = True
    invoked = []
    def fake_cloud(*args):
        invoked.append("groq")
        return LLMResponse(text="mocked cloud result", model="mocked-cloud", latency_ms=0)
    client._groq_generate = fake_cloud
    response = client.generate("unsupported request")
    report["airgap_routing"] = {"airgap_mode": True, "cloud_calls_mocked": invoked, "model": response.model}

    from operations.scraper import ScrapedTable
    try:
        report["csv_export"] = ScrapedTable(headers=["a"], rows=[["b"]]).to_csv()
    except Exception as exc:
        report["csv_export"] = f"{type(exc).__name__}: {exc}"

    import main
    shell = main.NeuroShell.__new__(main.NeuroShell)
    shell.target_graph = MagicMock()
    try:
        shell._update_target_graph_from_output("gobuster dir -u https://example.com", "/test (Status: 200)")
        report["target_graph_parse"] = "ok"
    except Exception as exc:
        report["target_graph_parse"] = f"{type(exc).__name__}: {exc}"

    executor = ShellExecutor(Config())
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1.2)"],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    started = time.time()
    res = executor._execute_with_streaming(child, "audit sleep", "python", started, .15,
                                          lambda line: None, None, ResourceUsage())
    report["streaming_timeout"] = {"requested_seconds": .15, "child_sleep_seconds": 1.2,
                                    "actual_seconds": time.time() - started, "status": str(res.status)}

    import nlp.embeddings as embeddings
    model = embeddings.EmbeddingModel()
    model._loaded = True
    model._backend = "tfidf"
    report["tfidf_similarity_disjoint"] = embeddings.cosine_similarity(model.embed("cat"), model.embed("dog"))
    model.fit_tfidf(["cat dog"])
    report["tfidf_oov_shapes"] = [list(model.embed("cat").shape), list(model.embed("new words").shape)]

    from starlette.testclient import TestClient

    import server
    calls = []
    def fake_execute(**kwargs):
        calls.append(kwargs["command"])
        return SimpleNamespace(exit_code=0, duration_ms=0)
    with patch.object(server, "SERVER_API_KEY", ""), \
         patch.object(server, "translator", SimpleNamespace(translate=lambda q: TranslationResult(
             command="git reset --hard HEAD", confidence=.99, explanation="audit stub", is_destructive=True))), \
         patch.object(server, "executor", SimpleNamespace(execute=fake_execute)):
        with TestClient(server.app) as api:
            with api.websocket_connect("/ws/terminal", headers={"Origin": "https://untrusted.example"}) as ws:
                ws.receive_text()
                ws.send_json({"type": "input", "payload": "audit stub"})
                messages = []
                for _ in range(8):
                    text = ws.receive_text()
                    messages.append(text)
                    if "Success" in text:
                        break
                report["websocket_mock_probe"] = {"untrusted_origin_accepted": True,
                    "execution_calls": calls, "danger_warning_present": any("DANGER" in m for m in messages)}
    server._PIPELINE_POOL.shutdown(wait=True)
    return report


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="neuroshell_behavior_", ignore_cleanup_errors=True) as state:
        with patch.object(Path, "home", return_value=Path(state)):
            result = probes()
            logging.shutdown()
    target = Path(__file__).with_name("behavior_results.json")
    target.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
