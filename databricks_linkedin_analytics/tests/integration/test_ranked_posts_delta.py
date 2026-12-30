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
    for name in names:
        spark.sql('DROP TABLE IF EXISTS '+name+'_ranked_publication_state')
        spark.sql('DROP TABLE IF EXISTS '+name)


@pytest.mark.parametrize('metric',['engagements','impressions'])
def test_replacement_retains_nulls_removes_stale_rows_and_preserves_other_dates(spark,tables,metric):
    source,target=tables
    other=ranked.ranked_post_frame(spark,frame(metric,[('https://example.test/other',None,95)]),metric,OTHER)
    other.write.format('delta').saveAsTable(target)
    values=frame(metric,[('https://example.test/a',None,10),('https://example.test/b',DAY,5)])
    ranked.write_ranked_stage(spark,source,values,metric,DAY)
    assert ranked.replace_ranked_day(spark,source,target,metric,DAY)==dict(source_version=0,rows=2,skipped=False)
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
    ranked.write_ranked_stage(spark,source,good,'impressions',DAY)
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
        cell=next(c for c in cells if c.startswith('# Publish changed versions') and "'"+metric+"'" in c)
        loop=ast.parse('stages ='+cell.split('stages =',1)[1])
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
        cell=next(c for c in cells if '# 3. Publish changed versions' in c)
        loop=ast.parse('stages ='+cell.split('stages =',1)[1])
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
            exec(compile(loop,str(path),'exec'),namespace)
        assert spark.table(target).first()[metric] is None
        assert spark.table(source).count()==1
    finally:
        spark.sql('DROP TABLE IF EXISTS '+source)
        if PERSONAL:spark.sql('DROP DATABASE '+database)


def test_batch_skips_unchanged_versions_without_target_or_state_commits(spark,tables,monkeypatch):
    first,target=tables
    second=first+'_second'
    state=target+'_ranked_publication_state'
    values=frame('impressions',[('https://example.test/a',None,2)])
    try:
        ranked.write_ranked_stage(spark,first,values,'impressions',DAY)
        ranked.write_ranked_stage(spark,second,values,'impressions',OTHER)
        ranked.ranked_post_frame(spark,frame('impressions',[]),'impressions',DAY).write.format('delta').saveAsTable(target)
        native=ranked.validate_ranked_projection
        calls=[]
        def checked(data,metric):
            calls.append(1)
            return native(data,metric)
        monkeypatch.setattr(ranked,'validate_ranked_projection',checked)
        stages=[(first,DAY),(second,OTHER)]
        initial=ranked.replace_ranked_days(spark,stages,target,'impressions')
        assert len(calls)==3 and not any(r['skipped'] for r in initial.values())
        versions=[DeltaTable.forName(spark,n).history(1).first().version for n in (target,state)]
        calls.clear()
        repeated=ranked.replace_ranked_days(spark,stages,target,'impressions')
        assert len(calls)==1 and all(r['skipped'] for r in repeated.values())
        assert [DeltaTable.forName(spark,n).history(1).first().version for n in (target,state)]==versions
        ranked.write_ranked_stage(spark,first,frame('impressions',[('https://example.test/a',None,None)]),'impressions',DAY)
        calls.clear()
        changed=ranked.replace_ranked_days(spark,stages,target,'impressions')
        assert len(calls)==2 and not changed[first]['skipped'] and changed[second]['skipped']
        assert spark.table(target).where("analytics_date = DATE '2025-10-01'").first().impressions is None
    finally:spark.sql('DROP TABLE IF EXISTS '+second)


def test_external_target_change_invalidates_receipts(spark,tables):
    source,target=tables
    ranked.write_ranked_stage(spark,source,frame('impressions',[('https://example.test/a',None,2)]),'impressions',DAY)
    ranked.replace_ranked_day(spark,source,target,'impressions',DAY)
    DeltaTable.forName(spark,target).update(set={'impressions':'99'})
    result=ranked.replace_ranked_day(spark,source,target,'impressions',DAY)
    assert not result['skipped'] and spark.table(target).first().impressions==2


def test_recreated_source_identity_does_not_reuse_same_version_receipt(spark,tables):
    source,target=tables
    ranked.write_ranked_stage(spark,source,frame('impressions',[('https://example.test/a',None,2)]),'impressions',DAY)
    ranked.replace_ranked_day(spark,source,target,'impressions',DAY)
    prior=DeltaTable.forName(spark,source).detail().first().id
    spark.sql('DROP TABLE '+source)
    ranked.write_ranked_stage(spark,source,frame('impressions',[('https://example.test/a',None,8)]),'impressions',DAY)
    assert DeltaTable.forName(spark,source).detail().first().id!=prior
    result=ranked.replace_ranked_day(spark,source,target,'impressions',DAY)
    assert result['source_version']==0 and not result['skipped']
    assert spark.table(target).first().impressions==8


@pytest.mark.parametrize('committed',[False,True])
def test_receipt_failure_replays_safely_or_skips_committed_receipt(spark,tables,monkeypatch,committed):
    source,target=tables
    ranked.write_ranked_stage(spark,source,frame('impressions',[('https://example.test/a',None,2)]),'impressions',DAY)
    native=ranked._write_ranked_state
    def uncertain(*args,**kwargs):
        if committed:native(*args,**kwargs)
        raise OSError('receipt acknowledgement lost')
    monkeypatch.setattr(ranked,'_write_ranked_state',uncertain)
    with pytest.raises(OSError,match='acknowledgement lost'):
        ranked.replace_ranked_day(spark,source,target,'impressions',DAY)
    assert spark.table(source).count()==1 and spark.table(target).first().impressions==2
    monkeypatch.setattr(ranked,'_write_ranked_state',native)
    result=ranked.replace_ranked_day(spark,source,target,'impressions',DAY)
    assert result['skipped'] is committed
    assert spark.table(target).count()==1


def test_target_commit_with_lost_acknowledgement_is_reconciled(spark,tables,monkeypatch):
    from delta.tables import DeltaMergeBuilder
    source,target=tables
    ranked.write_ranked_stage(spark,source,frame('impressions',[('https://example.test/a',None,2)]),'impressions',DAY)
    ranked.replace_ranked_day(spark,source,target,'impressions',DAY)
    ranked.write_ranked_stage(spark,source,frame('impressions',[('https://example.test/a',None,8)]),'impressions',DAY)
    native=DeltaMergeBuilder.execute
    def uncertain(operation):
        native(operation)
        raise OSError('target acknowledgement lost')
    monkeypatch.setattr(DeltaMergeBuilder,'execute',uncertain)
    with pytest.raises(OSError,match='target acknowledgement lost'):
        ranked.replace_ranked_day(spark,source,target,'impressions',DAY)
    assert spark.table(target).first().impressions==8
    monkeypatch.setattr(DeltaMergeBuilder,'execute',native)
    result=ranked.replace_ranked_day(spark,source,target,'impressions',DAY)
    assert not result['skipped'] and spark.table(target).count()==1


def test_malformed_matching_receipt_refuses_without_target_write(spark,tables):
    source,target=tables
    ranked.write_ranked_stage(spark,source,frame('impressions',[('https://example.test/a',None,2)]),'impressions',DAY)
    ranked.replace_ranked_day(spark,source,target,'impressions',DAY)
    before=DeltaTable.forName(spark,target).history(1).first().version
    DeltaTable.forName(spark,target+'_ranked_publication_state').update(set={'snapshots_json':"'not-json'"})
    with pytest.raises(ValueError,match='malformed'):
        ranked.replace_ranked_day(spark,source,target,'impressions',DAY)
    assert DeltaTable.forName(spark,target).history(1).first().version==before


def test_unchanged_batch_detects_target_change_after_receipt_read(spark,tables,monkeypatch):
    source,target=tables
    ranked.write_ranked_stage(spark,source,frame('impressions',[('https://example.test/a',None,2)]),'impressions',DAY)
    ranked.replace_ranked_day(spark,source,target,'impressions',DAY)
    native=ranked._read_ranked_state
    def raced(*args,**kwargs):
        result=native(*args,**kwargs)
        DeltaTable.forName(spark,target).update(set={'impressions':'99'})
        return result
    monkeypatch.setattr(ranked,'_read_ranked_state',raced)
    with pytest.raises(RuntimeError,match='changed before receipt'):
        ranked.replace_ranked_day(spark,source,target,'impressions',DAY)
    assert spark.table(target).first().impressions==99


def test_empty_stage_cannot_be_reassigned_to_another_report_date(spark,tables):
    source,target=tables
    ranked.write_ranked_stage(spark,source,frame('impressions',[]),'impressions',DAY)
    ranked.ranked_post_frame(spark,frame('impressions',[('https://example.test/other',None,8)]),'impressions',OTHER).write.format('delta').saveAsTable(target)
    before=spark.table(target).collect()
    with pytest.raises(ValueError,match='differs'):
        ranked.replace_ranked_day(spark,source,target,'impressions',OTHER)
    with pytest.raises(ValueError,match='another report date'):
        ranked.write_ranked_stage(spark,source,frame('impressions',[]),'impressions',OTHER)
    assert spark.table(target).collect()==before
    assert spark.table(source).schema['analytics_date'].metadata['ranked_report_date']==DAY.isoformat()


@pytest.mark.parametrize('metric', ['impressions', 'engagements'])
@pytest.mark.parametrize('empty_first', [False, True])
def test_silver_does_not_inherit_stage_date_binding(spark, tables, metric, empty_first):
    first, target = tables
    second = first + '_second'
    populated = frame(metric, [('https://example.test/a', None, 2)])
    try:
        ranked.write_ranked_stage(spark, first, frame(metric, []) if empty_first else populated, metric, DAY)
        ranked.write_ranked_stage(spark, second, populated, metric, OTHER)
        ranked.replace_ranked_day(spark, first, target, metric, DAY)
        assert spark.table(target).schema['analytics_date'].metadata == {'ranked_projection': 'multi-date-v1'}
        ranked.replace_ranked_day(spark, second, target, metric, OTHER)
        assert spark.table(target).schema['analytics_date'].metadata == {'ranked_projection': 'multi-date-v1'}
        for name, day in [(first, DAY), (second, OTHER)]:
            assert spark.table(name).schema['analytics_date'].metadata['ranked_report_date'] == day.isoformat()
        results = ranked.replace_ranked_days(spark, [(first, DAY), (second, OTHER)], target, metric)
        assert all(result['skipped'] for result in results.values())
        assert spark.table(target).schema['analytics_date'].metadata == {'ranked_projection': 'multi-date-v1'}
        assert {row.analytics_date for row in spark.table(target).collect()} == ({OTHER} if empty_first else {DAY, OTHER})
    finally:
        spark.sql('DROP TABLE IF EXISTS ' + second)


def test_signed_engagements_survive_stage_publication_and_replay(spark, tables):
    source, target = tables
    url = "https://example.test/signed"
    for value in ("-2", 0):
        values = frame("engagements", [(url, DAY, value)])
        ranked.write_ranked_stage(spark, source, values, "engagements", DAY)
        ranked.replace_ranked_day(spark, source, target, "engagements", DAY)
        assert spark.table(target).select("engagements").first()[0] == int(value)
    with pytest.raises(ValueError):
        ranked.ranked_post_frame(spark, frame("impressions", [(url, DAY, -1)]), "impressions", DAY)
