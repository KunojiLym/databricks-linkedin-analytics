from datetime import datetime, timezone
import ast
import importlib.util
import json
from pathlib import Path
import uuid
import pandas as pd
import pytest

HERE=Path(__file__).resolve()
PERSONAL=(HERE.parents[1]/'ranked_posts.py').exists()
if PERSONAL:
    from test_totals_write import spark
    ROOT=HERE.parents[1]
    UTIL=ROOT/'ranked_posts.py'
    NOTEBOOK=ROOT/'linkedin_pipeline.ipynb'
else:
    from test_post_snapshot_delta import spark
    ROOT=HERE.parents[2]/'src/linkedin_analytics_jobs'
    UTIL=ROOT/'utils/ranked_posts.py'
    NOTEBOOK=ROOT/'1. bronze ingestion/bronze daily ingest.ipynb'


def test_actual_bronze_ranked_read_and_stage_replace_nonempty_then_empty(spark,tmp_path):
    cells=[''.join(c['source']) for c in json.loads(NOTEBOOK.read_text(encoding='utf-8'))['cells'] if c['cell_type']=='code']
    embedded=next(c for c in cells if c.startswith('# Embedded ranked-post contract'))
    assert embedded.endswith(UTIL.read_text(encoding='utf-8'))
    source=next(c for c in cells if 'sheet_name="TOP POSTS"' in c)
    tree=ast.parse(source)
    selected=[]
    for node in ast.walk(tree):
        if isinstance(node,ast.Assign) and isinstance(node.targets[0],ast.Name) and node.targets[0].id in (
                ('ranked','engagement_df','impressions_df') if PERSONAL else ('ranked','provenance')):
            if ast.unparse(node.value) != 'pd.DataFrame()':selected.append(node)
    selected.sort(key=lambda n:n.lineno)
    if PERSONAL:
        block=next(n for n in ast.walk(tree) if isinstance(n,ast.If) and ast.unparse(n.test)=='not errors')
    else:
        body = next(n.body for n in ast.walk(tree) if isinstance(n, ast.Try) and any(
            isinstance(item, ast.Assign) and isinstance(item.targets[0], ast.Name)
            and item.targets[0].id == 'ranked' for item in n.body))
        start = next(i for i, n in enumerate(body) if isinstance(n, ast.Assign)
                     and isinstance(n.targets[0], ast.Name) and n.targets[0].id == 'ranked')
        end = next(i for i, n in enumerate(body) if isinstance(n, ast.Expr)
                   and isinstance(n.value, ast.Call) and isinstance(n.value.func, ast.Name)
                   and n.value.func.id == 'seed_pipeline_posts')
        selected, block = body[start:end], body[end]
    compiled=compile(ast.Module(body=selected+[block],type_ignores=[]),str(NOTEBOOK),'exec')
    names={m:'bronze_ranked_'+uuid.uuid4().hex for m in ('engagements','impressions')}
    posts = 'seeded_posts_' + uuid.uuid4().hex
    workbook=tmp_path/'source.xlsx'
    ns=dict(spark=spark,pd=pd,errors='',file_path=str(workbook),pending_path=str(workbook),
            date=pd.Timestamp('2025-10-01'),analytics_date=datetime(2025,10,1).date(),
            filename='source.xlsx',ingestion_timestamp=datetime.now(timezone.utc),file_timestamp=datetime.now(timezone.utc),
            bronze_logs_table='logs',current_file_hash='fixture',record_ingestion=lambda *a,**kw:None,
            mark_commit_attempted=lambda:None,bronze_engagement_table=names['engagements'],
            bronze_engagements_table=names['engagements'],bronze_impressions_table=names['impressions'])
    ns['bronze_posts_table'] = posts
    exec(compile(embedded,str(UTIL),'exec'),ns)
    if not PERSONAL:
        metadata_cell = next(c for c in cells if c.startswith('# Pipeline metadata comes'))
        assert metadata_cell.endswith((ROOT/'utils/pipeline_posts.py').read_text(encoding='utf-8'))
        exec(compile(metadata_cell, str(NOTEBOOK), 'exec'), ns)
    # Notebook globals use date for the loop variable and datetime for a module.
    ns['date']=pd.Timestamp('2025-10-01')
    ns['datetime']=__import__('datetime')
    headers=['Post URL','Post publish date','Engagements','Separator','Post URL.1','Post publish date.1','Impressions']
    try:
        for empty in (False,True):
            rows=[] if empty else [['https://example.test/a',None,None,None,'https://example.test/b','10/1/2025',0]]
            pd.DataFrame(rows,columns=headers).to_excel(workbook,sheet_name='TOP POSTS',startrow=2,index=False)
            from unittest.mock import patch
            with patch.object(spark.catalog, 'listTables', side_effect=AssertionError('Retained history must not be scanned')):
                exec(compiled,ns)
            if not PERSONAL:
                seeded = {row.post_url: row for row in spark.table(posts).collect()}
                assert set(seeded) == {'https://example.test/a', 'https://example.test/b'}
                assert seeded['https://example.test/a'].post_publish_date is None
                assert seeded['https://example.test/b'].post_publish_date == datetime(2025, 10, 1).date()
                assert all(row.source_file == 'source.xlsx' and row.title is None for row in seeded.values())
            for metric,table in names.items():
                result=spark.table(table).collect()
                assert len(result)==(0 if empty else 1)
                if not empty:
                    assert result[0][metric]==(0 if metric=='impressions' else None)
                    assert result[0].post_publish_date==(datetime(2025,10,1).date() if metric=='impressions' else None)
    finally:
        for name in [*names.values(), posts]:spark.sql('DROP TABLE IF EXISTS '+name)
