"""Validated provider settings and atomic publication to the active LLM facade."""
from __future__ import annotations

import copy
import logging
import math
import os
import threading

import config as config_module
from core.provider_catalog import PROVIDERS

_settings_log = logging.getLogger("neuroshell.runtime_settings")


class RuntimeSettings:
    def __init__(self, config, runtime):
        self.config = config
        self.runtime = runtime
        self._lock = threading.RLock()
        self._revision = 0
        self._saved_config = self._config_bytes()

    @staticmethod
    def _config_bytes():
        path = config_module.CONFIG_FILE
        return path.read_bytes() if path.exists() else None

    def snapshot(self):
        with self._lock:
            provider = self.config.llm.provider
            entry = next((p for p in PROVIDERS if p['id'] == provider), {})
            key_name = entry.get('env_key')
            present = bool(key_name and (os.environ.get(key_name, '') or
                self.config.get_secret(key_name, '') or self.config.get_secret(f'{provider}_api_key', '')))
            return {'protocol': 1, 'revision': self._revision, 'provider': provider,
                    'model': self.config.llm.model, 'base_url': self.config.llm.base_url,
                    'credential_present': present, 'providers': copy.deepcopy(PROVIDERS)}

    def update(self, values):
        fields = {'provider', 'model', 'api_key', 'revision', 'temperature', 'max_tokens',
                  'timeout', 'streaming', 'cache_enabled'}
        if not isinstance(values, dict) or not values or set(values) - fields:
            raise ValueError('Unknown or empty settings fields')
        with self._lock:
            if 'api_key' in values:
                raw_api_key = values['api_key']
                if not isinstance(raw_api_key, str) or raw_api_key:
                    raise ValueError('AI provider credentials are retired; the local model requires no API key')
            if values.get('provider', 'native') != 'native':
                raise ValueError('Only the installed native model is supported; hosted providers are retired')
            if 'revision' in values and (type(values['revision']) is not int or values['revision'] != self._revision):
                raise ValueError('Settings changed in another session; refresh before saving')
            if self._config_bytes() != self._saved_config:
                raise ValueError('Configuration changed outside this service; restart the service before saving')
            if set(values) == {'revision'}:
                return self.snapshot()
            provider = values.get('provider', self.config.llm.provider)
            entry = next((p for p in PROVIDERS if p['id'] == provider), None)
            if entry is None:
                raise ValueError('Unknown provider')
            candidate = copy.deepcopy(self.config)
            changed_provider = provider != candidate.llm.provider
            candidate.llm.provider = provider
            if changed_provider:
                candidate.llm.model = entry['default_model']
                candidate.llm.base_url = entry['default_url']
            model = values.get('model', candidate.llm.model)
            if not isinstance(model, str) or not model.strip() or len(model) > 256 or any(ord(c) < 32 for c in model):
                raise ValueError('Model must be a non-empty name without control characters')
            model = model.strip()
            allowed_native_models = {"neuroshell-coder-0.5b", "neuroshell-bge-small", "neuroshell-native"}
            if provider == "native" and model not in allowed_native_models:
                raise ValueError("The native provider requires the bundled local NeuroShell model")
            for other in PROVIDERS:
                if model == other['default_model'] and provider != other['id']:
                    raise ValueError('This model belongs to another provider; switch provider first')
            candidate.llm.model = model
            for name, low, high in [('temperature', 0, 2), ('max_tokens', 64, 32768), ('timeout', 5, 300)]:
                if name in values:
                    value = values[name]
                    allowed_types = (int, float) if name == 'temperature' else (int,)
                    if type(value) not in allowed_types or not math.isfinite(value) or not low <= value <= high:
                        raise ValueError(f'{name} must be between {low} and {high}')
                    setattr(candidate.llm, name, value)
            for name in ('streaming', 'cache_enabled'):
                if name in values:
                    if type(values[name]) is not bool:
                        raise ValueError(f'{name} must be a boolean')
                    setattr(candidate.llm, name, values[name])
            for env_name, setting in config_module.ENV_OVERRIDES.items():
                path, converter = setting if isinstance(setting, tuple) else (setting, str)
                if path.startswith('llm.') and env_name in os.environ:
                    raw_env = os.environ[env_name]
                    try:
                        parsed_env = converter(raw_env)
                        if isinstance(parsed_env, float) and not math.isfinite(parsed_env):
                            raise ValueError(f'non-finite float {raw_env!r}')
                    except (ValueError, TypeError) as exc:
                        _settings_log.warning(
                            "Ignoring malformed environment override %s=%r: %s",
                            env_name,
                            raw_env,
                            exc,
                        )
                        continue
                    if parsed_env != getattr(candidate.llm, path[4:]):
                        raise ValueError(f'{env_name} overrides this setting; update or unset it first')
            if candidate.llm == self.config.llm and candidate._secrets == self.config._secrets:
                return self.snapshot()
            try:
                prepared = self.runtime.prepare(candidate)
            except Exception:
                raise RuntimeError('Provider client could not be initialized') from None
            try:
                candidate.save()
            except Exception:
                self.runtime.discard(prepared)
                raise RuntimeError('Settings could not be saved; active settings were preserved') from None
            self.config.llm = candidate.llm
            self.config._secrets = candidate._secrets
            self.runtime.publish(prepared)
            self._saved_config = self._config_bytes()
            self._revision += 1
            return self.snapshot()

    def reset_llm(self):
        """Reset the live LLM configuration without changing unrelated settings."""
        defaults = config_module.LLMConfig()
        return self.update({name: getattr(defaults, name) for name in
                            ('provider', 'model', 'temperature', 'max_tokens', 'timeout', 'streaming', 'cache_enabled')})

    def record_config_save(self):
        """Track a successful save made by the same application's config editor."""
        with self._lock:
            self._saved_config = self._config_bytes()

    def save_config(self):
        with self._lock:
            if self._config_bytes() != self._saved_config:
                raise ValueError('Configuration changed outside this service; restart the service before saving')
            try:
                self.config.save()
            except Exception:
                raise RuntimeError('Configuration could not be saved') from None
            self.record_config_save()
