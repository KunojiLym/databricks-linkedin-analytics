CREATE MATERIALIZED VIEW IF NOT EXISTS ${GOLD_CATALOG}.${GOLD_SCHEMA}.${DIM_TIMESTAMP_TABLE} AS
-- Silver stores a timestamp but carries no verified source timezone/provenance.
-- Preserve that legacy key; do not turn its storage type into a UTC assertion.
-- Existing timezone columns stay typed for downstream compatibility, but unknown.
SELECT DISTINCT
  post_publish_timestamp AS timestamp,
  CAST(NULL AS TIMESTAMP) AS sg_timestamp,
  CAST(NULL AS DATE) AS utc_date,
  CAST(NULL AS INT) AS utc_hour,
  CAST(NULL AS INT) AS utc_minute,
  CAST(NULL AS DATE) AS sgt_date,
  CAST(NULL AS INT) AS sgt_hour,
  CAST(NULL AS INT) AS sgt_minute,
  'unverified_source_timezone' AS timezone_status
FROM ${SILVER_CATALOG}.${SILVER_SCHEMA}.${SILVER_POSTS_TABLE}
WHERE post_publish_timestamp IS NOT NULL
ORDER BY timestamp ASC;
