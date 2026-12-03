# Gold dates and unverified timestamp semantics — 4 December 2026

## Summary and affected artifacts

The [profile fact](../../src/linkedin_analytics_jobs/3.%20gold%20modelling/pipeline_gold_create/create_fct_daily_profile_stats_table.sql)
now retains dates supplied only by followers. Missing totals/counts remain null;
changes still compare only the immediately preceding calendar day.
The [date dimension](../../src/linkedin_analytics_jobs/3.%20gold%20modelling/pipeline_gold_create/create_dim_date_table.sql)
includes dates from totals, followers, both ranking projections and post metadata,
including ranked publication dates. It excludes null dates and remains an observed
date set, not a continuous calendar.

The [timestamp dimension](../../src/linkedin_analytics_jobs/3.%20gold%20modelling/pipeline_gold_create/create_dim_timestamp_table.sql)
preserves the existing timestamp key but no longer asserts that a legacy parsed
value originated in UTC. Silver has no verified source-timezone field. The seven
existing Singapore/UTC derived columns keep their types and become null; the new
string column timezone_status is unverified_source_timezone. This is an intentional
loss of unsupported precision, not a source-timestamp correction. Do not use the
remaining timestamp key as a verified instant or derive a timezone from its type.

No bundle variables or pipeline resources change. The configured date dimension
now reads all five silver sources; verify its runtime identity can read them.
The personal repository contains no corresponding gold DDL to update.

## Migration and acceptance

1. Inventory and preserve the existing view definitions, schemas, silver versions,
   original exports and dashboard bindings. Establish one reviewed writer window;
   distinct dates alone do not prove distinct, compatible observations. Refuse
   duplicate/null daily keys and unresolved post identities before publication.
2. Test the revised gold pipeline against reviewed candidate destinations. Existing
   CREATE MATERIALIZED VIEW IF NOT EXISTS statements do not update a deployed
   definition; plan an explicit native definition replacement/recreation and its
   dependencies. Do not drop live views merely to apply this change.
3. Verify follower-only days (including zero and unknown counts), dates present
   only in ranked observations, distinct/non-null date keys, and unchanged source
   rows. Check that missing adjacent-day metrics yield null changes.
4. Accept the new timestamp status field and blank timezone-dependent fields in
   every consumer. The bundled dashboard selects this dimension without deriving
   timezone fields elsewhere; saved/external dashboards still need inspection.
   Restoring time-of-day analytics requires original timestamp text, source-zone
   evidence and reviewed parsing/session-zone migration. No global UTC/SGT default
   or automatic historical backfill is introduced.
5. Compare candidate results and refresh behavior on Databricks before cutover.
   The offline Spark tests execute the SELECT bodies, not Lakeflow materialized
   view creation, native privileges or incremental refresh planning.

Rollback restores the recorded definitions and consumer bindings together; retain
candidate results for reconciliation. Old timezone-derived values remain unverified
and must not regain an accuracy claim merely because code was rolled back.

## Verification and remaining boundaries

Five new actual-SQL regressions reproduce the original failures and pass with the
fix, including two session timezones; existing gold/dashboard cases also pass.
The subsequent [dashboard grain migration](2026-12-04-dashboard-grain.md) removes
the former profile-total compatibility rows and updates their consumers. The
post fact remains an incomplete set of ranking observations, not a post census.
A continuous calendar, provenance/alias reconciliation, duplicate-source admission,
complete recovery and native deployment acceptance remain separate work.

Owner: repository maintainer for native migration and consumer sign-off.
