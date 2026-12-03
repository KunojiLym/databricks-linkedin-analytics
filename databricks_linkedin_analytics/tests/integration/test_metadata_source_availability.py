"""Execute actual enrichment against Delta; unavailable sources must never publish."""
from datetime import datetime
import json
from pathlib import Path
import uuid
from unittest.mock import patch
import pytest
from delta.tables import DeltaTable
from test_post_snapshot_delta import spark

ROOT = Path(__file__).resolve().parents[2] / 'src/linkedin_analytics_jobs'
NOTEBOOK = ROOT / '2. silver transformation/silver post enrichment.ipynb'
HELPER = ROOT / 'utils/pipeline_posts.py'
CELLS = [''.join(c['source']) for c in json.loads(NOTEBOOK.read_text(encoding='utf-8'))['cells'] if c['cell_type'] == 'code']

@pytest.mark.parametrize('missing', ['posts', 'patches', 'details'])
@pytest.mark.parametrize('target_state', ['existing', 'new'])
def test_missing_source_refuses_without_publishing(spark, missing, target_state):
    prefix = 'metadata_sources_' + uuid.uuid4().hex
    names = {key: prefix + '_' + key for key in ('posts', 'patches', 'details', 'silver')}
    logs = []
    namespace = dict(spark=spark, BRONZE_CATALOG='spark_catalog', BRONZE_SCHEMA='default',
        BRONZE_DATASET='spark_catalog.default', BRONZE_POSTS_TABLE=names['posts'],
        BRONZE_POST_PATCH_TABLE=names['patches'], BRONZE_POSTS_PATCH_TABLE=names['patches'],
        BRONZE_POST_DETAILS_TABLE=names['details'], SILVER_CATALOG='spark_catalog',
        SILVER_SCHEMA='default', SILVER_DATASET='spark_catalog.default', SILVER_POSTS_TABLE=names['silver'],
        LOGS_DATASET='fixture_logs', LOGS_SILVER_TABLE='silver', INCREMENTAL=True,
        record_ingestion=lambda *args, **kwargs: logs.append((args, kwargs)))
    helper = next(c for c in CELLS if c.startswith('# Pipeline metadata comes'))
    assert helper.endswith(HELPER.read_text(encoding='utf-8'))
    write = next(c for c in CELLS if 'merged_post_dedup = resolve_pipeline_posts(' in c)
    native = DeltaTable.forName
    def local_name(session, name): return native(session, name.removeprefix('spark_catalog.'))
    try:
        spark.createDataFrame([('source', None, 'base-link', 'old title', 'older body')],
            'post_url string, post_publish_date date, link string, title string, content string').write.format('delta').saveAsTable(names['posts'])
        spark.createDataFrame([('source', 'reviewed-link', 'reviewed title', 'reviewed body')],
            'post_url string, true_url string, title string, content string').write.format('delta').saveAsTable(names['patches'])
        spark.createDataFrame([('source', datetime(2025, 10, 1))], 'post_url string, post_timestamp timestamp').write.format('delta').saveAsTable(names['details'])
        exec(compile(helper, str(NOTEBOOK), 'exec'), namespace)
        with patch.object(DeltaTable, 'forName', side_effect=local_name):
            if target_state == 'existing':
                exec(compile(write, str(NOTEBOOK), 'exec'), namespace)
                before = spark.table(names['silver']).collect()
                version = spark.sql('DESCRIBE HISTORY ' + names['silver']).select('version').first()[0]
                assert before[0].content == 'reviewed body'
            spark.sql('DROP TABLE ' + names[missing])
            log_count = len(logs)
            retained = {name: spark.sql('DESCRIBE HISTORY '+name).select('version').first()[0]
                for key, name in names.items() if key not in ('silver', missing) and spark.catalog.tableExists(name)}
            with pytest.raises(ValueError, match='Required pipeline metadata source is missing') as error:
                exec(compile(write, str(NOTEBOOK), 'exec'), namespace)
            assert names[missing] in str(error.value)
            assert len(logs) == log_count
            if target_state == 'existing':
                assert spark.table(names['silver']).collect() == before
                assert spark.sql('DESCRIBE HISTORY '+names['silver']).select('version').first()[0] == version
            else:
                assert not spark.catalog.tableExists(names['silver'])
            for name, version in retained.items():
                assert spark.sql('DESCRIBE HISTORY '+name).select('version').first()[0] == version
    finally:
        for name in names.values(): spark.sql('DROP TABLE IF EXISTS '+name)
