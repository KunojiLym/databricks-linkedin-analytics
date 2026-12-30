# Post source-snapshot migration

Date: 2026-12-03. Status: prepared and tested locally; no live migration.

## Change and impact

The [post ingest notebook](../../src/linkedin_analytics_jobs/1.%20bronze%20ingestion/bronze%20post%20ingest.ipynb)
now captures one workbook buffer (maximum 32 MiB) and parses that exact buffer.
Its [snapshot helper](../../src/linkedin_analytics_jobs/utils/post_snapshot.py)
adds `snapshot_id`, `source_sha256`, `source_size_bytes` and `source_profile` to the
configured post-details table (`bronze_post_metrics_table`). Existing column
types are explicit, including nullable dates and timestamps.

The versioned key combines a stable profile identity with the workbook SHA-256.
For filenames, use the spacing in the current export. To preserve existing v1
keys, the writer still removes spaces and inserts one before each subsequent
capital letter. For example, `Alex McDonald` and `AlexMcDonald` both produce
the stored `source_profile` value `Alex Mc Donald`. This historical spelling
is part of the key. Changing it would duplicate a previously loaded workbook
on replay. No existing rows need to be rewritten for this filename fix.

Under a single writer, identical bytes/profile retain the first committed row
across sequential retries, renamed files and later processing days. Different
bytes or profiles create separate rows, even for the same URL/report date.
This identifies a source payload, not a separate acquisition event: identical
downloads acquired twice still share a key. Retain acquisition provenance
separately. Re-saving an XLSX can change its bytes without changing its metrics.

`analytics_date` stays null for both supported layouts. Ingestion and filesystem
times do not supply a missing report-as-of date. Legacy Reactions/Comment
Highlights windows describe individual categories; all headings remain in the
versioned metric JSON, even when their ranges differ. They do not establish a
global date for cumulative metrics. The existing post-time timezone assumption
and stored pipeline metadata still need separate acceptance.

The 4 December correction removes the rejection of multiple Highlights headings
and the inferred legacy global date. Insert-only replay retains previously
committed rows, including dates inferred by an earlier version. Rebuild a reviewed
candidate from original workbooks using the steps below if those rows exist;
this patch does not silently rewrite them.

The merge inserts new keys only. It does not overwrite the first row's provenance,
metrics or enrichment on replay. An existing table with the old schema, missing
snapshot provenance or duplicate snapshot keys refuses before ingestion. Adding
four empty columns is not a migration. There is no automatic historical rewrite.

## Migration and backfill

1. Pause arrivals, let the [coordinated writer](../orchestration.md) finish
   and check for manual or repair runs before working on the post-details table.
   Earlier deployments could have separate full-ingestion and post-only writers.
   If either still exists, stop it too. Keep uploaded files immutable and preserve
   the raw workbooks plus acquisition records outside the working landing folders.
   Inventory pending, processed and error paths.
2. Preserve the current Delta table/version and its consumers. Configure a new,
   empty post-details table through `bronze_post_metrics_table`; keep the profile
   identity stable. Reprocess retained original workbooks into this candidate.
   If original bytes are unavailable, retain those legacy rows separately;
   do not fabricate a checksum or observation date from their parsed values.
3. Compare raw-file hashes/profile identities, unique key counts, nullable dates,
   metric JSON and first-commit provenance. Replay identical bytes under another
   filename/day and test a revised workbook with the same URL/date. Check all
   downstream consumers before selecting the candidate table. In particular,
   silver post enrichment must reconcile conflicting timestamps across snapshots
   rather than treating arbitrary row-number order as source authority.
4. Rehearse lost write replies, failed/partial file moves and restart on the
   actual Databricks workspace. Inspect both Delta and landing paths before
   retrying. Confirm one active writer across all jobs, then approve cutover.
   No bundle defaults, live tables or jobs were changed by this preparation.

Backfill scope is the retained original workbook set; duration depends on its
size and workspace capacity. No runtime estimate is asserted.

## Interrupted work and rollback

After a Delta write may have begun, a failed write/move raises and stops the job;
the exception handler does not move that source into the error folder. A source
change detected before or after writing also stops routing. A confirmed move
return value is required. Verify source and destination bytes before recovery:
`dbutils.fs.mv` is copy/delete, not an atomic transaction with Delta, and a lost
reply can leave the source, destination or both present.

The checksum checks are not a lock against concurrent file replacement, and
Delta MERGE is not a unique constraint against independent concurrent writers.
The local checks prove sequential behavior, not distributed exactly-once
processing, durable acquisition archiving or full crash recovery.

For rollback, stop writers, preserve the candidate and landing evidence, restore
the previous code/table configuration together, and reconcile file placement.
Do not run the old writer against the candidate schema or delete the candidate
as part of an automatic rollback. The old writer's replay defect remains known.

## Validation

Synthetic XLSX tests execute the actual notebook cells and cover changed inputs,
uncertain writes and failed/lost move replies. Local Spark 3.5.7 / Delta 3.3.2
tests exercise actual table creation, nullable fields, sequential replay,
revisions and migration refusals. CI includes this separate Delta job. Native
Databricks and downstream migration acceptance remain required.

Owner: the repository operator, with independent PR review before rollout.

References: [Delta MERGE](https://docs.databricks.com/aws/en/delta/merge),
[explicit Spark schemas](https://spark.apache.org/docs/latest/api/python/reference/pyspark.sql/api/pyspark.sql.SparkSession.createDataFrame.html),
[Databricks file moves](https://docs.databricks.com/aws/en/dev-tools/databricks-utils#mv-command-dbutilsfsmv).

The notebook validates target provenance and duplicate keys once before its
exclusively owned batch. Its writes explicitly skip that expensive full-table
scan; standalone helper calls validate by default. This optimization requires
the same single-writer exclusion and is not concurrency protection.
