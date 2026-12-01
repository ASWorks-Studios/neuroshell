"""Configuration writes must survive failed storage without claiming success."""
from unittest.mock import Mock

import pytest

import config as module
from config import Config


@pytest.fixture
def storage(tmp_path, monkeypatch):
    monkeypatch.setattr(module, 'NEUROSHELL_DIR', tmp_path)
    monkeypatch.setattr(module, 'CONFIG_FILE', tmp_path / 'config.toml')
    monkeypatch.setattr(module, 'SECRETS_FILE', tmp_path / '.secrets.json')
    monkeypatch.setattr(module, 'PROFILES_DIR', tmp_path / 'profiles')
    return tmp_path


def test_failed_serialization_preserves_existing_config(storage, monkeypatch):
    config = Config()
    config.save()
    before = module.CONFIG_FILE.read_bytes()
    config.llm.model = 'changed'
    def fail_dump(*args, **kwargs):
        raise ValueError('cannot serialize')
    monkeypatch.setattr(module.toml, 'dump', fail_dump)
    monkeypatch.setattr(module.toml, 'dumps', fail_dump)
    with pytest.raises(ValueError, match='serialize'):
        config.save()
    assert module.CONFIG_FILE.read_bytes() == before


def test_failed_replace_preserves_config_and_cleans_temporary_file(storage, monkeypatch):
    config = Config()
    config.save()
    before = module.CONFIG_FILE.read_bytes()
    names = sorted(p.name for p in storage.iterdir())
    monkeypatch.setattr(module.os, 'replace', Mock(side_effect=OSError('disk unavailable')))
    config.llm.model = 'changed'
    with pytest.raises(OSError, match='disk unavailable'):
        config.save()
    assert module.CONFIG_FILE.read_bytes() == before
    assert sorted(p.name for p in storage.iterdir()) == names


@pytest.mark.parametrize('existing', [False, True])
def test_failed_secret_storage_preserves_memory_and_disk(storage, monkeypatch, existing):
    config = Config()
    if existing:
        config.set_secret('TEST_FIXTURE', 'previous-value')
    before = module.SECRETS_FILE.read_bytes() if existing else None
    monkeypatch.setattr(module, '_fernet_encrypt', Mock(side_effect=OSError('encryption unavailable')))
    with pytest.raises(OSError):
        config.set_secret('TEST_FIXTURE', 'replacement-value')
    assert config.get_secret('TEST_FIXTURE') == ('previous-value' if existing else '')
    assert (module.SECRETS_FILE.read_bytes() if module.SECRETS_FILE.exists() else None) == before


@pytest.mark.parametrize('name', ['', '../escape', '..\\escape', 'a/b', 'a\\b', 'a:b', '.', '..', 'NUL', 'name.'])
def test_profile_name_cannot_escape_profile_directory(storage, name):
    with pytest.raises(ValueError):
        Config().save_profile(name)
    assert not list(storage.rglob('*.toml'))


def test_unicode_config_and_profile_round_trip(storage):
    config = Config()
    config.llm.model = 'local/café-नमस्ते'
    config._active_profile = 'internal'
    config._secrets = {'fixture': 'not-in-config'}
    config.save()
    config.save_profile('Research notes')
    for path in (module.CONFIG_FILE, module.PROFILES_DIR / 'Research notes.toml'):
        data = module.toml.loads(path.read_text(encoding='utf-8'))
        assert data['llm']['model'] == config.llm.model
        assert all(not key.startswith('_') for key in data)
        assert 'not-in-config' not in path.read_text(encoding='utf-8')
    assert Config().list_profiles() == ['Research notes']


def test_missing_toml_cannot_report_success(storage, monkeypatch):
    monkeypatch.setattr(module, 'toml', None)
    with pytest.raises(RuntimeError, match='TOML'):
        Config().save()
    assert not module.CONFIG_FILE.exists()


def test_secret_replace_failure_is_atomic(storage, monkeypatch):
    config = Config()
    config.set_secret('FIXTURE', 'original-value')
    before = module.SECRETS_FILE.read_bytes()
    monkeypatch.setattr(module.os, 'replace', Mock(side_effect=OSError('cannot replace')))
    with pytest.raises(OSError):
        config.set_secret('FIXTURE', 'changed-value')
    assert module.SECRETS_FILE.read_bytes() == before
    assert config.get_secret('FIXTURE') == 'original-value'


def test_unreadable_master_key_is_not_replaced(storage, monkeypatch):
    from pathlib import Path
    key = storage / '.master.key'
    key.write_bytes(b'existing-key-must-not-change')
    original_read = Path.read_bytes
    def read(path):
        if path == key:
            raise PermissionError('key is unreadable')
        return original_read(path)
    monkeypatch.setattr(Path, 'read_bytes', read)
    with pytest.raises(PermissionError):
        module._get_master_seed()
    assert original_read(key) == b'existing-key-must-not-change'


def test_concurrent_first_use_keeps_one_master_key(storage, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    original_random = module.os.urandom
    barrier = Barrier(4)
    def random_bytes(size):
        barrier.wait(timeout=5)
        return original_random(size)
    monkeypatch.setattr(module.os, 'urandom', random_bytes)
    with ThreadPoolExecutor(max_workers=4) as pool:
        seeds = list(pool.map(lambda _: module._get_master_seed(), range(4)))
    assert len(set(seeds)) == 1
    assert (storage / '.master.key').read_bytes() == seeds[0]


@pytest.mark.parametrize('payload', [b'', b'not-base64', b'YWJj'])
def test_corrupt_master_key_cannot_encrypt_new_secrets(storage, payload):
    key = storage / '.master.key'
    key.write_bytes(payload)
    with pytest.raises(ValueError, match='master key'):
        Config().set_secret('FIXTURE', 'synthetic-value')
    assert key.read_bytes() == payload
    assert not module.SECRETS_FILE.exists()
