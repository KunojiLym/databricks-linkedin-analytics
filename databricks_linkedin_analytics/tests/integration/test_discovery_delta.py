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


def context(spark,table,workbook, *, include_preflight=False):
    cells=[''.join(c['source']) for c in json.loads(NOTEBOOK.read_text(encoding='utf-8'))['cells'] if c['cell_type']=='code']
    source=next(c for c in cells if 'def mark_commit_attempted' in c)
    tree=ast.parse(source)
    body=next(n.body for n in ast.walk(tree) if isinstance(n, ast.Try)
              and any(isinstance(item, ast.With) for item in n.body))
    # Keep the real workbook context. Isolated writer cases supply only DISCOVERY.
    start = next(i for i, n in enumerate(body) if isinstance(n, ast.With))
    if not include_preflight:
        block = body[start]
        block.body = [n for n in block.body if isinstance(n, ast.Assign)
                      and getattr(n.targets[0], 'id', None) == 'discovery_df']
    end = next(i for i, n in enumerate(body) if isinstance(n, ast.Expr)
               and isinstance(n.value, ast.Call) and getattr(n.value.func, 'id', None) == 'write_daily_counts')
    selected = body[start:end+1]
    if not include_preflight:
        # Only the DISCOVERY read, provenance and writer belong to the isolated tests.
        selected = [body[start], *[n for n in body[start+1:end] if isinstance(n, ast.Assign)
                                   and isinstance(n.targets[0], ast.Subscript)], body[end]]
    code=compile(ast.Module(body=selected,type_ignores=[]),str(NOTEBOOK),'exec')
    calls=[]
    ns=dict(spark=spark,pd=pd,pending_path=str(workbook),bronze_discovery_table=table,
            analytics_date=date(2025,10,1),ingestion_timestamp=datetime(2026,12,4,tzinfo=timezone.utc),
            file_timestamp=datetime(2026,12,3,tzinfo=timezone.utc),file_number=1,filename='source.xlsx',
            mark_commit_attempted=lambda:calls.append('dispatch'))
    routing = (ROOT/'utils/workbook_routing.py').read_text(encoding='utf-8')
    assert routing in source
    exec(routing, ns)
    utilities = ['discovery.py', 'daily_write.py']
    if include_preflight:
        ns['analytics_date_str'] = '2025-10-01'
        ns['bronze_posts_table'] = table + '_posts'
        utilities.extend(['daily_metrics.py', 'ranked_posts.py', 'pipeline_posts.py'])
    for filename in utilities:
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


def test_bad_workbook_revision_leaves_existing_discovery_untouched(spark, table, tmp_path):
    from delta.tables import DeltaTable

    file = tmp_path / 'source.xlsx'
    code, ns, calls = context(spark, table, file, include_preflight=True)
    def revision(reached, followers, include_ranking=True):
        with pd.ExcelWriter(file, engine='openpyxl') as writer:
            pd.DataFrame({'Date': ['10/01/2025'], 'Impressions': [12], 'Engagements': ['-1']}).to_excel(
                writer, sheet_name='ENGAGEMENT', index=False)
            pd.DataFrame({'Date': ['10/01/2025'], 'New followers': [followers]}).to_excel(
                writer, sheet_name='FOLLOWERS', startrow=2, index=False)
            pd.DataFrame({'Overall Performance': ['Members reached'], 'Value': [reached]}).to_excel(
                writer, sheet_name='DISCOVERY', index=False)
            if include_ranking:
                pd.DataFrame(columns=['Post URL', 'Post publish date', 'Engagements', 'Separator',
                                      'Post URL.1', 'Post publish date.1', 'Impressions']).to_excel(
                    writer, sheet_name='TOP POSTS', startrow=2, index=False)

    revision(7, -1)
    exec(code, ns)
    delta = DeltaTable.forName(spark, table)
    before = delta.history(1).first().version
    assert calls == ['dispatch']
    calls.clear()
    for value, include_ranking in [(1.5, True), ('1.5', True), (1, False)]:
        revision(12, value, include_ranking)
        with pytest.raises(ValueError, match='fractional|integer count|TOP POSTS'):
            exec(code, ns)
    assert calls == []
    assert delta.history(1).first().version == before
    assert spark.table(table).select('members_reached').first().members_reached == 7


def test_conflicting_publication_date_in_next_report_stops_before_discovery(spark, table, tmp_path):
    from delta.tables import DeltaTable

    path = tmp_path / 'source.xlsx'
    code, ns, calls = context(spark, table, path, include_preflight=True)
    posts = ns['bronze_posts_table']

    def report(day, published):
        ns.update(analytics_date=day, analytics_date_str=day.isoformat())
        with pd.ExcelWriter(path, engine='openpyxl') as writer:
            pd.DataFrame({'Date': [day], 'Impressions': [21], 'Engagements': [0]}).to_excel(
                writer, sheet_name='ENGAGEMENT', index=False)
            pd.DataFrame({'Date': [day], 'New followers': [3]}).to_excel(
                writer, sheet_name='FOLLOWERS', startrow=2, index=False)
            pd.DataFrame({'Overall Performance': ['Members reached'], 'Value': [7]}).to_excel(
                writer, sheet_name='DISCOVERY', index=False)
            pd.DataFrame([[None, None, None, None, 'https://example.org/post/1', published, 21]],
                         columns=['Post URL', 'Post publish date', 'Engagements', 'Separator',
                                  'Post URL.1', 'Post publish date.1', 'Impressions']).to_excel(
                writer, sheet_name='TOP POSTS', startrow=2, index=False)

    try:
        report(date(2026, 10, 22), date(2026, 10, 12))
        exec(code, ns)
        ns['write_pipeline_posts'](spark, posts, ns['prepared_posts'])
        assert calls == ['dispatch']
        calls.clear()
        targets = [DeltaTable.forName(spark, name) for name in (table, posts)]
        before = [target.history(1).first().version for target in targets]

        # The reporting day advances, but this URL's publication date moves backwards.
        report(date(2026, 10, 23), date(2026, 10, 11))
        with pytest.raises(ns['PostDateConflict'], match='Changed publication date'):
            exec(code, ns)
        assert not calls
        assert [target.history(1).first().version for target in targets] == before
    finally:
        spark.sql('DROP TABLE IF EXISTS ' + posts)
