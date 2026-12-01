"""Deterministic English regressions: inspect translations, never execute commands."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from intelligence.translator import Translator


@pytest.fixture(params=["powershell", "pwsh", "cmd", "bash", "zsh"])
def translator(request, tmp_path):
    shell = request.param
    context = SimpleNamespace(config=SimpleNamespace(default_shell=shell),
                              working_directory=str(tmp_path))
    history = Mock()
    history.search_commands.return_value = []
    instance = Translator(Mock(), context, history)
    instance._try_smart_open = Mock(return_value=None)
    instance._try_phrase_dictionary = Mock(return_value=None)
    instance._native_engine = Mock(translate=Mock(return_value=None),
                                   get_status=Mock(return_value={"ready": True}))
    return instance


def assert_local(translator, query):
    result = translator.translate(query)
    assert result.command, result.explanation
    assert result.source == "local"
    translator._native_engine.translate.assert_not_called()
    translator.llm.generate_json.assert_not_called()
    return result.command


@pytest.mark.parametrize("query", [
    "list files in the current folder", "list files in current directory",
    "show all files in this folder", "view files in the working directory",
    "please list files here", "list files in here", "list files in .",
])
def test_current_directory_aliases_remain_deterministic(translator, query):
    command = assert_local(translator, query)
    shell = translator._shell()
    assert command == ("Get-ChildItem -LiteralPath ." if shell in {"powershell", "pwsh"}
                       else "dir ." if shell == "cmd" else "ls -- .")


@pytest.mark.parametrize("query", [
    "find the biggest files in Downloads", "find PDF files larger than 10 MB in Downloads",
    "find report.pdf in Downloads", "search for report.pdf in Downloads", "search for *.pdf in Downloads",
    "search for files named notes.txt in Downloads", "search for largest files in Downloads",
    "find the ten newest documents in Downloads", "find reports in Downloads",
    "find files older than seven days in Downloads", "search PDF files in my Downloads folder",
])
def test_file_metadata_is_not_reinterpreted_as_content_search(translator, query):
    result = translator.translate(query)
    assert not result.command
    assert result.needs_disambiguation and result.source == "clarification"
    translator._native_engine.translate.assert_not_called()
    translator.llm.generate_json.assert_not_called()


@pytest.mark.parametrize("query,term,directory", [
    ("search error in logs", "error", "logs"),
    ('search for "disk full" in "My Logs"', "disk full", "My Logs"),
    ("find text error in logs", "error", "logs"),
    ('find "report.pdf" in logs', "report.pdf", "logs"),
    ('search for text "*.pdf" in logs', "*.pdf", "logs"),
    ('search for "the biggest files" in logs', "the biggest files", "logs"),
    ('search for text "PDF files larger than 10 MB" in logs', "PDF files larger than 10 MB", "logs"),
    ("search error in files", "error", "."),
    ("search error in all files", "error", "."),
    ("search error files", "error", "."),
    ("grep error in logs", "error", "logs"),
])
def test_explicit_content_search_is_literal_and_shell_specific(translator, query, term, directory):
    command = assert_local(translator, query)
    assert term in command and directory in command
    shell = translator._shell()
    if shell in {"powershell", "pwsh"}:
        assert command.startswith("Get-ChildItem -LiteralPath ")
        assert "-File -Recurse | Select-String -SimpleMatch -Pattern " in command
        assert "grep " not in command and "findstr " not in command
        if " " in directory:
            assert "'" + directory + "'" in command
        if " " in term:
            assert "'" + term + "'" in command
    elif shell == "cmd":
        assert 'findstr /S /P /L /C:"' + term + '"' in command
        assert '"' + directory + '\\*"' in command
        assert "grep " not in command
    else:
        assert command.startswith("grep -r -F -- ")
        if " " in term:
            assert "'" + term + "'" in command


@pytest.mark.parametrize("query", [
    "delete it", "remove them", "delete this file", "move that to archive",
    "copy these files to archive", "open those", "rename it to archive", "kill it",
    "stop that", "delete the file it", "copy notes.txt to there",
])
def test_ambiguous_pronouns_stop_before_cached_or_approximate_routes(translator, query):
    translator._feedback_corrections[translator._correction_key(query)] = "echo stale"
    result = translator.translate(query)
    assert not result.command and result.needs_disambiguation
    assert result.source == "clarification"
    translator._try_smart_open.assert_not_called()
    translator.history.search_commands.assert_not_called()
    translator._native_engine.translate.assert_not_called()


@pytest.mark.parametrize("query", ['delete "it"', "delete 'them'", "delete ./it", "delete this.txt", "delete ./there"])
def test_explicit_literal_pronoun_filenames_remain_supported(translator, query):
    result = translator.translate(query)
    assert result.command, result.explanation
    assert result.is_destructive
    assert result.source == "local"
    translator._native_engine.translate.assert_not_called()


@pytest.mark.parametrize("query", [
    "search error in logs without modifying files", "find text error in logs after backup",
    "search error in logs in dry-run mode", "do not search error in logs",
    'search error in "logs"; echo injected', 'search for "bad; echo injected" in logs',
    'search for "bad|echo injected" in logs', 'search error in "$(echo injected)"',
    'search error in "logs`whoami"', 'search error in "logs\nother"',
])
def test_search_constraints_and_control_syntax_never_select_commands(translator, query):
    result = translator.translate(query)
    assert not result.command and result.needs_disambiguation
    translator._native_engine.translate.assert_not_called()


def test_cmd_expansion_is_rejected_in_search_literals(translator):
    if translator._shell() != "cmd":
        pytest.skip("CMD-specific expansion contract")
    for query in ['search "%PATH%" in logs', 'search error in "!TARGET!"']:
        result = translator.translate(query)
        assert not result.command and result.needs_disambiguation


def test_explicit_text_with_constraint_words_keeps_quoted_literal(translator):
    command = assert_local(translator, 'search "without backup after 7 days" in logs')
    assert "without backup after 7 days" in command


@pytest.mark.parametrize("directory", ["here", "the current folder", "this directory"])
def test_quoted_current_directory_names_remain_literal(translator, directory):
    command = assert_local(translator, f'list files in "{directory}"')
    assert directory in command
    assert command != ("Get-ChildItem -LiteralPath ." if translator._shell() in {"powershell", "pwsh"}
                       else "dir ." if translator._shell() == "cmd" else "ls -- .")
