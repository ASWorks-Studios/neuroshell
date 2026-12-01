"""Context must describe actual workspace state without executing project files."""
import json
import socket
import subprocess
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from config import Config
from core.context import ContextManager, ContextSnapshot, GitContext, NetworkStatus


@pytest.fixture
def context():
    return ContextManager(Config())


@pytest.mark.parametrize('files,kind,manager,name,entry,count', [
    ({'pyproject.toml': '[project]\nname="demo"\nversion="1"\ndependencies=["one", "two"]\n[project.scripts]\ndemo="main:run"', 'main.py': ''}, 'python', 'pip', 'demo', 'main.py', 2),
    ({'pyproject.toml': '[tool.poetry]\nname="poem"\nversion="1"', 'poetry.lock': '', 'app.py': ''}, 'python', 'poetry', 'poem', 'app.py', 0),
    ({'pyproject.toml': '[project]\nname="demo"', 'Pipfile': ''}, 'python', 'pipenv', 'demo', '', 0),
    ({'requirements.txt': '# comment\n  # indented comment\none==1\n\ntwo>=2', '__main__.py': ''}, 'python', 'pip', '', '__main__.py', 2),
    ({'Pipfile': ''}, 'python', 'pipenv', '', '', 0),
    ({'setup.py': 'raise AssertionError("must not execute")'}, 'python', 'pip', '', '', 0),
    ({'package.json': '{"name":"web","main":"server.js","dependencies":{"one":"1"},"devDependencies":{"two":"2"}}'}, 'node', 'npm', 'web', 'server.js', 2),
    ({'package.json': '{"name":"web"}', 'yarn.lock': ''}, 'node', 'yarn', 'web', 'index.js', 0),
    ({'package.json': '{"name":"web"}', 'pnpm-lock.yaml': ''}, 'node', 'pnpm', 'web', 'index.js', 0),
    ({'package.json': '{"name":"web"}', 'bun.lockb': ''}, 'node', 'bun', 'web', 'index.js', 0),
    ({'Cargo.toml': '[package]\nname="crate"\nversion="1.0.0"', 'src/main.rs': ''}, 'rust', 'cargo', 'crate', 'src/main.rs', 0),
    ({'go.mod': 'module example.test/demo\ngo 1.22', 'cmd/main.go': ''}, 'go', 'go', 'example.test/demo', 'cmd/main.go', 0),
    ({'pom.xml': '<project/>'}, 'java', 'maven', '', '', 0),
    ({'build.gradle': ''}, 'java', 'gradle', '', '', 0),
    ({'build.gradle.kts': ''}, 'java', 'gradle', '', '', 0),
    ({'CMakeLists.txt': ''}, 'cpp', 'cmake', '', '', 0),
    ({'Makefile': '', 'main.c': ''}, 'cpp', 'make', '', '', 0),
    ({'main.tf': ''}, 'terraform', 'terraform', '', '', 0),
    ({'Makefile': ''}, '', '', '', '', 0), ({}, '', '', '', '', 0),
])
def test_project_metadata_matches_manifest_and_existing_entrypoint(context, tmp_path, files, kind, manager, name, entry, count):
    for filename, content in files.items():
        path = tmp_path / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')
    detected = context._detect_project(str(tmp_path))
    assert (detected.type, detected.manager, detected.name, detected.entry_point, detected.dependencies_count) == (kind, manager, name, entry, count)


def test_rust_metadata_comes_from_package_not_dependency_sections(context, tmp_path):
    (tmp_path / 'Cargo.toml').write_text('[package]\nname="real-package"\nversion="1.2.3"\n[dependencies.serde]\nversion="9.9.9"')
    project = context._detect_project(str(tmp_path))
    assert project.name == 'real-package' and project.version == '1.2.3'


def test_go_module_can_follow_leading_comments(context, tmp_path):
    (tmp_path / 'go.mod').write_text('// generated configuration\n\nmodule example.test/app // comment\ngo 1.22')
    assert context._detect_project(str(tmp_path)).name == 'example.test/app'


@pytest.mark.parametrize('filename,content,kind', [('pyproject.toml', '[broken', 'python'),
    ('package.json', '{broken', 'node'), ('package.json', '[]', 'node'), ('Cargo.toml', '[broken', 'rust')])
def test_malformed_manifest_does_not_prevent_other_workspace_detection(context, tmp_path, filename, content, kind):
    (tmp_path / filename).write_text(content)
    for name in ('tests', '.github/workflows'):
        (tmp_path / name).mkdir(parents=True)
    for name in ('Dockerfile.dev', 'Makefile', 'README.md', 'LICENSE.txt'):
        (tmp_path / name).write_text('')
    result = context._detect_project(str(tmp_path))
    assert result.type == kind
    assert result.has_tests and result.has_ci and result.has_dockerfile
    assert result.has_makefile and result.readme_exists and result.license_exists


@pytest.mark.parametrize('variable,value,kind,name', [('VIRTUAL_ENV', '/envs/project', 'venv', 'project'),
    ('CONDA_DEFAULT_ENV', 'project', 'conda', 'project'), ('POETRY_ACTIVE', '1', 'poetry', 'poetry'),
    ('PYENV_VERSION', '3.12.0', 'pyenv', '3.12.0'), ('NVM_DIR', '/nvm', 'nvm', 'v22.0.0'),
    ('UNRELATED', 'fixture', '', '')])
def test_environment_detection_uses_active_tool_not_another_project(context, monkeypatch, variable, value, kind, name):
    for key in ('VIRTUAL_ENV', 'CONDA_DEFAULT_ENV', 'CONDA_PREFIX', 'POETRY_ACTIVE', 'PYENV_VERSION', 'NVM_DIR'):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv(variable, value)
    monkeypatch.setattr(context, '_cmd_output', Mock(return_value='v22.0.0'))
    result = context._get_virtualenv_context()
    assert (result.type, result.name, result.active) == (kind, name, bool(kind))


def test_git_porcelain_leading_space_does_not_turn_unstaged_into_staged(context, monkeypatch, tmp_path):
    def run(args, **kwargs):
        command = args[1:]
        outputs = {('rev-parse', '--is-inside-work-tree'): 'true\n',
                   ('branch', '--show-current'): 'main\n',
                   ('status', '--porcelain'): ' M notes.txt\n?? new.txt\n',
                   ('rev-list', '--left-right', '--count', 'HEAD...@{u}'): '2\t3\n'}
        return subprocess.CompletedProcess(args, 0, outputs.get(tuple(command), ''), '')
    monkeypatch.setattr(subprocess, 'run', run)
    result = context._get_git_context(str(tmp_path))
    assert result.is_repo and result.has_changes
    assert (result.staged_count, result.unstaged_count, result.untracked_count) == (0, 1, 1)
    assert result.ahead == 2 and result.behind == 3


def test_bare_repository_is_not_reported_as_worktree(context, monkeypatch, tmp_path):
    monkeypatch.setattr(subprocess, 'run', Mock(return_value=subprocess.CompletedProcess([], 0, 'false\n', '')))
    assert not context._get_git_context(str(tmp_path)).is_repo


@pytest.mark.parametrize('exception', [FileNotFoundError('git missing'), subprocess.TimeoutExpired('git', 3)])
def test_git_probe_failure_leaves_context_usable(context, tmp_path, monkeypatch, exception):
    monkeypatch.setattr(subprocess, 'run', Mock(side_effect=exception))
    assert not context._get_git_context(str(tmp_path)).is_repo
    assert context._git_cmd(str(tmp_path), 'status') == ''
    assert context._cmd_output('node', '--version') == ''


@pytest.mark.parametrize('connection_error,dns_error,online,dns', [(False, False, True, True),
    (False, True, True, False), (True, False, False, False)])
def test_network_status_distinguishes_connectivity_from_dns(context, monkeypatch, connection_error, dns_error, online, dns):
    connection = Mock()
    connect = Mock(side_effect=TimeoutError() if connection_error else None, return_value=connection)
    monkeypatch.setattr(socket, 'create_connection', connect)
    monkeypatch.setattr(socket, 'getaddrinfo', Mock(side_effect=socket.gaierror() if dns_error else None, return_value=[]))
    assert context.check_network() is online
    status = context._get_network_status()
    assert status.is_online is online and status.dns_working is dns
    connect.assert_called_once()
    assert connection.close.called == (not connection_error)


def test_tool_cache_reuses_even_an_empty_result(context, monkeypatch):
    context.KNOWN_TOOLS = ['git', 'node']
    which = Mock(return_value=None)
    monkeypatch.setattr('shutil.which', which)
    assert context._get_available_tools() == []
    assert context._get_available_tools() == []
    assert which.call_count == 2
    context.invalidate_cache()
    assert context._get_available_tools() == [] and which.call_count == 4


@pytest.mark.parametrize('contents,services', [('services:\n  app: {}\n  db: {}\n', ['app', 'db']),
    ('[broken', []), ('services: null', [])])
def test_container_context_preserves_compose_file_on_parse_failure(context, tmp_path, monkeypatch, contents, services):
    (tmp_path / 'compose.yaml').write_text(contents)
    monkeypatch.setenv('CONTAINER', 'fixture')
    monkeypatch.setattr('shutil.which', lambda _: '/fake/docker')
    monkeypatch.setattr(subprocess, 'run', Mock(return_value=subprocess.CompletedProcess([], 0, 'first\nsecond\n', '')))
    result = context._get_container_context(str(tmp_path))
    assert result.is_inside_container and result.running_containers == 2
    assert result.compose_file == 'compose.yaml' and result.compose_services == services


def test_summary_and_prompt_include_real_session_metadata(context, tmp_path, monkeypatch):
    snapshot = ContextSnapshot(cwd=str(tmp_path), os_name='Fixture', shell='bash')
    snapshot.git = GitContext(is_repo=True, branch='main', ahead=1, behind=2, staged_count=3,
                              unstaged_count=4, untracked_count=5, stash_count=6, active_merge=True, active_rebase=True)
    snapshot.project.type = 'python'
    snapshot.project.manager = 'pip'
    snapshot.project.name = 'example'
    snapshot.virtualenv.active = True
    snapshot.virtualenv.type = 'venv'
    snapshot.virtualenv.name = 'example-env'
    snapshot.container.running_containers = 2
    snapshot.resources.cpu_percent = 90
    snapshot.files_in_cwd = ['Dockerfile', 'README.md']
    snapshot.available_tools = ['git']
    context.get_context = Mock(return_value=snapshot)
    identity = NS(cli_installed=True, authenticated=True, username='fixture-user', profile_url='https://example.test', install_command='')
    monkeypatch.setattr('operations.github_access.get_cached_github_identity', lambda _: identity)
    summary = context.get_context_summary()
    assert all(value in summary for value in ('main', 'MERGE', 'REBASE', 'python/pip', 'example-env', '2 running', 'CPU:90%', '@fixture-user'))
    prompt = context.get_prompt_context()
    assert prompt['git_branch'] == 'main' and prompt['virtual_env'] == 'example-env'
    assert prompt['github']['username'] == 'fixture-user'
    assert prompt['cwd'] == str(tmp_path)


def test_missing_working_directory_is_a_usable_empty_listing(context, tmp_path):
    assert context._get_cwd_files(str(tmp_path / 'missing')) == []


@pytest.mark.parametrize('state', ['planning', 'cyber', 'unavailable'])
@pytest.mark.parametrize('probe', ['git', 'git_command', 'container', 'runtime', 'network'])
def test_automatic_probes_respect_live_authority(context, tmp_path, monkeypatch, policy_service, state, probe):
    if state == 'unavailable':
        monkeypatch.setattr('core.scope_client.check_scope', Mock(side_effect=PermissionError('unavailable')))
    else:
        policy_service.state.update({'planning': True} if state == 'planning' else {'edition': 'cyber'})
    process = Mock(return_value=subprocess.CompletedProcess([], 0, 'true\n', ''))
    connect = Mock(return_value=Mock())
    dns = Mock(return_value=[])
    monkeypatch.setattr(subprocess, 'run', process)
    monkeypatch.setattr(socket, 'create_connection', connect)
    monkeypatch.setattr(socket, 'getaddrinfo', dns)
    monkeypatch.setattr('shutil.which', lambda _: '/fixture/docker')
    probes = {
        'git': lambda: context._get_git_context(str(tmp_path)),
        'git_command': lambda: context._git_cmd(str(tmp_path), 'status'),
        'container': lambda: context._get_container_context(str(tmp_path)),
        'runtime': lambda: context._cmd_output('node', '--version'),
        'network': context.check_network,
    }
    probes[probe]()
    process.assert_not_called()
    connect.assert_not_called()
    dns.assert_not_called()


def test_blocked_container_probe_still_reads_local_manifest(context, tmp_path, policy_service, monkeypatch):
    (tmp_path / 'compose.yaml').write_text('services:\n  app: {}\n')
    policy_service.state.update({'planning': True})
    monkeypatch.setattr('shutil.which', lambda _: '/fixture/docker')
    process = Mock()
    monkeypatch.setattr(subprocess, 'run', process)
    result = context._get_container_context(str(tmp_path))
    assert result.compose_services == ['app'] and result.compose_file == 'compose.yaml'
    process.assert_not_called()


def test_proxy_credentials_are_not_in_environment_context(context, monkeypatch):
    monkeypatch.setenv('HTTPS_PROXY', 'https://fixture-user:fixture-password@proxy.example:8443')
    assert 'fixture-password' not in json.dumps(context._get_safe_env_vars())
