# Ranked-post projection migration — 4 December 2026

The previous TOP POSTS path dropped any row with a missing field, skipped empty
staging writes and left old silver rows on replay. Public consolidation also
estimated an "others" count from ranked lists; the personal notebook discarded
URLs sharing a canonical link. None of those operations establishes coverage or
identity equivalence.

## Candidate behavior

The shared ranked_posts.py helper accepts the reviewed seven-column, two-block
layout. Entirely empty rows are omitted; populated rows retain nullable dates and
counts. Missing/invalid URLs, duplicate URLs within a ranking, conflicting known
publication dates, unsafe counts, populated separators and unreviewed layouts
refuse. XLSX reads use object dtype. Calendar dates accept Excel dates, ISO dates
or the explicitly supported M/d/yyyy format; no publication timezone is inferred.

Staging uses STRING source URLs, DATE publication/report dates and nullable BIGINT
counts. The reference bundle also retains its three typed provenance columns.
New tables use an explicit schema. Existing incompatible tables are refused;
there is no automatic cast, schema evolution or winner selection.

Each stage write atomically replaces that date-specific observed ranking through
Delta MERGE, including empty input. Silver pins a staging Delta version and
replaces only its selected report-date slice. Missing rows disappear from that
current projection; explicit NULLs stay unknown, and zero remains an observed
zero. Other dates remain unchanged. Source tables are retained, and a source
version change during publication raises a reconciliation error. This is not a
cross-table transaction or durable acquisition ledger. Replay order determines
the current projection; coordinate writers and retain original exports separately.

No synthetic residual, missing-date zero grid or canonical-link deduplication is
performed. Keys remain exact source URL plus report date. Duplicate/invalid target
keys or legacy "others" rows require review. The hardcoded 100-file/table stop is
removed; it was not a verified platform limit. Retained staging still needs a
capacity and retention policy backed by independent recovery evidence.

## Rollout and recovery gate

1. Stop all ingestion, transformation and dashboard writers. Preserve original
   workbooks, current table versions/schema/DDL and a restorable independent copy.
2. Inventory every affected stage, silver table and consumer. Build candidate DATE/
   BIGINT tables; reconcile legacy strings/doubles, duplicates, synthetic residuals
   and aliases against original exports. Do not drop or coerce unreviewed records.
3. Replay exports in a reviewed order. Accept partial rows, empty lists, zero/downward
   revisions, URL aliases, missing dates, source changes, failed commits and retries
   using the actual configured jobs. Demonstrate unrelated report dates survive.
4. Reference bundle: the old post/profile SQL definitions were bound to each
   other's table variables; the candidate aligns post observations with the post
   table and account totals/followers with the profile table. Replace/recreate the existing gold view through a reviewed
   migration; CREATE IF NOT EXISTS does not upgrade an installed view. Its updated
   SQL retains engagement-only rows, leaves missing metrics NULL and computes daily
   changes only across adjacent calendar days. Its post_id uses the exact source URL,
   so shared canonical-link metadata cannot collapse separate observations. Update
   consumers that previously treated the date/slug display label as a key. No
   estimated "others" rows remain. The dashboard no longer turns missing changes
   into zero; rates refuse incomplete paired counts or a zero denominator. Observed
   sums still do not establish complete activity coverage.
5. Personal deployment: the repository only refreshes gold.linkedin.daily_statistics;
   its creation DDL is absent. Capture and review that live DDL and dashboard queries
   before accepting downstream NULL/empty semantics. The shared silver fix alone
   does not establish personal dashboard acceptance.
6. Verify permissions, representative dashboards and interrupted-run recovery in
   Databricks before activation. Restore code and reviewed table/view versions
   together if rollback is needed; preserve candidate evidence before rollback.

Do not resume unmanaged concurrent writers. File hash/read/move races, immutable
acquisition history, automatic replay ordering, cross-job exclusion and durable
file/output completion receipts remain separate acceptance work. Delta history
retention and VACUUM bounds are not an independent backup.

## Validation and references

Tests execute real XLSX reads, actual notebook staging/publication code, real Delta
create/replacement/replay, empty ranking deletion scoped to one day, schema/key
refusals and a staging change during a pinned publication. They run in isolated
Python/Spark/Delta environments; they do not establish Databricks Runtime or live
migration acceptance.

- [Delta conditional unmatched-source deletion](https://docs.delta.io/delta-update/)
- [Databricks table version reads](https://docs.databricks.com/aws/en/tables/history)

## Changed-version publication receipts

Silver publication uses one batch call per metric and validates the full target
once before the batch. A sidecar Delta table named
"<silver_table>_ranked_publication_state" stores the contract, target Delta ID and
version, plus each report date's source Delta ID, version and row count. Unchanged
sources are skipped only while that target fence still matches. A recreated source
or any external target change invalidates the corresponding skip evidence.

Data and state are separate commits. Missing or stale state causes replay; it is
never treated as completion. A failed state write may repeat already-applied work,
while an acknowledged or unacknowledged committed state can safely skip the same
source version. Preserve and grant managed-writer access to the sidecar together
with the projection. Conflicting state writers, malformed matching receipts and
uncertain target/source changes stop for reconciliation. This does not replace
cross-job writer coordination or a durable acquisition/file-completion ledger.

Personal metadata seeding reads only the impressions/engagements stages for inputs
successfully written and routed in the current run. Retained older stages, including
legacy schemas, do not enter that union. The reference daily-ingestion path now
seeds directly from both ranking blocks of the current workbook before its confirmed
archive move; the post job no longer scans retained stages. Review explicit original
workbooks for historical metadata backfill. Native scale/permissions, source ordering
and exclusive-writer acceptance remain required.

Empty stages retain an explicit report-date binding in analytics_date column
metadata. Missing or mismatched bindings refuse; migration must restore them from
reviewed source evidence. The v2 receipt contract does not trust older receipts.
Silver replaces that stage-only binding with `ranked_projection: multi-date-v1`
because it contains multiple report dates. Empty metadata is inherited on Spark
3.5 ([SPARK-51426](https://issues.apache.org/jira/browse/SPARK-51426)); the explicit
nonempty marker avoids that behavior. Recreate any pre-existing candidate silver
table that retained `ranked_report_date` during the reviewed migration; ordinary
MERGE does not rewrite existing table metadata.
