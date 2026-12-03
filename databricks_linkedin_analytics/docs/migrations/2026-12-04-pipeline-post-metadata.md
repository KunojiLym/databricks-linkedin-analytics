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

The existing `post_id` report label now falls back to the source post URL when a
canonical link is absent or has no recognized slug. Missing publication dates
use an explicit `unknown-date` prefix. Known date/slug labels retain their format;
new posts remain distinguishable without enrichment. The posts join uses the
configured silver catalog/schema/table.

This field is a display label, not an immutable entity key: it can change when
metadata is corrected, and known slugs are not guaranteed globally unique. Check
dashboard grouping and saved filters during native acceptance; source URL is the
query join/partition identity. Durable cross-alias identity remains separate work.
