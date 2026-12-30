# Architecture - Reference overview

Maps to the following posts in [Build Your Own LinkedIn Analytics](https://www.yzouyang.com/category/blog-series/build-your-own-linkedin-analytics/): 
- [Part 2: Choosing the Data Source](https://www.yzouyang.com/build-your-own-linkedin-analytics-part-2-choosing-the-data-source/) 
- [Part 3: Creating the Data Architecture](https://www.yzouyang.com/build-your-own-linkedin-analytics-part-3-creating-the-data-architecture/)

## Purpose
This page describes the medallion architecture used in this project (Landing -> Bronze -> Silver -> Gold), the orchestration components, and where artifacts live in the repository.

## Repo references
- `databricks_linkedin_analytics/databricks.yml` - bundle targets and deployment settings
- `databricks_linkedin_analytics/resources/*.yml` - pipelines, jobs, dashboards, variables
- `databricks_linkedin_analytics/src/` - ingestion, transformation notebooks and SQL for modeling

## Components
- Databricks Workspace: notebooks and jobs are deployed via the bundle
- Landing (raw files): LinkedIn Excel workbooks stored in landing volumes
- Bronze: Delta tables for counts and post metadata, plus staging tables for each daily ranking
- Silver: cleaned and consolidated tables (impressions, engagements, posts, profiles)
- Gold: dimensional and fact tables for consumption by dashboards
- Orchestration: Databricks jobs and pipelines configured in `resources/jobs.yml` and `resources/pipelines.yml`

## Where to find code
- Bronze ingestion notebooks: `src/linkedin_analytics_jobs/1. bronze ingestion/`
- Silver transformation notebooks: `src/linkedin_analytics_jobs/2. silver transformation/`
- Gold modeling SQL: `src/linkedin_analytics_jobs/3. gold modelling/pipeline_gold_create/`
- Dashboards: `src/linkedin_analytics_jobs/4. data product/LinkedIn Statistics.lvdash.json`

## Diagrams
- Recommended: add `docs/images/architecture.svg` for a visual overview. For quick diagrams you can use Mermaid diagrams inline.

## Deployment model
The managed pipeline uses a Databricks Asset Bundle. Follow the [quickstart](quickstart.md)
for prerequisites, private settings and the first deployment. The [standalone POC](data_sources.md#standalone-poc)
uses the original tutorial layout.

## Configuration
- Bundle targets and workspace wiring live in `databricks_linkedin_analytics/databricks.yml`.
- Orchestration, pipelines, dashboards, and monitoring are defined in `databricks_linkedin_analytics/resources/*.yml`.

## Variables
- Core environment settings (catalogs, schemas, volumes, table names, monitoring) are defined in `databricks_linkedin_analytics/resources/variables.yml`.
- Per-target overrides can be supplied via `.databricks/bundle/<target>/variable-overrides.json` (see `docs/quickstart.md`).

## Reference
- Orchestration: `databricks_linkedin_analytics/resources/jobs.yml`, `databricks_linkedin_analytics/resources/pipelines.yml`
- Monitoring: `databricks_linkedin_analytics/resources/monitoring.yml`
- Dashboards: `databricks_linkedin_analytics/resources/dashboards.yml`

This page should be used as the high-level starting point for new contributors and operators.
