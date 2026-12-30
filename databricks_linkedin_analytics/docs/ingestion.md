# Ingestion (Bronze layer)

Maps to the following posts in [Build Your Own LinkedIn Analytics](https://www.yzouyang.com/category/blog-series/build-your-own-linkedin-analytics/): 
- [Part 3: Creating the Data Architecture](https://www.yzouyang.com/build-your-own-linkedin-analytics-part-3-creating-the-data-architecture/)
- [Part 4: Ingesting Data](https://www.yzouyang.com/build-your-own-linkedin-analytics-part-4-ingesting-data/) 

## Goals of the bronze layer
- Ingest Excel files from the landing volume (assumed already downloaded from LinkedIn analytics interface)
- Capture raw data as-is with minimal transformation
- Keep ingestion idempotent and traceable (source filename, load timestamp, status)

## Notebooks and flows

**Note:** This repository covers ingestion from the landing volume into bronze. Excel files are assumed to be already downloaded from the LinkedIn analytics interface and placed in the landing volume (external process, not covered here).

- Daily ingest: `src/linkedin_analytics_jobs/1. bronze ingestion/bronze daily ingest.ipynb`
  - Steps: discover Excel files in landing volume pending folder → parse Excel → normalize columns → write Delta table → move file to processed folder
- Historical ingest: `bronze historical ingest.ipynb` — larger files and backfill patterns
- Post ingest and patching: `bronze post ingest.ipynb` and `bronze post patch ingest.ipynb`

## Design patterns
- Use Delta for ACID and upsert operations
- Include a `_metadata` or `ingestion_audit` columns to track source path and ingestion status
- Post details use profile/byte-checksum source identities for sequential replay; see the [migration and single-writer limits](migrations/2026-12-03-post-source-snapshots.md). A nullable post/date pair is not a reliable snapshot identity.

## Landing volume setup

The [coordinated job](orchestration.md) scans all four input folders on every
run. Prepare them even if you only have a daily export. The paths below are
relative to `/Volumes/<landing_catalog>/<schema>/` and use the bundle
[defaults](../resources/variables.yml).

| Volume | Upload here | Processed | Rejected |
| --- | --- | --- | --- |
| `content_daily` | `pending/` | `processed/` | `errors/` |
| `historical_daily` | `pending/` | `processed/` | `errors/` |
| `posts` | `pending/` | `processed/` | `errors/` |
| `patch` | `pending/posts/` | `processed/posts/` | `errors/posts/` |

The tutorial calls the historical volume `content_historical`. Check your
resolved volume names and follow the [quickstart](quickstart.md) before
uploading files. Keep original exports separately. Use the managed job for
ingestion. The POC is a standalone example with its own file moves.

## Troubleshooting

- For a missing file, check the input folder above and the
  [filename pattern](data_sources.md#daily-and-historical-content-exports).
- File numbers describe progress within one notebook’s pending list. The upload
  app and each notebook count separately. The order in the errors folder can
  differ. Inspect the rejected batch privately using the worksheet or step in
  the log. For TOP POSTS, check both sets of headings and the values below them.
- If a TOP POSTS publication date conflicts with an existing date for the same
  URL, the daily task stops before writing any rows for that workbook. Leave
  it pending, compare the dates with earlier exports and follow the
  [recovery procedure](migrations/2026-12-04-coordinated-writer.md). A reporting
  date can change from file to file without changing when a post was published.
  If the original post has no publication date, later imports leave it blank.
  See the [insert-only behaviour](migrations/2026-12-04-pipeline-post-metadata.md#current-workbook-identity-seeding).
- If a write or move is uncertain, preserve the files and
  [reconcile the run](migrations/2026-12-04-coordinated-writer.md) before retrying.

## Configuration
- Ingest jobs and file-arrival triggers live in `resources/jobs.yml`.
- Landing volumes and schemas are defined in `resources/schemas.yml`.

## Variables
- `landing_catalog`, `landing_content_daily_volume`, `landing_content_historical_volume`, `landing_posts_volume`, `landing_patch_volume`: landing storage locations.
- `ingestion_folder`, `processed_folder`, `errors_folder`, `post_patch_subfolder`: input/output folders for ingest.
- `bronze_*_table`: bronze table names produced by ingestion.

## Reference
- Ingest notebooks: `src/linkedin_analytics_jobs/1. bronze ingestion/`
- Job triggers: `resources/jobs.yml`

## Existing pipeline post metadata

Post links, titles and text come from existing posts and patch tables. The job
seeds new identities directly from both TOP POSTS blocks of each current daily
workbook before its confirmed archive move, preserves existing records
and refuses conflicting metadata before silver writes. It does not fetch public
pages or scan retained ranking stages for metadata. The daily job requires the
configured BRONZE_POSTS_TABLE destination. See [behavior, compatibility and native acceptance](migrations/2026-12-04-pipeline-post-metadata.md).

Daily and historical count writes preserve known values when incoming counts are missing. Existing incompatible schemas require the [count-writer migration](migrations/2026-12-04-daily-count-writer.md); uncertain writes/moves stop for reconciliation. Ranked-post replacement has its [separate migration](migrations/2026-12-04-ranked-post-projections.md); DISCOVERY now has a [validated nullable-count parser/writer](migrations/2026-12-04-discovery-counts.md). Native migration and whole-file recovery remain open.
