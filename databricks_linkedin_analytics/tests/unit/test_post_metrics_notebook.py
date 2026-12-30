"""Execute the real post-details cell with real XLSX input and fake external sinks."""
import json
import builtins
import hashlib
from datetime import datetime, time, timezone
from pathlib import Path
import sys
import types

import pandas as pd
import pytest

NOTEBOOK = Path(__file__).resolve().parents[2] / 'src/linkedin_analytics_jobs/1. bronze ingestion/bronze post ingest.ipynb'


@pytest.mark.parametrize(('layout', 'case'), [('legacy', 'valid'), ('single', 'valid'),
    ('legacy', 'typed_timestamp'), ('single', 'typed_timestamp'),
    *((layout, case) for layout in ('legacy', 'single') for case in
      ('offset_timestamp', 'unsupported_zone', 'conflicting_day', 'padded_url', 'blank_url', 'numeric_url', 'marker_url',
       'metric_error', 'metric_formula', 'demographic_error', 'demographic_formula', 'literal_text')),
    ('single', 'read_failed'), ('single', 'reject_move_false'), ('legacy', 'invalid_name_move_raises'),
    ('legacy', 'category_windows'), ('legacy', 'different_category_windows'), ('legacy', 'no_highlights'),
    ('single', 'no_demographics'), ('legacy', 'duplicate_identity'), ('single', 'duplicate_identity'),
    ('legacy', 'extra_columns'), ('single', 'extra_columns'), ('single', 'malformed_demographics'),
    ('single', 'populated_preamble'), ('single', 'duplicate_category'), ('single', 'blank_preamble'),
    ('single', 'write_failure'), ('single', 'source_changed'), ('single', 'move_failed'), ('single', 'move_raises')])
def test_post_notebook_preserves_missing_and_duplicate_metrics_as_json(tmp_path, monkeypatch, layout, case):
    workbook = tmp_path / 'post.xlsx'
    rows = [
        ['Post URL', 'https://www.linkedin.com/posts/synthetic'],
        ['Post Date', '2025-10-01'], ['Post Publish Time', '12:00:00'],
        ['Post Highlights 2025-10-01 to 2025-10-02', None],
        ['Impressions', 120], ['Reactions', None],
        ['Repeated metric', 3], ['Repeated metric', 4],
        ["Reader's note", 'A "quoted" value'],
    ]
    if case in ('category_windows', 'different_category_windows'):
        # Historical PERFORMANCE layout has a separate window for each category.
        rows[3] = ['Reactions Highlights Sep 1, 2025 to Oct 5, 2025', None]
        end = 'Oct 4, 2025' if case == 'different_category_windows' else 'Oct 5, 2025'
        rows.append([f'Comment Highlights Sep 1, 2025 to {end}', None])
    if case == 'no_highlights': rows.pop(3)
    demographic = [['Industry', 'Technology', None], ['Industry', 'Education', 0.25]]
    if case == 'literal_text':
        rows.extend([['Region', 'NA'], ['Note', 'None'], ['Label', 'NULL'], ['Code', 'N/A']])
        demographic.extend([['Industry', value, None] for value in ('NA', 'None', 'NULL', 'N/A')])
    if case == 'typed_timestamp':
        rows[1][1] = datetime(2025, 10, 1)
        rows[2][1] = time(12, 34, 56)
    if case == 'offset_timestamp':
        rows[1][1] = 'Oct 1, 2025' if layout == 'legacy' else datetime(2025, 10, 1)
        rows[2][1] = '01:45:00+08:00'
    if case == 'unsupported_zone':
        rows[2][1] = '9:30 PM SGT'
    if case == 'conflicting_day':
        rows[1][1] = '2025-10-01 11:00:00'
    if case == 'padded_url':
        rows[0][1] += ' '
    if case == 'blank_url':
        rows[0][1] = '  '
    if case == 'marker_url':
        rows[0][1] = 'N/A' if layout == 'legacy' else 'NULL'
    if case == 'numeric_url':
        rows[0][1] = 123
    if case in ('duplicate_identity', 'reject_move_false'):
        rows.append(['Post URL', 'https://www.linkedin.com/posts/other'])
    with pd.ExcelWriter(workbook, engine='openpyxl') as writer:
        if layout == 'legacy':
            raw_rows = [r + ['unsupported'] for r in rows] if case == 'extra_columns' else rows
            pd.DataFrame(raw_rows).to_excel(writer, sheet_name='PERFORMANCE', header=False, index=False)
            pd.DataFrame(demographic, columns=['Category', 'Value', '%']).to_excel(writer, sheet_name='TOP DEMOGRAPHICS', index=False)
        else:
            all_rows = [r + [None] for r in rows] + [['Post viewer demographics', None, None],
                        ['Wrong heading' if case == 'malformed_demographics' else 'Category', 'Value', '%'], *demographic]
            if case in ('populated_preamble', 'blank_preamble'):
                all_rows.insert(len(rows) + 1, ['unexpected', None, None] if case == 'populated_preamble' else [None, None, None])
            if case == 'duplicate_category': all_rows.append(['Category', 'Value', '%'])
            if case == 'no_demographics': all_rows = [r + [None] for r in rows]
            if case == 'extra_columns': all_rows = [r + ['unsupported'] for r in all_rows]
            pd.DataFrame(all_rows).to_excel(writer, sheet_name='Post analytics', header=False, index=False)

        # Corrupt an optional observation. Its disappearance would otherwise look like a genuine blank.
        if case in ('metric_error', 'metric_formula', 'demographic_error', 'demographic_formula'):
            if layout == 'legacy':
                cell = (writer.sheets['PERFORMANCE']['B5'] if case.startswith('metric')
                        else writer.sheets['TOP DEMOGRAPHICS']['B2'])
            else:
                row = 5 if case.startswith('metric') else len(rows) + 3
                cell = writer.sheets['Post analytics'].cell(row, 2)
            cell.value = '#VALUE!' if case.endswith('error') else '=1+1'
            assert cell.data_type == ('e' if case.endswith('error') else 'f')

    # Resolve only the synthetic volume path to this real workbook.
    filename = ('PostAnalytics_AlexMcDonald_123.xlsx' if layout == 'legacy'
                else 'SinglePostAnalytics_Alex McDonald_123.xlsx')
    if case == 'invalid_name_move_raises':
        filename = 'other.xlsx'
    volume_path = '/Volumes/landing/linkedin/posts/pending/' + filename
    original_open = builtins.open
    captured_bytes = workbook.read_bytes()
    def volume_open(path, *args, **kwargs):
        if case == 'read_failed' and path == volume_path:
            raise OSError('synthetic read failure')
        return original_open(workbook if path == volume_path else path, *args, **kwargs)
    monkeypatch.setattr(builtins, 'open', volume_open)
    sql_module = types.ModuleType('pyspark.sql')
    sql_module.Row = lambda **values: values
    monkeypatch.setitem(sys.modules, 'pyspark.sql', sql_module)
    delta_module = types.ModuleType('delta.tables')
    delta_module.DeltaTable = object
    monkeypatch.setitem(sys.modules, 'delta.tables', delta_module)
    records, moves, fetches, table_checks = [], [], [], []
    def table_exists(name):
        table_checks.append(name)
        return False
    class Frame:
        @property
        def write(self): return self
        def format(self, name):
            assert name == 'delta'
            return self
        def saveAsTable(self, name):
            assert name == 'bronze.linkedin.post_details'
            if case == 'write_failure': raise RuntimeError('synthetic uncertain commit')
    def create_frame(values, *args, **kwargs):
        assert 'analytics_date date' in kwargs['schema']
        assert 'source_size_bytes bigint' in kwargs['schema']
        records.extend(values)
        return Frame()
    def move(a, b):
        moves.append((a, b))
        if case in ('move_raises', 'invalid_name_move_raises'):
            raise OSError('synthetic lost move reply')
        return case not in ('move_failed', 'reject_move_false')
    def fetch(url):
        fetches.append(url)
        raise AssertionError('Workbook ingestion must use pipeline metadata, never fetch a URL')
    namespace = dict(
        LANDING_CATALOG='landing', LANDING_SCHEMA='linkedin', LANDING_POSTS_VOLUME='posts',
        PENDING_FOLDER='pending', PROCESSED_FOLDER='processed', ERRORS_FOLDER='errors',
        BRONZE_CATALOG='bronze', BRONZE_SCHEMA='linkedin', BRONZE_POST_DETAILS_TABLE='post_details',
        LINKEDIN_PROFILE_NAME='Alex McDonald',
        dbutils=types.SimpleNamespace(fs=types.SimpleNamespace(
            ls=lambda path: [types.SimpleNamespace(path=volume_path, modificationTime=1759363200000)],
            mv=move)),
        spark=types.SimpleNamespace(catalog=types.SimpleNamespace(tableExists=table_exists), createDataFrame=create_frame),
        get_html_content=fetch,
        BeautifulSoup=lambda *a: types.SimpleNamespace(find=lambda tag: {'href': 'https://www.linkedin.com/posts/synthetic'}),
    )
    cells = [''.join(c['source']) for c in json.loads(NOTEBOOK.read_text(encoding='utf-8'))['cells'] if c['cell_type'] == 'code']
    # Exercise the real filename matcher as well as the snapshot writer.
    exec(compile(cells[1], str(NOTEBOOK), 'exec'), namespace)
    for cell in cells:
        if cell.startswith('# Embedded post metric serialization'):
            assert cell.endswith((NOTEBOOK.parent.parent/'utils/post_metrics.py').read_text(encoding='utf-8'))
            exec(compile(cell, str(NOTEBOOK), 'exec'), namespace)
        if cell.startswith('# Embedded post snapshot contract'):
            assert cell.endswith((NOTEBOOK.parent.parent/'utils/post_snapshot.py').read_text(encoding='utf-8'))
            exec(compile(cell, str(NOTEBOOK), 'exec'), namespace)
    if case == 'source_changed':
        serialize = namespace['post_metrics_json']
        def changed_source(frame):
            workbook.write_bytes(b'changed after capture')
            return serialize(frame)
        namespace['post_metrics_json'] = changed_source
    messages = []
    namespace['print'] = messages.append
    cell = next(c for c in cells if 'post_details_record' in c and 'read_post_snapshot(' in c)
    if case in ('read_failed', 'reject_move_false', 'invalid_name_move_raises'):
        with pytest.raises(RuntimeError, match='needs reconciliation'):
            exec(compile(cell, str(NOTEBOOK), 'exec'), namespace)
        assert records == []
        assert moves == ([] if case == 'read_failed' else [(volume_path, '/Volumes/landing/linkedin/posts/errors/' + filename)])
        return
    if case in ('write_failure', 'source_changed', 'move_failed', 'move_raises'):
        with pytest.raises(RuntimeError, match='needs reconciliation'):
            exec(compile(cell, str(NOTEBOOK), 'exec'), namespace)
        if case == 'source_changed':
            assert records == []
        else:
            assert records[0]['source_sha256'] == hashlib.sha256(captured_bytes).hexdigest()
        assert moves == ([(volume_path, '/Volumes/landing/linkedin/posts/processed/' + filename)]
                         if case.startswith('move_') else [])
        assert workbook.exists()
        if case == 'source_changed': assert workbook.read_bytes() == b'changed after capture'
        return
    exec(compile(cell, str(NOTEBOOK), 'exec'), namespace)
    if case not in ('valid', 'literal_text', 'typed_timestamp', 'offset_timestamp', 'no_demographics', 'blank_preamble',
                    'category_windows', 'different_category_windows', 'no_highlights'):
        assert records == [] and fetches == []
        assert 'File 1 rejected' in messages[-1] and filename not in messages[-1]
        if case == 'marker_url':
            assert 'Post URL' in messages[-1]
        if case == 'unsupported_zone':
            assert 'Post Publish Time' in messages[-1]
        assert moves == [(volume_path, '/Volumes/landing/linkedin/posts/errors/' + filename)]
        return
    # One batch preflight and one write-path existence check; no repeated scan.
    assert table_checks == ['bronze.linkedin.post_details'] * 2
    assert fetches == [] and records[0]['link'] is None
    assert len(records) == 1
    assert records[0]['source_sha256'] == hashlib.sha256(workbook.read_bytes()).hexdigest()
    # v1 stored a space before the capital D. Both filename layouts must replay that key.
    previous = namespace['post_snapshot_metadata'](captured_bytes, 'Alex Mc Donald')
    assert records[0]['source_profile'] == previous['source_profile']
    assert records[0]['snapshot_id'] == previous['snapshot_id']
    assert records[0]['analytics_date'] is None, 'Neither processing time nor category windows establish a global metrics as-of date'
    performance = json.loads(records[0]['performance_metrics'])
    demographics = json.loads(records[0]['demographics_metrics'])
    if case == 'typed_timestamp':
        assert records[0]['post_timestamp'] == datetime(2025, 10, 1, 12, 34, 56, tzinfo=timezone.utc)
        assert performance['rows'][1][:2] == ['Post Date', '2025-10-01T00:00:00']
        assert performance['rows'][2][:2] == ['Post Publish Time', '12:34:56']
    elif case == 'offset_timestamp':
        timestamp = records[0]['post_timestamp']
        assert timestamp == datetime(2025, 9, 30, 17, 45, tzinfo=timezone.utc)
        assert timestamp.utcoffset().total_seconds() == 0
        assert performance['rows'][2][:2] == ['Post Publish Time', '01:45:00+08:00']
    else:
        assert records[0]['post_timestamp'] == datetime(2025, 10, 1, 12, tzinfo=timezone.utc)
    if case in ('category_windows', 'different_category_windows'):
        expected = [r for r in rows if ' Highlights ' in r[0]]
        assert [r[:2] for r in performance['rows'] if ' Highlights ' in r[0]] == expected
    if case == 'literal_text':
        assert [r[:2] for r in performance['rows'][-4:]] == rows[-4:]
    assert performance['version'] == demographics['version'] == 1
    assert ['Reactions', None] in [r[:2] for r in performance['rows']]
    assert [r[1] for r in performance['rows'] if r[0] == 'Repeated metric'] == [3, 4]
    assert ["Reader's note", 'A "quoted" value'] in [r[:2] for r in performance['rows']]
    assert demographics['rows'] == ([] if case == 'no_demographics' else demographic)
    assert moves == [(volume_path, '/Volumes/landing/linkedin/posts/processed/' + filename)]
