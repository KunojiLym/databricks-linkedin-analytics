# Changelog

## 2026-12-30 — Public CI and private deployment

- Keep v1 post snapshot IDs stable on replay while matching the spacing in current filenames. The upload app now accepts periods and hyphens in legacy profile names.
- Explain empty rankings in the standalone walkthrough, missing publication dates and the change from separate jobs to one coordinated writer.

- Check publication dates against earlier posts before writing a daily workbook. A conflicting date for the same URL leaves the workbook pending for review.
- Preserve profile spacing in current export filenames. Clarify the standalone notebook sequence and link all 12 [blog entries](databricks_linkedin_analytics/docs/mapping.yml) to their project files.
- Check that public CI invokes both test suites, including the integration command.

- Public CI runs unit and local Spark/Delta tests. Each developer validates and deploys privately with [their own workspace settings](databricks_linkedin_analytics/docs/quickstart.md).
- Replaced personal examples with synthetic data and reduced identifying details in ingestion messages.
- Cached Python dependencies and Delta JARs while keeping the root and bundle project builds in CI.
- Documented catalog prerequisites and [standalone POC setup](databricks_linkedin_analytics/docs/data_sources.md#standalone-poc). The preview keeps its own schema and replaying a post with no Highlights updates the same undated row. Only the POC needs Beautiful Soup for HTML lookups.

- Support both LinkedIn workbook layouts, month-first dates, integer text, signed engagements and typed post times. See [data sources](databricks_linkedin_analytics/docs/data_sources.md).
- Read widget values consistently, confirm rejected-file moves and stop on catalog or storage failures. Ignore blank patch updates and require HTTP or HTTPS links in post and patch URL fields.
- Check all three metadata sources before admitting a run. See [first-time setup and recovery](databricks_linkedin_analytics/docs/migrations/2026-12-04-metadata-source-availability.md).

- Validate report dates before daily and historical writes. Preserve signed follower counts and stop on stored negative impressions.
- Check calendar dates and profile names consistently. Reject invalid post identities before archival and convert explicit clock offsets to UTC.
- Check all required worksheets before writing counts. Reject unsupported post timezone labels and retain UTC conversion for explicit offsets.
- Allow compound destination names such as `post_updates` while rejecting standalone SQL keywords.
- Parse all imported sheets from one captured copy of each LinkedIn export. Reject errors and formulas in imported rows, skip unused headings and keep literal text. Manual patches can use saved formula results.
- Show the failing worksheet or step when rejecting a file. See the [landing folders and troubleshooting guide](databricks_linkedin_analytics/docs/ingestion.md).
- Use each workbook’s own publication date and time in the [POC](databricks_linkedin_analytics/src/linkedin_analytics_jobs/0.%20poc/linkedin_pipeline_poc.ipynb).
- Check the export profile and configured bronze and silver destinations before claiming a run.
- Clarify [first installation](databricks_linkedin_analytics/docs/quickstart.md) when monitor sources do not yet exist.

## 2026-12-04 — Ranked-post projections

- Refuse replacement in the daily upload app, reject unsafe paths and missing destination configuration, and stop on uncertain acknowledgements; distinguish landing from processing. See [upload acceptance](databricks_linkedin_analytics/docs/migrations/2026-12-04-upload-custody.md). Align the contribution roadmap and optional Genie guidance with implemented data grains and remaining native gates.

- Profile retained workbook records and post metadata as full-table snapshots; align incident guidance with coordinated recovery. Review the [monitor migration](databricks_linkedin_analytics/docs/migrations/2026-12-04-observability-profiles.md) before applying.

- Bind dashboard datasets to the deployed gold namespace, require explicit production runner identity, and stabilize deployment state; see the [target migration](databricks_linkedin_analytics/docs/migrations/2026-12-04-bundle-target-context.md).

Preserve partial TOP POSTS rows with typed nullable fields, replace empty rankings
and remove stale silver rows only within the selected report date. Retain source
stages for recovery; refuse incompatible schemas and ambiguous keys. Gold retains
engagement-only rows and unknown counts without residual estimates or zero filling.
Native migration and coordinated acquisition/recovery remain required.

All notable changes to this repository will be documented in this file.

Format follows a simple dated "YYYY-MM-DD" style. Add a dated section when changes are merged; use `Unreleased` only if you later adopt a formal release workflow.

## [2026-12-04]

### Fixed
- Route managed ingestion through one queued coordinator with a durable unfinished-run hold; refuse configuration fallbacks and propagate uncertain metadata patch writes/moves. Triggers default to paused and retries are disabled pending native acceptance. [Migration](databricks_linkedin_analytics/docs/migrations/2026-12-04-coordinated-writer.md).
- Separate dashboard profile totals from ranked-post observations; correct filtered aggregates, peak rates, metadata visibility/text rendering and publication filter scope. [Migration](databricks_linkedin_analytics/docs/migrations/2026-12-04-dashboard-grain.md).
- Preserve follower-only profile dates and complete observed-date dimension coverage; keep unverified UTC/SGT projections null with an explicit status. [Migration](databricks_linkedin_analytics/docs/migrations/2026-12-04-gold-date-time-semantics.md).
- Refuse missing configured posts, patch or details sources before enrichment publication; retain explicit empty-source support. [Migration](databricks_linkedin_analytics/docs/migrations/2026-12-04-metadata-source-availability.md).
- Stop post enrichment on missing or invalid source/destination widgets instead of silently selecting default tables.
- Preserve partial DISCOVERY members-reached observations with explicit nullable bigint writes; reject ambiguous sheets and incompatible targets before dispatch. [Migration](databricks_linkedin_analytics/docs/migrations/2026-12-04-discovery-counts.md).
- Seed post identities from both ranking blocks of the current workbook before confirming its archive move; remove retained-stage metadata scans and require the configured posts-table destination.
- Use Python 3.10-compatible f-strings in the configured daily notebook; actual notebook integration tests now run on Python 3.11 CI.
- Preserve known daily totals/follower counts on partial exports with explicit bigint schemas; refuse ambiguous targets and stop routing after possible writes. [Migration and recovery](databricks_linkedin_analytics/docs/migrations/2026-12-04-daily-count-writer.md).
- Preserve multiple legacy category Highlights windows without rejecting valid workbooks or inventing a global analytics date; existing inferred dates require candidate-table replay and review. [Migration](databricks_linkedin_analytics/docs/migrations/2026-12-03-post-source-snapshots.md).
- Use exact source URLs for gold post identities, preserving distinct observations even when canonical metadata links match; retain unknown publication dates.
- Reuse existing pipeline post/patch metadata without public-page fetches; preserve missing values, retain patch-only posts, avoid replay appends and refuse conflicting metadata. [Compatibility and acceptance](databricks_linkedin_analytics/docs/migrations/2026-12-04-pipeline-post-metadata.md).

## [2026-12-03]

### Fixed
- Capture and key post workbooks by profile/bytes, retain first-commit snapshots on sequential replay, preserve unknown analytics dates, and use explicit Spark types. Refuse unmigrated targets and stop routing after uncertain writes/moves; add real local Delta tests. [Migration and limits](databricks_linkedin_analytics/docs/migrations/2026-12-03-post-source-snapshots.md).
- Preserve post metric rows, repeated labels and missing values in versioned JSON; reject ambiguous identity fields and unsupported populated sections before writes. See the [payload compatibility note](databricks_linkedin_analytics/docs/migrations/2026-12-03-post-metrics-json.md). Existing rows are not rewritten.
- Preserve final daily rows and missing engagement/follower metrics; explicitly validate dates and footer labels before table writes. Add synthetic XLSX and notebook-helper parity regressions. No live migration.

### Documentation
- Align the source contract with the tutorial review, correct the production-readiness claim, document volume-name differences and prioritise snapshot, coverage and crash-recovery acceptance gaps. No live pipeline or schema change.

## [2026-08-27]

### Fixed
- **Getting started**: Root and quickstart deploy snippets now `cd databricks_linkedin_analytics` before `databricks bundle deploy`, so clone-and-follow from the repository root finds `databricks.yml`.
- **CLI auth**: Replaced leftover `databricks configure --token` with `databricks auth login --host <workspace-url>`; PAT / env vars remain optional.
- **Bundle README and pyproject**: Replaced leftover DAB Python template copy (sample job, template ETL pipeline name, `(2025)` title, missing `databricks_linkedin_analytics.main` package) with accurate pointers to `docs/quickstart.md`, `resources/jobs.yml`, and `resources/pipelines.yml`. Inner hatch packaging now ships `src/linkedin_analytics_jobs` and `src/excel_ingestion_app`.
- **POC path**: Corrected `docs/data_sources.md` and `docs/mapping.yml` to `src/linkedin_analytics_jobs/0. poc/linkedin_pipeline_poc.ipynb`.
- **Blog pointer**: Quickstart now links Part 8 (orchestration); Part 10 is observability.
- **CI docs**: Documented that unit tests always run; bundle validate/deploy run only when Databricks secrets are set.

---

## [2026-06-20]

### Added
- **Dual-format LinkedIn Excel ingestion**: Support for current `AggregateAnalytics_{Profile}_{date}_{date}.xlsx` alongside legacy `Content_{date}_{date}_{Profile}.xlsx` in the Streamlit app, bronze daily/historical ingest notebooks, and shared `pipeline_utils` helpers.
- **SinglePostAnalytics post exports**: Support for `SinglePostAnalytics_{Profile}_{id}.xlsx` (single `Post analytics` sheet) alongside legacy `PostAnalytics_{Profile}_{id}.xlsx` (`PERFORMANCE` + `TOP DEMOGRAPHICS`).
- **Unit tests**: Additional cases for new filename patterns and `match_content_filename` / `match_post_filename` helpers (26 tests total).

### Changed
- **Dashboard refresh**: `LinkedIn Statistics.lvdash.json` aligned with the daily-use dashboard layout; dataset queries now target `gold.linkedin.fct_daily_profile_statistics` and `gold.linkedin.fct_daily_post_statistics`.
- **Profile name handling**: `LINKEDIN_PROFILE_NAME` accepts Title Case names with spaces (validated separately from SQL-safe bundle parameters).

### Fixed
- **Post ingest**: Corrected `post_timedelta_str` reference on the legacy `PostAnalytics` path.
- **Post patch ingest**: Fixed default-fallback variable name (`BRONZE_POST_PATCH_TABLE`).

### Documentation
- Updated `docs/data_sources.md` and `docs/dashboard_design.md` for new export formats and dashboard gold-table mapping.

---

## [2026-02-19]

### Added
- **Excel Ingestion App**: Implemented a Streamlit-based Databricks App for multi-file Excel uploads to Unity Catalog.
- **Genie Space**: Instructions for manually deploying Databricks Genie for AI-powered data analytics.
- **Modular Architecture**: 
    - Created `excel_validator.py` and `file_validation.py` for ingestion logic in App `utils` folder.
    - Centralized pipeline helpers in `pipeline_utils.py` in Jobs `utils` folder for parameter handling and time-series date filling.
- **Unit Testing Framework**: Implemented 14 tests using `pytest` and `unittest.mock` for local-first verification. Fixed argument order in `test_pipeline_utils.py` to prevent CI failures in strictly-typed environments.
- **CI/CD Integration**: Added GitHub Actions workflow for automated bundle validation and test execution. Hardened CI workflow with conditional step execution for safer OSS fork support.
- **Package Standardization**: Added `__init__.py` files across all directories for proper Python packaging.
- **Dashboards**: Created "Content Deep Dive" and "Engagement Analysis" pages.

### Refactored
- **Resource Management**: Extracted application-specific configurations into a dedicated `resources/apps.yml`.
- **Notebook Synchronization**: Patched silver transformation notebooks to use centralized utilities with robust pathing.

### Maintainability & CI/CD
- **Centralized Secrets**: Optimized GitHub Actions to use job-level environment variables for Databricks authentication.
- **Graceful CI**: Configured workflow steps to automatically skip host-dependent validation in forked repositories while maintaining 100% unit test coverage for all contributors.

### Documentation
- Significant updates to `README.md`, `quickstart.md`, and `maintainability.md` covering new testing patterns and development workflows.

---

## [2026-02-18]

### Added
- AI coding assistants support documentation and configuration files: [AGENTS.md](AGENTS.md) for quick reference and [docs/AGENTS.md](databricks_linkedin_analytics/docs/AGENTS.md) for comprehensive setup guide
- Tool-specific configuration files: `.copilotignore` (GitHub Copilot scope) and `.cursorrules` (Cursor AI rules)
- Support for 5 AI coding assistants: GitHub Copilot, Cursor, Claude Code, Codex, and JetBrains AI Chat
- Setup instructions in [docs/AGENTS.md](databricks_linkedin_analytics/docs/AGENTS.md) covering project context, tool-specific configurations, prompting patterns for notebooks/SQL/YAML/markdown, and best practices
- Clarified ingestion documentation: Bronze layer ingests from landing volume (Excel files manually uploaded); actual download from LinkedIn analytics interface is external to this repository
- Enhanced [docs/ingestion.md](databricks_linkedin_analytics/docs/ingestion.md) with landing volume setup guide and clarified scope boundaries

---

## [2026-02-14]

### Added
- Monitoring resources, email notification configuration, and related pipeline/job variables.
- Additional .gitignore rules.

### Fixed
- Default support email now uses the workspace user email to ensure notification delivery.

---

## [2026-01-19] - Initial docs consolidation

### Added
- Initial set of high-level docs and changelog file.

---

How to use this file
- For small documentation or code changes, add an entry under the latest dated section with a concise description.
- If you later adopt a release workflow, use an `Unreleased` section and move items into a dated section when you tag a release.

Example entry
- `### Fixed\n- Corrected variable name in resources/variables.yml`
