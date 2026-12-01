"""Exercise settings callbacks with real config objects and a headless widget adapter.

Widget drawing is not tested here; provider selection, validation and persistence are.
"""
import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock

import pytest

from config import Config


class Variable:
    def __init__(self, value=''):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class Widget(Variable):
    def __init__(self, master=None, **options):
        super().__init__()
        self.options = options
        self.children = []
        self.destroyed = False
        if isinstance(master, Widget):
            master.children.append(self)

    def configure(self, **options):
        self.options.update(options)

    def pack(self, **options):
        return None

    def title(self, value):
        self.options['title'] = value

    def geometry(self, value):
        self.options['geometry'] = value

    def resizable(self, *values):
        return None

    def winfo_children(self):
        return [child for child in self.children if not child.destroyed]

    def destroy(self):
        self.destroyed = True


@pytest.fixture
def wizard(monkeypatch, tmp_path):
    toolkit = ModuleType('customtkinter')
    for name in ('CTkToplevel', 'CTkFrame', 'CTkButton', 'CTkLabel', 'CTkEntry',
                 'CTkScrollableFrame', 'CTkOptionMenu', 'CTkCheckBox', 'CTkSlider'):
        setattr(toolkit, name, Widget)
    toolkit.StringVar = toolkit.BooleanVar = Variable
    monkeypatch.setitem(sys.modules, 'customtkinter', toolkit)
    path = Path(__file__).resolve().parents[1] / 'ui' / 'wizard.py'
    spec = importlib.util.spec_from_file_location('_wizard_under_test', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, 'CONFIG_FILE', tmp_path / 'config.toml')
    return module


@pytest.fixture
def config(monkeypatch, tmp_path):
    import config as module
    monkeypatch.setattr(module, 'NEUROSHELL_DIR', tmp_path)
    monkeypatch.setattr(module, 'CONFIG_FILE', tmp_path / 'config.toml')
    instance = Config()
    instance.set_secret = Mock()
    instance.get_secret = Mock(return_value='')
    return instance


def test_native_provider_is_available_and_defaults_remain_local(wizard, config):
    assert config.llm.provider in [p['id'] for p in wizard.PROVIDERS]
    panel = wizard.SettingsPanel(None, config)
    panel._provider_var.set('openai')
    panel._on_provider_change('openai')
    panel._reset_defaults()
    assert panel._provider_var.get() == Config().llm.provider
    assert panel._model_var.get() == Config().llm.model
    assert not (wizard.CONFIG_FILE).exists()
    panel._save()
    assert config.llm.provider == Config().llm.provider


@pytest.mark.parametrize('provider', ['native'])
def test_settings_saves_provider_specific_values(wizard, config, provider):
    callback = Mock()
    panel = wizard.SettingsPanel(None, config, callback)
    panel._provider_var.set(provider)
    panel._on_provider_change(provider)
    panel._model_var.set('neuroshell-coder-0.5b')
    panel._url_var.set('https://fixture.invalid/api')
    panel._api_key_var.set('')
    panel._tokens_var.set('1024')
    panel._temp_slider.set(0.0)
    panel._timeout_var.set('60')
    panel._save()
    assert panel.destroyed
    assert config.llm.provider == provider and config.llm.model == 'neuroshell-coder-0.5b'
    assert config.llm.temperature == 0 and config.llm.timeout == 60
    assert config.llm.max_tokens == 1024
    assert config.llm.base_url == ''
    callback.assert_called_once_with(config)
    text = wizard.CONFIG_FILE.read_text()
    assert 'neuroshell-coder-0.5b' in text and 'synthetic-fixture-key' not in text
    key = panel._ENV_KEYS[provider]
    if key:
        config.set_secret.assert_called_once_with(key, '')
    else:
        config.set_secret.assert_not_called()


@pytest.mark.parametrize('field,value', [('_tokens_var', 'bad'), ('_tokens_var', '-1'),
    ('_tokens_var', '0'), ('_tokens_var', '32769'), ('_timeout_var', '0'),
    ('_timeout_var', '301'), ('_timeout_var', 'bad'), ('_temp_slider', float('nan')),
    ('_temp_slider', float('inf')), ('_temp_slider', -1), ('_temp_slider', 3)])
def test_invalid_settings_do_not_partially_apply(wizard, config, field, value):
    before = config.to_dict()
    callback = Mock()
    panel = wizard.SettingsPanel(None, config, callback)
    panel._model_var.set('neuroshell-coder-0.5b')
    getattr(panel, field).set(value)
    panel._save()
    assert config.to_dict() == before
    assert not panel.destroyed and not wizard.CONFIG_FILE.exists()
    callback.assert_not_called()
    config.set_secret.assert_not_called()
    assert panel._status_label.options['text']


def test_blank_settings_key_keeps_existing_credentials(wizard, config):
    config.llm.provider = 'openai'
    panel = wizard.SettingsPanel(None, config)
    panel._api_key_var.set(' ')
    panel._save()
    config.set_secret.assert_not_called()




@pytest.mark.parametrize('provider', ['native'])
def test_first_run_finishes_only_after_persistence(wizard, config, monkeypatch, provider):
    monkeypatch.setattr(wizard, 'Config', lambda: config)
    callback = Mock()
    window = wizard.FirstRunWizard(on_complete=callback)
    chosen = next(p for p in wizard.PROVIDERS if p['id'] == provider)
    window._select_provider(chosen)
    if chosen['needs_key']:
        assert not window.destroyed
        window._finish(provider=chosen, api_key='  synthetic-key  ')
        config.set_secret.assert_called_once_with(chosen['env_key'], 'synthetic-key')
    assert window.destroyed and not wizard.needs_first_run()
    assert config.llm.provider == provider
    callback.assert_called_once_with(config)




def test_raw_mode_setup_needs_no_provider(wizard, config, monkeypatch):
    monkeypatch.setattr(wizard, 'Config', lambda: config)
    window = wizard.FirstRunWizard()
    window._raw_mode_var.set(True)
    window._on_welcome_next()
    assert window.destroyed and config.raw_shell_mode
    config.set_secret.assert_not_called()




@pytest.mark.parametrize('failure', ['save'])
def test_settings_storage_failure_preserves_live_values(wizard, config, monkeypatch, failure):
    config.llm.provider = 'openai'
    before = config.to_dict()
    callback = Mock()
    monkeypatch.setattr(config, failure, Mock(side_effect=OSError('fixture storage unavailable')))
    panel = wizard.SettingsPanel(None, config, callback)
    panel._model_var.set('neuroshell-coder-0.5b')
    panel._tokens_var.set('1024')
    panel._api_key_var.set('')
    panel._save()
    assert config.to_dict() == before
    assert not panel.destroyed
    assert 'not saved' in panel._status_label.options['text'].lower()
    callback.assert_not_called()


