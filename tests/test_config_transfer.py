"""Configuration transfer preserves boundaries, approval context and failed-write state."""
import json
import os
from pathlib import Path
from unittest.mock import Mock

import pytest

from extensions.config_transfer import MachineSync, TransferError


def bundle(tmp_path, data, **extra):
    path = tmp_path / 'import with spaces.json'
    path.write_text(json.dumps({'machine': 'fixture', 'data': data, **extra}), encoding='utf-8')
    return path


def commit(service, path):
    review = service.preview_import(path)
    assert 'error' not in review, review
    return service.import_config(path, review['token'])


def test_round_trip_loads_real_consumers_and_shared_memory_path(tmp_path, monkeypatch):
    from extensions.alias_manager import AliasManager
    from extensions.desktop_features import SnippetManager, ThemeEngine
    from extensions.session_memory import SessionMemory
    source, target = tmp_path/'source', tmp_path/'target'
    source.mkdir()
    monkeypatch.setattr('extensions.alias_manager.ALIASES_FILE', source/'aliases.json')
    assert AliasManager(False).add('fixture', 'echo "a;b"')
    SnippetManager(source).save('demo', 'git status', tags=['dev'])
    ThemeEngine(source).set_theme('ocean')
    memory = SessionMemory(source/'memory')
    memory.record('list', 'ls', True, 1.5)
    exported = MachineSync(source).export_config()
    assert 'memory/session_memory.json' in json.loads(exported.read_text())['data']
    service = MachineSync(target)
    preview = service.preview_import(exported)
    assert not target.exists()
    result = service.import_config(exported, preview['token'])
    assert 'error' not in result, result
    assert set(result['imported'].values()) == {'created'}
    monkeypatch.setattr('extensions.alias_manager.ALIASES_FILE', target/'aliases.json')
    assert AliasManager(False).get('fixture') == 'echo "a;b"'
    assert SnippetManager(target).get('demo').command == 'git status'
    assert ThemeEngine(target).current_name == 'ocean'
    assert len(SessionMemory(target/'memory')._entries) == 1


def test_preview_required_and_bound_to_source_destination_root_and_expiry(tmp_path, monkeypatch):
    from extensions import config_transfer as module
    path = bundle(tmp_path, {'aliases.json': {'fixture': 'echo first'}})
    service = MachineSync(tmp_path/'config')
    assert service.import_config(path)['error']
    assert not service.config_dir.exists()
    for mutation in ('source', 'destination', 'root', 'expiry'):
        path = bundle(tmp_path, {'aliases.json': {'fixture': 'echo first'}})
        service = MachineSync(tmp_path/('config-'+mutation))
        preview = service.preview_import(path)
        if mutation == 'source':
            path.write_text(path.read_text().replace('first', 'second'))
        elif mutation == 'destination':
            service.config_dir.mkdir()
            (service.config_dir/'aliases.json').write_text('{}')
        elif mutation == 'root':
            service.config_dir = tmp_path/'another-root'
        else:
            monkeypatch.setattr(module.time, 'monotonic', lambda deadline=service._review[1]+301: deadline)
        assert 'error' in service.import_config(path, preview['token'])


def test_merge_normalizes_legacy_aliases_and_backup_is_exact(tmp_path):
    root = tmp_path/'config'
    root.mkdir()
    original = b'{ "old": "echo old" }\n'
    (root/'aliases.json').write_bytes(original)
    path = bundle(tmp_path, {'aliases.json': {'new': 'echo new'}})
    result = commit(MachineSync(root), path)
    assert result['imported'] == {'aliases.json': 'merged'}
    aliases = json.loads((root/'aliases.json').read_text())
    assert aliases['old']['command'] == 'echo old' and aliases['new']['command'] == 'echo new'
    assert (Path(result['backup'])/'aliases.json').read_bytes() == original


@pytest.mark.parametrize('data', [[], None, 'bad', {'aliases.json': []}, {'aliases.json': {'x': 4}},
    {'aliases.json': {'x': {'name': 'x', 'command': 'echo x', 'usage_count': 'wrong'}}},
    {'snippets.json': {'x': {'name': 'x', 'command': 'echo x', 'tags': [4]}}},
    {'theme.json': {'current': 'x', 'custom': {'x': {'primary': 4}}}},
    {'memory/session_memory.json': {'x': {'input_text': 'x', 'command': 'x', 'success': True}}},
    {'corrections.json': {'x': {}}}, {'aliases.json': {'x': {'name': 'y', 'command': 'x'}}}])
def test_invalid_bundle_is_preflighted_without_changes(tmp_path, data):
    root = tmp_path/'config'
    result = MachineSync(root).preview_import(bundle(tmp_path, data))
    assert 'error' in result and not root.exists()


@pytest.mark.parametrize('raw', ['[]', 'null', '{bad', '{"data":{},"data":{}}',
    '{"schema":true,"data":{}}', '{"schema":999,"data":{}}', '{"data":{"aliases.json":{"x":NaN}}}'])
def test_invalid_envelope_and_json_are_rejected(tmp_path, raw):
    path = tmp_path/'bundle.json'
    path.write_text(raw)
    assert 'error' in MachineSync(tmp_path/'config').preview_import(path)


def test_unknown_files_never_write_credentials_policy_or_traversal(tmp_path):
    path = bundle(tmp_path, {'../../escape': {}, 'config.toml': {}, 'scope.json': {}, 'workspaces.json': {},
                            'aliases.json': {'ok': 'echo ok'}})
    service = MachineSync(tmp_path/'config')
    preview = service.preview_import(path)
    assert len(preview['skipped']) == 4
    result = service.import_config(path, preview['token'])
    assert result['imported'] == {'aliases.json': 'created'}
    assert not (service.config_dir/'config.toml').exists()
    assert not (tmp_path/'escape').exists()


def test_symlink_or_hardlink_cannot_escape_config_sibling_prefix(tmp_path):
    outside = tmp_path/'config-other'
    outside.mkdir()
    victim = outside/'aliases.json'
    victim.write_text('{}')
    root = tmp_path/'config'
    root.mkdir()
    try:
        os.link(victim, root/'aliases.json')
    except OSError:
        pytest.skip('hardlinks unavailable')
    service = MachineSync(root)
    assert 'error' in service.preview_import(bundle(tmp_path, {'aliases.json': {'x': 'echo x'}}))
    with pytest.raises(TransferError):
        service.export_config()
    assert victim.read_text() == '{}'


def test_atomic_failure_rolls_back_and_reports_no_imports(tmp_path, monkeypatch):
    from extensions import config_transfer as module
    root = tmp_path/'config'
    root.mkdir()
    original = b'{"old":"echo old"}'
    (root/'aliases.json').write_bytes(original)
    path = bundle(tmp_path, {'aliases.json': {'new': 'echo new'}, 'corrections.json': {'hello': 'echo hello'}})
    service = MachineSync(root)
    review = service.preview_import(path)
    real = module._atomic
    def fail_second(path, payload, expected=...):
        if path.name == 'corrections.json':
            raise OSError('fixture disk failure')
        return real(path, payload, expected)
    monkeypatch.setattr(module, '_atomic', fail_second)
    result = service.import_config(path, review['token'])
    assert result['imported'] == {} and result['rolled_back'] and result['error']
    assert (root/'aliases.json').read_bytes() == original
    assert not (root/'corrections.json').exists()
    assert Path(result['backup']).exists()


def test_export_is_no_clobber_bounded_and_preserves_corrupt_local_files(tmp_path, monkeypatch):
    from extensions import config_transfer as module
    root = tmp_path/'config'
    root.mkdir()
    service = MachineSync(root)
    target = service.export_config()
    before = target.read_bytes()
    with pytest.raises(TransferError):
        service.export_config()
    assert target.read_bytes() == before
    (root/'aliases.json').write_text('{invalid')
    with pytest.raises(TransferError):
        service.export_config(tmp_path/'new.json')
    assert not (tmp_path/'new.json').exists()
    path = bundle(tmp_path, {'aliases.json': {'x': 'x'*100}})
    monkeypatch.setattr(module, 'MAX_BYTES', 64)
    assert 'error' in service.preview_import(path)


def test_ui_confirms_only_reviewed_data_and_handles_quoted_paths(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from main import NeuroShell
    calls = []
    monkeypatch.setattr('core.scope_client.require_scope', lambda *args: calls.append(args))
    service = MachineSync(tmp_path/'config')
    path = bundle(tmp_path, {'aliases.json': {'x': 'echo x'}})
    ui = Mock()
    ui.confirm.return_value = False
    app = SimpleNamespace(ext_sync=service, executor=SimpleNamespace(cwd=str(tmp_path)), ui=ui)
    NeuroShell._handle_config_transfer(app, f'sync import "{path.name}"')
    assert not service.config_dir.exists()
    ui.confirm.return_value = True
    NeuroShell._handle_config_transfer(app, f'sync import "{path.name}"')
    assert (service.config_dir/'aliases.json').exists()
    assert any('Restart' in str(call) for call in ui.method_calls)
    assert ('file', str(service.config_dir)) in calls


def test_preview_shows_exact_before_after_without_executing(tmp_path, monkeypatch):
    import subprocess
    root = tmp_path/'config'
    root.mkdir()
    (root/'aliases.json').write_text('{"x":"echo before"}')
    monkeypatch.setattr(subprocess, 'Popen', Mock(side_effect=AssertionError('must not execute')))
    path = bundle(tmp_path, {'aliases.json': {'x': 'echo after'}})
    service = MachineSync(root)
    review = service.preview_import(path)
    assert review['files']['aliases.json']['before']['x'] == 'echo before'
    assert review['files']['aliases.json']['after']['x']['command'] == 'echo after'
    service.cancel_import(review['token'])
    assert 'error' in service.import_config(path, review['token'])
    assert json.loads((root/'aliases.json').read_text()) == {'x': 'echo before'}


def test_skipped_names_cannot_inject_terminal_controls(tmp_path):
    service = MachineSync(tmp_path/'config')
    path = bundle(tmp_path, {'\x1b[2J': {}, 'aliases.json': {'x': 'echo x'}})
    review = service.preview_import(path)
    assert not any('\x1b' in name for name in review['skipped'])


def test_symlinked_parent_and_root_are_rejected(tmp_path):
    outside = tmp_path/'outside'
    outside.mkdir()
    root = tmp_path/'linked'
    try:
        root.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip('symlink creation unavailable')
    service = MachineSync(root)
    path = bundle(tmp_path, {'aliases.json': {'x': 'echo x'}})
    assert 'error' in service.preview_import(path)
    with pytest.raises(TransferError):
        service.export_config()
    assert list(outside.iterdir()) == []


def test_backup_failure_changes_no_live_files(tmp_path, monkeypatch):
    from extensions import config_transfer as module
    service = MachineSync(tmp_path/'config')
    path = bundle(tmp_path, {'aliases.json': {'x': 'echo x'}})
    review = service.preview_import(path)
    monkeypatch.setattr(module, '_atomic', Mock(side_effect=OSError('backup unavailable')))
    result = service.import_config(path, review['token'])
    assert result['error'] and result['imported'] == {} and result['rolled_back']
    assert not (service.config_dir/'aliases.json').exists()


def test_rollback_failure_reports_remaining_changes_and_backup(tmp_path, monkeypatch):
    from extensions import config_transfer as module
    root = tmp_path/'config'
    root.mkdir()
    original = b'{"old":"echo old"}'
    (root/'aliases.json').write_bytes(original)
    service = MachineSync(root)
    path = bundle(tmp_path, {'aliases.json': {'new': 'echo new'}, 'corrections.json': {'x': 'echo x'}})
    review = service.preview_import(path)
    real = module._atomic
    published = False
    def failing(target, payload, expected):
        nonlocal published
        if target == root/'corrections.json' or target == root/'aliases.json' and published:
            raise OSError('injected publish/rollback failure')
        real(target, payload, expected)
        if target == root/'aliases.json':
            published = True
    monkeypatch.setattr(module, '_atomic', failing)
    result = service.import_config(path, review['token'])
    assert result['error'] and not result['rolled_back']
    assert 'aliases.json' in result['imported'] and result['rollback_errors']
    assert (Path(result['backup'])/'aliases.json').read_bytes() == original


def test_ui_revoked_scope_after_review_writes_nothing(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from main import NeuroShell
    service = MachineSync(tmp_path/'config')
    path = bundle(tmp_path, {'aliases.json': {'x': 'echo x'}})
    check = Mock(side_effect=[{}, {}, PermissionError('scope revoked')])
    monkeypatch.setattr('core.scope_client.require_scope', check)
    ui = Mock()
    ui.confirm.return_value = True
    app = SimpleNamespace(ext_sync=service, executor=SimpleNamespace(cwd=str(tmp_path)), ui=ui)
    NeuroShell._handle_config_transfer(app, f'sync import "{path.name}"')
    assert not service.config_dir.exists() and service._review is None
    assert 'scope revoked' in ui.print_error.call_args.args[0]


def test_rollback_preserves_concurrent_writer_and_reports_remaining_changes(tmp_path, monkeypatch):
    from extensions import config_transfer as module
    root = tmp_path/'config'
    root.mkdir()
    (root/'aliases.json').write_text('{"old":"echo old"}')
    path = bundle(tmp_path, {'aliases.json': {'new': 'echo new'}, 'corrections.json': {'hi': 'echo hi'}})
    service = MachineSync(root)
    review = service.preview_import(path)
    real = module._atomic
    def interfere(target, payload, expected):
        if target == root/'corrections.json':
            (root/'aliases.json').write_text('{"concurrent":"echo concurrent"}')
            raise OSError('fixture concurrent writer')
        return real(target, payload, expected)
    monkeypatch.setattr(module, '_atomic', interfere)
    result = service.import_config(path, review['token'])
    assert not result['rolled_back'] and result['rollback_errors']
    assert 'aliases.json' in result['imported']
    assert 'concurrent' in (root/'aliases.json').read_text()
    assert (Path(result['backup'])/'aliases.json').read_text() == '{"old":"echo old"}'


def test_backup_failure_never_changes_live_files(tmp_path, monkeypatch):
    from extensions import config_transfer as module
    root = tmp_path/'config'
    root.mkdir()
    original = b'{"old":"echo old"}'
    (root/'aliases.json').write_bytes(original)
    service = MachineSync(root)
    path = bundle(tmp_path, {'aliases.json': {'x': 'echo x'}})
    review = service.preview_import(path)
    monkeypatch.setattr(module, '_atomic', Mock(side_effect=OSError('backup failed')))
    result = service.import_config(path, review['token'])
    assert result['error'] and result['imported'] == {}
    assert (root/'aliases.json').read_bytes() == original


def test_legacy_memory_alias_canonicalization_and_conflict(tmp_path):
    memory = {'hash': {'input_text': 'list', 'command': 'ls', 'success': True, 'timestamp': 1}}
    service = MachineSync(tmp_path/'config')
    path = bundle(tmp_path, {'session_memory.json': memory})
    assert commit(service, path)['imported'] == {'memory/session_memory.json': 'created'}
    assert not (service.config_dir/'session_memory.json').exists()
    path = bundle(tmp_path, {'session_memory.json': memory, 'memory/session_memory.json': memory})
    assert 'error' in service.preview_import(path)


def test_request_local_import_path_does_not_use_other_session_cwd(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from core.request_context import command_request
    from main import NeuroShell
    monkeypatch.setattr('core.scope_client.require_scope', lambda *args: {})
    service = MachineSync(tmp_path/'config')
    path = bundle(tmp_path, {'aliases.json': {'x': 'echo x'}})
    ui = Mock()
    ui.confirm.return_value = False
    app = SimpleNamespace(ext_sync=service, executor=SimpleNamespace(cwd=str(tmp_path/'other')), ui=ui)
    with command_request(str(tmp_path)):
        NeuroShell._handle_config_transfer(app, f'sync import "{path.name}"')
    ui.confirm.assert_called_once()
    assert not service.config_dir.exists()


def test_empty_or_unsupported_import_reports_no_change_without_confirmation(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from main import NeuroShell
    monkeypatch.setattr('core.scope_client.require_scope', lambda *args: {})
    service = MachineSync(tmp_path/'config')
    path = bundle(tmp_path, {'config.toml': {'unsafe': True}})
    ui = Mock()
    app = SimpleNamespace(ext_sync=service, executor=SimpleNamespace(cwd=str(tmp_path)), ui=ui)
    NeuroShell._handle_config_transfer(app, f'sync import "{path.name}"')
    ui.confirm.assert_not_called()
    assert service._review is None and not service.config_dir.exists()
    assert 'No supported files' in ui.print_info.call_args.args[0]
