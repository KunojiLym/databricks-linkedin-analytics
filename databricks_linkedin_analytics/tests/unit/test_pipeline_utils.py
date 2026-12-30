import pytest
import sys
import os
import json
from pathlib import Path
from types import SimpleNamespace
import yaml
from pyspark.sql import SparkSession
from datetime import date

# Add src to path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../../src')))
from linkedin_analytics_jobs.utils.pipeline_utils import (
    get_valid_parameter_value,
    fill_missing_dates,
    remove_spaces,
    ensure_spaces,
    get_valid_profile_name,
    match_content_filename,
    match_post_filename,
    profile_name_variants,
)
from linkedin_analytics_jobs.utils import pipeline_utils

from unittest.mock import MagicMock, patch

@pytest.fixture
def mock_spark():
    return MagicMock()

def test_get_valid_parameter_value_success():
    assert get_valid_parameter_value("valid_table_name") == "valid_table_name"
    assert get_valid_parameter_value("gold") == "gold"


@pytest.mark.parametrize('shared', [True, False], ids=['imported', 'embedded'])
@pytest.mark.parametrize('name', [
    'bronze daily ingest', 'bronze historical ingest', 'bronze post ingest', 'bronze post patch ingest',
    'silver engagements consolidation', 'silver impressions consolidation', 'silver metrics consolidation',
    'silver post enrichment', 'silver views update',
])
def test_notebook_widget_lookup_validates_values_in_both_paths(monkeypatch, name, shared):
    base = Path(__file__).resolve().parents[2]
    path = next((base/'src/linkedin_analytics_jobs').rglob(name + '.ipynb'))
    cells = [''.join(c['source']) for c in json.loads(path.read_text(encoding='utf-8'))['cells']]
    setup = next(c for c in cells if 'def get_valid_parameter(' in c)
    settings = yaml.safe_load((base/'resources/variables.yml').read_text(encoding='utf-8'))['variables']
    values = {
        'LANDING_CATALOG': settings['landing_catalog']['default'],
        'LANDING_DAILY_VOLUME': settings['landing_content_historical_volume']['default'],
        'ERRORS_FOLDER': settings['errors_folder']['default'],
        'SILVER_SCHEMA': 'custom_schema',
        'BRONZE_POST_PATCH_TABLE': 'post_updates',
        'SILVER_POSTS_TABLE': 'select_all',
        'BRONZE_POST_DETAILS_TABLE': 'post_update_log',
    }
    monkeypatch.setattr(sys, 'path', sys.path.copy())
    monkeypatch.setitem(sys.modules, 'pipeline_utils', pipeline_utils if shared else None)
    ns = {'__file__': str(path), 'dbutils': SimpleNamespace(widgets=SimpleNamespace(get=values.__getitem__))}
    exec(compile(setup, str(path), 'exec'), ns)
    assert (ns['get_valid_parameter_value'] is get_valid_parameter_value) is shared
    for key, expected in values.items():
        assert ns['get_valid_parameter'](key) == expected
    with pytest.raises(KeyError):
        ns['get_valid_parameter']('UNSET')
    for value in ('bad-name', 'DROP', 'update', 'select', 'or', 'and', 'xp_test'):
        values['SILVER_SCHEMA'] = value
        with pytest.raises(ValueError) as exc:
            ns['get_valid_parameter']('SILVER_SCHEMA')
        reason = 'Invalid characters in' if value == 'bad-name' else 'Potentially dangerous value for'
        assert str(exc.value) == f'{reason} SILVER_SCHEMA'
    if name in ('bronze daily ingest', 'bronze historical ingest', 'bronze post ingest'):
        assert ns['get_valid_profile_name']('Jordan Lee') == 'Jordan Lee'
        profile = ns['get_valid_profile_name']('Alex McDonald')
        assert profile == 'Alex McDonald'
        if name == 'bronze post ingest':
            assert ns['match_post_filename']('SinglePostAnalytics_Alex McDonald_123.xlsx', profile)[0]
            assert ns['match_post_filename']('PostAnalytics_AlexMcDonald_123.xlsx', profile)[0]
        else:
            assert ns['match_content_filename']('AggregateAnalytics_Alex McDonald_2026-06-07_2026-06-07.xlsx', profile)[0]
            assert ns['match_content_filename']('Content_2026-06-07_2026-06-07_AlexMcDonald.xlsx', profile)[0]
        assert ns['get_valid_profile_name']('Walter Smith') == 'Walter Smith'
        assert ns['get_valid_profile_name']('ExampleDropUser') == 'Example Drop User'
        for value in ('', '   ', 'Example/User', 'Example;User'):
            with pytest.raises(ValueError):
                ns['get_valid_profile_name'](value)
    if name in ('bronze daily ingest', 'bronze historical ingest'):
        for pattern in ('Content_{}_{}_WalterSmith.xlsx', 'AggregateAnalytics_Walter Smith_{}_{}.xlsx'):
            assert_content_calendar(ns['match_content_filename'], pattern, daily=name == 'bronze daily ingest')


def assert_content_calendar(matcher, pattern, daily):
    def match(start, end):
        return matcher(pattern.format(start, end), 'Walter Smith', require_same_dates=daily)

    assert match('2024-02-29', '2024-02-29')[:3] == (True, '2024-02-29', '2024-02-29')
    assert match('2024-02-29', '2024-03-01')[0] == (not daily)
    assert match('2024-03-01', '2024-02-29') == (False, None, None, None)
    for start, end in [('2025-02-29', '2025-02-29'), ('2025-04-31', '2025-05-01'), ('2025-04-01', '2025-04-31')]:
        assert match(start, end) == (False, None, None, None)


@pytest.mark.parametrize('name', [
    'post_updates', 'post_update_log', 'drop_table', 'select_all', 'recent_deletes',
    'altered_records', 'insertions', 'created_at', 'executive', 'reunion',
])
def test_parameter_keyword_substrings_preserve_custom_names(name):
    assert get_valid_parameter_value(name) == name


@pytest.mark.parametrize('name', [
    'alter', 'DROP', 'insert', 'Delete', 'UpDaTe', 'select', 'create', 'exec',
    'union', 'or', 'and', 'xp_test',
])
def test_get_valid_parameter_value_forbidden_patterns(name):
    with pytest.raises(ValueError, match="^Potentially dangerous value for TABLE_NAME$"):
        get_valid_parameter_value(name, 'TABLE_NAME')


def test_get_valid_parameter_value_invalid_chars():
    with pytest.raises(ValueError, match="Invalid characters"):
        get_valid_parameter_value("table; drop") # semicolon and space are invalid
    
    with pytest.raises(ValueError, match="Invalid characters"):
        get_valid_parameter_value("table-name") # hyphen not allowed

def test_fill_missing_dates(mock_spark):
    mock_df = MagicMock()
    # Mock date_range collect
    mock_date_range = MagicMock()
    mock_date_range.min_date = date(2023, 1, 1)
    mock_date_range.max_date = date(2023, 1, 3)
    mock_df.select.return_value.collect.return_value = [mock_date_range]
    
    # Mock sequence/explode part
    mock_date_seq_df = MagicMock()
    mock_spark.createDataFrame.return_value.select.return_value = mock_date_seq_df
    
    # Mock unique keys
    mock_unique_keys_df = MagicMock()
    mock_df.select.return_value.distinct.return_value = mock_unique_keys_df
    
    # Mock join/fillna
    mock_filled_df = MagicMock()
    mock_unique_keys_df.crossJoin.return_value.join.return_value.fillna.return_value = mock_filled_df
    
    from linkedin_analytics_jobs.utils.pipeline_utils import fill_missing_dates
    result = fill_missing_dates(mock_df, "analytics_date", ["post_url"], "impressions", spark=mock_spark)
    
    assert result == mock_filled_df
    mock_unique_keys_df.crossJoin.assert_called_once_with(mock_date_seq_df)
    mock_unique_keys_df.crossJoin.return_value.join.assert_called()

def test_remove_spaces():
    assert remove_spaces("Your Profile Name Here") == "YourProfileNameHere"

def test_ensure_spaces():
    assert ensure_spaces("YourProfileNameHere") == "Your Profile Name Here"
    assert ensure_spaces("Your Profile Name Here") == "Your Profile Name Here"

def test_get_valid_profile_name_accepts_spaces():
    assert get_valid_profile_name("Your Profile Name Here") == "Your Profile Name Here"

def test_rejected_profile_is_not_returned_in_errors():
    for value in ("Example!User", "Example/User"):
        with pytest.raises(ValueError) as exc:
            get_valid_profile_name(value)
        assert "LINKEDIN_PROFILE_NAME" in str(exc.value)
        assert "Example" not in str(exc.value)

def test_get_valid_profile_name_accepts_compact():
    assert get_valid_profile_name("YourProfileNameHere") == "Your Profile Name Here"

def test_profile_name_variants_equivalent():
    spaced, compact = profile_name_variants("Your Profile Name Here")
    assert spaced == "Your Profile Name Here"
    assert compact == "YourProfileNameHere"
    assert profile_name_variants("YourProfileNameHere") == (spaced, compact)


@pytest.mark.parametrize('name, wrong_spacing', [
    ('Alex McDonald', 'Alex Mc Donald'),
    ('Anne-Marie Lee', 'Anne- Marie Lee'),
    ('Hana de Silva', 'Hanade Silva'),
])
def test_current_exports_match_only_the_supplied_spacing(name, wrong_spacing):
    profile = get_valid_profile_name(name)
    assert profile_name_variants(profile) == (name, name.replace(' ', ''))
    dates = '2026-06-01_2026-06-07'
    assert match_content_filename(f'AggregateAnalytics_{name}_{dates}.xlsx', profile, require_same_dates=False)[0]
    assert not match_content_filename(f'AggregateAnalytics_{wrong_spacing}_{dates}.xlsx', profile, require_same_dates=False)[0]
    assert match_post_filename(f'SinglePostAnalytics_{name}_123.xlsx', profile)[0]
    assert not match_post_filename(f'SinglePostAnalytics_{wrong_spacing}_123.xlsx', profile)[0]


def test_get_valid_profile_name_rejects_semicolon():
    with pytest.raises(ValueError, match="Invalid characters"):
        get_valid_profile_name("bad;name")

def test_match_content_filename_daily_aggregate():
    matched, d1, d2, fmt = match_content_filename(
        "AggregateAnalytics_Your Profile Name Here_2026-06-18_2026-06-18.xlsx",
        "Your Profile Name Here",
        require_same_dates=True,
    )
    assert matched is True
    assert d1 == "2026-06-18"
    assert d2 == "2026-06-18"
    assert fmt == "aggregate_analytics"

def test_match_content_filename_daily_legacy():
    matched, d1, d2, fmt = match_content_filename(
        "Content_2025-08-01_2025-08-01_YourProfileNameHere.xlsx",
        "Your Profile Name Here",
        require_same_dates=True,
    )
    assert matched is True
    assert fmt == "content"

def test_match_content_filename_historical_different_dates():
    matched, d1, d2, fmt = match_content_filename(
        "Content_2024-08-17_2025-08-16_YourProfileNameHere.xlsx",
        "Your Profile Name Here",
        require_same_dates=False,
    )
    assert matched is True
    assert d1 == "2024-08-17"
    assert d2 == "2025-08-16"

def test_match_post_filename_single_post():
    matched, post_id, fmt = match_post_filename(
        "SinglePostAnalytics_Your Profile Name Here_1111111111111111111.xlsx",
        "Your Profile Name Here",
    )
    assert matched is True
    assert post_id == "1111111111111111111"
    assert fmt == "single_post_analytics"

def test_match_content_filename_daily_aggregate_compact_profile():
    matched, d1, d2, fmt = match_content_filename(
        "AggregateAnalytics_Your Profile Name Here_2026-06-18_2026-06-18.xlsx",
        "YourProfileNameHere",
        require_same_dates=True,
    )
    assert matched is True
    assert fmt == "aggregate_analytics"

def test_match_content_filename_daily_legacy_compact_profile():
    matched, _, _, fmt = match_content_filename(
        "Content_2025-08-01_2025-08-01_YourProfileNameHere.xlsx",
        "YourProfileNameHere",
        require_same_dates=True,
    )
    assert matched is True
    assert fmt == "content"

def test_match_post_filename_single_post_compact_profile():
    matched, post_id, fmt = match_post_filename(
        "SinglePostAnalytics_Your Profile Name Here_1111111111111111111.xlsx",
        "YourProfileNameHere",
    )
    assert matched is True
    assert post_id == "1111111111111111111"
    assert fmt == "single_post_analytics"

def test_match_post_filename_legacy_with_suffix():
    matched, post_id, fmt = match_post_filename(
        "PostAnalytics_YourProfileNameHere_2222222222222222222 (1).xlsx",
        "Your Profile Name Here",
    )
    assert matched is True
    assert post_id == "2222222222222222222"
    assert fmt == "post_analytics"
