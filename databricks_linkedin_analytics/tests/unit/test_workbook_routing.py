"""Exercise the bronze file handlers without a live volume or Spark session."""
import ast
import builtins
import json
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2] / 'src/linkedin_analytics_jobs'
ROUTING = (ROOT / 'utils/workbook_routing.py').read_text(encoding='utf-8')


def execution_cell(kind):
    path = ROOT / '1. bronze ingestion' / f'bronze {kind} ingest.ipynb'
    cells = json.loads(path.read_text(encoding='utf-8'))['cells']
    source, = (''.join(c['source']) for c in cells if ROUTING in ''.join(c['source']))
    return source


@pytest.mark.parametrize('kind', ['daily', 'historical', 'post'])
@pytest.mark.parametrize('outcome', ['false', 'raises'])
def test_invalid_filename_requires_confirmed_error_move(kind, outcome):
    tree = ast.parse(execution_cell(kind))
    branch, = (n for n in ast.walk(tree) if isinstance(n, ast.If) and ast.unparse(n.test) == 'matched')
    moves = []

    def move(src, dst):
        moves.append((src, dst))
        if outcome == 'raises':
            raise OSError('lost acknowledgement')
        return False

    ns = dict(dbutils=SimpleNamespace(fs=SimpleNamespace(mv=move)), file_number=1,
              pending_path='pending/bad.xlsx', errors_path='errors/bad.xlsx')
    exec(ROUTING, ns)
    with pytest.raises(RuntimeError, match='needs reconciliation'):
        exec(compile(ast.Module(body=branch.orelse, type_ignores=[]), kind, 'exec'), ns)
    assert moves == [('pending/bad.xlsx', 'errors/bad.xlsx')]


@pytest.mark.parametrize('case', ['catalog', 'target', 'read', 'invalid', 'bad_filename', 'false_move', 'lost_move',
                                  'excel_error', 'uncached_formula', 'literal_text'])
def test_patch_rejection_is_reserved_for_bad_input(tmp_path, monkeypatch, case):
    definitions, routing = execution_cell('post patch').split('# Patch file routing')
    moves = []
    filename = 'patch.txt' if case == 'bad_filename' else 'patch.xlsx'

    root = '/Volumes/landing/candidate/patch/'
    pending = root + 'pending/posts/' + filename
    workbook = tmp_path / 'patch.xlsx'
    rows = [('https://example.test/a', None, 'NA', 'None'),
            ('https://example.test/b', None, 'NULL', 'N/A'),
            ('https://example.test/c', None, None, ' ')]
    with pd.ExcelWriter(workbook, engine='openpyxl') as writer:
        pd.DataFrame(rows, columns=['post_url', 'true_url', 'title', 'content']).to_excel(
            writer, sheet_name='Patches', index=False)
        if case in ('excel_error', 'uncached_formula'):
            cell = writer.sheets['Patches']['D3']
            cell.value = '#DIV/0!' if case == 'excel_error' else '=1+1'
            assert cell.data_type == ('e' if case == 'excel_error' else 'f')

    original_open = builtins.open

    def volume_open(path, *args, **kwargs):
        if path == pending:
            if case == 'read':
                raise OSError('volume unavailable')
            path = workbook
        return original_open(path, *args, **kwargs)

    def move(src, dst):
        moves.append((src, dst))
        if case == 'lost_move':
            raise OSError('lost move acknowledgement')
        return case != 'false_move'

    writes = []

    def write(spark, table, frame, *, before_write):
        writes.append(table)
        if case == 'literal_text':
            typed = ns['patch_frame'](spark, frame)
            assert typed == [*rows[:2], ('https://example.test/c', None, None, None)]
            before_write()
            return
        if case == 'catalog':
            raise OSError('catalog unavailable')
        if case == 'target':
            raise ValueError('target requires migration')
        raise ns['PatchInputError']('invalid input')

    monkeypatch.setattr(builtins, 'open', volume_open)
    fs = SimpleNamespace(ls=lambda path: [SimpleNamespace(path=path + filename)], mv=move)
    ns = dict(spark=SimpleNamespace(createDataFrame=lambda data, schema: data), dbutils=SimpleNamespace(fs=fs),
              LANDING_CATALOG='landing', LANDING_SCHEMA='candidate',
              LANDING_PATCH_VOLUME='patch', POST_PATCH_SUBFOLDER='posts', PENDING_FOLDER='pending',
              PROCESSED_FOLDER='processed', ERRORS_FOLDER='errors', BRONZE_CATALOG='bronze',
              BRONZE_SCHEMA='candidate', BRONZE_POST_PATCH_TABLE='patches')
    exec(definitions, ns)
    messages = []
    ns['print'] = messages.append
    ns['write_post_patch'] = write
    if case in ('invalid', 'bad_filename', 'excel_error', 'uncached_formula', 'literal_text'):
        exec(routing, ns)
    else:
        with pytest.raises(RuntimeError, match='needs reconciliation'):
            exec(routing, ns)
    if case in ('excel_error', 'uncached_formula'):
        assert 'File 1 rejected' in messages[-1] and 'patch.xlsx' not in messages[-1]
        assert ('Excel error' if case == 'excel_error' else 'cached result') in messages[-1]
    assert ns['patch_write_attempted'] == (case == 'literal_text')
    if case in ('bad_filename', 'read', 'excel_error', 'uncached_formula'):
        assert writes == []
    else:
        assert writes == ['bronze.candidate.patches']
    if case in ('catalog', 'target', 'read'):
        assert not moves
    else:
        folder = 'processed' if case == 'literal_text' else 'errors'
        assert moves == [(pending, root + folder + '/posts/' + filename)]
