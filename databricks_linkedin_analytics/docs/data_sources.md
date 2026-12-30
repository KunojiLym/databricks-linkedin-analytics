# Data sources and contracts

Maps to the following posts in [Build Your Own LinkedIn Analytics](https://www.yzouyang.com/category/blog-series/build-your-own-linkedin-analytics/): 
- [Part 2: Choosing the Data Source](https://www.yzouyang.com/build-your-own-linkedin-analytics-part-2-choosing-the-data-source/) 
- [Part 3: Creating the Data Architecture](https://www.yzouyang.com/build-your-own-linkedin-analytics-part-3-creating-the-data-architecture/)

## Overview
This project ingests LinkedIn profile and content metrics from manually downloaded Excel workbooks. API acquisition is not implemented; an approved API integration would need its own eligibility, consent and permission checks. The repository includes example notebooks and configuration for both daily and historical ingestion.

## Relevant files
- Ingestion POC: `src/linkedin_analytics_jobs/0. poc/linkedin_pipeline_poc.ipynb`
- Landing schema and volumes: `resources/schemas.yml`
- Variable defaults: `resources/variables.yml`

## Standalone POC

The [original walkthrough](../src/linkedin_analytics_jobs/0.%20poc/linkedin_pipeline_poc.ipynb)
uses the legacy exports from Parts 2–4. Run it section by section in an
isolated workspace with copies of your files. It uses the `linkedin` schema
in `landing`, `bronze` and `silver`. Its landing volumes are `content_historical`,
`content_daily` and `posts`, each with `pending`, `processed` and `errors` folders.
The bundle uses `historical_daily` for the first volume by default.

Run cells 1–3 in order to install dependencies, define the daily parser and
create the widgets. Enter the compact name from your legacy filenames in
`LINKEDIN_PROFILE_NAME`, for example `AlexPatel`. Use the managed readers below
for current files. The POC can move unrecognised files to errors.

- For a fresh walkthrough, choose a legacy daily sample with rows in both TOP POSTS
  rankings. Cell 7 skips empty rankings. Without impressions, skip cells 14–15.
  Cell 31 needs both Silver tables from cells 27 and 29. Skip that preview if
  either table is missing.
- Cell 7 reads daily files from `landing.linkedin.content_daily`. The optional
  preview in cell 8 and reprocessing in cell 10 use `POC_DEV_SCHEMA`. Cell 10
  moves **all** processed and rejected daily files in that schema back to pending.
  Use `linkedin` for cell 7’s isolated copies. Choosing `linkedin_dev` targets a
  separate set of files.
- Run cell 7 before cell 14 to stage impressions. Run cell 13 before cells 14,
  22 and 24 for the HTML helpers. These examples make live requests. Cell 14
  appends to `bronze.linkedin.posts` and can duplicate posts on rerun.
- Set `POST_ID` to the digits in a processed filename (e.g. `123` in
  `PostAnalytics_AlexPatel_123.xlsx`) for cells 17–23. Cell 24 processes pending
  files without the sample.
- Cell 36 joins the posts and post details from cells 14 and 24 to the separate
  TSV table imported in [Part 4](https://www.yzouyang.com/build-your-own-linkedin-analytics-part-4-ingesting-data/).
  Import it as `bronze.linkedin.linkedin_patch` or skip that example.

## Data contracts
- Landing files are expected in the `content_daily`, `historical_daily`, `posts`, and `patch` volumes (see `variables.yml` defaults)
- Bronze tables are named via variables in `resources/variables.yml` (e.g., `bronze_profile_metrics_table`, `bronze_post_metrics_table`)

### Excel cells in the bronze notebooks

The managed [workbook reader](../src/linkedin_analytics_jobs/utils/workbook_routing.py)
opens each LinkedIn export once with `pd.ExcelFile`. It skips the first two
rows of FOLLOWERS and TOP POSTS. An Excel error or formula in the rows being
imported rejects the export before writing. This prevents a broken ranking
from looking empty and clearing a day's saved results.

Manual patches may contain formulas. Save the recalculated workbook before
uploading it. The patch reader uses saved results and rejects errors or
missing results. It cannot recalculate a formula or tell if its value is stale.

Empty cells remain missing. The readers preserve text such as `NA`, `None`,
`NULL` and `N/A` in titles and content. They reject these strings in post
URLs, patch links, daily counts and ranking counts.

### Daily and historical content exports

Both readers use `ENGAGEMENT` and `FOLLOWERS`. Daily ingestion also uses
`DISCOVERY` and `TOP POSTS`. Historical exports may include unused sheets
such as `DEMOGRAPHICS`.

| Format | Filename pattern | Profile name in filename |
|--------|------------------|--------------------------|
| **Current** | `AggregateAnalytics_{Profile}_{from}_{to}.xlsx` | With spaces, e.g. `Alex Patel` |
| **Legacy** | `Content_{from}_{to}_{Profile}.xlsx` | Without spaces, e.g. `AlexPatel` |

The filename dates must be valid and in ascending order. Daily ingest requires
one reporting day. Both dated sheets and any DISCOVERY date range must agree
with that day before the first write. Historical ENGAGEMENT and FOLLOWERS rows
must fall within the inclusive filename range. The sheets can have different
gaps. The follower total above the header can reflect a later extraction date.
TOP POSTS publication dates describe when posts were published.

Before the first write for a workbook, both readers check the required count
columns and values in ENGAGEMENT and FOLLOWERS. The daily reader also checks
DISCOVERY and both TOP POSTS rankings. A missing ranking sheet is invalid.
An empty ranking with the expected headings is valid. A failure after writes
begin still requires reconciliation.

### Profile names

Set `linkedin_profile_name` in your [private settings](quickstart.md#private-development-settings)
to the exact spelling and spacing in your current exports, for example
`Alex McDonald` or `Hana de Silva`. The managed readers remove spaces for legacy
filenames. Compact input such as `AlexPatel` still works for simple names.
The profile check rejects the template value
`Your Profile Name Here` and its compact form.

The managed readers accept letters `A–Z` and `a–z`, digits `0–9`, spaces,
underscores, periods and hyphens. For example, `Anne-Marie Lee` and
`John A. Smith` work. Names with accented letters, apostrophes or non-Latin
characters, such as `José Silva`, `Alex O’Neill` or `李 明`, are currently unsupported.

The upload app can accept an `AggregateAnalytics` filename containing one of
these names. The managed job still checks the configured profile before
processing any files. Changing only the spelling in your settings prevents
the reader from matching the original filename.

### Per-post analytics exports

Post URLs and patch source URLs must be HTTP or HTTPS links with a host
and no whitespace. The same check applies to a supplied patch destination
(`true_url`). Leave it blank to retain the existing link. Markers such as
`N/A` remain valid in titles and content. Store each link exactly as supplied.
A separate date and clock define publication time. Convert
explicit offsets to UTC, including a possible change of calendar day. A clock
without a zone retains the existing UTC assumption. The reader accepts Excel
clock cells, AM/PM or 24-hour clocks, UTC, GMT, Z and numeric offsets such as
+08:00. Unsupported labels such as SGT or PDT require review. Use a complete
calendar date with no conflicting time. Daily reporting dates remain separate.

| Format | Filename pattern | Sheets |
|--------|------------------|--------|
| **Current** | `SinglePostAnalytics_{Profile}_{post_id}.xlsx` | `Post analytics` (performance key/values + demographics table) |
| **Legacy** | `PostAnalytics_{ProfileNoSpaces}_{post_id}.xlsx` | `PERFORMANCE`, `TOP DEMOGRAPHICS` |

The [POC](../src/linkedin_analytics_jobs/0.%20poc/linkedin_pipeline_poc.ipynb)
demonstrates the legacy layout. Its sample and batch steps use each workbook’s
`Post Date` and `Post Publish Time`. A Highlights window describes a category.
The POC retains the first window’s end in its legacy `analytics_date` field
when available. With no Highlights it stores a null date. Replaying that URL
without Highlights updates the same undated row. A dated window stays separate.

The filename matcher uses the supplied spacing. The snapshot writer preserves
the original v1 profile spelling for replay. For example, use `Alex McDonald`
in the current filename even though `source_profile` stores `Alex Mc Donald`.
The [snapshot guide](migrations/2026-12-03-post-source-snapshots.md) explains why.

**Managed post snapshots** keep `analytics_date` null in both layouts. Processing/upload times and category-specific Highlights windows do not establish an overall metrics as-of date. The notebook captures one workbook buffer and uses a versioned profile-plus-byte-checksum key. Sequential replay retains the first committed row; changed bytes create another source payload. Existing tables require the [reviewed migration](migrations/2026-12-03-post-source-snapshots.md). This is not a distributed exactly-once or acquisition-time guarantee.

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

Bronze replaces date-specific staging projections. Silver retains the stages
and leaves missing ranked observations unknown. File moves and separate table
writes still need reconciliation. See [the prioritised backlog](TODO.md).

### Daily-row parser correction

The historical, daily and POC readers now use `parse_daily_metrics` for
ENGAGEMENT and FOLLOWERS. It preserves the final dated row and missing metrics,
omits only entirely empty rows and explicitly labelled Total/Totals rows, and
refuses duplicate or missing dates. The parser accepts Excel calendar dates, ISO dates and LinkedIn's
month-first M/D/YYYY text. Unknown date layouts and empty data are rejected.
The readers accept integer cells and exact decimal integer text. Signed
engagement and new follower counts are preserved as reported, including text cells.

The managed readers also require nonnegative impressions and reach. Managed
daily ingestion checks that both TOP POSTS date headers follow the same export
layout. The standalone POC reads the rankings by position.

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
