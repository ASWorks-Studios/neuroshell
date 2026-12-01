"""Local project views must inspect the session workspace and report evidence."""
from unittest.mock import Mock

import pytest

from operations.project_inspection import inspect_project
from tests.test_application_contracts import app


def test_inventory_observes_files_and_excludes_dependency_trees(tmp_path):
    (tmp_path / '.github/workflows').mkdir(parents=True)
    (tmp_path / '.github/workflows/ci.yml').write_text('name: CI')
    (tmp_path / 'LICENSE').write_text('license')
    (tmp_path / 'SECURITY.md').write_text('contact')
    (tmp_path / 'node_modules').mkdir()
    (tmp_path / 'node_modules/ignored').write_text('data')
    report = inspect_project(tmp_path)
    assert report['files'] == ['LICENSE', 'SECURITY.md', '.github/workflows/ci.yml']
    assert report['has_ci'] and report['has_license'] and report['has_security_policy']
    assert not report['truncated'] and not report['errors']


@pytest.mark.parametrize('count,limit,truncated', [(0, 1, False), (1, 1, False), (2, 1, True)])
def test_inventory_limit_is_reported(tmp_path, count, limit, truncated):
    for i in range(count):
        (tmp_path / str(i)).touch()
    report = inspect_project(tmp_path, limit=limit)
    assert report['truncated'] is truncated
    assert len(report['files']) == min(count, limit)


def test_invalid_inventory_target(tmp_path):
    with pytest.raises(ValueError):
        inspect_project(tmp_path, limit=0)
    (tmp_path / 'file').touch()
    with pytest.raises(ValueError):
        inspect_project(tmp_path / 'file')


def test_local_audit_cannot_invent_a_security_score(app, capsys):
    app.process_input('audit')
    output = capsys.readouterr().out
    assert 'Files inventoried: 0' in output
    assert 'no security score is assigned' in output
    assert '98 / 100' not in output and '0 Exposed Secrets' not in output


@pytest.mark.parametrize('syntax', ['read "{}"', 'read file "{}"', 'view "{}"'])
def test_read_uses_literal_filename_in_session_directory(app, tmp_path, capsys, syntax):
    name = 'Quarter  Two.txt'
    (tmp_path / name).write_text('literal [/unmatched] data', encoding='utf-8')
    app.github_access = Mock()
    app.process_input(syntax.format(name))
    assert 'literal [/unmatched] data' in capsys.readouterr().out
    app.github_access.repo_readme.assert_not_called()


def test_local_tree_works_without_platform_shell_command(app, tmp_path, capsys):
    (tmp_path / 'nested').mkdir()
    (tmp_path / 'nested/hello.txt').touch()
    app.process_input('tree .')
    assert 'nested/hello.txt' in capsys.readouterr().out
    app.executor.execute.assert_not_called()
