"""Real local Spark/Delta behavior with synthetic records; no Databricks login."""

import ast
from datetime import date, datetime, timezone
import importlib.util
from importlib.metadata import version
import json
from pathlib import Path
import uuid
from zipfile import BadZipFile, ZipFile

from delta import configure_spark_with_delta_pip
from delta.tables import DeltaTable
from pyspark.sql import SparkSession
import pytest

path = Path(__file__).resolve().parents[2] / 'src/linkedin_analytics_jobs/utils/post_snapshot.py'
spec = importlib.util.spec_from_file_location('post_snapshot_delta_tested', path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def _cached_delta_jars(directory):
    """Use the complete runtime for the installed Delta version or let Ivy resolve it."""
    delta = version('delta-spark')
    # Spark 3.5 uses Scala 2.12. Ivy prefixes filenames with the group ID,
    # while a local copy from Maven may have the plain artifact filename.
    runtime = (
        ('io.delta', 'delta-spark_2.12', 'delta-spark', delta),
        ('io.delta', 'delta-storage', 'delta-storage', delta),
        ('org.antlr', 'antlr4-runtime', 'ANTLR 4 Runtime', '4.9.3'),
    )
    jars = []
    for group, artifact, title, expected in runtime:
        name = f'{artifact}-{expected}.jar'
        path = directory / f'{group}_{name}'
        if not path.is_file():
            path = directory / name
        try:
            with ZipFile(path) as jar:
                manifest = jar.read('META-INF/MANIFEST.MF').splitlines()
        except (OSError, BadZipFile, KeyError):
            return []
        if (f'Implementation-Title: {title}'.encode() not in manifest or
                f'Implementation-Version: {expected}'.encode() not in manifest):
            return []
        jars.append(path)
    return jars


@pytest.fixture(scope='module')
def spark(tmp_path_factory):
    root = tmp_path_factory.mktemp('post-snapshot-delta')
    # The full suite retains Delta snapshots across many synthetic tables.
    # 512 MiB exhausted the JVM heap in CI; use Spark's standard 1 GiB budget.
    builder = (SparkSession.builder.master('local[1]').appName('post-snapshot-acceptance')
               .config('spark.ui.enabled', 'false').config('spark.sql.shuffle.partitions', '1')
               .config('spark.databricks.delta.snapshotPartitions', '1')
               .config('spark.driver.memory', '1g').config('spark.sql.session.timeZone', 'UTC')
               .config('spark.sql.warehouse.dir', str(root / 'warehouse'))
               .config('spark.sql.extensions', 'io.delta.sql.DeltaSparkSessionExtension')
               .config('spark.sql.catalog.spark_catalog', 'org.apache.spark.sql.delta.catalog.DeltaCatalog'))
    cached = _cached_delta_jars(Path.home() / '.ivy2/jars')
    if cached:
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


def test_delta_cache_requires_matching_runtime_and_ignores_other_jars(tmp_path):
    def write_jar(name, title, release):
        path = tmp_path / name
        with ZipFile(path, 'w') as jar:
            jar.writestr('META-INF/MANIFEST.MF', f'Implementation-Title: {title}\r\nImplementation-Version: {release}\r\n')
        return path

    delta = version('delta-spark')
    assert not _cached_delta_jars(tmp_path)
    spark_jar = write_jar(f'io.delta_delta-spark_2.12-{delta}.jar', 'delta-spark', delta)
    antlr = write_jar('org.antlr_antlr4-runtime-4.9.3.jar', 'ANTLR 4 Runtime', '4.9.3')
    write_jar('io.delta_delta-storage-0.1.jar', 'delta-storage', '0.1')
    assert not _cached_delta_jars(tmp_path)
    storage = write_jar(f'io.delta_delta-storage-{delta}.jar', 'delta-storage', '0.1')
    assert not _cached_delta_jars(tmp_path)  # Right filename, wrong manifest.
    write_jar(storage.name, 'delta-storage', delta)
    assert _cached_delta_jars(tmp_path) == [spark_jar, storage, antlr]
    storage.write_bytes(b'incomplete archive')
    assert not _cached_delta_jars(tmp_path)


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


metadata_path = path.with_name('pipeline_posts.py')
metadata_spec = importlib.util.spec_from_file_location('pipeline_posts_tested', metadata_path)
metadata = importlib.util.module_from_spec(metadata_spec)
metadata_spec.loader.exec_module(metadata)


@pytest.fixture
def metadata_tables(spark):
    names = ['post_metadata_' + uuid.uuid4().hex for _ in range(2)]
    try:
        yield names
    finally:
        for name in names:
            spark.sql(f'DROP TABLE IF EXISTS {name}')


def test_pipeline_metadata_reuses_values_preserves_patch_only_and_unknown(spark, metadata_tables):
    posts, patches = metadata_tables
    existing = [('one', '2025-10-01', 'original-link', 'original-title', 'original-body'),
                ('one', '2025-10-01', 'original-link', 'original-title', 'original-body'),
                ('unknown', None, None, None, None)]
    spark.createDataFrame(existing, 'post_url string, post_publish_date string, link string, title string, content string').write.format('delta').saveAsTable(posts)
    spark.createDataFrame([('one', 'patched-link', '', None), ('patch-only', None, 'title only', None)],
                          'post_url string, true_url string, title string, content string').write.format('delta').saveAsTable(patches)
    rows = {r.post_url: r for r in metadata.resolve_pipeline_posts(spark, posts, patches).collect()}
    assert set(rows) == {'one', 'unknown', 'patch-only'}
    assert rows['one'].link == 'patched-link' and rows['one'].title == 'original-title'
    assert rows['one'].content == 'original-body' and rows['one'].post_publish_date.isoformat() == '2025-10-01'
    assert rows['unknown'].link is None and rows['unknown'].content is None
    assert rows['patch-only'].title == 'title only' and rows['patch-only'].content is None


@pytest.mark.parametrize('problem', ['conflicting-title', 'missing-key', 'wrong-type'])
def test_pipeline_metadata_refuses_unreviewed_conflicts(spark, metadata_tables, problem):
    posts, patches = metadata_tables
    spark.createDataFrame([], metadata.METADATA_SCHEMA).write.format('delta').saveAsTable(posts)
    if problem == 'conflicting-title':
        values, schema = [('one', 'A'), ('one', 'B')], 'post_url string, title string'
    elif problem == 'missing-key':
        values, schema = [(None, 'A')], 'post_url string, title string'
    else:
        values, schema = [('one', 42)], 'post_url string, title int'
    spark.createDataFrame(values, schema).write.format('delta').saveAsTable(patches)
    with pytest.raises(ValueError):
        metadata.resolve_pipeline_posts(spark, posts, patches)


def test_post_seed_replay_preserves_pipeline_metadata_and_refuses_date_revision(spark, metadata_tables):
    posts, patches = metadata_tables
    # This synthetic midnight belongs to the Spark session's UTC calendar day.
    existing = [('one', datetime(2025, 10, 1, tzinfo=timezone.utc), 'raw HTML', 'known-link', 'known-title', 'known-body')]
    spark.createDataFrame(existing, 'post_url string, post_publish_date timestamp, html_content string, link string, title string, content string').write.format('delta').saveAsTable(posts)
    incoming = spark.createDataFrame([('one', '10/1/2025'), ('new', '2025-10-02'), ('new', '2025-10-02')],
                                     'post_url string, post_publish_date string')
    assert metadata.seed_pipeline_posts(spark, posts, incoming) == 1
    assert metadata.seed_pipeline_posts(spark, posts, incoming) == 0
    rows = {r.post_url: r for r in spark.table(posts).collect()}
    assert len(rows) == 2 and rows['one'].content == 'known-body' and rows['one'].html_content == 'raw HTML'
    assert rows['new'].content is None and rows['new'].link is None
    revised = spark.createDataFrame([('one', '2025-10-02')], 'post_url string, post_publish_date string')
    with pytest.raises(ValueError, match='Changed publication date'):
        metadata.seed_pipeline_posts(spark, posts, revised)
    assert spark.table(posts).count() == 2


def test_post_seed_keeps_an_initially_unknown_publication_date(spark, table):
    url = 'https://example.org/post/1'

    def observe(published):
        rows = spark.createDataFrame([(url, published)], 'post_url string, post_publish_date date')
        return metadata.seed_pipeline_posts(spark, table, rows)

    assert observe(None) == 1
    # Each subsequent report is compared with the original null date.
    assert observe(date(2026, 10, 12)) == 0
    assert observe(date(2026, 10, 11)) == 0
    assert spark.table(table).select('post_url', 'post_publish_date').collect() == [(url, None)]


def test_post_seed_creates_explicit_nullable_types_and_refuses_ambiguous_dates(spark, metadata_tables):
    posts, patches = metadata_tables
    rows = spark.createDataFrame([('one', None)], 'post_url string, post_publish_date date')
    assert metadata.seed_pipeline_posts(spark, posts, rows) == 1
    found = spark.table(posts).first()
    assert found.post_publish_date is None and found.html_content is None and found.link is None
    assert {f.name: f.dataType.simpleString() for f in spark.table(posts).schema} == metadata.POSTS_TYPES
    ambiguous = spark.createDataFrame([('other', '2025-10-01'), ('other', '2025-10-02')],
                                      'post_url string, post_publish_date string')
    with pytest.raises(ValueError, match='Conflicting'):
        metadata.seed_pipeline_posts(spark, posts, ambiguous)
    assert spark.table(posts).count() == 1

import json
NOTEBOOK_PATHS = [path.parent.parent / '1. bronze ingestion/bronze post ingest.ipynb',
                  path.parent.parent / '2. silver transformation/silver post enrichment.ipynb']


@pytest.mark.parametrize('empty', [False, True])
def test_actual_notebook_reuses_pipeline_data_without_fetching(spark, metadata_tables, empty):
    posts, patches = metadata_tables
    impressions, silver = posts + '_impressions', posts + '_silver'
    namespace = dict(spark=spark, BRONZE_CATALOG='spark_catalog', BRONZE_SCHEMA='default',
                     BRONZE_DATASET='spark_catalog.default', BRONZE_DATASET_IMPRESSIONS='spark_catalog.default',
                     BRONZE_POSTS_TABLE=posts, BRONZE_POST_PATCH_TABLE=patches, BRONZE_POSTS_PATCH_TABLE=patches,
                     BRONZE_POST_DETAILS_TABLE=posts + '_details', BRONZE_IMPRESSIONS_TABLE=impressions,
                     SILVER_CATALOG='spark_catalog', SILVER_SCHEMA='default', SILVER_DATASET='spark_catalog.default',
                     SILVER_POSTS_TABLE=silver, LOGS_DATASET='metadata.logs', LOGS_BRONZE_TABLE='bronze',
                     LOGS_SILVER_TABLE='silver', INCREMENTAL=True, display=lambda frame: None,
                     record_ingestion=lambda *args, **kwargs: None)
    namespace['get_html_content'] = lambda *args: pytest.fail('Unexpected public-page fetch')
    try:
        if not empty:
            spark.createDataFrame([('one', datetime(2025, 10, 1), 'old-link', 'old-title', 'old-body')],
                                  'post_url string, post_publish_date timestamp, link string, title string, content string').write.format('delta').saveAsTable(posts)
            spark.createDataFrame([('one', 'new-link', None, None), ('patch-only', None, 'patch title', None)],
                                  'post_url string, true_url string, title string, content string').write.format('delta').saveAsTable(patches)
        else:
            spark.createDataFrame([], 'post_url string, true_url string, title string, content string').write.format('delta').saveAsTable(patches)
        values = [] if empty else [('one', datetime(2025, 10, 1), datetime(2025, 10, 2), 'file-one', datetime(2025, 10, 2)),
                                   ('new', datetime(2025, 10, 2), datetime(2025, 10, 3), 'file-new', datetime(2025, 10, 3))]
        spark.createDataFrame(values, 'post_url string, post_publish_date timestamp, ingestion_timestamp timestamp, source_file string, source_file_timestamp timestamp').write.format('delta').saveAsTable(impressions)
        spark.createDataFrame([], 'post_url string, post_timestamp timestamp').write.format('delta').saveAsTable(namespace['BRONZE_POST_DETAILS_TABLE'])
        # Daily ingestion now seeds this bounded workbook projection before archival.
        metadata.seed_pipeline_posts(spark, posts, spark.table(impressions))
        # Old stages may have incompatible schemas and must not be read by the post job.
        from unittest.mock import patch
        from delta.tables import DeltaTable
        native_for_name = DeltaTable.forName
        # OSS Delta's forName parser accepts two parts; UC accepts three. Only
        # remove this fixture's local catalog prefix, retaining real Delta I/O.
        def local_for_name(session, name):
            return native_for_name(session, name.removeprefix('spark_catalog.'))
        with patch.object(spark.catalog, 'listTables', side_effect=AssertionError('Unexpected retained-stage scan')), \
             patch.object(DeltaTable, 'forName', side_effect=local_for_name):
            for file in NOTEBOOK_PATHS:
                notebook = json.loads(file.read_text(encoding='utf-8'))
                cells = [''.join(c['source']) for c in notebook['cells'] if c['cell_type'] == 'code']
                assert not any('requests.get' in cell or 'BeautifulSoup' in cell for cell in cells)
                embedded = next(cell for cell in cells if cell.startswith('# Pipeline metadata comes'))
                assert embedded.endswith(metadata_path.read_text(encoding='utf-8'))
                exec(compile(embedded, str(file), 'exec'), namespace)
                for cell in cells:
                    if cell.startswith('# Seed') or ('resolve_pipeline_posts(' in cell and not cell.startswith('# Pipeline metadata comes')):
                        exec(compile(cell, str(file), 'exec'), namespace)
        rows = {row.post_url: row for row in spark.table(silver).collect()}
        assert set(rows) == (set() if empty else {'one', 'new', 'patch-only'})
        if not empty:
            # A later conflicting source timestamp must not replace accepted silver rows.
            detail_name = namespace['BRONZE_POST_DETAILS_TABLE']
            spark.createDataFrame([('one', datetime(2025, 10, 1)), ('one', datetime(2025, 10, 2))],
                                  'post_url string, post_timestamp timestamp').write.format('delta').mode('append').saveAsTable(detail_name)
            try:
                with patch.object(DeltaTable, 'forName', side_effect=local_for_name):
                    with pytest.raises(ValueError, match='Conflicting publication timestamps'):
                        exec(compile(cell, str(file), 'exec'), namespace)
                assert {row.post_url: row for row in spark.table(silver).collect()} == rows
            finally:
                spark.sql(f'DROP TABLE IF EXISTS {detail_name}')
            assert rows['one'].link == 'new-link' and rows['one'].content == 'old-body'
            assert rows['new'].title is None and rows['new'].content is None
            assert rows['patch-only'].post_url == 'patch-only' and rows['patch-only'].content is None
    finally:
        for name in (impressions, silver, namespace['BRONZE_POST_DETAILS_TABLE']):
            spark.sql(f'DROP TABLE IF EXISTS {name}')


def test_gold_post_ids_remain_distinct_with_missing_or_shared_metadata(spark):
    from datetime import date
    sql_path = path.parent.parent / '3. gold modelling/pipeline_gold_create/create_fct_daily_post_stats_table.sql'
    query = sql_path.read_text(encoding='utf-8').split(' AS', 1)[1]
    names = {key: 'gold_test_' + uuid.uuid4().hex for key in ('impressions', 'engagements', 'posts', 'totals')}
    try:
        urls = ['https://www.linkedin.com/feed/update/urn:li:activity:' + str(i) for i in range(1, 6)]
        spark.createDataFrame([(url, None if i == 0 else date(2025, 10, 1), i + 1, date(2025, 10, 2))
                               for i, url in enumerate(urls)],
                              'post_url string, post_publish_date date, impressions bigint, analytics_date date').createOrReplaceTempView(names['impressions'])
        spark.createDataFrame([], 'post_url string, post_publish_date date, engagements bigint, analytics_date date').createOrReplaceTempView(names['engagements'])
        spark.createDataFrame([(urls[0], None, None, None, None),
                               (urls[1], 'https://www.linkedin.com/feed/update/urn:li:activity:2', None, None, None),
                               (urls[2], 'https://www.linkedin.com/posts/profile_known-slug-activity-3', None, 'Known', 'Body'),
                               (urls[3], 'https://www.linkedin.com/posts/profile_known-slug-activity-3', None, 'Shared canonical', None)],
                              'post_url string, link string, post_publish_timestamp timestamp, title string, content string').createOrReplaceTempView(names['posts'])
        spark.createDataFrame([], 'date date, impressions bigint, engagements bigint').createOrReplaceTempView(names['totals'])
        for variable, key in [('SILVER_IMPRESSIONS_TABLE', 'impressions'), ('SILVER_ENGAGEMENTS_TABLE', 'engagements'),
                              ('SILVER_POSTS_TABLE', 'posts'), ('SILVER_TOTALS_TABLE', 'totals')]:
            query = query.replace('${SILVER_CATALOG}.${SILVER_SCHEMA}.${' + variable + '}', names[key])
        assert 'silver.linkedin.posts' not in query
        rows = spark.sql(query).collect()
        labels = [row.post_id for row in rows]
        assert len(rows) == 5 and len(set(labels)) == 5
        assert all(row.engagements is None for row in rows)
        assert all(label and label.strip() for label in labels)
        assert set(labels) == set(urls)
    finally:
        for name in names.values():
            spark.catalog.dropTempView(name)


def test_poc_replays_a_post_without_highlights_and_keeps_dated_windows(spark, table):
    notebook = path.parents[1] / '0. poc/linkedin_pipeline_poc.ipynb'
    batch = ''.join(json.loads(notebook.read_bytes())['cells'][23]['source'])
    # Exercise only the actual writer, without running the POC's HTML or file operations.
    writer = next(n for n in ast.parse(batch).body if isinstance(n, ast.FunctionDef) and n.name == 'upsert_post_details')
    ns = {'spark': spark, 'DeltaTable': DeltaTable}
    exec(compile(ast.Module(body=[writer], type_ignores=[]), str(notebook), 'exec'), ns)
    write = ns['upsert_post_details']
    stamp = datetime(2025, 9, 7, 15, 40, tzinfo=timezone.utc)
    record = dict(post_url='https://example.org/post/1', link='https://example.org/story',
                  post_timestamp=stamp, analytics_date=None, performace_metrics='{}',
                  demographics_metrics='{}', ingestion_timestamp=stamp,
                  source_file='first.xlsx', source_file_timestamp=stamp)
    write(table, record)
    write(table, dict(record, source_file='replay.xlsx'))
    end = date(2025, 9, 9)
    write(table, dict(record, analytics_date=end, source_file='dated.xlsx'))
    rows = spark.table(table).select('analytics_date', 'source_file').orderBy('analytics_date').collect()
    assert rows == [(None, 'replay.xlsx'), (end, 'dated.xlsx')]
