# Databricks LinkedIn Analytics bundle

This directory is the Databricks Asset Bundle for the LinkedIn analytics medallion pipeline (bronze → silver → gold → data product).

**Start here:** [docs/quickstart.md](docs/quickstart.md)

## Layout

- `src/linkedin_analytics_jobs/` — notebooks and SQL for bronze ingestion, silver transformation, gold modeling, and the dashboard
- `src/excel_ingestion_app/` — Streamlit app for Excel uploads to Unity Catalog
- `resources/jobs.yml` — coordinated bronze-to-dashboard writer and arrival dispatchers
- `resources/pipelines.yml` — gold `gold_create` pipeline
- `databricks.yml` — bundle targets (`dev`, `prod`)

## Getting started (CLI)

Use Databricks CLI 0.283.0 or newer. Follow the [quickstart](docs/quickstart.md) to authenticate and configure a private copy of the [example settings](variable-overrides.example.json). Read the [target migration](docs/migrations/2026-12-04-bundle-target-context.md) before deployment. Validate permissions, isolation and recovery in your own workspace.

Deployed resources come from `resources/*.yml` — for example the `linkedin coordinated pipeline` job in [`resources/jobs.yml`](resources/jobs.yml) and the `gold_create` pipeline in [`resources/pipelines.yml`](resources/pipelines.yml). This bundle does not define a template ETL pipeline or `resources/sample_job.job.yml`.

## Testing

Unit tests live in `tests/unit/` and do not need a Databricks workspace. They import application code by adding `src/` to `sys.path`.

From this directory:

```bash
uv sync
uv run pytest tests/unit
```

[Public CI](../.github/workflows/ci_cd_bundle.yml) runs `uv sync` at the repository root and `uv run pytest tests/unit` in this directory. A separate Spark/Delta job uses [the pinned integration dependencies](tests/requirements.txt). Both jobs use synthetic data and run without workspace credentials. Workspace validation and deployment happen separately.

## Documentation

Docs are high-level; implementation details live in notebooks, SQL, and YAML.

- Docs index: [`docs/README.md`](docs/README.md)
- Quickstart: [`docs/quickstart.md`](docs/quickstart.md)
- Architecture: [`docs/architecture.md`](docs/architecture.md)
- Orchestration: [`docs/orchestration.md`](docs/orchestration.md)
- Changelog: [`../CHANGELOG.md`](../CHANGELOG.md)

See [`CONTRIBUTING.md`](CONTRIBUTING.md) for how to propose changes.
