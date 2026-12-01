"""Retired scraping never fetches, browses or writes exports."""
import importlib
import json
import socket
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from core.retired_features import RetiredFeatureError, is_retired_request
from ui.table_data import ScrapedTable


@pytest.mark.parametrize('module,service', [
    ('operations.scraper', 'WebScraper'),
    ('operations.harvester', 'TerminalHarvester'),
    ('intelligence.rag_engine', 'DualRAGEngine'),
])
def test_retired_constructor_never_networks_spawns_or_creates_state(module, service, tmp_path, monkeypatch):
    network = Mock(side_effect=AssertionError('network forbidden'))
    process = Mock(side_effect=AssertionError('process forbidden'))
    monkeypatch.setattr(socket, 'create_connection', network)
    monkeypatch.setattr(subprocess, 'Popen', process)
    with pytest.raises(RetiredFeatureError):
        getattr(importlib.import_module(module), service)(tmp_path / 'absent')
    network.assert_not_called()
    process.assert_not_called()
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize('module', ['operations.scraper', 'operations.harvester', 'intelligence.rag_engine'])
def test_legacy_module_cli_explicitly_fails(module, tmp_path):
    result = subprocess.run([sys.executable, '-m', module, 'https://example.invalid', '--csv', str(tmp_path / 'out.csv')],
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 2
    assert 'retired' in result.stderr
    assert not (tmp_path / 'out.csv').exists()


def test_retired_features_absent_from_registry(capsys):
    from core.native_commands import main
    assert main(['list']) == 0
    features = json.loads(capsys.readouterr().out)['features']
    assert {'scrape', 'harvest', 'rag'}.isdisjoint(features)
    assert {'download', 'run', 'read', 'table'} <= set(features)
    for feature in ('scrape', 'harvest', 'rag'):
        assert main([feature, 'https://example.invalid']) == 2
        assert 'retired' in capsys.readouterr().err


@pytest.mark.parametrize('command', ['SCRAPE https://example.invalid', '/harvest', '/rag vim', 'extract tables from https://example.invalid', 'crawl https://example.invalid'])
def test_retired_commands_are_recognized(command):
    assert is_retired_request(command)


@pytest.mark.parametrize('command', ['extract archive.zip', 'git fetch', 'ssh host', 'pip install package', 'echo scrape', 'scraper.py', 'curl https://example.invalid'])
def test_normal_developer_commands_not_retired(command):
    assert not is_retired_request(command)


def test_local_table_conversion_is_independent():
    assert ScrapedTable(headers=['a'], rows=[['b']]).to_csv() == 'a\r\nb\r\n'


def test_startup_no_longer_imports_or_constructs_rag():
    import ast
    root = Path(__file__).resolve().parents[1]
    for file in ('main.py', 'intelligence/__init__.py'):
        tree = ast.parse((root / file).read_text(encoding='utf-8'))
        assert not any(isinstance(n, ast.ImportFrom) and n.module == 'intelligence.rag_engine' for n in ast.walk(tree))
        assert not any(isinstance(n, ast.Name) and n.id == 'DualRAGEngine' for n in ast.walk(tree))


@pytest.mark.parametrize('command', ['/scrape https://example.invalid', '/harvest https://example.invalid', '/rag vim', '/kb vim', '/cve fixture'])
def test_slash_retirement_precedes_state_or_execution(command):
    from main import NeuroShell
    shell = NeuroShell.__new__(NeuroShell)
    shell.ui = Mock()
    shell.session_state = Mock()
    assert shell._dispatch_slash_command(command)
    shell.ui.print_error.assert_called_once()
    assert 'retired' in shell.ui.print_error.call_args.args[0]
    shell.session_state.snapshot.assert_not_called()


@pytest.mark.parametrize('query', ['scrape data from https://example.invalid', 'harvest files from https://example.invalid', 'extract tables from https://example.invalid', 'rag vim'])
def test_retired_translation_never_initializes_model_or_reads_context(query):
    from intelligence.translator import Translator
    translator = Translator.__new__(Translator)
    # Retirement must precede feedback, context, dictionary or neural retrieval.
    result = translator.translate(query)
    assert not result.has_command and result.source == 'retired'


def test_retired_slash_records_ipc_failure_not_success(tmp_path):
    from main import NeuroShell
    from core.ipc_server import NamedPipeServer
    from core.request_context import record_command_error
    from types import SimpleNamespace
    shell = NeuroShell.__new__(NeuroShell)
    shell.ui = SimpleNamespace(print_error=record_command_error)
    shell._wait_for_modules = lambda timeout: True
    service = NamedPipeServer(shell)
    try:
        reply = service._handle_request({'jsonrpc': '2.0', 'id': 1, 'method': 'slash',
                                         'params': {'command': '/rag fixture', 'cwd': str(tmp_path)}})
        assert reply['result']['handled']
        assert 'retired' in reply['result']['error']
    finally:
        service.stop()
