"""Regression tests for v5.18.0 navigation & translation UX fixes."""

from __future__ import annotations

import os
import sys
from unittest.mock import Mock

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from config import Config
from core.context import ContextManager
from intelligence.translator import Translator


@pytest.fixture
def translator(tmp_path):
    config = Config()
    config.llm.provider = "native"
    config.llm.allow_cloud_fallback = False
    context = ContextManager(config)
    context.working_directory = str(tmp_path)
    llm = Mock(config=config.llm)
    llm.generate_json.return_value = None
    history = Mock()
    history.search_commands.return_value = []
    history.get_recent.return_value = []
    instance = Translator(llm, context, history)
    instance._native_engine = Mock(translate=Mock(return_value=None), get_status=Mock(return_value={"ready": True}))
    return instance


@pytest.mark.parametrize("shell", ["powershell", "bash"])
def test_translator_go_back_does_not_become_cd_back(translator, shell) -> None:
    translator.context.config.default_shell = shell
    for phrase in ("go back", "go up", "go back one directory"):
        res = translator.translate(phrase)
        assert res.command != "cd back" and res.command != "cd up"
        assert ".." in res.command or "Pop-Location" in res.command, f"Unexpected for {phrase!r} ({shell}): {res.command!r}"


def test_translator_tool_version_queries(translator) -> None:
    translator.context.config.default_shell = "powershell"
    assert translator.translate("show c++ version").command == "g++ --version"
    py_res = translator.translate("show python language version")
    assert "python --version" in py_res.command


def test_polyglot_git_github_and_top_n_workflows(translator, tmp_path) -> None:
    from core.shell_syntax import chain_commands
    from intelligence.safety import SafetyChecker

    translator.context.config.default_shell = "powershell"

    # Non-killing interactive PowerShell chaining
    chained = chain_commands(["git add -A", "git commit -m fix"], "powershell")
    assert "exit 1" not in chained
    assert "if ($?)" in chained

    # Git branch switch vs cd precedence + unblocked 'stage all files' + single-word push/pull
    git_dir = tmp_path / ".git"
    (git_dir / "refs" / "heads").mkdir(parents=True)
    (git_dir / "refs" / "heads" / "main").write_text("0" * 40 + "\n", encoding="utf-8")
    assert translator.translate("switch to main").command == "git checkout main"
    assert translator.translate("stage all files").command == "git add -A"
    assert translator.translate("push").command == "git push"
    assert translator.translate("pull").command == "git pull"
    assert "operations.code_runner" in translator.translate("run app.cpp").command
    assert "operations.code_runner" in translator.translate("compile and run test.java").command

    # Top-N largest files preserves explicit count
    top5 = translator.translate("show top 5 largest files").command
    assert "-First 5" in top5

    # External repo clone + profile open + screen-entity grounded clone/readme
    assert "torvalds/linux" in translator.translate("clone torvalds/linux").command
    assert "https://github.com/torvalds" in translator.translate("go to torvalds github").command

    grounded = translator.for_directory(
        str(tmp_path),
        shell="powershell",
        screen_entities=["abneeshsingh21/zero-desktop", "abneeshsingh21/EPL"],
    )
    clone_res = grounded.translate("clone zero-desktop")
    assert "abneeshsingh21/zero-desktop" in clone_res.command
    readme_res = grounded.translate("open EPL readme")
    assert readme_res.command == "gh repo view abneeshsingh21/EPL"

    # Safety calibration
    safety = SafetyChecker(translator.context.config)
    assert safety.check("git push").risk_level.value == "CAUTION"
    assert safety.check("git reset HEAD~1").risk_level.value == "CAUTION"


def test_sanitizer_hallucination_and_grounding_guards() -> None:
    from intelligence.sanitizer import detect_hallucinated_placeholders, find_ungrounded_entities

    assert detect_hallucinated_placeholders("git clone https://github.com/johndoe/exampleRepo.git", "open EPL readme") == "johndoe"
    assert detect_hallucinated_placeholders("gh repo view abneeshsingh21/EPL", "open EPL readme") is None
    assert "microsoft/zero-desktop" in find_ungrounded_entities(
        "git clone https://github.com/microsoft/zero-desktop.git",
        "clone zero-desktop",
        {"abneeshsingh21", "abneeshsingh21/zero-desktop"},
    )
    assert find_ungrounded_entities(
        "gh repo clone abneeshsingh21/zero-desktop",
        "clone zero-desktop",
        {"abneeshsingh21", "abneeshsingh21/zero-desktop"},
    ) == []
