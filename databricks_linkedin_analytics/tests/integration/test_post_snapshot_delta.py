"""Real local Spark/Delta behavior with synthetic records; no Databricks login."""

from datetime import datetime, timezone
import importlib.util
from pathlib import Path
import uuid

from delta import configure_spark_with_delta_pip
from pyspark.sql import SparkSession
import pytest

path = Path(__file__).resolve().parents[2] / 'src/linkedin_analytics_jobs/utils/post_snapshot.py'
spec = importlib.util.spec_from_file_location('post_snapshot_delta_tested', path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


@pytest.fixture(scope='module')
def spark(tmp_path_factory):
    root = tmp_path_factory.mktemp('post-snapshot-delta')
    builder = (SparkSession.builder.master('local[1]').appName('post-snapshot-acceptance')
               .config('spark.ui.enabled', 'false').config('spark.sql.shuffle.partitions', '1')
               .config('spark.databricks.delta.snapshotPartitions', '1')
               .config('spark.driver.memory', '512m').config('spark.sql.session.timeZone', 'UTC')
               .config('spark.sql.warehouse.dir', str(root / 'warehouse'))
               .config('spark.sql.extensions', 'io.delta.sql.DeltaSparkSessionExtension')
               .config('spark.sql.catalog.spark_catalog', 'org.apache.spark.sql.delta.catalog.DeltaCatalog'))
    cached = list((Path.home() / '.ivy2/jars').glob('*.jar'))
    if any('delta-spark' in p.name for p in cached):
        builder = builder.config('spark.jars', ','.join(map(str, cached)))
    else:
        builder = configure_spark_with_delta_pip(builder)
    session = builder.getOrCreate()
    session.sparkContext.setLogLevel('ERROR')
    try:
        yield session
    finally:
        session.stop()


@pytest.fixture
def table(spark):
    name = 'post_snapshot_' + uuid.uuid4().hex
    try:
        yield name
    finally:
        spark.sql(f'DROP TABLE IF EXISTS {name}')


def record(raw=b'original', profile='Profile'):
    return {**module.post_snapshot_metadata(raw, profile), 'post_url': 'https://www.linkedin.com/posts/synthetic',
            'link': None, 'post_timestamp': None, 'analytics_date': None,
            'performance_metrics': '{"version":1,"rows":[]}', 'demographics_metrics': '{"version":1,"rows":[]}',
            'ingestion_timestamp': datetime(2025, 10, 1, tzinfo=timezone.utc),
            'source_file': '/synthetic/original.xlsx', 'source_file_timestamp': None}


def test_real_delta_preserves_nulls_first_commit_and_revised_snapshots(spark, table):
    first = record()
    module.write_post_snapshot(spark, table, first)
    replay = {**first, 'ingestion_timestamp': datetime(2026, 12, 3, tzinfo=timezone.utc),
              'source_file': '/synthetic/renamed.xlsx', 'link': 'unverified changed result'}
    module.write_post_snapshot(spark, table, replay)
    rows = spark.table(table).collect()
    assert len(rows) == 1
    assert rows[0].analytics_date is None and rows[0].post_timestamp is None
    assert rows[0].source_file == first['source_file'] and rows[0].link is None
    assert rows[0].ingestion_timestamp.year == 2025
    module.write_post_snapshot(spark, table, record(b'revised'))
    module.write_post_snapshot(spark, table, record(profile='Other'))
    assert spark.table(table).count() == 3
    assert spark.table(table).select('snapshot_id').distinct().count() == 3


def test_real_delta_retry_after_committed_write_loses_reply(spark, table, monkeypatch):
    from pyspark.sql.readwriter import DataFrameWriter

    original = DataFrameWriter.saveAsTable
    def commit_then_lose_reply(writer, *args, **kwargs):
        original(writer, *args, **kwargs)
        raise OSError('synthetic lost commit acknowledgement')
    first = record()
    with monkeypatch.context() as patch:
        patch.setattr(DataFrameWriter, 'saveAsTable', commit_then_lose_reply)
        with pytest.raises(OSError, match='lost commit'):
            module.write_post_snapshot(spark, table, first)
    assert spark.table(table).count() == 1
    module.write_post_snapshot(spark, table, {**first, 'source_file': '/synthetic/retry.xlsx'})
    rows = spark.table(table).collect()
    assert len(rows) == 1 and rows[0].source_file == first['source_file']


@pytest.mark.parametrize('state', ['legacy-schema', 'null-provenance', 'duplicate-key'])
def test_real_delta_refuses_unmigrated_or_duplicate_target_without_writes(spark, table, state):
    row = record()
    schema = module.POST_DETAILS_SCHEMA
    if state == 'legacy-schema':
        row = {k: v for k, v in row.items() if k not in ('snapshot_id', 'source_sha256', 'source_size_bytes', 'source_profile')}
        schema = ', '.join(f'{k} {module.POST_DETAILS_TYPES[k]}' for k in row)
    elif state == 'null-provenance':
        row['snapshot_id'] = None
    rows = [row, row] if state == 'duplicate-key' else [row]
    spark.createDataFrame(rows, schema=schema).write.format('delta').saveAsTable(table)
    with pytest.raises(ValueError): module.write_post_snapshot(spark, table, record(b'new'))
    assert spark.table(table).count() == len(rows)


def test_exclusive_batch_validates_once_and_standalone_writes_still_validate(spark, table, monkeypatch):
    checked = []
    original = module.require_post_snapshot_table
    def validate(session, target):
        checked.append(target)
        return original(session, target)
    monkeypatch.setattr(module, 'require_post_snapshot_table', validate)
    module.require_post_snapshot_table(spark, table)
    for raw in (b'first', b'second'):
        module.write_post_snapshot(spark, table, record(raw), validate_target=False)
    assert checked == [table]
    assert spark.table(table).count() == 2
    module.write_post_snapshot(spark, table, record(b'third'))
    assert checked == [table, table]
    assert spark.table(table).count() == 3
