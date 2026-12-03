# Data sources and contracts

Maps to the following posts in [Build Your Own LinkedIn Analytics](https://www.yzouyang.com/category/blog-series/build-your-own-linkedin-analytics/): 
- [Part 2: Choosing the Data Source](https://www.yzouyang.com/build-your-own-linkedin-analytics-part-2-choosing-the-data-source/) 
- [Part 3: Creating the Data Architecture](https://www.yzouyang.com/build-your-own-linkedin-analytics-part-3-creating-the-data-architecture/)

## Overview
This project ingests LinkedIn profile and content metrics exported as Excel/CSV files downloaded manually from LinkedIn. API acquisition is not implemented; an approved API integration would need its own eligibility, consent and permission checks. The repository includes example notebooks and configuration for both daily and historical ingestion.

## Relevant files
- Ingestion POC: `src/linkedin_analytics_jobs/0. poc/linkedin_pipeline_poc.ipynb`
- Landing schema and volumes: `resources/schemas.yml`
- Variable defaults: `resources/variables.yml`

## Data contracts
- Landing files are expected in the `content_daily`, `historical_daily`, `posts`, and `patch` volumes (see `variables.yml` defaults)
- Bronze tables are named via variables in `resources/variables.yml` (e.g., `bronze_profile_metrics_table`, `bronze_post_metrics_table`)

### Daily and historical content exports

The parsers consume `DISCOVERY`, `ENGAGEMENT`, `FOLLOWERS` and `TOP POSTS`. This is not an exhaustive workbook inventory: historical exports also contain `DEMOGRAPHICS`. Names and layouts are versioned source observations, not a permanent LinkedIn schema.

| Format | Filename pattern | Profile name in filename |
|--------|------------------|--------------------------|
| **Current** | `AggregateAnalytics_{Profile}_{from}_{to}.xlsx` | Title Case with spaces, e.g. `Your Profile Name Here` |
| **Legacy** | `Content_{from}_{to}_{Profile}.xlsx` | camelCase, no spaces, e.g. `YourProfileNameHere` |

Daily ingest requires matching from/to dates. Historical ingest allows different from/to dates.

Configure `linkedin_profile_name` in bundle variable overrides to your LinkedIn display name. Either spaced (`Your Profile Name Here`) or compact (`YourProfileNameHere`) works; the pipeline normalizes both to the correct filename variants.

### Per-post analytics exports

| Format | Filename pattern | Sheets |
|--------|------------------|--------|
| **Current** | `SinglePostAnalytics_{Profile}_{post_id}.xlsx` | `Post analytics` (performance key/values + demographics table) |
| **Legacy** | `PostAnalytics_{ProfileNoSpaces}_{post_id}.xlsx` | `PERFORMANCE`, `TOP DEMOGRAPHICS` |

**Post snapshot identity:** In both supported post layouts, `analytics_date` stays null. Processing/upload times and category-specific Highlights windows do not establish an overall metrics as-of date. The notebook captures one workbook buffer and uses a versioned profile-plus-byte-checksum key. Sequential replay retains the first committed row; changed bytes create another source payload. Existing tables require the [reviewed migration](migrations/2026-12-03-post-source-snapshots.md). This is not a distributed exactly-once or acquisition-time guarantee.

## Sample shapes and notes

New post `performance_metrics` and `demographics_metrics` values use a JSON
object with `version: 1`, ordered `columns`, and ordered `rows` arrays. Missing
cells become `null`; repeated metric labels and partially missing demographic
rows remain present. Required post URL/date/time fields must each occur once.
Unknown populated sections or extra columns refuse instead of being discarded.
The [compatibility and validation note](migrations/2026-12-03-post-metrics-json.md)
covers older Python-dictionary strings. The [snapshot migration](migrations/2026-12-03-post-source-snapshots.md) covers sequential replay and its remaining concurrency/recovery limits.

- Profile daily totals: expected numeric columns for impressions, engagements, followers
- Per-post metrics: post id, timestamp, impressions, likes, comments, shares

## Where to find ingestion examples
- `src/linkedin_analytics_jobs/1. bronze ingestion/bronze daily ingest.ipynb` - daily Excel ingestion
- `src/linkedin_analytics_jobs/1. bronze ingestion/bronze historical ingest.ipynb` - historical batch ingest
- `src/linkedin_analytics_jobs/1. bronze ingestion/bronze post ingest.ipynb` - post-level ingest

## If you extend sources
- Document expected file layout and column names in this doc and add a notebook under `src/` showing how to ingest it.

## Configuration
- Landing schemas and volumes are defined in `resources/schemas.yml`.
- File-arrival triggers and ingest jobs are defined in `resources/jobs.yml`.

## Variables
- `landing_catalog`, `landing_content_daily_volume`, `landing_content_historical_volume`, `landing_posts_volume`, `landing_patch_volume`: landing storage locations.
- `ingestion_folder`, `processed_folder`, `errors_folder`: input/output folders for ingest.
- `bronze_*_table`: bronze table names used by ingestion notebooks.

## Reference
- Ingest notebooks: `src/linkedin_analytics_jobs/1. bronze ingestion/`
- Variable definitions: `resources/variables.yml`


## Revised contract and implementation gaps — 3 December 2026

- Retain original bytes and an acquisition manifest: checksum, profile/post
  identity, export selection, acquisition time and source version. An ingestion
  timestamp cannot reconstruct a missing acquisition timestamp.
- Keep account/day, post/day and cumulative snapshot grains distinct. Ranked
  exports are partial observations; absence is unknown, not zero. Do not add
  overlapping rankings or mix lifetime totals with selected-window events.
- Preserve revisions and verify post URL aliases. A completed day may change;
  follower gains alone do not establish net follower history or unfollows.
- Treat `processed`/`errors` as operational folders. Durable input/run/output
  records and reconciliation are still needed for failures between table writes
  and file movement. A folder move is not an atomic multi-table commit.
- The tutorial uses `content_historical`; this bundle's historical-volume default
  is `historical_daily`. Inspect `resources/variables.yml` and explicitly map the
  intended existing volume. Do not rename a live volume to follow an article.
- Use the workspace's supported managed storage, inspect parent and volume
  privileges, and retain independent input copies. Free Edition availability,
  quotas and storage options are not production guarantees.

These are acceptance requirements, not implemented guarantees. Bronze ingestion
still overwrites staging tables and moves files independently; silver notebook
zero-filling needs source-coverage validation. See [the prioritised backlog](TODO.md).
No fresh export, API integration or live Databricks run was exercised by this review.


### Daily-row parser correction

The historical, daily and POC readers now use `parse_daily_metrics` for
ENGAGEMENT and FOLLOWERS. It preserves the final dated row and missing metrics,
omits only entirely empty rows and explicitly labelled Total/Totals rows, and
refuses duplicate or missing dates. It accepts Excel date values and ISO
`YYYY-MM-DD` strings; localised date strings need an explicit adapter rather
than a guessed day/month order. Empty data and unknown footer layouts refuse.

The canonical helper is `src/linkedin_analytics_jobs/utils/daily_metrics.py`.
A matching helper cell is embedded before ingestion in each notebook so execution
does not depend on notebook `__file__` or import-path behaviour. Tests require the
embedded source to match. Synthetic XLSX tests cover missing metrics and footer-free
exports. This fixes row selection, not the remaining acquisition, table-write,
file-move or replay guarantees above; fresh workspace acceptance remains required.

## Existing pipeline post metadata

Post links, titles and text come from existing posts and patch tables. The job
seeds new identities with missing enrichment fields, preserves existing records
and refuses conflicting metadata before silver writes. It does not fetch public
pages. See [behavior, compatibility and native acceptance](migrations/2026-12-04-pipeline-post-metadata.md).

**Daily count updates:** missing input preserves known totals/follower counts; explicit values revise them. Typed schemas and invalid-target refusals replace inference. These are current-value projections with row-level provenance, not complete source history. See the [migration and recovery contract](migrations/2026-12-04-daily-count-writer.md).
