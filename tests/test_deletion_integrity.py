"""Filesystem failure handling uses temporary user-owned targets only."""
from unittest.mock import Mock

import pytest

from operations.deleter import AssetDeleter
from operations.downloader import UniversalDownloader


def test_trash_failure_preserves_original_file(tmp_path, monkeypatch):
    target = tmp_path/'keep.txt'
    target.write_text('preserve me')
    deleter = AssetDeleter(tmp_path)
    deleter.trash_dir = tmp_path/'trash'
    monkeypatch.setattr('operations.deleter.shutil.move', Mock(side_effect=PermissionError('trash unavailable')))
    result = deleter.delete('keep.txt')
    assert not result.success
    assert not result.deleted_paths
    assert target.read_text() == 'preserve me'
    assert result.total_bytes_recovered == 0


def test_directory_counts_and_partial_failure_are_truthful(tmp_path, monkeypatch):
    directory = tmp_path/'folder'
    directory.mkdir()
    (directory/'note').write_text('hello')
    deleter = AssetDeleter(tmp_path)
    deleter.trash_dir = tmp_path/'trash'
    result = deleter.delete('folder')
    assert result.success
    assert result.dirs_deleted == 1 and result.items_deleted == 0
    assert result.total_bytes_recovered == 5


def test_delete_symlink_preserves_target(tmp_path):
    target = tmp_path/'original.txt'
    target.write_text('keep')
    link = tmp_path/'alias.txt'
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip('Symlink creation not available to this test account')
    deleter = AssetDeleter(tmp_path)
    deleter.trash_dir = tmp_path/'trash'
    assert deleter.delete('alias.txt', force=True).success
    assert target.read_text() == 'keep'
    assert not link.is_symlink()


@pytest.mark.parametrize('system,output,expected', [
    ('Linux', 'blender-data - auxiliary data\nblender - modeller\n', 'blender'),
    ('Linux', 'blender-data - auxiliary data\n', None),
    ('Darwin', '==> Formulae\nblender-tools blender\n', 'blender'),
    ('Windows', 'Name  Id  Version\n------------------\nBlender  Vendor.Blender  1\nBlender  Other.Blender  2\n', None),
])
def test_package_selection_requires_unique_exact_match(monkeypatch, system, output, expected):
    monkeypatch.setattr('operations.downloader.platform.system', lambda: system)
    monkeypatch.setattr('operations.downloader.subprocess.run', Mock(return_value=Mock(returncode=0, stdout=output)))
    assert UniversalDownloader()._resolve_package_dynamically('blender') == expected
