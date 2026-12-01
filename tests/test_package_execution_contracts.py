"""Package manager boundaries are mocked: these tests never change installed apps."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from operations.downloader import UniversalDownloader
from operations.uninstaller import InstalledApp, UniversalUninstaller


@pytest.fixture
def managers(monkeypatch):
    run = Mock(return_value=SimpleNamespace(returncode=0))
    monkeypatch.setattr('subprocess.run', run)
    monkeypatch.setattr(UniversalDownloader, '_resolve_package_dynamically', lambda *args: None)
    return run


@pytest.mark.parametrize('system,expected', [
    ('Windows', [['winget', 'install', '--id', 'testpackage', '--exact', '--accept-source-agreements', '--accept-package-agreements']]),
    ('Darwin', [['brew', 'install', 'testpackage']]),
    ('Linux', [['sudo', 'apt', 'update'], ['sudo', 'apt', 'install', '-y', 'testpackage']]),
])
def test_installer_passes_literal_argv(managers, monkeypatch, system, expected):
    monkeypatch.setattr('platform.system', lambda: system)
    assert UniversalDownloader()._download_application('testpackage').success
    assert [call.args[0] for call in managers.call_args_list] == expected
    assert all(call.kwargs['shell'] is False for call in managers.call_args_list)


@pytest.mark.parametrize('system', ['Windows', 'Darwin', 'Linux'])
@pytest.mark.parametrize('package', ['test;echo bad', '$(echo bad)', '--help', '../local', 'test\nother', 'ambiguous package'])
def test_installer_rejects_unresolved_or_unsafe_identifiers(managers, monkeypatch, system, package):
    monkeypatch.setattr('platform.system', lambda: system)
    assert not UniversalDownloader()._download_application(package).success
    managers.assert_not_called()


def test_failed_repository_update_never_starts_install(managers, monkeypatch):
    monkeypatch.setattr('platform.system', lambda: 'Linux')
    managers.return_value.returncode = 17
    result = UniversalDownloader()._download_application('testpackage')
    assert not result.success and '17' in result.error_message
    managers.assert_called_once_with(['sudo', 'apt', 'update'], shell=False)


@pytest.fixture
def removal(monkeypatch, managers):
    uninstaller = UniversalUninstaller()
    app = InstalledApp('Fixture App', source='winget', app_id='Fixture.App',
                       uninstall_args=['winget', 'uninstall', '--id', 'Fixture.App', '--exact'])
    monkeypatch.setattr(uninstaller, 'discover_installed_apps', Mock(return_value=[app]))
    return uninstaller, app, managers


@pytest.mark.parametrize('answer', ['n', '', 'maybe'])
def test_uninstall_honors_declined_confirmation(removal, monkeypatch, answer):
    uninstaller, _, run = removal
    monkeypatch.setattr('builtins.input', lambda _: answer)
    result = uninstaller.uninstall('Fixture App', silent=True)
    assert not result.success and 'cancelled' in result.details
    run.assert_not_called()


def test_uninstall_without_input_fails_closed(removal, monkeypatch):
    uninstaller, _, run = removal
    monkeypatch.setattr('builtins.input', Mock(side_effect=EOFError))
    assert not uninstaller.uninstall('Fixture App').success
    run.assert_not_called()


@pytest.mark.parametrize('confirm', [True, False])
def test_uninstall_confirmation_and_silent_flags_are_independent(removal, monkeypatch, confirm):
    uninstaller, app, run = removal
    prompt = Mock(return_value='yes')
    monkeypatch.setattr('builtins.input', prompt)
    assert uninstaller.uninstall('Fixture App', silent=True, confirm=confirm).success
    assert prompt.call_count == int(confirm)
    run.assert_called_once_with([*app.uninstall_args, '--silent'], shell=False, executable=None)


def test_missing_and_ambiguous_apps_never_fall_back_to_uninstall(removal):
    uninstaller, app, run = removal
    for matches in ([], [app, InstalledApp('Fixture Editor')]):
        uninstaller.discover_installed_apps.return_value = matches
        assert not uninstaller.uninstall('Fixture', confirm=False).success
    run.assert_not_called()


def test_exact_app_id_resolves_ambiguous_name(removal):
    uninstaller, app, run = removal
    uninstaller.discover_installed_apps.return_value = [InstalledApp('Other App'), app]
    assert uninstaller.uninstall('Fixture.App', confirm=False).success
    run.assert_called_once()


def test_application_suffix_is_part_of_the_exact_name(removal):
    uninstaller, app, run = removal
    uninstaller.discover_installed_apps.return_value = [InstalledApp('Fixture'), app]
    assert uninstaller.uninstall('Fixture App', confirm=False).success
    assert run.call_args.args[0] == app.uninstall_args


def test_same_name_different_ids_remain_visible_for_disambiguation(removal, monkeypatch):
    _, app, _ = removal
    uninstaller = UniversalUninstaller()
    monkeypatch.setattr('operations.uninstaller._IS_WINDOWS', True)
    monkeypatch.setattr(uninstaller, '_query_windows_registry_apps', lambda _: [app])
    monkeypatch.setattr(uninstaller, '_query_winget_apps', lambda _: [InstalledApp(app.name, app_id='Other.ID')])
    assert {row.app_id for row in uninstaller.discover_installed_apps('Fixture')} == {'Fixture.App', 'Other.ID'}


@pytest.mark.parametrize('error', [FileNotFoundError('missing manager'), OSError('execution failed')])
def test_uninstall_launch_errors_are_returned(removal, error):
    uninstaller, _, run = removal
    run.side_effect = error
    result = uninstaller.uninstall('Fixture App', confirm=False)
    assert not result.success and str(error) in result.details


def test_nonzero_uninstall_status_is_not_success(removal):
    uninstaller, _, run = removal
    run.return_value.returncode = 9
    result = uninstaller.uninstall('Fixture App', confirm=False)
    assert not result.success and result.exit_code == 9


def test_windows_registry_preserves_quoted_paths_and_quiet_selection(monkeypatch):
    monkeypatch.setattr('operations.uninstaller._IS_WINDOWS', True)
    command = r'"C:\Program Files\Fixture\uninstall.exe" /remove'
    app = InstalledApp('Fixture', uninstall_command=command, quiet_uninstall_command=command + ' /quiet')
    assert UniversalUninstaller._uninstall_invocation(app, False) == (command, r'C:\Program Files\Fixture\uninstall.exe')
    assert UniversalUninstaller._uninstall_invocation(app, True)[0] == command + ' /quiet'


@pytest.mark.parametrize('command', ['', r'C:\Program Files\Fixture\uninstall.exe', 'cmd.exe /c echo bad',
                                     'powershell.exe -Command bad', 'remove.cmd'])
def test_ambiguous_or_shell_registry_command_is_rejected(monkeypatch, command):
    monkeypatch.setattr('operations.uninstaller._IS_WINDOWS', True)
    with pytest.raises(ValueError):
        UniversalUninstaller._uninstall_invocation(InstalledApp('Fixture', uninstall_command=command), False)


def test_msi_registry_maintenance_command_becomes_removal(monkeypatch):
    monkeypatch.setattr('operations.uninstaller._IS_WINDOWS', True)
    args, executable = UniversalUninstaller._uninstall_invocation(
        InstalledApp('Fixture', uninstall_command='MsiExec.exe /I{FIXTURE-GUID}'), False)
    assert args == 'MsiExec.exe /X{FIXTURE-GUID}' and executable == 'MsiExec.exe'






def test_legacy_frontend_uses_supported_console(monkeypatch):
    import ui.standalone_terminal
    run = Mock()
    monkeypatch.setattr('main.main', run)
    ui.standalone_terminal.main()
    run.assert_called_once_with()
