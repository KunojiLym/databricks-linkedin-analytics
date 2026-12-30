"""Execute notebook routing around real XLSX reads with controlled write outcomes."""
import ast
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2] / 'src/linkedin_analytics_jobs'
spec = importlib.util.spec_from_file_location('routing_daily_parser', ROOT/'utils/daily_metrics.py')
parser = importlib.util.module_from_spec(spec)
spec.loader.exec_module(parser)
spec = importlib.util.spec_from_file_location('routing_ranked', ROOT/'utils/ranked_posts.py')
ranked = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ranked)
spec = importlib.util.spec_from_file_location('routing_discovery', ROOT/'utils/discovery.py')
discovery = importlib.util.module_from_spec(spec)
spec.loader.exec_module(discovery)
spec = importlib.util.spec_from_file_location('routing_daily_writer', ROOT/'utils/daily_write.py')
writer_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(writer_module)


# Real workbook cells exercise the parser and count checks before the stub writers.
INVALID_CELLS = {
    'excel_error': ('ENGAGEMENT', 'C2', '#VALUE!'),
    'uncached_formula': ('FOLLOWERS', 'B4', '=1+1'),
    'literal_null': ('ENGAGEMENT', 'B2', 'NULL'),
    'error_reach': ('DISCOVERY', 'B2', '#DIV/0!'),
    'formula_reach': ('DISCOVERY', 'B2', '=1+1'),
    'error_ranking': ('TOP POSTS', 'A4', '#N/A'),
    'formula_ranking': ('TOP POSTS', 'A4', '=1+1'),
    'negative_impressions': ('ENGAGEMENT', 'B2', -1),
    'negative_impressions_text': ('ENGAGEMENT', 'B2', '-1'),
    'fractional_engagements': ('ENGAGEMENT', 'C2', 1.5),
    'fractional_engagements_text': ('ENGAGEMENT', 'C2', '1.5'),
    'fractional_followers': ('FOLLOWERS', 'B4', 1.5),
    'fractional_followers_text': ('FOLLOWERS', 'B4', '1.5'),
    'boolean_followers': ('FOLLOWERS', 'B4', True),
    'missing_count': ('ENGAGEMENT', 'C1', 'Unrecognised'),
    'duplicate_normalized_column': ('FOLLOWERS', 'C3', 'new_followers'),
    'source_provenance_collision': ('ENGAGEMENT', 'D1', 'Source File'),
    'bad_rank_header': ('TOP POSTS', 'G3', 'Unrecognised'),
    'bad_rank_count': ('TOP POSTS', 'G4', -1),
}


@pytest.mark.parametrize('name', ['bronze daily ingest.ipynb', 'bronze historical ingest.ipynb'])
@pytest.mark.parametrize('outcome', [
    'success', 'ignored_summary', 'parse_failure', 'validation_failure', 'write_failure', 'move_false', 'move_raises',
    'catalog_failure', 'target_failure', 'read_failure', 'reject_move_false', 'reject_move_raises',
])
def test_actual_notebook_routing_preserves_uncertain_input(tmp_path, monkeypatch, name, outcome):
    workbook = tmp_path/'source.xlsx'
    totals_date = '10/2/2025' if outcome == 'wrong_totals' else datetime(2025, 10, 1)
    followers_date = '9/30/2025' if outcome == 'wrong_followers' else datetime(2025, 10, 1)
    window = '10/1/2025 - 10/2/2025' if outcome == 'wrong_discovery' else '10/1/2025 - 10/1/2025'
    with pd.ExcelWriter(workbook, engine='openpyxl') as writer:
        pd.DataFrame({'Date': [totals_date], 'Impressions': [12], 'Engagements': [None]}).to_excel(
            writer, sheet_name='ENGAGEMENT', index=False)
        pd.DataFrame({'Date': [followers_date], 'New followers': [None]}).to_excel(
            writer, sheet_name='FOLLOWERS', startrow=2, index=False)
        pd.DataFrame({'Overall Performance': ['Members reached'], window: [1.5 if outcome == 'invalid_discovery' else 20]}).to_excel(
            writer, sheet_name='DISCOVERY', index=False)
        # The snapshot date in the title can differ from the reporting day for a backfill.
        writer.sheets['FOLLOWERS']['A1'] = 'Total followers on 10/29/2025'
        if outcome != 'missing_rankings':
            pd.DataFrame(columns=['Post URL', 'Post publish date', 'Engagements', 'Separator',
                                  'Post URL.1', 'Post publish date.1', 'Impressions']).to_excel(
                writer, sheet_name='TOP POSTS', startrow=2, index=False)
        if outcome == 'ignored_summary':
            writer.sheets['FOLLOWERS']['B1'] = '#DIV/0!'
            writer.sheets['TOP POSTS']['A2'] = '=1+1'
        if outcome in INVALID_CELLS:
            sheet, coordinate, value = INVALID_CELLS[outcome]
            writer.sheets[sheet][coordinate] = value
            if outcome == 'bad_rank_count':
                writer.sheets[sheet]['E4'] = 'https://example.com/post'
    nbpath = ROOT/'1. bronze ingestion'/name
    cells = [''.join(c['source']) for c in json.loads(nbpath.read_text(encoding='utf-8'))['cells'] if c['cell_type']=='code']
    source = next(c for c in cells if 'def mark_commit_attempted' in c)
    tree = ast.parse(source)
    block = next(n for n in ast.walk(tree) if isinstance(n, ast.Try)
                 and any(isinstance(item, ast.With) for item in n.body))
    writes, moves = [], []
    class Frame:
        @property
        def write(self): return self
        def select(self, *args): return self
        def unionByName(self, other): return self
        def format(self, value): return self
        def saveAsTable(self, table): writes.append(table)
    def counts(spark, table, data, kind, *, before_write):
        if outcome == 'catalog_failure': raise OSError('catalog not available')
        if outcome == 'target_failure': raise ValueError('target requires schema migration')
        if outcome == 'validation_failure' and kind != 'discovery':
            raise writer_module.DailyInputError('invalid count before dispatch')
        before_write()
        writes.append(table)
        assert data.shape[0] == 1
        if kind == 'discovery':
            assert data['members_reached'].iloc[0] == 20
        else:
            assert pd.isna(data['engagements' if kind == 'totals' else 'new_followers'].iloc[0])
        if outcome == 'write_failure' and kind == 'followers': raise OSError('lost commit reply')
    def stage(spark, table, frame, metric, day, *, provenance, before_write):
        before_write()
        writes.append(table)
    def prepare(spark, table, observations):
        assert not writes
        if outcome == 'publication_conflict':
            raise ns['PostDateConflict']('private URL from source.xlsx')
        return observations
    def seed(spark, table, observations):
        writes.append(table)
        if outcome == 'metadata_failure': raise OSError('lost metadata commit reply')
    def move(src, dst):
        moves.append((src, dst))
        if outcome in ('move_raises', 'reject_move_raises'): raise OSError('lost move reply')
        return outcome not in ('move_false', 'reject_move_false')
    if outcome in ('parse_failure', 'reject_move_false', 'reject_move_raises'):
        workbook.write_bytes(b'invalid workbook')
    if outcome == 'read_failure':
        def invalid(*args, **kwargs): raise OSError('volume read unavailable')
        monkeypatch.setattr(pd, 'ExcelFile', invalid)
    if outcome == 'ignored_summary':
        from unittest.mock import Mock
        import openpyxl
        loads = Mock(wraps=openpyxl.load_workbook)
        monkeypatch.setattr(openpyxl, 'load_workbook', loads)
    messages = []
    ns = dict(pd=pd, print=messages.append, spark=SimpleNamespace(catalog=SimpleNamespace(tableExists=lambda t:False),
              createDataFrame=lambda data:Frame()), write_daily_counts=counts, DailyInputError=writer_module.DailyInputError,
              parse_daily_metrics=parser.parse_daily_metrics, parse_ranked_posts=ranked.parse_ranked_posts,
              prepare_daily_sheet=writer_module.prepare_daily_sheet,
              validate_report_dates=parser.validate_report_dates, report_start='2025-10-01', report_end='2025-10-01',
              parse_discovery=discovery.parse_discovery,
              write_ranked_stage=stage, ranked_post_frame=lambda *a, **kw:Frame(),
              commit_attempted=False,
              pending_path=str(workbook), processed_path='processed/source.xlsx', errors_path='errors/source.xlsx',
              file_number=1, filename='source.xlsx', ingestion_timestamp=datetime.now(timezone.utc), file_timestamp=datetime.now(timezone.utc),
              analytics_date=datetime(2025,10,1).date(), analytics_date_str='2025-10-01', dates_processed=[],
              table_count_in_bronze_schema=0, tables_to_create=0,
              dbutils=SimpleNamespace(fs=SimpleNamespace(mv=move)),
              **{'bronze_'+k+'_table':k for k in ['totals','followers','discovery','impressions','engagements','posts']})
    marker = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'mark_commit_attempted')
    routing = (ROOT/'utils/workbook_routing.py').read_text(encoding='utf-8')
    assert routing in source
    exec(compile(routing, str(nbpath), 'exec'), ns)
    if 'daily' in name:
        metadata = next(cell for cell in cells if cell.startswith('# Pipeline metadata comes'))
        exec(metadata, ns)
        ns.update(prepare_pipeline_posts=prepare, write_pipeline_posts=seed)
    exec(compile(ast.Module(body=[marker],type_ignores=[]),str(nbpath),'exec'),ns)
    code=compile(ast.Module(body=[block],type_ignores=[]),str(nbpath),'exec')
    if outcome in INVALID_CELLS or outcome in ('wrong_totals', 'wrong_followers', 'wrong_discovery', 'missing_rankings'):
        exec(code, ns)
        assert writes == []
        assert moves == [(str(workbook), 'errors/source.xlsx')]
        expected = INVALID_CELLS[outcome][0] if outcome in INVALID_CELLS else {
            'missing_rankings': 'Missing required TOP POSTS', 'wrong_totals': 'reporting dates',
            'wrong_followers': 'reporting dates', 'wrong_discovery': 'DISCOVERY',
        }[outcome]
        assert expected in messages[-1] and 'source.xlsx' not in messages[-1]
    elif outcome == 'publication_conflict':
        with pytest.raises(RuntimeError, match='TOP POSTS publication date') as error:
            exec(code, ns)
        assert not writes and not moves and not ns['commit_attempted']
        assert 'pending' in str(error.value) and 'source.xlsx' not in str(error.value)
        assert 'private URL' not in str(error.value)
    elif outcome in ('catalog_failure', 'target_failure', 'read_failure', 'reject_move_false', 'reject_move_raises'):
        with pytest.raises(RuntimeError, match='needs reconciliation'):
            exec(code, ns)
        assert not writes
        assert moves == ([(str(workbook), 'errors/source.xlsx')] if outcome.startswith('reject_move_') else [])
    elif outcome in ('write_failure','move_false','move_raises','metadata_failure') or (outcome=='validation_failure' and 'daily' in name):
        with pytest.raises(RuntimeError,match='needs reconciliation'): exec(code,ns)
        assert all(dst != 'errors/source.xlsx' for _,dst in moves)
        assert moves == ([] if outcome in ('write_failure','validation_failure','metadata_failure') else [(str(workbook),'processed/source.xlsx')])
    else:
        exec(code,ns)
        assert moves == [(str(workbook),('errors' if outcome in ('parse_failure','validation_failure','invalid_discovery') else 'processed')+'/source.xlsx')]
        if outcome in ('parse_failure','validation_failure','invalid_discovery'): assert not writes
    if outcome == 'ignored_summary':
        assert loads.call_count == 1
        assert 'totals' in writes and 'followers' in writes
    if 'daily' in name:
        assert ns['dates_processed'] == (['2025-10-01'] if outcome in ('success', 'ignored_summary') else [])
    assert workbook.exists()


def test_conflicting_post_date_stops_before_any_write_or_move(tmp_path, monkeypatch):
    test_actual_notebook_routing_preserves_uncertain_input(
        tmp_path, monkeypatch, 'bronze daily ingest.ipynb', 'publication_conflict')


def test_metadata_commit_uncertainty_retains_daily_workbook(tmp_path, monkeypatch):
    test_actual_notebook_routing_preserves_uncertain_input(
        tmp_path, monkeypatch, 'bronze daily ingest.ipynb', 'metadata_failure')


@pytest.mark.parametrize('missing', [False, True])
def test_daily_metadata_destination_is_required_before_any_io(missing):
    notebook = ROOT/'1. bronze ingestion/bronze daily ingest.ipynb'
    cells = [''.join(c['source']) for c in json.loads(notebook.read_text(encoding='utf-8'))['cells']]
    source = next(c for c in cells if 'def mark_commit_attempted' in c)
    config = ast.parse(source)
    end = next(i for i, n in enumerate(config.body) if isinstance(n, ast.FunctionDef))
    config.body = [n for n in config.body[:end] if not isinstance(n, (ast.Import, ast.ImportFrom))]
    def parameter(key):
        if key == 'BRONZE_POSTS_TABLE':
            if missing: raise ValueError('Required post metadata destination absent')
            return 'custom_posts'
        return {'BRONZE_CATALOG':'custom_catalog', 'BRONZE_SCHEMA':'custom_schema'}.get(key, 'fixture')
    ns = dict(get_valid_parameter=parameter, get_valid_profile_name=lambda value:value,
              dbutils=SimpleNamespace(widgets=SimpleNamespace(get=lambda key:'Fixture')))
    code = compile(config, str(notebook), 'exec')
    if missing:
        with pytest.raises(ValueError, match='Required post metadata destination absent'):
            exec(code, ns)
        assert 'bronze_posts_table' not in ns
    else:
        exec(code, ns)
        assert ns['bronze_posts_table'] == 'custom_catalog.custom_schema.custom_posts'


def test_invalid_discovery_refuses_before_any_write(tmp_path, monkeypatch):
    test_actual_notebook_routing_preserves_uncertain_input(
        tmp_path, monkeypatch, 'bronze daily ingest.ipynb', 'invalid_discovery')


@pytest.mark.parametrize("name,outcome", [
    ("bronze daily ingest.ipynb", "wrong_totals"),
    ("bronze daily ingest.ipynb", "wrong_followers"),
    ("bronze daily ingest.ipynb", "wrong_discovery"),
    ("bronze historical ingest.ipynb", "wrong_totals"),
    ("bronze historical ingest.ipynb", "wrong_followers"),
])
def test_mismatched_reporting_days_refuse_before_first_write(tmp_path, monkeypatch, name, outcome):
    test_actual_notebook_routing_preserves_uncertain_input(tmp_path, monkeypatch, name, outcome)


@pytest.mark.parametrize('name', ['bronze daily ingest.ipynb', 'bronze historical ingest.ipynb'])
@pytest.mark.parametrize('outcome', [key for key, (sheet, _, _) in INVALID_CELLS.items() if sheet in ('ENGAGEMENT', 'FOLLOWERS')])
def test_bad_count_or_columns_reject_before_any_write(tmp_path, monkeypatch, name, outcome):
    test_actual_notebook_routing_preserves_uncertain_input(tmp_path, monkeypatch, name, outcome)


@pytest.mark.parametrize('outcome', ['missing_rankings', 'bad_rank_header', 'bad_rank_count',
                                      'error_reach', 'formula_reach', 'error_ranking', 'formula_ranking'])
def test_bad_rankings_reject_before_discovery_write(tmp_path, monkeypatch, outcome):
    test_actual_notebook_routing_preserves_uncertain_input(
        tmp_path, monkeypatch, 'bronze daily ingest.ipynb', outcome)


@pytest.mark.parametrize('cached', ['0', '27', 'Saved title', '#VALUE!', None])
def test_formulas_are_only_accepted_in_manual_patches_with_saved_values(cached, tmp_path):
    import xml.etree.ElementTree as ET
    from io import BytesIO
    from zipfile import ZipFile
    from openpyxl import Workbook

    book = Workbook()
    book.active.append(['Metric'])
    book.active.append(['=A3'])
    raw, revised = BytesIO(), BytesIO()
    book.save(raw)
    # openpyxl writes an empty formula cache. Model a spreadsheet application
    # that saved a numeric result (including zero) or a calculation error.
    with ZipFile(raw) as original, ZipFile(revised, 'w') as target:
        for item in original.infolist():
            data = original.read(item)
            if item.filename == 'xl/worksheets/sheet1.xml' and cached is not None:
                sheet = ET.fromstring(data)
                cell = sheet.find(".//{*}c[@r='A2']")
                assert cell.find('{*}f').text == 'A3'
                cell.find('{*}v').text = cached
                if cached.startswith('#'):
                    cell.set('t', 'e')
                elif cached == 'Saved title':
                    cell.set('t', 'str')
                data = ET.tostring(sheet, encoding='utf-8')
            target.writestr(item, data)

    ns = {}
    exec((ROOT/'utils/workbook_routing.py').read_text(encoding='utf-8'), ns)
    with ns['open_export'](revised.getvalue()) as export:
        with pytest.raises(ValueError, match='formula'):
            ns['read_export_sheet'](export, 'Sheet')

    exec((ROOT/'utils/post_patch.py').read_text(encoding='utf-8'), ns)
    path = tmp_path/'patch.xlsx'
    path.write_bytes(revised.getvalue())
    if cached in (None, '#VALUE!'):
        with pytest.raises(ns['PatchInputError'], match='Excel error|no cached result'):
            ns['read_patch_sheet'](path)
    else:
        expected = cached if cached == 'Saved title' else int(cached)
        assert ns['read_patch_sheet'](path).iloc[0, 0] == expected
