"""Real Delta admission, uncertainty and metadata-patch behavior."""
from datetime import datetime
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import uuid

import pandas as pd
import pytest
from delta.tables import DeltaTable
from test_post_snapshot_delta import spark

ROOT = Path(__file__).resolve().parents[2] / 'src/linkedin_analytics_jobs'


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'utils' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


guard = load('pipeline_guard')
patch = load('post_patch')
POST_A = 'https://example.test/a'
POST_B = 'https://example.test/b'
LINK_A = 'https://example.test/canonical-a'
CONTROL_SCHEMA = 'job_id string, run_id string, state string, revision bigint, changed_at timestamp, recovery_note string'


@pytest.fixture
def control(spark):
    name = 'custody_' + uuid.uuid4().hex
    spark.createDataFrame([('101', None, 'READY', 0, datetime(2026, 12, 4), 'reviewed initialization')],
                          CONTROL_SCHEMA).write.format('delta').saveAsTable(name)
    try:
        yield name
    finally:
        spark.sql(f'DROP TABLE IF EXISTS {name}')


def test_failed_run_holds_every_later_request_until_completion(spark, control):
    guard.claim_pipeline_run(spark, control, '101', '201')
    for run_id in ('201', '202', '203'):
        with pytest.raises(RuntimeError, match='Unfinished'):
            guard.claim_pipeline_run(spark, control, '101', run_id)
    with pytest.raises(RuntimeError, match='does not own'):
        guard.complete_pipeline_run(spark, control, '101', '202')
    assert spark.table(control).first().revision == 1
    guard.complete_pipeline_run(spark, control, '101', '201')
    with pytest.raises(RuntimeError, match='Reusing'):
        guard.claim_pipeline_run(spark, control, '101', '201')
    guard.claim_pipeline_run(spark, control, '101', '202')
    row = spark.table(control).first()
    assert row.state == 'RUNNING' and row.run_id == '202' and row.revision == 3


def test_lost_claim_reply_does_not_dispatch_a_second_run(spark, control, monkeypatch):
    original = DeltaTable.update
    def lose_reply(self, *args, **kwargs):
        original(self, *args, **kwargs)
        raise OSError('claim acknowledgement lost')
    with monkeypatch.context() as context:
        context.setattr(DeltaTable, 'update', lose_reply)
        with pytest.raises(OSError, match='acknowledgement'):
            guard.claim_pipeline_run(spark, control, '101', '201')
    assert spark.table(control).first().state == 'RUNNING'
    with pytest.raises(RuntimeError, match='Unfinished'):
        guard.claim_pipeline_run(spark, control, '101', '202')


def test_stale_revision_cannot_steal_an_active_run(spark, control):
    stale = guard._guard_row(spark, control, '101')
    guard.claim_pipeline_run(spark, control, '101', '201')
    with pytest.raises(RuntimeError, match='not confirmed'):
        guard._guard_transition(spark, control, stale, '202', 'RUNNING')
    row = spark.table(control).first()
    assert row.run_id == '201' and row.revision == 1


@pytest.mark.parametrize('case', ['missing', 'empty', 'duplicate', 'wrong-owner', 'bad-state', 'bad-schema'])
def test_custody_refuses_uninitialized_or_corrupt_state_without_writes(spark, control, case):
    if case == 'missing':
        spark.sql(f'DROP TABLE {control}')
    elif case == 'empty':
        spark.sql(f'DELETE FROM {control}')
    elif case == 'duplicate':
        spark.createDataFrame([('101', None, 'READY', 0, datetime(2026,12,4), 'duplicate')], CONTROL_SCHEMA).write.format('delta').mode('append').saveAsTable(control)
    elif case == 'wrong-owner':
        spark.sql(f"UPDATE {control} SET job_id = '999'")
    elif case == 'bad-state':
        spark.sql(f"UPDATE {control} SET state = 'UNKNOWN'")
    else:
        spark.sql(f'ALTER TABLE {control} ADD COLUMNS (unexpected STRING)')
    before = spark.table(control).collect() if case != 'missing' else None
    with pytest.raises(RuntimeError):
        guard.claim_pipeline_run(spark, control, '101', '201')
    if before is None:
        assert not spark.catalog.tableExists(control)
    else:
        assert spark.table(control).collect() == before


@pytest.fixture
def metadata_tables(spark):
    schemas = {
        'BRONZE_POSTS_TABLE': load('pipeline_posts').METADATA_SCHEMA,
        'BRONZE_POST_PATCH_TABLE': 'post_url string, true_url string, title string, content string',
        'BRONZE_POST_DETAILS_TABLE': load('post_snapshot').POST_DETAILS_SCHEMA,
    }
    tables = {key: 'metadata_' + uuid.uuid4().hex for key in schemas}
    try:
        for key, table in tables.items():
            spark.createDataFrame([], schemas[key]).write.format('delta').saveAsTable(table)
        yield tables
    finally:
        for table in tables.values():
            spark.sql(f'DROP TABLE IF EXISTS {table}')


def test_actual_custody_notebook_requires_initialized_sources_on_every_claim(spark, control, metadata_tables, monkeypatch):
    # OSS Delta forName parses two-part names; native Unity Catalog resolution
    # remains a separate acceptance gate. Adapt only the known local catalog.
    original_for_name = DeltaTable.forName
    def local_for_name(session, name):
        return original_for_name(session, name.removeprefix("spark_catalog."))
    monkeypatch.setattr(DeltaTable, "forName", local_for_name)
    nb = json.loads((ROOT/'0. orchestration/pipeline custody.ipynb').read_text(encoding='utf-8'))
    cells = [''.join(c['source']) for c in nb['cells'] if c['cell_type'] == 'code']
    values = {key: 'select_all' for key in guard.DESTINATION_KEYS}
    values.update({'CONTROL_CATALOG':'spark_catalog', 'CONTROL_SCHEMA':'default', 'CONTROL_TABLE':control,
              'JOB_ID':'101', 'RUN_ID':'201', 'GUARD_ACTION':'claim', **metadata_tables})
    namespace = {'spark':spark, 'dbutils':SimpleNamespace(widgets=SimpleNamespace(get=values.__getitem__))}
    exec(compile(cells[0], 'custody-helper', 'exec'), namespace)
    # An existing table can still violate the downstream widget contract.
    # No admission or control-table version change is allowed in this case.
    invalid = 'exp_patch_' + uuid.uuid4().hex
    try:
        spark.createDataFrame([], spark.table(metadata_tables['BRONZE_POST_PATCH_TABLE']).schema
                              ).write.format('delta').saveAsTable(invalid)
        values['BRONZE_POST_PATCH_TABLE'] = invalid
        delta = DeltaTable.forName(spark, control)
        before = delta.history(1).first().version
        with pytest.raises(ValueError, match='Invalid destination identifier for BRONZE_POST_PATCH_TABLE'):
            exec(compile(cells[1], 'custody-dispatch', 'exec'), namespace)
        assert delta.history(1).first().version == before
        assert spark.table(control).first().state == 'READY'
    finally:
        spark.sql(f'DROP TABLE IF EXISTS {invalid}')
    values.update(metadata_tables)
    exec(compile(cells[1], 'custody-dispatch', 'exec'), namespace)
    assert spark.table(control).first().state == 'RUNNING'
    values['GUARD_ACTION']='clear'
    with pytest.raises(ValueError, match='Unsupported'):
        exec(compile(cells[1], 'custody-dispatch', 'exec'), namespace)
    assert spark.table(control).first().state == 'RUNNING'
    values['GUARD_ACTION']='complete'
    exec(compile(cells[1], 'custody-dispatch', 'exec'), namespace)
    completed = spark.table(control).first()
    assert completed.state == 'COMPLETE'

    # A source disappearing after successful initialization must stop the next
    # dispatch before the custody update or any legacy bronze bootstrap cell.
    values.update(GUARD_ACTION='claim', RUN_ID='202')
    for key, table in metadata_tables.items():
        schema = spark.table(table).schema
        spark.sql(f'DROP TABLE {table}')
        with pytest.raises(RuntimeError, match='Missing metadata source ' + key):
            exec(compile(cells[1], 'custody-dispatch', 'exec'), namespace)
        assert spark.table(control).first() == completed
        assert not spark.catalog.tableExists(table)
        spark.createDataFrame([], schema).write.format('delta').saveAsTable(table)


@pytest.fixture
def patch_table(spark):
    name = 'patch_' + uuid.uuid4().hex
    try:
        yield name
    finally:
        spark.sql(f'DROP TABLE IF EXISTS {name}')


def test_patch_missing_fields_preserve_known_metadata(spark, patch_table):
    frame = pd.DataFrame([[POST_A, LINK_A, 'Known title', 'Known text']], columns=patch.PATCH_COLUMNS)
    patch.write_post_patch(spark, patch_table, frame)
    update = pd.DataFrame([[POST_A, '  ', '\t', 'Revised text'], [POST_B, None, '\u00a0', None]], columns=patch.PATCH_COLUMNS)
    patch.write_post_patch(spark, patch_table, update)
    rows = {r.post_url:r for r in spark.table(patch_table).collect()}
    assert rows[POST_A].true_url == LINK_A and rows[POST_A].title == 'Known title'
    assert rows[POST_A].content == 'Revised text'
    assert rows[POST_B].title is None and rows[POST_B].content is None


def test_patch_normalizes_only_blank_optional_fields_on_matching_rows(spark, patch_table):
    spark.createDataFrame([(POST_A, '\t', ' Keep title ', ' \u00a0'), (POST_B, None, '  ', None)],
                          'post_url string, true_url string, title string, content string'
                          ).write.format('delta').saveAsTable(patch_table)
    frame = pd.DataFrame([[POST_A, None, None, None]], columns=patch.PATCH_COLUMNS)
    patch.write_post_patch(spark, patch_table, frame)
    rows = {r.post_url: r for r in spark.table(patch_table).collect()}
    assert tuple(rows[POST_A]) == (POST_A, None, ' Keep title ', None)
    assert rows[POST_B].title == '  '


@pytest.mark.parametrize('case', ['duplicate-source', 'invalid-source-type', 'duplicate-target', 'wrong-target-type',
                                  'padded-source', 'padded-target', 'padded-link', 'padded-target-link'])
def test_patch_refusal_precedes_write_marker(spark, patch_table, case):
    frame = pd.DataFrame([[POST_A, None, 'Title', 'Text']], columns=patch.PATCH_COLUMNS)
    if case == 'duplicate-source': frame = pd.concat([frame,frame],ignore_index=True)
    if case == 'invalid-source-type': frame.loc[0,'title']=42
    if case == 'padded-source': frame.loc[0,'post_url'] = POST_A + ' '
    if case == 'padded-link': frame.loc[0,'true_url'] = '\t' + LINK_A
    if case in ('padded-target', 'padded-target-link'):
        row = ('\u00a0' + POST_A, None, None, None) if case == 'padded-target' else (POST_A, LINK_A + ' ', None, None)
        spark.createDataFrame([row], 'post_url string, true_url string, title string, content string'
                              ).write.format('delta').saveAsTable(patch_table)
    if case == 'duplicate-target':
        spark.createDataFrame([(POST_A,None,None,None),(POST_A,None,None,None)],
                              'post_url string, true_url string, title string, content string').write.format('delta').saveAsTable(patch_table)
    if case == 'wrong-target-type':
        spark.createDataFrame([(POST_A,None,42,None)],
                              'post_url string, true_url string, title bigint, content string').write.format('delta').saveAsTable(patch_table)
    before = spark.table(patch_table).collect() if spark.catalog.tableExists(patch_table) else None
    marked=[]
    with pytest.raises(ValueError) as failure:
        patch.write_post_patch(spark, patch_table, frame, before_write=lambda:marked.append(True))
    assert isinstance(failure.value, patch.PatchInputError) == ('target' not in case)
    assert marked == []
    if before is None: assert not spark.catalog.tableExists(patch_table)
    else: assert spark.table(patch_table).collect()==before


@pytest.mark.parametrize('failure', ['lost-write-reply','false-processed-move','lost-processed-reply'])
def test_actual_patch_notebook_propagates_uncertain_writes(spark, patch_table, tmp_path, monkeypatch, failure):
    from pyspark.sql.readwriter import DataFrameWriter
    path=tmp_path/'patch.xlsx'
    pd.DataFrame([[POST_A,None,'Title','Text']],columns=patch.PATCH_COLUMNS).to_excel(path,index=False)
    nb=json.loads((ROOT/'1. bronze ingestion/bronze post patch ingest.ipynb').read_text(encoding='utf-8'))
    source=next(''.join(c['source']) for c in nb['cells'] if '# Patch file routing' in ''.join(c.get('source',[])))
    moves=[]
    import builtins
    original_open = builtins.open

    def volume_open(source_path, *args, **kwargs):
        if source_path == '/Volumes/landing/candidate/patch/pending/posts/patch.xlsx':
            source_path = path
        return original_open(source_path, *args, **kwargs)

    def move(source,destination):
        moves.append((source,destination))
        if failure=='lost-processed-reply':raise OSError('move reply lost')
        return False
    original=DataFrameWriter.saveAsTable
    def lose_write_reply(writer,*args,**kwargs):
        original(writer,*args,**kwargs)
        raise OSError('write reply lost')
    namespace={'spark':spark,'dbutils':SimpleNamespace(fs=SimpleNamespace(
        ls=lambda _: [SimpleNamespace(path='/synthetic/patch.xlsx')],mv=move)),
        'LANDING_CATALOG':'landing','LANDING_SCHEMA':'candidate','LANDING_PATCH_VOLUME':'patch',
        'PENDING_FOLDER':'pending','PROCESSED_FOLDER':'processed','ERRORS_FOLDER':'errors',
        'POST_PATCH_SUBFOLDER':'posts','BRONZE_CATALOG':'spark_catalog','BRONZE_SCHEMA':'default',
        'BRONZE_POST_PATCH_TABLE':patch_table}
    with monkeypatch.context() as context:
        context.setattr(builtins, 'open', volume_open)
        if failure=='lost-write-reply':context.setattr(DataFrameWriter,'saveAsTable',lose_write_reply)
        with pytest.raises(RuntimeError, match='uncertain'):
            exec(compile(source,'patch-routing','exec'),namespace)
    assert spark.table(patch_table).count()==1
    assert not any('/errors/' in destination for _,destination in moves)
    assert len(moves)==(0 if failure=='lost-write-reply' else 1)


def test_patch_excel_literals_round_trip_to_delta(spark, patch_table, tmp_path):
    cells = json.loads((ROOT/'1. bronze ingestion/bronze post patch ingest.ipynb').read_bytes())['cells']
    reader = (ROOT/'utils/post_patch.py').read_text(encoding='utf-8')
    assert any(reader in ''.join(c['source']) for c in cells)
    path = tmp_path / 'patch.xlsx'
    rows = [(POST_A, LINK_A, 'NA', 'None'), (POST_B, None, 'NULL', 'N/A'), ('https://example.test/c', None, None, ' ')]
    pd.DataFrame(rows, columns=patch.PATCH_COLUMNS).to_excel(path, index=False)
    patch.write_post_patch(spark, patch_table, patch.read_patch_sheet(path))
    # The same text in a URL must neither create a post nor overwrite its known link.
    for source, link in [('N/A', None), (POST_A, 'None')]:
        pd.DataFrame([(source, link, 'Revised', None)], columns=patch.PATCH_COLUMNS).to_excel(path, index=False)
        frame = patch.read_patch_sheet(path)
        with pytest.raises(patch.PatchInputError):
            patch.write_post_patch(spark, patch_table, frame, before_write=lambda: pytest.fail('Unexpected patch write'))
    assert [(r.true_url, r.title, r.content) for r in spark.table(patch_table).orderBy('post_url').collect()] == [
        (LINK_A, 'NA', 'None'), (None, 'NULL', 'N/A'), (None, None, None)]
