import ast
from datetime import date, datetime, time, timedelta, timezone
import importlib.util
import json
from pathlib import Path
from unittest.mock import Mock

import numpy as np
import pandas as pd
import pytest

path = Path(__file__).resolve().parents[2] / 'src/linkedin_analytics_jobs/utils/post_metrics.py'
spec = importlib.util.spec_from_file_location('post_metrics_tested', path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_json_keeps_duplicate_columns_and_rows_and_typed_scalars_without_mutating_input():
    frame = pd.DataFrame([[None, pd.NA, pd.NaT, float('nan')],
                          [np.int64(0), np.float64(0.125), np.bool_(False), '中文 "quoted"'],
                          [datetime(2025, 10, 1, tzinfo=timezone.utc), time(12, 30), 'repeat', 'repeat']],
                         columns=['same', 'same', 'third', 'fourth'], dtype=object)
    before = frame.copy(deep=True)
    parsed = json.loads(module.post_metrics_json(frame))
    assert parsed == {'version': 1, 'columns': list(frame.columns), 'rows': [
        [None, None, None, None], [0, 0.125, False, '中文 "quoted"'],
        ['2025-10-01T00:00:00+00:00', '12:30:00', 'repeat', 'repeat']]}
    pd.testing.assert_frame_equal(frame, before)


@pytest.mark.parametrize('value', [float('inf'), -float('inf'), {'nested': 'object'}, ['nested'], object()])
def test_unsupported_values_refuse_instead_of_silent_string_conversion(value):
    with pytest.raises(ValueError):
        module.post_metrics_json(pd.DataFrame({'metric': [value]}))


@pytest.mark.parametrize('values', [[], [None], [''], ['  '], ['one', 'two'], [' url'], ['url\t'], [123], [False],
                                    ['NA'], ['None'], ['NULL'], ['N/A'], ['https://'], ['https://example.test/a b']])
def test_missing_or_ambiguous_identity_fields_refuse(values):
    frame = pd.DataFrame({'key': ['Post URL'] * len(values), 'value': values})
    with pytest.raises(ValueError): module.required_post_metric(frame, 'Post URL')


def test_identity_selection_does_not_collapse_repeated_ordinary_metrics():
    frame = pd.DataFrame({'key': [' Post URL ', 'Impressions', 'Impressions'], 'value': ['https://example.test/item?x=1', 1, 2]})
    assert module.required_post_metric(frame, 'Post URL') == 'https://example.test/item?x=1'
    assert json.loads(module.post_metrics_json(frame))['rows'][-2:] == [['Impressions', 1], ['Impressions', 2]]


@pytest.mark.parametrize('day, clock', [
    (date(2025, 10, 1), '1:45 PM'),
    (pd.Timestamp('2025-10-01'), time(13, 45)),
    ('10/01/2025', time(13, 45)),
    ('Oct 1, 2025', '1:45 PM'),
    ('2025-10-01 00:00:00', '13:45'),
])
def test_post_timestamp_uses_separate_excel_or_text_fields(day, clock):
    frame = pd.DataFrame([['Post Date', day], ['Post Publish Time', clock]], columns=['key', 'value'], dtype=object)
    assert module.parse_post_timestamp(frame) == datetime(2025, 10, 1, 13, 45, tzinfo=timezone.utc)


@pytest.mark.parametrize('day, clock, expected', [
    ('10/01/2025', '01:45:00+08:00', datetime(2025, 9, 30, 17, 45, tzinfo=timezone.utc)),
    (datetime(2025, 10, 1), time(21, 30, tzinfo=timezone(timedelta(hours=-4))),
     datetime(2025, 10, 2, 1, 30, tzinfo=timezone.utc)),
])
def test_post_timestamp_preserves_offsets_across_utc_midnight(day, clock, expected):
    frame = pd.DataFrame([['Post Date', day], ['Post Publish Time', clock]], columns=['key', 'value'], dtype=object)
    parsed = module.parse_post_timestamp(frame)
    assert parsed == expected and parsed.utcoffset() == timedelta(0)


@pytest.mark.parametrize('day', [datetime(2025, 10, 1, 11), '2025-10-01 11:00:00', '10/01/2025 1:00 PM',
                                 '2025-10-01T00:00:00Z', '00:00', '2025-10'])
def test_post_timestamp_refuses_conflicting_clock_in_date_cell(day):
    frame = pd.DataFrame([['Post Date', day], ['Post Publish Time', time(13, 45)]],
                         columns=['key', 'value'], dtype=object)
    with pytest.raises(ValueError, match='calendar day'):
        module.parse_post_timestamp(frame)


@pytest.mark.parametrize('clock, expected', [
    ('9:30 PM +08:00', datetime(2025, 10, 1, 13, 30, tzinfo=timezone.utc)),
    ('01:45+0800', datetime(2025, 9, 30, 17, 45, tzinfo=timezone.utc)),
    ('21:30 -04', datetime(2025, 10, 2, 1, 30, tzinfo=timezone.utc)),
    ('12:05 AM UTC', datetime(2025, 10, 1, 0, 5, tzinfo=timezone.utc)),
    ('12:05 pm GMT', datetime(2025, 10, 1, 12, 5, tzinfo=timezone.utc)),
    ('09:30:15.25Z', datetime(2025, 10, 1, 9, 30, 15, 250000, tzinfo=timezone.utc)),
])
def test_post_clock_parses_only_explicit_zones_or_offsets(clock, expected):
    frame = pd.DataFrame([['Post Date', 'Oct 1, 2025'], ['Post Publish Time', clock]], columns=['key', 'value'])
    parsed = module.parse_post_timestamp(frame)
    assert parsed == expected and parsed.utcoffset() == timedelta(0)
    assert frame.iloc[1, 1] == clock


@pytest.mark.parametrize('clock', [
    '9:30 PM SGT', '09:30:00 PDT', '09:30 GMT+8', '9:30 PM +08:60', '09:30 +24:00',
    '09:30 +08:00 UTC', '25:01', '13:00 PM', '00:00 AM', '2025-10-02 01:45',
])
def test_post_clock_refuses_unsupported_zones_and_malformed_values(clock):
    frame = pd.DataFrame([['Post Date', 'Oct 1, 2025'], ['Post Publish Time', clock]], columns=['key', 'value'])
    with pytest.raises(ValueError):
        module.parse_post_timestamp(frame)


def test_poc_uses_the_publication_fields_from_each_workbook():
    notebook = path.parents[1] / '0. poc/linkedin_pipeline_poc.ipynb'
    cells = [''.join(cell['source']) for cell in json.loads(notebook.read_bytes())['cells']]
    sample = pd.DataFrame([['Post Date', 'Sep 8, 2025'], ['Post Publish Time', '8:10 AM'],
                           ['Post Highlights Sep 1, 2025 to Sep 9, 2025', None]], columns=['key', 'value'])
    ns = {'pd': pd}
    for frame in (sample, sample.iloc[:2]):
        ns['test_df'] = frame
        exec(cells[18], ns)
        exec(cells[19], ns)
        assert ns['sample_timestamp'] == datetime(2025, 9, 8, 8, 10, tzinfo=timezone.utc)
    assert ns['date_start'] is ns['date_end'] is None

    # Run the batch calculation on its own, with no sample state or Spark session.
    helper = next(n for n in ast.parse(cells[23]).body if isinstance(n, ast.FunctionDef) and n.name == 'post_dates')
    batch = {'pd': pd}
    exec(compile(ast.Module(body=[helper], type_ignores=[]), str(notebook), 'exec'), batch)
    current = sample.copy()
    current.loc[:1, 'value'] = ['Sep 7, 2025', '3:40 PM']
    expected = datetime(2025, 9, 7, 15, 40, tzinfo=timezone.utc)
    assert batch['post_dates'](current) == (expected, date(2025, 9, 9))
    assert batch['post_dates'](current.iloc[:2]) == (expected, None)


@pytest.mark.parametrize('cell, setup', [(5, 'cells 1'), (7, 'cells 1'), (24, 'cell 13')])
def test_poc_missing_setup_stops_before_listing_files_or_writing(cell, setup):
    notebook = path.parents[1] / '0. poc/linkedin_pipeline_poc.ipynb'
    cells = [''.join(c['source']) for c in json.loads(notebook.read_bytes())['cells']]
    dbutils, spark = Mock(), Mock()
    ns = {'dbutils': dbutils, 'spark': spark}
    # Simulate creating the widgets and jumping straight to a batch cell.
    exec(cells[2], ns)
    dbutils.widgets.get.return_value = 'AlexPatel'
    dbutils.fs.reset_mock()
    with pytest.raises(RuntimeError, match=setup):
        exec(cells[cell - 1], ns)
    assert not dbutils.fs.mock_calls
    assert not spark.mock_calls


def test_poc_preview_uses_the_widget_without_redirecting_later_writes():
    notebook = path.parents[1] / '0. poc/linkedin_pipeline_poc.ipynb'
    cells = [''.join(cell['source']) for cell in json.loads(notebook.read_bytes())['cells']]
    dbutils, spark = Mock(), Mock()
    ns = {'dbutils': dbutils, 'spark': spark, 'display': Mock(), 'BRONZE_SCHEMA': 'linkedin'}
    exec(cells[2], ns)
    defaults = {call.args[0]: call.args[1] for call in dbutils.widgets.text.call_args_list}
    assert defaults == {'LINKEDIN_PROFILE_NAME': '', 'POC_DEV_SCHEMA': '', 'POST_ID': ''}

    dbutils.widgets.get.return_value = 'linkedin_dev'
    exec(cells[7], ns)
    dbutils.widgets.get.assert_called_once_with('POC_DEV_SCHEMA')
    sql = spark.sql.call_args.args[0]
    for name in ('posts', 'linkedin_patch', 'post_details'):
        assert f'bronze.linkedin_dev.{name} ' in sql
    assert ns['BRONZE_SCHEMA'] == 'linkedin'

    # Evaluate the destination in cell 14 without starting Spark or fetching posts.
    for node in ast.parse(cells[13]).body:
        if isinstance(node, ast.Assign):
            exec(compile(ast.Module(body=[node], type_ignores=[]), str(notebook), 'exec'), ns)
            if 'bronze_posts_table' in ns:
                break
    assert ns['bronze_posts_table'] == 'bronze.linkedin.posts'
