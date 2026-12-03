# Modeling (Gold layer)

The gold layer prepares the reviewed silver projections for dashboards. Its SQL
is run by the [gold pipeline](../resources/pipelines.yml). It does not establish
source completeness, post equivalence or timestamp provenance.

## Contracts

- [Post statistics](../src/linkedin_analytics_jobs/3.%20gold%20modelling/pipeline_gold_create/create_fct_daily_post_stats_table.sql): source URL and report-date observations from either ranking; unknown counts stay null. Adjacent-calendar-day differences are changes in observed counts, not growth rates. Profile totals live only in the profile fact; synthetic total/others rows are absent.
- [Profile statistics](../src/linkedin_analytics_jobs/3.%20gold%20modelling/pipeline_gold_create/create_fct_daily_profile_stats_table.sql): the union of totals and follower dates, preserving partial metrics and follower-only days.
- [Date dimension](../src/linkedin_analytics_jobs/3.%20gold%20modelling/pipeline_gold_create/create_dim_date_table.sql): distinct non-null observed dates from every configured silver source. This is not a complete calendar; year is calendar year and week follows ISO-style week numbering, so do not treat the pair as an ISO week-year key.
- [Timestamp dimension](../src/linkedin_analytics_jobs/3.%20gold%20modelling/pipeline_gold_create/create_dim_timestamp_table.sql): a legacy key with unverified source timezone. UTC/SGT derived fields stay null until provenance and parsing are reviewed.

See the [dashboard grain migration](migrations/2026-12-04-dashboard-grain.md),
[date/time migration](migrations/2026-12-04-gold-date-time-semantics.md)
and [ranked-post migration](migrations/2026-12-04-ranked-post-projections.md)
before replacing existing definitions. CREATE IF NOT EXISTS is not an upgrade.

## Operation and performance

Materialized views cache query results and require refresh acceptance. These files
do not configure partitioning or clustering; neither should be inferred from the
word materialized. Choose layout based on the actual runtime, supported features
and measured workload. [Databricks materialized-view documentation](https://docs.databricks.com/aws/en/ldp/concepts/materialized-views)
and [clustering documentation](https://docs.databricks.com/aws/en/tables/clustering)
describe their separate behavior.

Names come from [variables](../resources/variables.yml); [dashboard bindings](../src/linkedin_analytics_jobs/4.%20data%20product/LinkedIn%20Statistics.lvdash.json)
must use the same targets. Native permissions, refresh, schema migration and
consumer acceptance remain required. This corresponds to [tutorial Part 6](https://www.yzouyang.com/build-your-own-linkedin-analytics-part-6-modelling-the-data/).
