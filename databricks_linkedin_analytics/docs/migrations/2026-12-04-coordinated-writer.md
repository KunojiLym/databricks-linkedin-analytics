# Coordinated writer and durable failure hold

Status: prepared and locally tested; no live job or table change.

## Why this changes the execution contract

The prior file-arrival jobs each wrote shared bronze tables before requesting a
separate transformation job. A queue on each job did not serialize those writes.
A failed job could also be followed by another request without reconciling partial
table writes or file moves. Patch ingestion swallowed those failures and could
report success after moving uncertain input into errors.

[Jobs](../../resources/jobs.yml) now send every arrival to the same coordinator,
which scans historical, daily, post and patch pending folders sequentially before
allowing silver, gold and dashboard tasks. The resource key linkedin_transformation
is retained to preserve its bundle identity; its display name and scope change.
Each job explicitly allows one run and enables queueing. All task retries and
serverless auto-optimization are disabled. No claim is made that a queue delivers
every file exactly once or bounds its waiting time.

A read-only profile check runs before the claim. A blank, unsupported or
unchanged example profile stops the job without touching the control row.
Set the private profile to the name used in the export filenames and start
a new run. The claim and completion tasks receive no profile name.

The [control row](../../src/linkedin_analytics_jobs/utils/pipeline_guard.py) moves
from READY or COMPLETE to RUNNING using its recorded job ID, run ID, state and
revision as a conditional update. Completion requires the same active owner.
Any uncertain claim result refuses dispatch; no timer releases a hold. A lost
completion reply can leave a durable COMPLETE marker, which is valid only because
completion is the final task after every dependency succeeds.

## Prepare an isolated native candidate

1. Inventory all jobs, direct notebooks, partial/repair runs, pipeline schedules,
   external writers and dev/prod deployments sharing the outputs. Pause triggers,
   stop/drain active work and preserve actual job settings, notebook revisions,
   original inputs, folder inventories, source/target schemas and Delta versions.
   Local file changes neither update deployed jobs nor establish this exclusion.
2. Deploy reviewed candidate resources with ingestion_pause_status = PAUSED. The
   new defaults do not authorize enabling triggers. Keep candidate inputs/outputs
   separate from live data; create and verify every pending/processed/errors folder
   and intentionally initialized source table. Missing sources must not be replaced
   with empty tables merely to get a run to pass. Every claim checks the
   [three bronze metadata inputs](2026-12-04-metadata-source-availability.md)
   before changing the control row or dispatching any writer. Restore missing
   sources before retrying. A preflight refusal alone requires no control reset.
3. Bind one dedicated Delta control table in the bronze schema to the actual
   coordinator job ID. It must have exactly these columns and one row:

| Column | Type | Initial value |
| --- | --- | --- |
| job_id | STRING | Actual coordinator job ID, as decimal text |
| run_id | STRING | NULL |
| state | STRING | READY |
| revision | BIGINT | 0 |
| changed_at | TIMESTAMP | Current initialization time |
| recovery_note | STRING | Nonempty reviewed initialization/evidence reference |

   Create a new table explicitly; do not overwrite, recreate or initialize an
   existing control table automatically. A missing/empty/duplicate row refuses
   admission. Restrict table DDL/ownership and recovery edits to the operator;
   retain control history and recovery evidence independently before retention
   or VACUUM can remove it. Prevent unreviewed job-parameter overrides, task edits,
   direct notebook/pipeline execution and partial runs from bypassing the graph.
   Separate control tables must never grant independent ownership of shared outputs.
4. Validate all configured destinations, schemas and key uniqueness. Required
   widgets in active notebooks now refuse missing/invalid values rather than using
   default destinations. Metadata patch targets require exactly post_url, true_url,
   title and content as strings with distinct nonempty source URLs. Reject
   whitespace within or around URLs in both the workbook and target before
   merging. An empty or whitespace-only optional cell counts as missing and
   preserves a known target value. On matched rows, an existing whitespace-only
   optional field is treated as unknown. Nonblank title and body text retain
   their spacing. Reconcile legacy inferred float/extra-column patch tables into a
   reviewed candidate using original XLSX evidence.
5. Exercise simultaneous requests from all four dispatchers and verify exactly
   one coordinator run writes at a time. Check queued/failing/canceled/expired
   requests and rescan behavior. Confirm actual dynamic job/run IDs, native Delta
   catalog resolution, task retry settings, disabled auto-optimization, permissions
   and notification recipients. The supplied tests do not replace these checks.
6. Inject interruption after claim, each output commit and file move, and before
   completion. Every later fresh request must refuse while the original RUNNING
   row remains. Compare source bytes and every output version; an empty pending
   folder or green task alone is not a recovery proof. Test failure notification
   delivery and a reviewed recovery before enabling the real dispatcher triggers.

## Recover a held run

Pause dispatchers and verify all old tasks, queued work, direct writers and repairs
are stopped before editing custody. Capture the exact row, revision, Delta history,
job/task output, input bytes, source versions and both sides of each file move.
Determine which effects committed and reconcile all destinations and files using
those records. This helper does not implement rollback or whole-file recovery.

Choose a reviewed repair of the original run or a fresh replay after reconciliation.
Do not use an automatic repair that skips admission while another run can start.
For fresh replay, the operator may conditionally change the observed RUNNING row
to READY only when job ID, run ID, revision and state still match the captured row.
Increment revision, update changed_at, retain the old run_id and record a nonempty
recovery_note linking the decision/evidence. Confirm exactly that one transition
committed. The old run ID cannot be reused for a new claim. No clear/force/expiry
action is exposed by the runtime notebook.

READY means the operator accepted a replay boundary; changing the flag does not
repair any data. If the transition or file/table state is uncertain, remain held.
A fresh run must acquire custody before ingestion, and complete only after the
whole graph succeeds. Retain the recovery evidence beyond Delta log retention.

Rollback restores preserved code, job settings and compatible data/control state
together while all entry points remain paused. Do not restore the old concurrent
writers and unpause them as a shortcut.

## Local evidence and limits

Actual local Delta cases cover held-run rejection, lost claim acknowledgement,
stale revision refusal, wrong owner/schema/state, notebook action dispatch, typed
patches and uncertain writes/moves. Topology tests inspect the exported DAG, check literal widget and SQL-marker
bindings, and execute active configuration failure blocks. The post-ingest patch
table name is explicitly supplied and validated before its SQL cell executes. The notebook dispatch test adapts
only the known spark_catalog prefix because OSS Delta forName accepts two-part
names; Unity Catalog resolution remains a native acceptance gate.

This provides managed-job serialization and a persistent failure boundary. It does
not prove source acquisition atomicity, complete input coverage, causal/source
ordering, cross-table/file atomicity, direct-writer exclusion or deployed recovery.
See the [daily-count](2026-12-04-daily-count-writer.md),
[ranked-projection](2026-12-04-ranked-post-projections.md),
[source-availability](2026-12-04-metadata-source-availability.md) and
[dashboard](2026-12-04-dashboard-grain.md) migration gates as well.
