import importlib.util
from pathlib import Path

import pytest

path = Path(__file__).resolve().parents[2] / 'src/linkedin_analytics_jobs/utils/post_snapshot.py'
spec = importlib.util.spec_from_file_location('post_snapshot_tested', path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_snapshot_identity_follows_bytes_and_profile_not_file_name_or_mtime(tmp_path):
    original = tmp_path / 'first.xlsx'
    duplicate = tmp_path / 'renamed.xlsx'
    original.write_bytes(b'original workbook')
    duplicate.write_bytes(original.read_bytes())
    raw, first = module.read_post_snapshot(original, 'Profile')
    assert module.read_post_snapshot(duplicate, 'Profile') == (raw, first)
    duplicate.write_bytes(b'revised workbook')
    assert module.read_post_snapshot(duplicate, 'Profile')[1]['snapshot_id'] != first['snapshot_id']
    assert module.read_post_snapshot(original, 'Other')[1]['snapshot_id'] != first['snapshot_id']
    assert first['source_size_bytes'] == len(raw)


@pytest.mark.parametrize('profile', ['', ' ', ' padded', 'padded ', None, 4, 'p' * 201])
def test_missing_or_unstable_profile_identity_refuses(profile):
    with pytest.raises(ValueError): module.post_snapshot_metadata(b'workbook', profile)


@pytest.mark.parametrize('raw', [b'', 'not bytes', None])
def test_invalid_workbook_bytes_refuse(raw):
    with pytest.raises(ValueError): module.post_snapshot_metadata(raw, 'Profile')


def test_capture_limit_and_changed_source_refuse(tmp_path, monkeypatch):
    file = tmp_path / 'input.xlsx'
    file.write_bytes(b'1234')
    _, expected = module.read_post_snapshot(file, 'Profile')
    file.write_bytes(b'1235')
    with pytest.raises(ValueError, match='changed'): module.verify_post_source(file, expected)
    monkeypatch.setattr(module, 'MAX_POST_WORKBOOK_BYTES', 3)
    with pytest.raises(ValueError, match='capture limit'): module.read_post_snapshot(file, 'Profile')
