"""Retired AI backends cannot be revived by settings, secrets or callers."""
import socket
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from config import Config
from core.provider_catalog import PROVIDERS
from llm.client import LLMClient


@pytest.mark.parametrize('provider', ['native', 'ollama', 'groq', 'openai', 'anthropic', 'gemini', 'openrouter'])
def test_retired_generation_never_opens_a_transport(provider, monkeypatch):
    connect = Mock(side_effect=AssertionError('Inference must not open a network connection'))
    monkeypatch.setattr(socket, 'create_connection', connect)
    config = Config()
    config.llm.provider = provider
    config.llm.allow_cloud_fallback = True
    monkeypatch.setenv('GROQ_API_KEY', 'synthetic-' * 6)
    client = LLMClient(config)
    for response in (client.generate('private prompt'), client.chat('private prompt')):
        assert not response.success and 'local-only' in response.error.lower()
    assert client.generate_json('private prompt') is None
    assert list(client.stream('private prompt')) == []
    client.warmup_async()
    assert not client._cloud_allowed() and not client.has_any_llm
    assert not client.is_available()
    assert not hasattr(client, '_groq_client') and not hasattr(client, '_openai_client')
    connect.assert_not_called()


def test_provider_catalog_is_native_only():
    assert [p['id'] for p in PROVIDERS] == ['native']
    assert not PROVIDERS[0]['needs_key'] and not PROVIDERS[0]['default_url']


@pytest.mark.parametrize('provider', ['openai', 'ollama', 'groq'])
def test_legacy_configuration_migrates_without_modifying_other_settings(provider):
    config = Config()
    config.llm.provider = provider
    config.llm.base_url = 'https://retired.invalid/v1'
    config.llm.allow_cloud_fallback = True
    config.executor.command_timeout = 77
    config._validate()
    assert config.llm.provider == 'native'
    assert config.llm.model == 'neuroshell-coder-0.5b'
    assert config.llm.base_url == '' and not config.llm.allow_cloud_fallback
    assert config.executor.command_timeout == 77


def test_native_health_distinguishes_retrieval_from_generation():
    client = LLMClient(Config())
    client._native_engine = SimpleNamespace(get_status=lambda: {'ready': True, 'backend': 'onnx'})
    status = client.health_status()
    assert status['available'] and status['capabilities']['retrieval']
    assert not status['capabilities']['generation'] and not status['capabilities']['agent']
    assert status['active_backend'] == 'onnx'


def test_retired_voice_and_fallback_never_read_or_send_data(monkeypatch):
    import asyncio
    from intelligence.voice.whisper_bridge import WhisperBridge
    from intelligence.offline_fallback import OfflineFallbackManager, check_provider, check_ollama, check_internet
    connect = Mock(side_effect=AssertionError('No network probes permitted'))
    monkeypatch.setattr(socket, 'create_connection', connect)
    with pytest.raises(RuntimeError, match='retired'):
        asyncio.run(WhisperBridge('synthetic-key').transcribe_audio('must-not-open.wav'))
    assert not check_provider('groq') and not check_ollama() and not check_internet()
    assert OfflineFallbackManager(Config()).get_active_provider()[0] == 'native'
    connect.assert_not_called()


def test_no_retired_sdk_is_a_declared_runtime_dependency():
    from pathlib import Path
    import tomllib
    root = Path(__file__).resolve().parents[1]
    project = tomllib.loads((root / 'pyproject.toml').read_text())['project']
    dependencies = project.get('dependencies', []) + [entry for group in project.get('optional-dependencies', {}).values() for entry in group]
    dependencies += (root / 'requirements.txt').read_text().splitlines()
    assert not any(entry.strip().lower().startswith(('groq>', 'ollama>', 'openai>', 'anthropic>')) for entry in dependencies)
