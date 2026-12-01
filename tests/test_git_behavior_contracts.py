"""Repository workflows run in disposable repositories, with no remote services."""
import asyncio
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

from operations.git_ops import GitOps, GitTool


@pytest.fixture
def repo(tmp_path, monkeypatch):
    config = tmp_path / 'empty-config'
    config.write_text('')
    templates = tmp_path / 'templates'
    templates.mkdir()
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(config))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    monkeypatch.setenv('GIT_CONFIG_COUNT', '0')
    monkeypatch.setenv('GIT_TEMPLATE_DIR', str(templates))
    directory = tmp_path / 'repo'
    directory.mkdir()
    git = GitOps(directory)
    for args in (['init', '-b', 'main'], ['config', 'user.name', 'Fixture'],
                 ['config', 'user.email', 'fixture@example.test']):
        assert git._run(args).returncode == 0
    (directory / 'notes.txt').write_text('original\n')
    git.commit_all('Initial fixture')
    return git


def test_git_branch_commit_diff_tag_stash_and_restore_workflow(repo):
    assert repo.root().resolve() == repo.cwd.resolve()
    assert repo.current_branch() == 'main'
    assert repo.status().is_clean
    repo.switch_branch('feature', create=True)
    path = repo.cwd / 'notes.txt'
    path.write_text('feature\n')
    assert repo.status().unstaged == ['notes.txt']
    repo.add(['notes.txt'])
    assert repo.status().staged == ['notes.txt']
    sha = repo.commit('Feature | literal separator')
    assert sha != '?'
    assert repo.last_commit().message == 'Feature | literal separator'
    assert 'feature' in repo.diff()
    assert 'notes.txt' in repo.diff(stat_only=True)
    assert 'Feature | literal separator' in repo.show()
    repo.create_tag('v1', 'Fixture release')
    assert repo.tags() == ['v1']
    repo.switch_branch('main')
    repo.merge('feature')
    assert path.read_text() == 'feature\n'
    assert set(repo.branches(include_remote=True)) == {'main', 'feature'}
    path.write_text('uncommitted')
    repo.stash('retain fixture')
    assert path.read_text() == 'feature\n'
    repo.stash_pop()
    assert path.read_text() == 'uncommitted'
    repo.restore_file('notes.txt')
    assert path.read_text() == 'feature\n'
    assert repo.reflog()
    assert "branch='main'" in repr(repo)


def test_discard_removes_only_disposable_repository_changes(repo):
    path = repo.cwd / 'notes.txt'
    path.write_text('modified')
    repo.add('notes.txt')
    extra = repo.cwd / 'untracked.txt'
    extra.write_text('temporary')
    repo.discard_all_changes()
    assert path.read_text() == 'original\n'
    assert not extra.exists()
    assert repo.status().is_clean


@pytest.mark.parametrize('failure_step', [0, 1, 2])
def test_discard_stops_at_failed_step_and_reports_failure(tmp_path, failure_step):
    git = GitOps(tmp_path)
    success = subprocess.CompletedProcess([], 0, '', '')
    failure = subprocess.CompletedProcess([], 1, '', 'fixture failure')
    git._run = Mock(side_effect=[success] * failure_step + [failure] + [success] * 3)
    with pytest.raises(RuntimeError, match='fixture failure'):
        git.discard_all_changes()
    assert git._run.call_count == failure_step + 1


@pytest.mark.parametrize('operation,args', [('log', ()), ('reflog', ()), ('branches', ()),
    ('tags', ()), ('diff', ()), ('show', ())])
def test_read_errors_are_not_presented_as_empty_success(tmp_path, operation, args):
    git = GitOps(tmp_path)
    git._run = Mock(return_value=subprocess.CompletedProcess([], 1, '', 'repository unavailable'))
    with pytest.raises(RuntimeError, match='repository unavailable'):
        getattr(git, operation)(*args)


@pytest.mark.parametrize('operation,args', [('restore_file', ('notes.txt',)),
    ('revert_commit', ('HEAD',)), ('stash', ()), ('stash_pop', ()),
    ('switch_branch', ('main',)), ('merge', ('main',)), ('add', ('.',)),
    ('commit', ('message',)), ('push', ('origin', 'main')), ('pull', ('origin', 'main')),
    ('create_tag', ('v1',))])
def test_mutation_errors_preserve_failure_reason(tmp_path, operation, args):
    git = GitOps(tmp_path)
    git._run = Mock(return_value=subprocess.CompletedProcess([], 1, '', 'fixture denial'))
    with pytest.raises(RuntimeError, match='fixture denial'):
        getattr(git, operation)(*args)


@pytest.mark.parametrize('operation,args', [('log', (5, '--all')), ('show', ('--output=notes.txt',)),
    ('diff', ('--output=notes.txt', 'HEAD')), ('push', ('--all', 'main')),
    ('pull', ('--upload-pack=unexpected', 'main')), ('create_tag', ('--delete',)),
    ('revert_commit', ('--abort',))])
def test_reference_arguments_cannot_become_git_options(tmp_path, operation, args):
    git = GitOps(tmp_path)
    git._run = Mock(side_effect=AssertionError('process must not start'))
    with pytest.raises(ValueError):
        getattr(git, operation)(*args)
    git._run.assert_not_called()


@pytest.mark.parametrize('operation', ['status', 'log', 'reflog', 'branches', 'tags', 'show'])
def test_git_helpers_cannot_launch_configured_processes_during_planning(repo, policy_service, operation, monkeypatch):
    policy_service.state.update({'planning': True})
    process = Mock(side_effect=AssertionError('process must not start'))
    monkeypatch.setattr(subprocess, 'run', process)
    with pytest.raises(PermissionError, match='Plan mode'):
        getattr(repo, operation)()
    process.assert_not_called()


def test_local_clone_preserves_source_and_reports_actual_location(repo, tmp_path):
    result = repo.clone(str(repo.cwd), destination=str(tmp_path / 'cloned'))
    assert Path(result.destination) == tmp_path / 'cloned'
    assert (tmp_path / 'cloned' / 'notes.txt').read_text() == 'original\n'
    assert repo.status().is_clean


@pytest.mark.parametrize('action,kwargs,expected', [
    ('commit', {'message': 'fixture'}, 'Committed: abc123'),
    ('push', {}, 'pushed'), ('pull', {}, 'pulled'),
    ('search', {'url': 'fixture'}, 'Found owner/repo (5 stars)'),
    ('log', {}, 'first\nsecond'),
])
def test_tool_returns_only_actual_backend_result(action, kwargs, expected):
    backend = Mock()
    backend.commit.return_value = 'abc123'
    backend.push.return_value = 'pushed'
    backend.pull.return_value = 'pulled'
    backend.log.return_value = ['first', 'second']
    backend.search_github_repo.return_value = [{'full_name': 'owner/repo', 'stars': 5, 'clone_url': 'https://example.test/repo'}]
    async def invoke():
        return [row async for row in GitTool(backend).call(action=action, confirmed=True, **kwargs)]
    rows = asyncio.run(invoke())
    assert rows[-1]['type'] == 'result' and expected in rows[-1]['data']
    if action == 'commit':
        backend.add.assert_called_once_with('.')
        backend.commit.assert_called_once_with('fixture')


@pytest.mark.parametrize('action', ['clone', 'commit', 'search', 'unknown'])
def test_tool_validation_produces_no_backend_side_effects(action):
    backend = Mock()
    async def invoke():
        return [row async for row in GitTool(backend).call(action=action, confirmed=True)]
    rows = asyncio.run(invoke())
    assert rows[-1]['type'] == 'error' and not backend.mock_calls
