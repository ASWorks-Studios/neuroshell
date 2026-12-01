"""Behavioral regressions from the resumed command/runtime review.

Only benign commands run, inside temporary directories. Destructive candidates
are tested by translation or with mocked executors.
"""
import json
import os
import shutil
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from config import Config
from core.executor import ShellExecutor
from core.shell_syntax import chain_commands, quote_argument
from intelligence.native_engine import NativeEngine
from intelligence.translator import Translator


def make_translator(tmp_path, shell="powershell"):
    config = Config()
    config.default_shell = shell
    context = SimpleNamespace(config=config, working_directory=str(tmp_path), get_context_summary=lambda: shell)
    llm = Mock()
    llm.generate_json.return_value = None
    translator = Translator(llm, context, Mock(get_recent=lambda *args: []))
    translator._try_smart_open = lambda query: None
    translator._check_history_cache = lambda query: None
    translator._native_engine = NativeEngine(tmp_path)
    return translator


@pytest.fixture(scope="module")
def keyword_engine(tmp_path_factory):
    return NativeEngine(tmp_path_factory.mktemp("no_model"))


@pytest.mark.parametrize("query", [
    "clean stopped docker containers and unused images older than 7 days",
    "remove stopped docker containers and unused images in project demo",
    "pull latest changes and install python dependencies",
    "reset all git changes in file README.md",
    "show top 5 memory consuming processes for user alice",
    "show my public ip address in json",
])
def test_retrieval_must_retain_explicit_constraints(keyword_engine, query):
    assert keyword_engine.translate(query) is None


@pytest.mark.parametrize("shell, expected", [
    ("powershell", "New-Item -ItemType Directory -Path 'my  project'"),
    ("pwsh", "New-Item -ItemType Directory -Path 'my  project'"),
    ("cmd", 'mkdir "my  project"'),
    ("bash", "mkdir -- 'my  project'"),
])
def test_selected_shell_and_exact_path_survive_translation(tmp_path, shell, expected):
    result = make_translator(tmp_path, shell).translate('create folder "my  project"')
    assert result.command == expected


@pytest.mark.parametrize("query", ["commit all", "create react app", "install nextjs", "uninstall nextjs"])
def test_missing_arguments_or_package_manager_require_clarification(tmp_path, query):
    translator = make_translator(tmp_path)
    result = translator.translate(query)
    assert not result.command and result.needs_disambiguation
    translator.llm.generate_json.assert_not_called()


def test_argument_is_rendered_once_and_quote_sensitive_shell_values_rejected(tmp_path):
    result = make_translator(tmp_path, "bash").translate('commit with message "release {0}  build"')
    assert 'release {0}  build' in result.command
    assert quote_argument("O'Brien", "powershell") == "'O''Brien'"
    with pytest.raises(ValueError):
        quote_argument("%TEMP%", "cmd")


@pytest.mark.parametrize("query", ["show first aid instructions", "install nextjs", "inspect stepper motor"])
def test_words_inside_single_requests_do_not_trigger_multi_step(query):
    assert not Translator._is_multi_step(None, query)


@pytest.mark.parametrize("plan", [
    {"steps": [{"command": "echo ok"}, {"command": "rm -rf /"}]},
    {"steps": [{"command": "echo ok"}, {"command": None}]},
    {"steps": [{"command": "echo ok", "condition": "on_failure"}]},
    {"steps": [{"command": "echo ok", "order": 2}, {"command": "echo later", "order": 1}]},
    {"steps": [{"command": "echo ok"}], "confidence": float("nan")},
    {"steps": []},
])
def test_invalid_or_unsafe_plan_rejected_as_a_whole(tmp_path, plan):
    translator = make_translator(tmp_path)
    translator.llm.generate_json.return_value = plan
    result = translator.translate("prepare workspace and then run checks")
    assert not result.command and result.needs_disambiguation


def test_multistep_risk_and_success_dependencies_are_preserved(tmp_path):
    translator = make_translator(tmp_path)
    translator.llm.generate_json.return_value = {
        "steps": [{"command": "git status"}, {"command": "docker container prune -f"}], "confidence": .9}
    result = translator._translate_multi_step("fixture")
    assert not result.command and result.needs_disambiguation
    translator.llm.generate_json.assert_not_called()


@pytest.mark.parametrize("payload", [
    {"command": None}, {"command": ["echo ok"]},
    {"command": "echo ok", "confidence": float("inf")},
    {"command": "echo ok", "confidence": float("nan")},
    {"command": "ec\x00ho ok"},
])
def test_malformed_model_response_never_becomes_shell_source(tmp_path, payload):
    translator = make_translator(tmp_path)
    translator.llm.generate_json.return_value = payload
    result = translator._llm_translate("a request")
    assert not result.command and result.needs_disambiguation


def test_phrase_index_has_consistent_tfidf_and_exact_only_execution():
    from intelligence.phrase_dictionary import PhraseDictionary
    dictionary = PhraseDictionary()
    dictionary._phrases = [("show file inventory", "dir", "ls"), ("show memory", "tasklist", "free")]
    dictionary._build_index()
    assert dictionary.translate("show file inventory")["confidence"] == 1.0
    assert dictionary.search("show file inventory")[0]["confidence"] == 1.0
    assert dictionary.translate("show file inventory for account bob", exact_only=True) is None
    assert all(isinstance(vector, dict) for vector in dictionary._vectors)


def test_native_shell_rendering_is_request_local(keyword_engine):
    query = "show my public ip address"
    ps = keyword_engine.translate(query, shell="powershell")
    bash = keyword_engine.translate(query, shell="bash")
    cmd = keyword_engine.translate(query, shell="cmd")
    assert "Invoke-RestMethod" in ps.command
    assert bash.command.startswith("curl")
    assert cmd.command.startswith("curl")
    assert keyword_engine.translate(query, shell="powershell").command == ps.command


def test_missing_shell_does_not_execute_in_another_interpreter(tmp_path, monkeypatch):
    config = Config()
    executor = ShellExecutor(config)
    executor._cwd = str(tmp_path)
    monkeypatch.setattr("core.executor.shutil.which", lambda value: None)
    result = executor.execute("echo ok", shell="bash", capture_snapshot=False)
    assert result.exit_code == 127
    assert "not installed" in result.stderr


def test_directory_stack_preserved_on_failure_and_cd_dash(tmp_path):
    executor = ShellExecutor(Config())
    executor._cwd = str(tmp_path)
    child = tmp_path / "child"
    child.mkdir()
    assert executor.execute('cd "child"').exit_code == 0
    assert executor.execute("cd -").exit_code == 0
    assert executor.cwd == str(tmp_path)
    assert executor.execute("pushd missing-directory").exit_code != 0
    assert executor._dir_stack == []


@pytest.mark.parametrize("shell", ["powershell", "cmd", "bash"])
def test_benign_translation_executes_with_exact_spaced_filename(tmp_path, shell):
    if not shutil.which(shell) or (os.name == "nt" and shell == "bash"):
        pytest.skip("This shell runtime is not available locally")
    translator = make_translator(tmp_path, shell)
    result = translator.translate('create file "my  notes.txt"')
    executor = ShellExecutor(translator.context.config)
    executor._cwd = str(tmp_path)
    executed = executor.execute(result.command, shell=shell, timeout=5, capture_snapshot=False)
    assert executed.exit_code == 0, executed.stderr
    assert (tmp_path / "my  notes.txt").is_file()
    assert not (tmp_path / "my notes.txt").exists()


@pytest.mark.skipif(not shutil.which("powershell"), reason="PowerShell not installed")
def test_powershell_chain_stops_on_failure_and_preserves_literal_output(tmp_path):
    executor = ShellExecutor(Config())
    executor._cwd = str(tmp_path)
    command = chain_commands(["Write-Error 'expected failure'", "Write-Output 'must-not-run'"], "powershell")
    result = executor.execute(command, shell="powershell", timeout=5, capture_snapshot=False)
    assert result.exit_code != 0 and "must-not-run" not in result.stdout
    result = executor.execute("echo '$literal  spaces'", shell="powershell", timeout=5, capture_snapshot=False)
    assert result.stdout.strip() == "$literal  spaces"


def test_compound_cd_is_left_to_the_shell(tmp_path):
    executor = ShellExecutor(Config())
    assert executor._handle_builtin("cd subdir && echo marker", time.time(), "bash") is None


def test_mcp_requires_actual_boolean_approval(tmp_path):
    from core.mcp_server import MCPServer
    server = MCPServer(audit_path=tmp_path / "audit.jsonl")
    result = server._tool_execute({"command": "echo ok", "confirm": "false"})
    assert result["isError"]
    assert "boolean" in json.loads(result["content"][0]["text"])["error"]


def test_type_gate_reports_missing_checker_without_claiming_zero_debt(monkeypatch, capsys):
    from scripts import check_types
    monkeypatch.setattr(check_types.subprocess, "run", lambda *a, **kw: SimpleNamespace(
        returncode=1, stdout="", stderr="No module named mypy"))
    assert check_types.main() == 1
    assert "Existing mypy debt: 0" not in capsys.readouterr().out
