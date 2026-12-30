# Daily count writer migration and recovery

Date: 2026-12-04. Status: prepared; no live table or job change.

The [daily](../../src/linkedin_analytics_jobs/1.%20bronze%20ingestion/bronze%20daily%20ingest.ipynb)
and [historical](../../src/linkedin_analytics_jobs/1.%20bronze%20ingestion/bronze%20historical%20ingest.ipynb)
notebooks now use the [typed count writer](../../src/linkedin_analytics_jobs/utils/daily_write.py).
Missing counts preserve known stored values; explicit counts, including zero and
downward revisions, replace them. New dates retain null for unknown metrics.
An all-unknown update to an existing date leaves its provenance unchanged.

## Schema and provenance

Totals require date, impressions, engagements and the existing ingestion_timestamp,
source_file and source_file_timestamp columns. Followers require date,
new_followers and those same provenance columns. Discovery uses members_reached
and those provenance columns under its [reviewed input contract](2026-12-04-discovery-counts.md). Counts are nullable bigint;
new tables use a DATE key. Existing DATE or midnight TIMESTAMP keys are accepted. Legacy TIMESTAMP keys
require an explicit UTC Spark session and use UTC midnight as a calendar-key
encoding; this is not evidence about the timezone of LinkedIn publication times.
Extra/missing columns, other count types, duplicate/null/non-daily keys and
lossy numeric inputs refuse instead of being cast or evolved implicitly.
Both workbook readers use object dtype before explicit typed conversion.
The readers accept numeric cells and unformatted decimal integer text. Retain
signed engagements and new follower counts, including integer text. Reject
negative impressions and reach. Check existing totals for negative impressions
before merging even a partial update. Reconcile affected records against
retained source evidence before replay.
Dates may be Excel dates, ISO dates or month-first LinkedIn M/D/YYYY strings.

Both readers validate the required columns and values of both dated worksheets
before the first write for each workbook. The daily reader also parses DISCOVERY
and TOP POSTS before dispatch. A numeric fraction and its text representation
follow the same rejection path. Target checks still run at each destination.

These tables are current-value projections, not immutable source history. A row
can combine counts from different exports. Row provenance identifies the latest
input applied to the row, not field-level lineage; it is not a source-as-of date.
Missing input is not a retraction. Explicit retraction and source-authority rules
need a separate reviewed contract. Replay order determines which non-null revision
wins; no source-version ordering or simultaneous-writer guarantee is claimed.

## Migration and backfill

1. Stop all daily/historical jobs and manual writers targeting these tables.
   Keep original workbook bytes, acquisition records, pending/processed/error
   inventories and the prior Delta versions independently recoverable.
2. Inspect actual schemas and keys. Existing bigint counts and valid DATE or
   midnight TIMESTAMP keys need no automatic rewrite. Other schemas require a
   separately configured candidate table; do not cast floating-point history to
   bigint without checking original evidence for precision and missing values.
3. Rebuild candidates from retained original workbooks in a reviewed order.
   Compare daily keys, null counts, zero/downward revisions, provenance and
   consumers. Previously overwritten values cannot be recovered from this code
   change alone. Use original exports or verified table history.
4. Exercise actual Databricks replay, conflicting jobs, partial output commits,
   failed moves and downstream consumers before selecting candidate tables and
   enabling one coordinated writer. Preserve the old code/table configuration
   together for rollback; no production cutover is included in this patch.

## Interrupted runs

After any write may have begun, a later failure stops the notebook with the input
left in place for reconciliation. The handler does not relabel that input as an
untouched parse failure in errors. A false or lost processed-move result also
stops. Inspect both paths and every destination before retrying. Before any
write, only identified workbook format and input errors qualify for a move to
the errors folder. A failed or unconfirmed move stops the job. Catalog, I/O,
permissions, duplicate target keys and target schema errors require reconciliation.
If a prior output may already have committed (for example DISCOVERY before totals),
the same validation failure retains the input for whole-file reconciliation.

This is conservative failure handling, not an atomic transaction across tables
and files. DISCOVERY now uses this writer; TOP POSTS has a separate
[ranked-projection migration](2026-12-04-ranked-post-projections.md). Source capture,
coverage, replay ordering, retention/capacity, native migration and durable whole-file
recovery remain open. Do not infer whole-file acceptance from count-writer tests.

## Validation

Real local Spark/Delta tests execute the actual totals/followers write blocks in
both notebooks and reproduce the old null overwrite. Additional cases cover
all-unknown input, target schema/key refusal and provenance retention. Real XLSX
routing tests exercise both notebook handlers with parse errors, partial writes,
false move results and lost move replies. Local Spark is not native Databricks
acceptance; independent PR review and runtime migration checks remain required.
