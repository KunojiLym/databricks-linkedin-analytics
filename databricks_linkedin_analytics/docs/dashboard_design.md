# Dashboard design

The [LinkedIn Statistics export](../src/linkedin_analytics_jobs/4.%20data%20product/LinkedIn%20Statistics.lvdash.json)
is the source of truth for datasets, calculations, filters and widgets. The
[bundle resource](../resources/dashboards.yml) imports that file; the
[job](../resources/jobs.yml) declares its refresh after gold. Native import,
permissions, refresh and visual acceptance are still required.

## Grain and meaning

- Profile totals come only from fct_daily_profile_statistics. They retain dates
  observed in totals or followers, including dates with unknown impressions or
  engagements. They are not sums of a ranked post list.
- Post views use fct_daily_post_statistics or enriched_daily_posts: one source
  URL/report-date observation, from either ranking. There are no synthetic total
  or others posts. Missing counts and absent ranking dates are not zero.
- observed_post_metadata groups pipeline title/text by source URL, without a
  publication-day observation requirement. Conflicting known values become null.
  It covers posts observed in the fact, not an inventory of every published post.
- Post sums aggregate the observations selected by active filters. They are not
  lifetime totals or a complete census. The engagement/impression ratio requires
  both counts on every included row and a positive summed denominator. Peak daily
  rate uses the maximum known daily ratio with a positive denominator.
- Weekday profile baselines average known values over all available history before
  the selected-day filter. They ignore unknown values, are not a rolling average,
  and do not establish the best day to publish. Impressions are not unique reach.

## Pages and filters

| Page | Purpose and scope |
| --- | --- |
| Summary | Selected-date profile totals/range/rate, plus explicitly labelled ranked-post observations. The age slider affects post widgets only. |
| By post | Source URL selection across both post facts and metadata; age limits affect the enriched observation widgets, not metadata or the unfiltered post series. |
| By day | One report date across post, profile and date datasets; all-history profile weekday baselines remain comparable on profile-only days. |
| Historical | Profile time series and separately ranked-post observations by age. |
| Content deep dive | Observed sums and pipeline text grouped by post under active filters. |
| Engagement analysis | Observed post sums and mean known profile engagements by weekday, with distinct grains. |

The global publication-date filter targets all three post datasets, defaults to
All (including unknown dates), and cannot filter profile totals. Selecting a date
range excludes unknown publication dates. Page filters affect their bound datasets
only; matching column names alone do not connect datasets. Cross-filter and default
behavior must be checked in the imported dashboard. See the
[Databricks filter guide](https://docs.databricks.com/aws/en/dashboards/manage/filters).

Dataset catalog/schema context comes from the resolved gold resource through the
bundle (CLI >=0.283.0); the historical fixed namespace parameters are removed.
Custom table-name parameters still need alignment with the deployed gold names.
See the [target migration](migrations/2026-12-04-bundle-target-context.md).

Dataset queries and identifier parameters require reviewed read permissions.
Dashboard filters are display controls, not access restrictions; restrict source
columns/rows and permissions before sharing. See
[dataset guidance](https://docs.databricks.com/aws/en/dashboards/manage/data-modeling/datasets).

## Change and acceptance

Read the [grain migration](migrations/2026-12-04-dashboard-grain.md) before replacing
old total-row consumers. The [regressions](../tests/integration/test_dashboard_grain.py)
execute exported SQL against deliberately different profile/post totals, missing
metadata, unknown counts, profile-only dates and filter predicates. They do not
prove native widget rendering or Lakeflow materialized-view migration. Time-of-day
claims remain gated by [timestamp provenance](migrations/2026-12-04-gold-date-time-semantics.md).

This is the maintained implementation accompanying
[tutorial Part 7](https://www.yzouyang.com/build-your-own-linkedin-analytics-part-7-dashboard-design-for-insights-and-impact/).
