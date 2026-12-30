"""Exercise the actual daily/historical write blocks against local Delta."""
import ast
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import uuid

import pandas as pd
import pytest
from delta.tables import DeltaTable
from test_post_snapshot_delta import spark

ROOT = Path(__file__).resolve().parents[2]
UTIL = ROOT / 'src/linkedin_analytics_jobs/utils/daily_write.py'
NOTEBOOKS = ROOT / 'src/linkedin_analytics_jobs/1. bronze ingestion'


def input_frame(kind, revised=False):
    values = {'date': pd.to_datetime(['2025-10-01', '2025-10-02'])}
    if kind == 'totals':
        values.update(impressions=pd.Series([None, 0] if revised else [10, 20], dtype=object),
                      engagements=pd.Series([0, None] if revised else [2, 3], dtype=object))
    else:
        values['new_followers'] = pd.Series([None, 0] if revised else [2, 3], dtype=object)
    values.update(ingestion_timestamp=datetime(2026, 12, 4, tzinfo=timezone.utc),
                  source_file='revision.xlsx' if revised else 'original.xlsx',
                  source_file_timestamp=datetime(2026, 12, 3, tzinfo=timezone.utc))
    return pd.DataFrame(values)


def notebook_namespace(name, spark, table, kind, frame):
    nb = json.loads((NOTEBOOKS / name).read_text(encoding='utf-8'))
    cells = [''.join(c['source']) for c in nb['cells'] if c['cell_type'] == 'code']
    ns = dict(spark=spark, DeltaTable=DeltaTable, **{kind+'_df': frame, 'bronze_'+kind+'_table': table})
    for cell in cells:
        if cell.startswith('# Embedded daily count writer'):
            assert cell.endswith(UTIL.read_text(encoding='utf-8'))
            exec(compile(cell, str(UTIL), 'exec'), ns)
    ingest = next(c for c in cells if 'def mark_commit_attempted' in c)
    tree = ast.parse(ingest)
    marker = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'mark_commit_attempted')
    exec(compile(ast.Module(body=[marker], type_ignores=[]), name, 'exec'), ns)
    block = next(n for n in ast.walk(tree) if isinstance(n, ast.If)
                 and ast.unparse(n.test) == 'not '+kind+'_df.empty')
    return ns, compile(ast.Module(body=[block], type_ignores=[]), name, 'exec')


@pytest.mark.parametrize('name', ['bronze daily ingest.ipynb', 'bronze historical ingest.ipynb'])
@pytest.mark.parametrize('kind', ['totals', 'followers'])
def test_actual_notebook_partial_export_preserves_known_counts(spark, name, kind):
    table = 'daily_writer_' + uuid.uuid4().hex
    try:
        first = input_frame(kind)
        ns, block = notebook_namespace(name, spark, table, kind, first)
        exec(block, ns)
        ns[kind+'_df'] = input_frame(kind, revised=True)
        exec(block, ns)
        exec(block, ns)
        rows = spark.table(table).orderBy('date').collect()
        if kind == 'totals':
            assert [(r.impressions, r.engagements) for r in rows] == [(10, 0), (0, 3)]
        else:
            assert [r.new_followers for r in rows] == [2, 0]
    finally:
        spark.sql('DROP TABLE IF EXISTS '+table)


@pytest.mark.parametrize('problem', ['double-count', 'duplicate-date', 'missing-date', 'non-daily-date', 'negative-impressions'])
def test_existing_ambiguous_target_refuses_without_mutation(spark, problem):
    spec = importlib.util.spec_from_file_location('daily_write_delta_tested', UTIL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    table = 'daily_invalid_' + uuid.uuid4().hex
    try:
        original = input_frame('totals')
        source = module.daily_count_frame(spark, original, 'totals')
        revision = input_frame('totals', True)
        if problem == 'double-count': source = source.withColumn('impressions', source.impressions.cast('double'))
        elif problem == 'negative-impressions':
            # A partial revision would retain the invalid stored counts through coalesce.
            source = source.withColumn('impressions', -source.impressions)
            revision['impressions'] = None
            revision.loc[0, 'engagements'] = -1
        elif problem == 'duplicate-date': source = source.unionByName(source)
        elif problem == 'missing-date': source = source.selectExpr('CAST(NULL AS DATE) AS date', *[c for c in source.columns if c != 'date'])
        elif problem == 'non-daily-date': source = source.selectExpr("CAST('2025-10-01 12:00:00' AS TIMESTAMP) AS date", *[c for c in source.columns if c != 'date'])
        source.write.format('delta').saveAsTable(table)
        before = spark.table(table).collect()
        dispatch = []
        expected = 'negative impressions' if problem == 'negative-impressions' else None
        with pytest.raises(ValueError, match=expected):
            module.write_daily_counts(spark, table, revision, 'totals', before_write=lambda: dispatch.append(True))
        assert not dispatch
        assert spark.table(table).collect() == before
    finally:
        spark.sql('DROP TABLE IF EXISTS '+table)


def test_all_unknown_replay_preserves_provenance_and_new_day_stays_unknown(spark):
    spec = importlib.util.spec_from_file_location('daily_write_unknown_tested', UTIL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    table = 'daily_unknown_' + uuid.uuid4().hex
    try:
        original = input_frame('totals')
        module.write_daily_counts(spark, table, original, 'totals')
        revised = input_frame('totals', True)
        revised['impressions'] = None
        revised['engagements'] = None
        revised.loc[1, 'date'] = pd.Timestamp('2025-10-03')
        module.write_daily_counts(spark, table, revised, 'totals')
        rows = spark.table(table).orderBy('date').collect()
        assert len(rows) == 3
        assert rows[0].impressions == 10 and rows[0].source_file == 'original.xlsx'
        assert rows[-1].impressions is None and rows[-1].engagements is None
        assert rows[-1].source_file == 'revision.xlsx'
    finally:
        spark.sql('DROP TABLE IF EXISTS '+table)


def test_existing_midnight_timestamp_keys_remain_compatible(spark):
    spec = importlib.util.spec_from_file_location('daily_write_timestamp_tested', UTIL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    table = 'daily_timestamp_' + uuid.uuid4().hex
    try:
        original = module.daily_count_frame(spark, input_frame('totals'), 'totals')
        original = original.withColumn('date', original.date.cast('timestamp'))
        original.write.format('delta').saveAsTable(table)
        revised = input_frame('totals', True)
        revised['impressions'] = pd.Series([None, 5], dtype=object)
        module.write_daily_counts(spark, table, revised, 'totals')
        rows = spark.table(table).orderBy('date').collect()
        assert [(r.impressions, r.engagements) for r in rows] == [(10, 0), (5, 3)]
        assert spark.table(table).schema['date'].dataType.simpleString() == 'timestamp'
        spark.conf.set('spark.sql.session.timeZone', 'Asia/Singapore')
        try:
            with pytest.raises(ValueError, match='UTC Spark session'):
                module.write_daily_counts(spark, table, revised, 'totals')
        finally:
            spark.conf.set('spark.sql.session.timeZone', 'UTC')
        assert spark.table(table).orderBy('date').collect() == rows
    finally:
        spark.sql('DROP TABLE IF EXISTS '+table)


def test_commit_marker_runs_only_after_validation(spark):
    spec = importlib.util.spec_from_file_location('daily_write_dispatch_tested', UTIL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    table = 'daily_dispatch_' + uuid.uuid4().hex
    dispatch = []
    try:
        invalid = input_frame('totals')
        invalid['impressions'] = 'not a count'
        with pytest.raises(ValueError):
            module.write_daily_counts(spark, table, invalid, 'totals', before_write=lambda:dispatch.append('create'))
        assert dispatch == [] and not spark.catalog.tableExists(table)
        module.write_daily_counts(spark, table, input_frame('totals'), 'totals', before_write=lambda:dispatch.append('create'))
        assert dispatch == ['create']
        before = spark.table(table).orderBy('date').collect()
        with pytest.raises(ValueError):
            module.write_daily_counts(spark, table, invalid, 'totals', before_write=lambda:dispatch.append('merge'))
        assert dispatch == ['create']
        assert spark.table(table).orderBy('date').collect() == before
        module.write_daily_counts(spark, table, input_frame('totals', True), 'totals', before_write=lambda:dispatch.append('merge'))
        assert dispatch == ['create','merge']
    finally:
        spark.sql('DROP TABLE IF EXISTS '+table)
