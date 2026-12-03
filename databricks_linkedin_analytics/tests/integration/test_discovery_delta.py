"""Execute actual DISCOVERY notebook code against real XLSX and Delta tables."""
import ast
from datetime import date, datetime, timezone
import json
from pathlib import Path

import pandas as pd
import pytest
from test_post_snapshot_delta import spark, table

ROOT=Path(__file__).resolve().parents[2]/'src/linkedin_analytics_jobs'
NOTEBOOK=ROOT/'1. bronze ingestion/bronze daily ingest.ipynb'


def context(spark,table,workbook):
    cells=[''.join(c['source']) for c in json.loads(NOTEBOOK.read_text(encoding='utf-8'))['cells'] if c['cell_type']=='code']
    source=next(c for c in cells if '# 3. execute the ingestion' in c)
    tree=ast.parse(source)
    body=next(n.body for n in ast.walk(tree) if isinstance(n,ast.Try) and any(
        isinstance(n,ast.Assign) and isinstance(n.targets[0],ast.Name) and n.targets[0].id=='discovery_df' for n in n.body))
    end=next(i for i,n in enumerate(body) if isinstance(n,ast.Assign) and isinstance(n.targets[0],ast.Name) and n.targets[0].id=='totals_df')
    code=compile(ast.Module(body=body[:end],type_ignores=[]),str(NOTEBOOK),'exec')
    calls=[]
    ns=dict(spark=spark,pd=pd,pending_path=str(workbook),bronze_discovery_table=table,
            analytics_date=date(2025,10,1),ingestion_timestamp=datetime(2026,12,4,tzinfo=timezone.utc),
            file_timestamp=datetime(2026,12,3,tzinfo=timezone.utc),filename='source.xlsx',
            mark_commit_attempted=lambda:calls.append('dispatch'))
    for filename in ('discovery.py','daily_write.py'):
        utility=(ROOT/'utils'/filename).read_text(encoding='utf-8')
        cell=next(c for c in cells if c.endswith(utility))
        exec(compile(cell,str(NOTEBOOK),'exec'),ns)
    return code,ns,calls


def workbook(path,reached,impressions=None):
    pd.DataFrame([['Overall Performance','Value'],['Impressions',impressions],['Members reached',reached]],
                 dtype=object).to_excel(path,sheet_name='DISCOVERY',header=False,index=False)


def test_actual_discovery_preserves_unknown_zero_revisions_provenance_and_other_days(spark,table,tmp_path):
    file=tmp_path/'source.xlsx'
    code,ns,calls=context(spark,table,file)
    ns['analytics_date']=date(2025,9,30)
    workbook(file,7)
    exec(code,ns)
    ns['analytics_date']=date(2025,10,1)
    known=None
    accepted_source=None
    for i,value in enumerate([None,12,None,0,9,5,None]):
        ns['filename']=f'source-{i}.xlsx'
        workbook(file,value)
        exec(code,ns)
        if value is not None or i==0:
            known=value
            accepted_source=ns['filename']
        rows={r.date:r for r in spark.table(table).collect()}
        assert set(rows)=={date(2025,9,30),date(2025,10,1)}
        assert rows[date(2025,9,30)].members_reached==7
        assert rows[date(2025,10,1)].members_reached==known
        assert rows[date(2025,10,1)].source_file==accepted_source
    assert spark.table(table).schema['members_reached'].dataType.simpleString()=='bigint'
    assert len(calls)==8


@pytest.mark.parametrize('problem',['double-count','string-date','negative-count'])
def test_actual_discovery_refuses_legacy_schema_before_dispatch(spark,table,tmp_path,problem):
    file=tmp_path/'source.xlsx'
    workbook(file,12)
    code,ns,calls=context(spark,table,file)
    value=1.5 if problem=='double-count' else -1 if problem=='negative-count' else 1
    day='2025-10-01' if problem=='string-date' else date(2025,10,1)
    schema=('date date, members_reached double' if problem=='double-count' else
            'date string, members_reached bigint' if problem=='string-date' else 'date date, members_reached bigint')
    schema+=', ingestion_timestamp timestamp, source_file string, source_file_timestamp timestamp'
    spark.createDataFrame([(day,value,datetime(2026,12,4),'old.xlsx',datetime(2026,12,3))],schema).write.format('delta').saveAsTable(table)
    before=spark.table(table).collect()
    with pytest.raises(ValueError,match='migration|requires'):
        exec(code,ns)
    assert calls==[] and spark.table(table).collect()==before
