CREATE MATERIALIZED VIEW IF NOT EXISTS ${GOLD_CATALOG}.${GOLD_SCHEMA}.${FCT_DAILY_PROFILE_STATS_TABLE} AS
WITH observed AS (
  SELECT
    coalesce(t.date, f.date) AS analytics_date,
    f.new_followers,
    t.impressions,
    t.engagements
  FROM ${SILVER_CATALOG}.${SILVER_SCHEMA}.${SILVER_TOTALS_TABLE} t
  FULL OUTER JOIN ${SILVER_CATALOG}.${SILVER_SCHEMA}.${SILVER_FOLLOWERS_TABLE} f ON f.date = t.date
)
SELECT
  o.analytics_date,
  o.new_followers,
  o.impressions,
  o.engagements,
  o.impressions - prev_t.impressions AS change_in_impressions,
  o.engagements - prev_t.engagements AS change_in_engagements
FROM observed o
LEFT JOIN ${SILVER_CATALOG}.${SILVER_SCHEMA}.${SILVER_TOTALS_TABLE} prev_t
  ON prev_t.date = date_sub(o.analytics_date, 1)
ORDER BY o.analytics_date ASC;
