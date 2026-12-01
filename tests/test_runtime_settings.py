"""Provider changes must reach real clients without partial saves or mixed calls."""
import gc
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import config as config_module
from config import Config
from core.provider_catalog import PROVIDERS
from core.runtime_settings import RuntimeSettings
from llm.runtime import LLMRuntime


class Client:
    def __init__(self, config):
        self.config = config.llm
        self._transport = Mock()

    def identity(self, entered=None, release=None):
        if entered is not None:
            entered.set()
            assert release.wait(5)
        return self.config.provider, self.config.model


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.setattr(config_module, 'NEUROSHELL_DIR', tmp_path)
    monkeypatch.setattr(config_module, 'CONFIG_FILE', tmp_path / 'config.toml')
    monkeypatch.setattr(config_module, 'SECRETS_FILE', tmp_path / '.secrets.json')
    for name in config_module.ENV_OVERRIDES:
        monkeypatch.delenv(name, raising=False)
    for provider in PROVIDERS:
        if provider['env_key']:
            monkeypatch.delenv(provider['env_key'], raising=False)
    config = Config()
    runtime = LLMRuntime(config, client_factory=Client)
    service = RuntimeSettings(config, runtime)
    yield service
    runtime.close()


def test_provider_save_preserves_other_settings_and_extension_sections(settings):
    path = config_module.CONFIG_FILE
    path.write_text('[extension]\nlabel = "preserve"\n[llm]\nfuture_option = 7\n')
    settings.record_config_save()
    settings.config.executor.command_timeout = 77
    result = settings.update({'provider': 'native', 'model': 'neuroshell-coder-0.5b', 'temperature': .4})
    saved = config_module.toml.loads(path.read_text())
    assert saved['extension'] == {'label': 'preserve'}
    assert saved['llm']['future_option'] == 7
    assert saved['llm']['model'] == 'neuroshell-coder-0.5b'
    assert result['base_url'] == ''
    assert settings.runtime.identity() == ('native', 'neuroshell-coder-0.5b')
    assert result['revision'] == 1 and not result['credential_present']




@pytest.mark.parametrize('values', [
    {}, {'extra': 'bad'}, {'provider': None}, {'provider': 'unknown'},
    {'model': ''}, {'model': 'x\ny'}, {'model': 1}, {'model': 'x' * 257},
    {'model': 'unknown-native'}, {'provider': 'native', 'model': 'gemini-3.1-pro'},
    {'api_key': 'native-does-not-need-key'}, {'api_key': 7}, {'api_key': 'x\ny'},
    {'api_key': 'x' * 8193}, {'revision': True}, {'revision': -1},
    {'temperature': float('nan')}, {'temperature': float('inf')},
    {'max_tokens': 63}, {'max_tokens': 64.0}, {'timeout': True}, {'timeout': 301},
    {'streaming': 'true'}, {'cache_enabled': 1},
])
def test_invalid_settings_never_publish_or_write(settings, values):
    before = settings.snapshot()
    with pytest.raises(ValueError):
        settings.update(values)
    assert settings.snapshot() == before
    assert not config_module.CONFIG_FILE.exists()
    assert not config_module.SECRETS_FILE.exists()


def test_noop_does_not_save_or_change_revision(settings):
    assert settings.update({'revision': 0}) == settings.snapshot()
    assert settings.update({'provider': 'native'})['revision'] == 0
    assert not config_module.CONFIG_FILE.exists()


def test_only_one_concurrent_stale_revision_can_commit(settings):
    barrier = threading.Barrier(2)
    def update(temperature):
        barrier.wait()
        try:
            return settings.update({'temperature': temperature, 'revision': 0})
        except ValueError:
            return None
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(update, [.4, .5]))
    assert sum(result is not None for result in results) == 1
    assert settings.snapshot()['revision'] == 1
    assert settings.runtime.identity()[0] == settings.snapshot()['provider']


def test_external_config_edit_is_not_overwritten(settings):
    config_module.CONFIG_FILE.write_text('[external]\nkeep = true\n')
    with pytest.raises(ValueError, match='outside'):
        settings.update({'provider': 'native'})
    assert 'keep = true' in config_module.CONFIG_FILE.read_text()


@pytest.mark.parametrize('stage', ['prepare', 'config'])
@pytest.mark.parametrize('existing', [False, True])
def test_failed_update_preserves_active_config_and_credentials(settings, monkeypatch, stage, existing):
    if existing:
        settings.config.set_secret('OPENAI_API_KEY', 'old-synthetic-key')
        settings.config.set_secret('other-key', 'preserve-this')
    paths = [config_module.SECRETS_FILE, config_module.SECRETS_FILE.with_suffix('.json.bak')]
    before_files = [p.read_bytes() if p.exists() else None for p in paths]
    before = settings.snapshot()
    if stage == 'prepare':
        monkeypatch.setattr(LLMRuntime, 'prepare', Mock(side_effect=RuntimeError('synthetic-private-key')))
    else:
        monkeypatch.setattr(Config, '_persist_secrets' if stage == 'secrets' else 'save',
                            Mock(side_effect=OSError('synthetic-private-key')))
    with pytest.raises(RuntimeError) as error:
        settings.update({'temperature': .4})
    assert 'synthetic-private-key' not in str(error.value)
    assert settings.snapshot() == before
    assert [p.read_bytes() if p.exists() else None for p in paths] == before_files
    assert settings.runtime.identity()[0] == 'native'


def test_retired_credentials_are_rejected_without_persistence(settings):
    before = settings.snapshot()
    with pytest.raises(ValueError, match='retired'):
        settings.update({'provider': 'native', 'api_key': 'synthetic-private-key'})
    assert settings.snapshot() == before
    assert not config_module.SECRETS_FILE.exists()


def test_retired_keys_remain_rejected_without_crypto(settings, monkeypatch):
    monkeypatch.setattr(config_module, 'HAS_FERNET', False)
    with pytest.raises(ValueError, match='retired'):
        settings.update({'api_key': 'fixture'})


@pytest.mark.parametrize('env,values', [
    ('OPENAI_API_KEY', {'provider': 'native', 'api_key': 'different'}),
    ('NEUROSHELL_MODEL', {'provider': 'native', 'model': 'different'}),
    ('NEUROSHELL_LLM_URL', {'provider': 'native'}),
])
def test_environment_override_cannot_make_save_misleading(settings, monkeypatch, env, values):
    monkeypatch.setenv(env, 'environment-value')
    with pytest.raises(ValueError):
        settings.update(values)


def test_inflight_request_keeps_original_client_then_closes_it(settings):
    entered, release = threading.Event(), threading.Event()
    old_transport = settings.runtime._transport
    with ThreadPoolExecutor(1) as pool:
        pending = pool.submit(settings.runtime.identity, entered, release)
        assert entered.wait(5)
        try:
            settings.update({'temperature': .4})
            old_transport.close.assert_not_called()
            assert settings.runtime.identity()[0] == 'native'
        finally:
            release.set()
        assert pending.result()[0] == 'native'
    gc.collect()
    old_transport.close.assert_called_once()
    with pytest.raises(AttributeError):
        settings.runtime.config = Config()


def test_close_waits_for_existing_bound_call_and_is_idempotent(settings):
    call = settings.runtime.identity
    transport = settings.runtime._transport
    settings.runtime.close()
    settings.runtime.close()
    assert call()[0] == 'native'
    transport.close.assert_not_called()
    del call
    gc.collect()
    transport.close.assert_called_once()
    with pytest.raises(RuntimeError, match='closed'):
        settings.runtime.identity()




def test_model_manager_switches_actual_runtime_and_reports_invalid_model(settings):
    from llm.model_manager import ModelManager
    manager = ModelManager(settings.config, settings.runtime, settings)
    settings.update({'provider': 'native'})
    assert not manager.switch_model('custom-cloud-model')[0]
    assert settings.runtime.identity() == ('native', 'neuroshell-coder-0.5b')
    assert manager.switch_model('neuroshell-coder-0.5b')[0]
    assert settings.runtime.identity()[0] == 'native'
    assert not manager.switch_model('')[0]




def test_config_editor_llm_edits_reach_runtime(settings):
    from extensions.config_editor import ConfigEditor
    editor = ConfigEditor(settings.config, settings)
    assert editor.set_value('llm.temperature', '0.8')[0]
    assert settings.runtime.config.temperature == 0.8
    assert not editor.set_value('llm.temperature', 'nan')[0]
    assert settings.runtime.config.temperature == 0.8
    editor.reset_to_defaults()
    assert settings.runtime.config.temperature == Config().llm.temperature


@pytest.mark.parametrize('key', ['llm.streaming', 'safety.enabled'])
def test_invalid_boolean_cannot_silently_disable_a_setting(settings, key):
    from extensions.config_editor import ConfigEditor
    before = settings.config.to_dict()
    editor = ConfigEditor(settings.config, settings)
    assert not editor.set_value(key, 'garbage')[0]
    assert settings.config.to_dict() == before




def test_settings_rpc_snapshot_update_and_error(settings):
    from core.ipc_server import NamedPipeServer
    server = NamedPipeServer(SimpleNamespace(config=settings.config, runtime_settings=settings))
    def call(params):
        return server._handle_request({'jsonrpc': '2.0', 'id': 10, 'method': 'settings', 'params': params})
    try:
        assert call({})['result']['provider'] == 'native'
        assert call({'temperature': .4, 'revision': 0})['result']['revision'] == 1
        assert 'error' in call({'provider': 'gemini', 'revision': 0})
    finally:
        server.stop()


def test_readiness_does_not_block_or_expose_initialization_error(settings):
    from core.ipc_server import NamedPipeServer
    event = threading.Event()
    shell = SimpleNamespace(_modules_ready=event, _load_error=None,
                            _wait_for_modules=Mock(side_effect=AssertionError('must not block')))
    server = NamedPipeServer(shell)
    try:
        def status():
            return server._handle_request({'jsonrpc': '2.0', 'id': 11, 'method': 'readiness'})['result']
        assert status() == {'protocol': 1, 'status': 'loading'}
        event.set()
        assert status()['status'] == 'ready'
        shell._load_error = 'synthetic-private-detail'
        assert status() == {'protocol': 1, 'status': 'failed'}
        shell._wait_for_modules.assert_not_called()
    finally:
        server.stop()


def test_model_manager_partial_name_stays_native(settings):
    from llm.model_manager import ModelManager
    manager = ModelManager(settings.config, settings.runtime, settings)
    assert manager.switch_model('neuroshell-coder')[0]
    assert settings.snapshot()['provider'] == 'native'
    assert not manager.switch_model('llama3')[0]
    assert 'Autonomous' not in manager.get_formatted_list()
