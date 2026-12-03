"""Durable admission for one coordinated writer job; never expires a failed run.

The dedicated Delta control row is initialized/reconciled by an operator. This
module cannot bootstrap, steal, or clear an unfinished run. Catalog/table custody
and exclusion of direct notebook/repair writers are native acceptance conditions.
"""
import re


def _guard_identity(table, job_id, run_id):
    if not isinstance(table, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*){0,2}', table):
        raise ValueError('Invalid pipeline control table identifier')
    for value in (job_id, run_id):
        if not isinstance(value, str) or not re.fullmatch(r'[1-9][0-9]*', value):
            raise ValueError('Pipeline custody requires explicit numeric job and run IDs')


def _guard_row(spark, table, job_id):
    from pyspark.sql.types import LongType, StringType, TimestampType

    if not spark.catalog.tableExists(table):
        raise RuntimeError('Pipeline control table is absent; operator initialization is required')
    frame = spark.table(table)
    expected = {'job_id': StringType, 'run_id': StringType, 'state': StringType,
                'revision': LongType, 'changed_at': TimestampType, 'recovery_note': StringType}
    if len(frame.schema) != len(expected) or set(frame.columns) != set(expected):
        raise RuntimeError('Pipeline control schema requires reconciliation')
    if any(not isinstance(field.dataType, expected[field.name]) for field in frame.schema):
        raise RuntimeError('Pipeline control schema requires reconciliation')
    rows = frame.limit(2).collect()
    if len(rows) != 1:
        raise RuntimeError('Pipeline control must contain exactly one custody row')
    row = rows[0].asDict()
    if row['job_id'] != job_id:
        raise RuntimeError('Pipeline control belongs to a different job')
    if row['state'] not in ('READY', 'RUNNING', 'COMPLETE') or row['changed_at'] is None:
        raise RuntimeError('Pipeline control state requires reconciliation')
    if row['revision'] is None or not 0 <= row['revision'] < 2**63 - 1:
        raise RuntimeError('Pipeline control revision requires reconciliation')
    if row['run_id'] is not None and not re.fullmatch(r'[1-9][0-9]*', row['run_id']):
        raise RuntimeError('Pipeline control run ID requires reconciliation')
    if row['state'] != 'READY' and row['run_id'] is None:
        raise RuntimeError('Pipeline control owner is missing')
    if row['state'] == 'READY' and (not row['recovery_note'] or not row['recovery_note'].strip()):
        raise RuntimeError('Ready control state requires an initialization or recovery record')
    return row


def _guard_transition(spark, table, before, run_id, state):
    from delta.tables import DeltaTable
    from pyspark.sql.functions import col, current_timestamp, lit

    predicate = ((col('job_id') == lit(before['job_id'])) &
                 (col('revision') == lit(before['revision'])) &
                 (col('state') == lit(before['state'])) &
                 col('run_id').eqNullSafe(lit(before['run_id'])))
    # The old revision/state/owner must still match. A conflict or lost reply is
    # an error, never evidence that it is safe to dispatch downstream work.
    DeltaTable.forName(spark, table).update(predicate, {
        'run_id': lit(run_id), 'state': lit(state),
        'revision': lit(before['revision'] + 1), 'changed_at': current_timestamp(),
    })
    after = _guard_row(spark, table, before['job_id'])
    if (after['run_id'], after['state'], after['revision']) != (run_id, state, before['revision'] + 1):
        raise RuntimeError('Pipeline custody transition was not confirmed; reconcile before replay')


def claim_pipeline_run(spark, table, job_id, run_id):
    """Admit a fresh run only after initialization or an accepted prior completion."""
    _guard_identity(table, job_id, run_id)
    row = _guard_row(spark, table, job_id)
    if row['state'] == 'RUNNING':
        raise RuntimeError('Unfinished pipeline run requires operator reconciliation')
    if row['run_id'] == run_id:
        raise RuntimeError('Reusing a prior run ID requires operator reconciliation')
    _guard_transition(spark, table, row, run_id, 'RUNNING')


def complete_pipeline_run(spark, table, job_id, run_id):
    """Called only after every writer, gold refresh and dashboard task succeeds."""
    _guard_identity(table, job_id, run_id)
    row = _guard_row(spark, table, job_id)
    if row['state'] != 'RUNNING' or row['run_id'] != run_id:
        raise RuntimeError('Pipeline completion does not own the unfinished run')
    _guard_transition(spark, table, row, run_id, 'COMPLETE')
