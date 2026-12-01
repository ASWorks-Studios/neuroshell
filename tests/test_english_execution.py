"""User-facing English and actual shell semantics, with harmless temp-file commands."""
import os
import shutil
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from config import Config
from core.executor import ShellExecutor
from intelligence.action_contract import clarification_reason
from intelligence.native_engine import NativeEngine
from intelligence.project_graph import WorkspaceProjectGraph
from intelligence.request_language import constraint_numbers, normalize_request
from intelligence.translator import Translator


def translator_at(path, shell):
    config = Config()
    config.default_shell = shell
    llm = Mock()
    llm.generate_json.return_value = None
    history = Mock()
    history.search_commands.return_value = []
    translator = Translator(llm, SimpleNamespace(config=config, working_directory=str(path),
        get_context_summary=lambda: shell), history)
    translator._native_engine = NativeEngine(path / 'no-model')
    return translator


@pytest.mark.parametrize('query', ['tell me what git reset does', 'how do I delete files',
    'could you please explain Remove-Item -Recurse', 'please do not delete logs'])
def test_explanations_and_exclusions_never_become_execution(query):
    assert clarification_reason(query)


def test_prefix_normalization_keeps_literals():
    query = '''could you please create file "don't  erase.txt"'''
    assert normalize_request(query) == '''create file "don't  erase.txt"'''
    assert not clarification_reason(query)
    assert constraint_numbers('delete log files older than twenty-one days') == {'21'}


@pytest.mark.parametrize('suffix', ['if the backup is complete', 'after I confirm', 'in dry-run mode',
    'unless someone is using it', 'tomorrow', 'before running the tests'])
def test_execution_conditions_survive_all_translation_routes(tmp_path, suffix):
    translator = translator_at(tmp_path, 'powershell')
    result = translator.translate('clean up all stopped docker containers and unused images ' + suffix)
    assert not result.command
    assert result.needs_disambiguation
    assert result.source == 'clarification'


def test_conditions_inside_literal_names_do_not_block_creation(tmp_path):
    translator = translator_at(tmp_path, 'powershell')
    result = translator.translate('create file "before dry-run.txt"')
    assert result.command == "New-Item -ItemType File -Path 'before dry-run.txt'"


@pytest.mark.parametrize('query', ['start the server on port 9876', 'run tests with coverage in XML',
    'build the project for arm64', 'run the linter on src only'])
def test_workspace_cannot_drop_arguments(tmp_path, query):
    (tmp_path/'package.json').write_text('{"scripts":{"dev":"echo dev","test":"echo test","build":"echo build","lint":"echo lint"}}')
    assert WorkspaceProjectGraph.resolve_action(query, tmp_path) is None


def test_workspace_selects_declared_tool_and_correct_task(tmp_path):
    (tmp_path/'package.json').write_text('{"packageManager":"pnpm@10.0.0","scripts":{"test":"echo test","typecheck":"echo types","format":"echo format","lint":"echo lint"}}')
    (tmp_path/'pyproject.toml').write_text('[project]\nname="mixed"')
    translator = translator_at(tmp_path, 'powershell')
    assert translator.translate('please run tests').command == 'pnpm test'
    assert translator.translate('run typecheck').command == 'pnpm run typecheck'
    assert translator.translate('run formatting').command == 'pnpm run format'


def test_compose_volume_is_not_a_service(tmp_path):
    (tmp_path/'compose.yaml').write_text('services:\n  postgres:\n    image: postgres\nvolumes:\n  database:\nnetworks:\n  redis:\n')
    assert WorkspaceProjectGraph.resolve_action('start postgres database', tmp_path) == 'docker compose up -d postgres'
    assert WorkspaceProjectGraph.resolve_action('start database', tmp_path) is None
    assert WorkspaceProjectGraph.resolve_action('start redis', tmp_path) is None


def available_shells():
    if os.name == 'nt':
        shells = ['powershell', 'pwsh', 'cmd']
        git_bash = Path('C:/Program Files/Git/bin/bash.exe')
        if git_bash.exists():
            shells.append(str(git_bash))
    else:
        shells = ['bash', 'sh', 'zsh']
    return [shell for shell in shells if shutil.which(shell)]


@pytest.mark.parametrize('shell', available_shells())
def test_friendly_english_creates_exact_filename(tmp_path, shell):
    translator = translator_at(tmp_path, shell)
    result = translator.translate('could you please create file "Quarter  Two.txt"')
    assert result.command
    executor = ShellExecutor(translator.context.config)
    executor._cwd = str(tmp_path)
    executed = executor.execute(result.command, shell=shell, timeout=8)
    assert executed.exit_code == 0, executed.stderr
    assert (tmp_path/'Quarter  Two.txt').is_file()


@pytest.mark.parametrize('shell', available_shells())
def test_multiline_preserves_selected_shell_and_unicode_output(tmp_path, shell):
    from core.shell_syntax import shell_name
    dialect = shell_name(shell)
    if dialect == 'cmd':
        command = '@echo off\necho alpha\necho beta'
        expected = ('alpha', 'beta')
    elif dialect in {'powershell', 'pwsh'}:
        command = "Write-Output 'नमस्ते café'\nWrite-Output $PSVersionTable.PSEdition"
        expected = ('नमस्ते café', 'Desktop' if dialect == 'powershell' else 'Core')
    else:
        command = "printf '%s\\n' 'नमस्ते café'\nprintf '%s\\n' beta"
        expected = ('नमस्ते café', 'beta')
    executor = ShellExecutor(Config())
    executor._cwd = str(tmp_path)
    result = executor.execute(command, shell=shell, timeout=8)
    assert result.exit_code == 0, result.stderr
    assert all(text in result.stdout for text in expected), result.stdout


@pytest.mark.parametrize('shell', available_shells())
def test_literal_environment_assignment_survives_next_command(tmp_path, shell):
    from core.shell_syntax import shell_name
    dialect = shell_name(shell)
    if dialect == 'cmd':
        assignment, read = 'set "NS_TEST_WORDS=two  words"', 'echo %NS_TEST_WORDS%'
    elif dialect in {'powershell', 'pwsh'}:
        assignment, read = "$env:NS_TEST_WORDS = 'two  words'", 'Write-Output $env:NS_TEST_WORDS'
    else:
        assignment, read = "export NS_TEST_WORDS='two  words'", 'printf "%s" "$NS_TEST_WORDS"'
    executor = ShellExecutor(Config())
    executor._cwd = str(tmp_path)
    assert executor.execute(assignment, shell=shell, timeout=8).exit_code == 0
    result = executor.execute(read, shell=shell, timeout=8)
    assert result.exit_code == 0, result.stderr
    assert result.stdout.strip() == 'two  words'


@pytest.mark.parametrize('shell', available_shells())
def test_literal_directory_change_persists_in_selected_shell(tmp_path, shell):
    from core.shell_syntax import quote_argument, shell_name
    directory = tmp_path / "O'Brien  Notes"
    directory.mkdir()
    dialect = shell_name(shell)
    prefix = 'cd /d ' if dialect == 'cmd' else 'Set-Location -LiteralPath ' if dialect in {'powershell', 'pwsh'} else 'cd -- '
    executor = ShellExecutor(Config())
    executor._cwd = str(tmp_path)
    changed = executor.execute(prefix + quote_argument(directory.name, shell), shell=shell, timeout=8)
    assert changed.exit_code == 0, changed.stderr
    assert Path(executor.cwd) == directory
    result = executor.execute('echo marker', shell=shell, timeout=8)
    assert result.exit_code == 0, result.stderr
    assert Path(result.cwd) == directory
