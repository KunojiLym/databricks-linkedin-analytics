"""Real Delta replacement, nullable rows and notebook publication regressions."""
from datetime import date, datetime, timezone
import ast
import importlib.util
import json
from pathlib import Path
import uuid

import pandas as pd
import pytest
from delta.tables import DeltaTable

HERE=Path(__file__).resolve()
PERSONAL=(HERE.parents[1]/'ranked_posts.py').exists()
if PERSONAL:
    from test_totals_write import spark
    ROOT=HERE.parents[1]
    UTIL=ROOT/'ranked_posts.py'
else:
    from test_post_snapshot_delta import spark
    ROOT=HERE.parents[2]/'src/linkedin_analytics_jobs'
    UTIL=ROOT/'utils/ranked_posts.py'
spec=importlib.util.spec_from_file_location('ranked_delta',UTIL)
ranked=importlib.util.module_from_spec(spec)
spec.loader.exec_module(ranked)
DAY=date(2025,10,1)
OTHER=date(2025,10,2)


def frame(metric, rows):
    return pd.DataFrame(rows,columns=['post_url','post_publish_date',metric],dtype=object)


@pytest.fixture
def tables(spark):
    names=['ranked_'+uuid.uuid4().hex for _ in range(2)]
    yield names
    for name in names:spark.sql('DROP TABLE IF EXISTS '+name)


@pytest.mark.parametrize('metric',['engagements','impressions'])
def test_replacement_retains_nulls_removes_stale_rows_and_preserves_other_dates(spark,tables,metric):
    source,target=tables
    other=ranked.ranked_post_frame(spark,frame(metric,[('https://example.test/other',None,95)]),metric,OTHER)
    other.write.format('delta').saveAsTable(target)
    values=frame(metric,[('https://example.test/a',None,10),('https://example.test/b',DAY,5)])
    ranked.write_ranked_stage(spark,source,values,metric,DAY)
    assert ranked.replace_ranked_day(spark,source,target,metric,DAY)==dict(source_version=0,rows=2)
    values=frame(metric,[('https://example.test/a',None,None),('https://example.test/c',None,0)])
    ranked.write_ranked_stage(spark,source,values,metric,DAY)
    for _ in range(2):ranked.replace_ranked_day(spark,source,target,metric,DAY)
    rows={r.post_url:r for r in spark.table(target).collect()}
    assert set(rows)=={'https://example.test/a','https://example.test/c','https://example.test/other'}
    assert rows['https://example.test/a'][metric] is None
    assert rows['https://example.test/c'][metric]==0
    assert rows['https://example.test/other'][metric]==95
    ranked.write_ranked_stage(spark,source,frame(metric,[]),metric,DAY)
    ranked.replace_ranked_day(spark,source,target,metric,DAY)
    assert spark.table(source).count()==0 and spark.catalog.tableExists(source)
    assert [r.post_url for r in spark.table(target).collect()]==['https://example.test/other']


@pytest.mark.parametrize('problem',['string-date','double-count','duplicate-key','synthetic-identity'])
def test_unreviewed_target_refuses_before_mutation(spark,tables,problem):
    source,target=tables
    good=frame('impressions',[('https://example.test/a',DAY,2)])
    ranked.write_ranked_stage(spark,source,good,'impressions',DAY)
    bad=ranked.ranked_post_frame(spark,good,'impressions',DAY)
    if problem=='string-date':bad=bad.withColumn('post_publish_date',bad.post_publish_date.cast('string'))
    if problem=='double-count':bad=bad.withColumn('impressions',bad.impressions.cast('double'))
    if problem=='duplicate-key':bad=bad.unionByName(bad)
    if problem=='synthetic-identity':bad=bad.selectExpr("'others' AS post_url",'post_publish_date','impressions','analytics_date')
    bad.write.format('delta').saveAsTable(target)
    before=spark.table(target).collect()
    with pytest.raises(ValueError):ranked.replace_ranked_day(spark,source,target,'impressions',DAY)
    assert spark.table(target).collect()==before
    assert spark.table(source).count()==1


def test_wrong_day_stage_and_write_preflight_refuse(spark,tables):
    source,target=tables
    calls=[]
    good=frame('impressions',[('https://example.test/a',DAY,2)])
    ranked.write_ranked_stage(spark,source,good,'impressions',DAY,before_write=lambda:calls.append('write'))
    with pytest.raises(ValueError,match='another report date'):
        ranked.write_ranked_stage(spark,source,good,'impressions',OTHER,before_write=lambda:calls.append('write'))
    with pytest.raises(ValueError,match='differs'):
        ranked.replace_ranked_day(spark,source,target,'impressions',OTHER)
    assert calls==['write'] and not spark.catalog.tableExists(target)


def test_stage_change_retains_new_source_and_reports_uncertain_publication(spark,tables,monkeypatch):
    source,target=tables
    good=frame('impressions',[('https://example.test/a',DAY,2)])
    ranked.write_ranked_stage(spark,source,good,'impressions',DAY)
    ranked.replace_ranked_day(spark,source,target,'impressions',DAY)
    native=ranked.validate_ranked_projection
    validations=[]
    def changed(frame,metric):
        native(frame,metric)
        validations.append(1)
        if len(validations)==2:
            ranked.write_ranked_stage(spark,source,pd.DataFrame([['https://example.test/a',DAY,9]],
                columns=['post_url','post_publish_date','impressions']),'impressions',DAY)
    monkeypatch.setattr(ranked,'validate_ranked_projection',changed)
    with pytest.raises(RuntimeError,match='changed during publication'):
        ranked.replace_ranked_day(spark,source,target,'impressions',DAY)
    assert spark.table(target).first().impressions==2
    assert spark.table(source).first().impressions==9
    monkeypatch.setattr(ranked,'validate_ranked_projection',native)
    ranked.replace_ranked_day(spark,source,target,'impressions',DAY)
    assert spark.table(target).first().impressions==9


@pytest.mark.parametrize('metric',['impressions','engagements'])
def test_actual_notebook_calls_real_publication_and_preserves_stage(spark,tables,metric):
    source,target=tables
    # Extract the actual publication loop, with real table reads/Delta writes.
    if PERSONAL:
        path=ROOT/'linkedin_pipeline.ipynb'
        cells=[''.join(c['source']) for c in json.loads(path.read_text(encoding='utf-8'))['cells'] if c['cell_type']=='code']
        cell=next(c for c in cells if c.startswith('# Publish each observed ranking') and "'"+metric+"'" in c)
        loop=next(n for n in ast.parse(cell).body if isinstance(n,ast.For))
        # Real source table has the date suffix expected by the notebook.
        database='ranked_db_'+uuid.uuid4().hex
        spark.sql('CREATE DATABASE '+database)
        source=database+'.2025_10_01'
        namespace=dict(pd=pd,spark=spark,DATE_START='2025-10-01',DATE_END='2025-10-01',
            **{'BRONZE_DATASET_'+metric.upper():database,'silver_'+metric+'_table':target},
            silver_logs_table='test_logs',record_ingestion=lambda *a,**kw:None)
    else:
        path=ROOT/'2. silver transformation'/('silver '+metric+' consolidation.ipynb')
        cells=[''.join(c['source']) for c in json.loads(path.read_text(encoding='utf-8'))['cells'] if c['cell_type']=='code']
        cell=next(c for c in cells if '# 3. Publish a pinned stage version' in c)
        loop=next(n for n in ast.parse(cell).body if isinstance(n,ast.For))
        # Source names match the configured daily staging pattern.
        prefix=source
        source=prefix+'_2025_10_01'
        namespace=dict(spark=spark,datetime=__import__('datetime'),BRONZE_CATALOG='spark_catalog',BRONZE_SCHEMA='default',
            **{'BRONZE_'+metric.upper()+'_TABLE_PREFIX':prefix,'bronze_'+metric+'_tables':[source],
               'silver_'+metric+'_table':target})
    embedded=next(c for c in cells if c.startswith('# Embedded ranked-post contract'))
    assert embedded.endswith(UTIL.read_text(encoding='utf-8'))
    exec(compile(embedded,str(path),'exec'),namespace)
    good=frame(metric,[('https://example.test/a',None,None)])
    native_for_name=DeltaTable.forName
    from unittest.mock import patch
    try:
        ranked.write_ranked_stage(spark,source,good,metric,DAY)
        # OSS Delta's forName accepts two parts; UC accepts the catalog prefix.
        with patch.object(DeltaTable,'forName',side_effect=lambda session,name:native_for_name(session,name.removeprefix('spark_catalog.'))):
            exec(compile(ast.Module(body=[loop],type_ignores=[]),str(path),'exec'),namespace)
        assert spark.table(target).first()[metric] is None
        assert spark.table(source).count()==1
    finally:
        spark.sql('DROP TABLE IF EXISTS '+source)
        if PERSONAL:spark.sql('DROP DATABASE '+database)
