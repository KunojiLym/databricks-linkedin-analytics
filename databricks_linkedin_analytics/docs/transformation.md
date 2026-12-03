# Transformation (Silver layer)

Maps to the following post in [Build Your Own LinkedIn Analytics](https://www.yzouyang.com/category/blog-series/build-your-own-linkedin-analytics/): 
- [Part 5: Cleaning and Transforming Data](https://www.yzouyang.com/build-your-own-linkedin-analytics-part-5-cleaning-and-transforming-data/)

## Purpose
- Consolidate and standardize raw bronze tables into clean, analysis-ready silver tables: `impressions`, `engagements`, `posts`, `followers`, `totals`.

## Notebooks
- `src/linkedin_analytics_jobs/2. silver transformation/silver impressions consolidation.ipynb`
- `src/linkedin_analytics_jobs/2. silver transformation/silver engagements consolidation.ipynb`
- `src/linkedin_analytics_jobs/2. silver transformation/silver post enrichment.ipynb`
- `src/linkedin_analytics_jobs/2. silver transformation/silver metrics consolidation.ipynb`
- `src/linkedin_analytics_jobs/2. silver transformation/silver views update.ipynb`

## Key topics
- Schema enforcement and casting (dates, numeric types)
- Deduplication and late-arriving data handling
- Enrichment joins (e.g., join post metadata to metrics)
- Data quality checks: null thresholds, row count checks, value ranges

## Best practices
- Keep transformations idempotent and use transactional writes (Delta)
- Break large notebooks into smaller, testable functions or modules
- Surface DQ metrics into a monitoring table or logs

## Configuration
- Silver task orchestration is defined in `resources/jobs.yml`.
- Schema naming is defined in `resources/schemas.yml`.

## Variables
- `silver_post_impressions`, `silver_post_engagements`, `silver_post_metadata`, `silver_profile_followers`, `silver_profile_metrics`: silver table names.
- `bronze_*_table` and `bronze_staging_*_prefix`: input sources for silver transformations.

## Reference
- See `resources/schemas.yml` for canonical schema naming and `resources/variables.yml` for table names.

## Ranked-post replacement

Configured engagement/impression consolidation publishes a pinned staging version
as one report-date slice. NULLs and source URLs are preserved, stale observations
for that date are removed, and staging remains for reconciliation. No residual
estimate, zero grid or alias-based winner is created. The old combined consolidation
notebook is retired and refuses execution. See the [migration gate](migrations/2026-12-04-ranked-post-projections.md).

## Enrichment configuration and evidence

The configured post-enrichment notebook requires all eight source/destination
widgets. Missing or invalid values stop before any names are bound; there is no
fallback to bronze.linkedin or silver.linkedin. Select reviewed candidate tables
explicitly when validating a migration. Actual-cell tests cover every missing and
invalid widget and preserve custom source/destination routing.

Existing posts and reviewed patches supply links, titles and body text. Nonblank
patch values take priority; patch-only identities and unknown body text survive.
Conflicting values within one source or conflicting publication timestamps refuse.
Exact source URLs remain distinct even when stored links match.

The metadata MERGE updates matching identities and inserts new ones; it does not
delete all unmatched target rows. Configured posts, patch and details sources must
exist; a missing source stops before publication. Reviewed empty sources remain
valid. See the [availability migration](migrations/2026-12-04-metadata-source-availability.md).
Retractions, target schema/key reconciliation, source acquisition, coordinated
writers and native acceptance still need explicit review. The article’s old ROW_NUMBER winner,
title-to-body fallback and drop-after-consolidation examples are retired.
