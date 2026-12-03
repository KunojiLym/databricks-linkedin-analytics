# Post metric JSON payload compatibility

Date: 2026-12-03. Status: prepared and tested locally; no workspace rollout or
historical data conversion has been performed. Owner: repository maintainer.

## Change and affected artifacts

The [post ingest notebook](../../src/linkedin_analytics_jobs/1.%20bronze%20ingestion/bronze%20post%20ingest.ipynb)
uses the embedded [post metric helper](../../src/linkedin_analytics_jobs/utils/post_metrics.py)
to serialize `performance_metrics` and `demographics_metrics` in the configured
`BRONZE_POST_DETAILS_TABLE`. Their SQL type remains STRING; configuration,
variables and job identities are unchanged. New values are valid JSON objects
containing `version`, `columns` and `rows`. Ordered row arrays preserve repeated
labels, null values and quotes without collapsing them into dictionary keys.

The old implementation wrote Python dictionary representations and could drop
rows or repeated labels. Existing table values are not automatically converted.
Converting quotes or using `eval` is not a migration strategy; already discarded
values require the original workbook. Current repository silver post enrichment
does not read these two metric payloads, but external consumers must be checked.

## Rollout and validation

1. Inventory payload consumers and retain a restorable version of the affected
   table plus the original workbooks. Readers must distinguish the versioned
   JSON format from historical values; do not assume every STRING is JSON.
2. In a development target, run the post ingest notebook with representative
   workbooks for both supported layouts. Compare payload row counts, duplicate
   labels and missing cells against each workbook, and verify the real Delta
   write and file-move results before production rollout.
3. Deploy the notebook and helper together. No schema DDL or automatic backfill
   is supplied by this change. Check the first newly ingested payloads for
   `version = 1` and expected row/column arrays.

The initial JSON fix retained the old processing-date key. The subsequent
[source-snapshot migration](2026-12-03-post-source-snapshots.md) replaces it with
profile/byte identity, explicit types and insert-only sequential replay. That
follow-up requires a reviewed target-schema migration as well as this payload
compatibility work. Do not bulk-reingest before reviewing both migration notes.
Acquisition provenance, concurrent writers, URL enrichment, timestamp meaning
and native crash recovery remain separate acceptance work.

## Rollback and tests

Reverting code affects future writes only; it does not convert versioned rows
back to Python representations. Keep consumers compatible with both generations
while evaluating rollback, and restore a table snapshot only through a reviewed
data-recovery operation that accounts for subsequent writes.

Two synthetic XLSX notebook regressions failed before the fix. The expanded
suite validates both layouts, absent demographics, repeated metrics, null/zero
distinctions, quotes, unsupported values and refusal before external calls for
ambiguous identities or layouts, including populated preamble rows and repeated
demographics headers. Blank preambles remain accepted. The complete local unit suite passes 70 tests.
Notebook cases use real Excel parsing with fake HTTP, Delta and filesystem
sinks; they are not Databricks deployment or transaction-recovery acceptance.
