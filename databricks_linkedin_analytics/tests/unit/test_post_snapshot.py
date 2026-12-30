import importlib.util
from pathlib import Path

import pytest

path = Path(__file__).resolve().parents[2] / 'src/linkedin_analytics_jobs/utils/post_snapshot.py'
spec = importlib.util.spec_from_file_location('post_snapshot_tested', path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


@pytest.mark.parametrize('configured,stored', [
    ('Alex McDonald', 'Alex Mc Donald'),
    ('AlexMcDonald', 'Alex Mc Donald'),
    ('Anne-Marie Lee', 'Anne- Marie Lee'),
    ('Hana de Silva', 'Hanade Silva'),
    ('Alex Patel', 'Alex Patel'),
])
def test_replay_keeps_v1_profile_spelling(configured, stored):
    assert module.snapshot_profile_v1(configured) == stored


def test_snapshot_replay_matches_the_original_v1_key():
    # Fixture generated before the filename spelling fix, with the same input bytes.
    profile = module.snapshot_profile_v1('Alex McDonald')
    replay = module.post_snapshot_metadata(b'original workbook', profile)
    assert replay['snapshot_id'] == 'post-v1:3d6477e88212bbd600ba8ada82da54b05bfa1dad4d23d7e1a288e7f5f24ec203'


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
