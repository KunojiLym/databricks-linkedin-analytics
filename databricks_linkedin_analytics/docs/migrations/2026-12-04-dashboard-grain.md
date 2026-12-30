# Separate profile totals from observed post statistics

## Change

The [post fact](../../src/linkedin_analytics_jobs/3.%20gold%20modelling/pipeline_gold_create/create_fct_daily_post_stats_table.sql)
no longer unions profile totals under post_id = total. Every remaining row is a
source-URL/report-date ranking observation. The profile fact remains the sole
source of profile metrics and retains totals-only and follower-only dates.

The [dashboard](../../src/linkedin_analytics_jobs/4.%20data%20product/LinkedIn%20Statistics.lvdash.json)
now binds Summary and By day profile metrics directly to that fact. Weekday
baselines use known profile observations across all history, not a post join.
Per-post sums aggregate after active filters; repeated all-history totals and
day-zero deduplication are removed. Pipeline metadata has a separate grouped
dataset and text rendering. Peak rate is the maximum known daily ratio, rather
than an unfiltered aggregate ratio. Daily minima/maxima have explicit table
headings instead of repurposing a counter target.

The publication-date filter defaults to All and binds every post dataset, never
the profile dataset. A selected range excludes unknown publication dates. A
post-age filter intentionally does not hide metadata or change profile totals.
Metric labels qualify ranked coverage; null counts stay unknown. See
[dashboard design](../dashboard_design.md) for page scopes.

## Migration and acceptance

1. Preserve live definitions, dashboard export, parameter values, permissions and
   source versions. Inventory every saved/external consumer of post_id = total,
   all-history total_impressions/total_engagements fields and the old ranked-rate
   calculation. Move profile consumers to the profile fact and recalculate post
   aggregates from filtered observations. Do not silently retain mixed grains.
2. Validate candidate gold definitions and dashboard in an isolated native target.
   CREATE MATERIALIZED VIEW IF NOT EXISTS does not replace a deployed definition.
   Plan explicit native replacement and dependency refresh; do not drop live
   objects merely to apply the files. No automatic schema migration is supplied.
3. Verify unique non-null source URL/report-date keys, no sentinel posts, and
   unchanged silver source rows. Reconcile known profile totals independently of
   rankings. A missing post ranking is not zero or a complete profile residual.
4. Import the candidate dashboard and inspect all six canvas pages and global
   filters. Test different catalog/schema/table parameters; unknown publication
   dates under All; selected date and age intersections; source URL selection;
   profile-only and follower-only days; empty results; null/zero counts; pipeline
   text rendering; minimum/maximum headings and filter indicators. Confirm
   publication filters never affect profile charts and age filters never hide
   metadata. Compare each chart with the underlying SQL, including filter resets.
5. Verify native permissions, scheduled refresh, subscribed delivery and rollback
   before publishing. Offline Spark tests cover dataset/widget expressions and
   recorded filter bindings, not the native dashboard compiler, client-side
   filtering, UI layout, permissions or materialized-view incremental planning.

Rollback restores the preserved view and matching dashboard together. Old mixed
grains remain known limitations, not accepted totals. Native acceptance belongs
to the repository maintainer; this change does not deploy or merge the PR.

## Evidence

Seven adversarial cases exercise the actual exported queries; six fail against
the previous export and all pass after the change. Existing ranked gold tests
also pass. Fixtures deliberately use profile totals much larger than post sums,
posts first observed after publication, unknown metadata/counts, zero denominators
and a profile-only date. Separate local tests cannot establish source completeness
or causal explanations for changes in engagement.
