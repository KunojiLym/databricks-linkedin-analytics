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


@pytest.mark.parametrize('name', ['bronze daily ingest.ipynb', 'bronze historical ingest.ipynb'])
@pytest.mark.parametrize('outcome', ['success', 'parse_failure', 'validation_failure', 'write_failure', 'move_false', 'move_raises'])
def test_actual_notebook_routing_preserves_uncertain_input(tmp_path, monkeypatch, name, outcome):
    workbook = tmp_path/'source.xlsx'
    with pd.ExcelWriter(workbook, engine='openpyxl') as writer:
        pd.DataFrame({'Date': [datetime(2025, 10, 1)], 'Impressions': [12], 'Engagements': [None]}).to_excel(
            writer, sheet_name='ENGAGEMENT', index=False)
        pd.DataFrame({'Date': [datetime(2025, 10, 1)], 'New followers': [None]}).to_excel(
            writer, sheet_name='FOLLOWERS', startrow=2, index=False)
        pd.DataFrame({'Overall Performance': ['Members reached'], 'Value': [1.5 if outcome == 'invalid_discovery' else 20]}).to_excel(
            writer, sheet_name='DISCOVERY', index=False)
        pd.DataFrame(columns=['Post URL', 'Post publish date', 'Engagements', 'Separator',
                              'Post URL.1', 'Post publish date.1', 'Impressions']).to_excel(
            writer, sheet_name='TOP POSTS', startrow=2, index=False)
    nbpath = ROOT/'1. bronze ingestion'/name
    cells = [''.join(c['source']) for c in json.loads(nbpath.read_text(encoding='utf-8'))['cells'] if c['cell_type']=='code']
    source = next(c for c in cells if '# 3. execute the ingestion' in c and 'followers_df' in c)
    assert 'sheet_name="ENGAGEMENT", dtype=object' in source
    assert 'sheet_name="FOLLOWERS", skiprows=2, dtype=object' in source
    tree = ast.parse(source)
    block = next(n for n in ast.walk(tree) if isinstance(n, ast.Try) and
                 any(isinstance(h.body[0], ast.If) and ast.unparse(h.body[0].test)=='commit_attempted' for h in n.handlers))
    writes, moves = [], []
    class Frame:
        @property
        def write(self): return self
        def select(self, *args): return self
        def unionByName(self, other): return self
        def format(self, value): return self
        def saveAsTable(self, table): writes.append(table)
    def counts(spark, table, data, kind, *, before_write):
        if outcome == 'validation_failure' and kind != 'discovery': raise ValueError('invalid count before dispatch')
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
    def seed(spark, table, observations):
        writes.append(table)
        if outcome == 'metadata_failure': raise OSError('lost metadata commit reply')
    def move(src, dst):
        moves.append((src, dst))
        if outcome == 'move_raises': raise OSError('lost move reply')
        return outcome != 'move_false'
    if outcome == 'parse_failure':
        def invalid(*args, **kwargs): raise ValueError('unreadable workbook')
        monkeypatch.setattr(pd, 'read_excel', invalid)
    ns = dict(pd=pd, spark=SimpleNamespace(catalog=SimpleNamespace(tableExists=lambda t:False),
              createDataFrame=lambda data:Frame()), write_daily_counts=counts,
              parse_daily_metrics=parser.parse_daily_metrics, parse_ranked_posts=ranked.parse_ranked_posts,
              parse_discovery=discovery.parse_discovery,
              write_ranked_stage=stage, ranked_post_frame=lambda *a, **kw:Frame(),
              seed_pipeline_posts=seed, commit_attempted=False,
              pending_path=str(workbook), processed_path='processed/source.xlsx', errors_path='errors/source.xlsx',
              filename='source.xlsx', ingestion_timestamp=datetime.now(timezone.utc), file_timestamp=datetime.now(timezone.utc),
              analytics_date=datetime(2025,10,1).date(), analytics_date_str='2025-10-01', dates_processed=[],
              table_count_in_bronze_schema=0, tables_to_create=0,
              dbutils=SimpleNamespace(fs=SimpleNamespace(mv=move)),
              **{'bronze_'+k+'_table':k for k in ['totals','followers','discovery','impressions','engagements','posts']})
    marker = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'mark_commit_attempted')
    exec(compile(ast.Module(body=[marker],type_ignores=[]),str(nbpath),'exec'),ns)
    code=compile(ast.Module(body=[block],type_ignores=[]),str(nbpath),'exec')
    if outcome in ('write_failure','move_false','move_raises','metadata_failure') or (outcome=='validation_failure' and 'daily' in name):
        with pytest.raises(RuntimeError,match='needs reconciliation'): exec(code,ns)
        assert all(dst != 'errors/source.xlsx' for _,dst in moves)
        assert moves == ([] if outcome in ('write_failure','validation_failure','metadata_failure') else [(str(workbook),'processed/source.xlsx')])
    else:
        exec(code,ns)
        assert moves == [(str(workbook),('errors' if outcome in ('parse_failure','validation_failure','invalid_discovery') else 'processed')+'/source.xlsx')]
        if outcome in ('parse_failure','validation_failure','invalid_discovery'): assert not writes
    if 'daily' in name:
        assert ns['dates_processed'] == (['2025-10-01'] if outcome == 'success' else [])
    assert workbook.exists()


def test_metadata_commit_uncertainty_retains_daily_workbook(tmp_path, monkeypatch):
    test_actual_notebook_routing_preserves_uncertain_input(
        tmp_path, monkeypatch, 'bronze daily ingest.ipynb', 'metadata_failure')


@pytest.mark.parametrize('missing', [False, True])
def test_daily_metadata_destination_is_required_before_any_io(missing):
    notebook = ROOT/'1. bronze ingestion/bronze daily ingest.ipynb'
    cells = [''.join(c['source']) for c in json.loads(notebook.read_text(encoding='utf-8'))['cells']]
    source = next(c for c in cells if '# 3. execute the ingestion' in c)
    config = ast.parse(source.split('# 3. execute the ingestion')[0])
    config.body = [n for n in config.body if not isinstance(n, (ast.Import, ast.ImportFrom))]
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
