CREATE MATERIALIZED VIEW IF NOT EXISTS ${GOLD_CATALOG}.${GOLD_SCHEMA}.${FCT_DAILY_POST_STATS_TABLE} AS
WITH observed AS (
  SELECT
    coalesce(i.post_url, e.post_url) AS post_url,
    CASE WHEN i.post_publish_date IS NOT NULL AND e.post_publish_date IS NOT NULL
              AND i.post_publish_date <> e.post_publish_date THEN NULL
         ELSE coalesce(i.post_publish_date, e.post_publish_date) END AS post_publish_date,
    i.impressions,
    e.engagements,
    coalesce(i.analytics_date, e.analytics_date) AS analytics_date
  FROM ${SILVER_CATALOG}.${SILVER_SCHEMA}.${SILVER_IMPRESSIONS_TABLE} i
  FULL OUTER JOIN ${SILVER_CATALOG}.${SILVER_SCHEMA}.${SILVER_ENGAGEMENTS_TABLE} e
    ON i.post_url = e.post_url AND i.analytics_date = e.analytics_date
), ranked AS (
  SELECT *,
    lag(analytics_date) OVER (PARTITION BY post_url ORDER BY analytics_date) AS previous_date,
    lag(impressions) OVER (PARTITION BY post_url ORDER BY analytics_date) AS previous_impressions,
    lag(engagements) OVER (PARTITION BY post_url ORDER BY analytics_date) AS previous_engagements
  FROM observed
)
-- Only source-observed rows. Missing ranking membership/counts remain unknown.
SELECT
  i.post_url AS post_id,
  i.post_publish_date,
  p.post_publish_timestamp,
  i.impressions,
  i.engagements,
  i.analytics_date,
  datediff(i.analytics_date, i.post_publish_date) AS days_since_post,
  CASE WHEN i.previous_date = date_sub(i.analytics_date, 1)
       THEN i.impressions - i.previous_impressions END AS change_in_impressions,
  CASE WHEN i.previous_date = date_sub(i.analytics_date, 1)
       THEN i.engagements - i.previous_engagements END AS change_in_engagements,
  p.title,
  p.content
FROM ranked i
LEFT JOIN ${SILVER_CATALOG}.${SILVER_SCHEMA}.${SILVER_POSTS_TABLE} p ON i.post_url = p.post_url

UNION ALL

-- 3: select total stats
SELECT
  "total" AS post_id,
  NULL AS post_publish_date,
  NULL AS post_publish_timestamp,
  t.impressions,
  t.engagements,
  t.date AS analytics_date,
  NULL AS days_since_post,
  coalesce(
    t.impressions - prev_t.impressions
  ) AS change_in_impressions,
  coalesce(
    t.engagements - prev_t.engagements
  ) AS change_in_engagements,
  NULL AS title,
  NULL AS content
FROM
  ${SILVER_CATALOG}.${SILVER_SCHEMA}.${SILVER_TOTALS_TABLE} t
  LEFT JOIN ${SILVER_CATALOG}.${SILVER_SCHEMA}.${SILVER_TOTALS_TABLE} prev_t
    ON prev_t.date = DATE_SUB(t.date, 1)
;
