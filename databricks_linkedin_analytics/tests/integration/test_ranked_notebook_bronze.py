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
        block=next(n for n in ast.walk(tree) if isinstance(n,ast.For) and 'write_ranked_stage(' in ast.unparse(n))
        # Select the innermost write loop, not the outer file-discovery loop.
        while any(isinstance(n,ast.For) and n is not block and 'write_ranked_stage(' in ast.unparse(n) for n in ast.walk(block)):
            block=next(n for n in ast.walk(block) if isinstance(n,ast.For) and n is not block and 'write_ranked_stage(' in ast.unparse(n))
    compiled=compile(ast.Module(body=selected+[block],type_ignores=[]),str(NOTEBOOK),'exec')
    names={m:'bronze_ranked_'+uuid.uuid4().hex for m in ('engagements','impressions')}
    workbook=tmp_path/'source.xlsx'
    ns=dict(spark=spark,pd=pd,errors='',file_path=str(workbook),pending_path=str(workbook),
            date=pd.Timestamp('2025-10-01'),analytics_date=datetime(2025,10,1).date(),
            filename='source.xlsx',ingestion_timestamp=datetime.now(timezone.utc),file_timestamp=datetime.now(timezone.utc),
            bronze_logs_table='logs',current_file_hash='fixture',record_ingestion=lambda *a,**kw:None,
            mark_commit_attempted=lambda:None,bronze_engagement_table=names['engagements'],
            bronze_engagements_table=names['engagements'],bronze_impressions_table=names['impressions'])
    exec(compile(embedded,str(UTIL),'exec'),ns)
    # Notebook globals use date for the loop variable and datetime for a module.
    ns['date']=pd.Timestamp('2025-10-01')
    ns['datetime']=__import__('datetime')
    headers=['Post URL','Post publish date','Engagements','Separator','Post URL.1','Post publish date.1','Impressions']
    try:
        for empty in (False,True):
            rows=[] if empty else [['https://example.test/a',None,None,None,'https://example.test/b','10/1/2025',0]]
            pd.DataFrame(rows,columns=headers).to_excel(workbook,sheet_name='TOP POSTS',startrow=2,index=False)
            exec(compiled,ns)
            for metric,table in names.items():
                result=spark.table(table).collect()
                assert len(result)==(0 if empty else 1)
                if not empty:
                    assert result[0][metric]==(0 if metric=='impressions' else None)
                    assert result[0].post_publish_date==(datetime(2025,10,1).date() if metric=='impressions' else None)
    finally:
        for name in names.values():spark.sql('DROP TABLE IF EXISTS '+name)
