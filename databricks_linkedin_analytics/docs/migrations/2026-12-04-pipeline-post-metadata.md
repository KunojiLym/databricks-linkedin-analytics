# Reuse pipeline post metadata — 4 December 2026

The configured bronze and silver notebooks now reuse existing pipeline tables.
They do not fetch workbook URLs or parse public HTML. Existing post rows retain
their link, title, body and stored HTML; newly observed identities are inserted
with unknown enrichment fields. Replays do not append another copy or replace
known metadata with nulls. Source paths/times, where available, are retained from
one deterministic observation; they are not acquisition evidence.

Silver resolves existing posts together with `linkedin_patch`. Nonblank patch
values retain their existing precedence. Identical duplicates and complementary
missing fields can be combined; conflicting values within either input source
refuse before silver writes. Patch-only post identities survive. Missing body
text stays null even when a title is known. The reference bundle also refuses
conflicting publication timestamps instead of choosing an arbitrary snapshot.

## Current-workbook identity seeding

Before the first write for each daily workbook, the notebook combines both
TOP POSTS rankings and matches posts by exact URL. If the incoming and stored
publication dates are both known and disagree, the task stops with the new
file still pending. Review the source dates before resuming. Earlier workbooks
in the run may already have been processed.

The posts table is insert-only. If the first workbook supplies no publication
date for a URL, that date stays null. For example, if later workbooks report
12 October and then 11 October, neither date conflicts with the stored null.
The check compares each workbook with the posts table, so it cannot detect
this disagreement between later reports.

The notebook inserts new posts after the staging writes and before the archive
move. Engagement-only posts and complementary dates are included. Empty rankings
leave existing metadata intact. Inserts can be replayed under the existing
exclusive-writer requirement. The writes and file move remain separate operations.

The daily task requires an explicit `BRONZE_POSTS_TABLE` parameter, wired from the
bundle's `bronze_post_metadata_table` variable. Missing or invalid values refuse
before source discovery instead of selecting a default destination. The later
post-ingestion task only initializes/validates an empty posts projection when
necessary; it does not enumerate or union retained ranking stages. Unused daily
catalog counts have also been removed.

Retained stages are recovery evidence, not an automatic metadata backfill queue.
For existing history, preserve originals and current posts versions, review an
explicit input inventory and replay selected workbooks through the revised daily
path into candidate targets. Do not re-enable a prefix-wide table scan. Legacy
staging schemas, source ordering, shared-writer exclusion and native permissions
still need the migration checks below.

## Operator acceptance

1. Preserve table versions and original input/patch files. Inventory current
   schemas, duplicate URLs, differing publication dates and conflicting metadata.
   Existing pipeline data may include historical scraped values: table presence
   does not prove an alias or metadata value is correct.
2. Resolve genuine conflicts with their source evidence. Do not use lexical order
   or a newest-ingestion timestamp as evidence of authority. Patch ingestion's
   provenance, explicit retraction and interrupted-write handling remain open.
3. Pause all jobs/manual writers sharing these targets before testing the revision.
   The supported legacy posts shape has URL, publication date, link, title and
   content, with optional HTML and ingestion/source columns. Unknown columns or
   incompatible types refuse; test a reviewed candidate table rather than altering
   live schema to suppress a refusal.
4. Validate representative existing records, a new post with missing metadata,
   patch-only rows, replay, conflicts and downstream dashboards on Databricks.
   New posts can have null titles/content until pipeline data supplies them.
   Publication timezone and the snapshot/file-move recovery gates remain open.
5. Roll back code and target table versions together if acceptance fails. Retain
   candidate inputs and outputs for reconciliation. No live migration is automated.

The standalone POC notebook is historical and still contains old fetching code;
no configured job points to it. Do not use it as an accepted replacement pipeline.

Implementation: [shared helper](../../src/linkedin_analytics_jobs/utils/pipeline_posts.py),
[bronze notebook](../../src/linkedin_analytics_jobs/1.%20bronze%20ingestion/bronze%20post%20ingest.ipynb),
[silver notebook](../../src/linkedin_analytics_jobs/2.%20silver%20transformation/silver%20post%20enrichment.ipynb).

## Gold report compatibility

The later ranked-post correction uses the exact source URL as `post_id`, retaining
separate source identities even when their canonical metadata links match. Unknown
publication dates stay null. This supersedes the earlier date/slug display-label
fallback described in this review's first revision.

Review saved dashboard grouping/filters and recreate affected materialized views
as part of the [ranked-post migration](2026-12-04-ranked-post-projections.md).
Existing views are not upgraded by CREATE IF NOT EXISTS. A source URL is the
observation key; equivalence between different URL aliases remains separate work.

See the [metadata source availability gate](2026-12-04-metadata-source-availability.md) before initializing or restoring enrichment sources.
