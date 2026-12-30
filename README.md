# Personal LinkedIn Analytics on Databricks: A Reference Data Pipeline

A compact, code-first reference implementation of a LinkedIn analytics medallion pipeline for Databricks. The documentation is intentionally high-level — the notebooks, SQL, and YAML resource files are the authoritative source of implementation details.

This repo contains a Databricks asset bundle (`databricks_linkedin_analytics/`) with notebooks for ingestion, transformation, and modeling plus resource manifests for jobs, pipelines, and dashboards.

## Review status — 3 December 2026

This is a learning/reference implementation, not an accepted production deployment.
The updated tutorial source contract exposes remaining snapshot, coverage and
retry-recovery gaps. Read [data sources and contracts](databricks_linkedin_analytics/docs/data_sources.md)
and the [prioritised follow-up](databricks_linkedin_analytics/docs/TODO.md) before
running against valuable data. The current fix preserves dated engagement/follower rows instead of deleting the last row or dropping missing metrics. It does not deploy or rewrite live tables.

## Quick navigation
- Docs index (recommended starting point): `databricks_linkedin_analytics/docs/README.md`
- Quickstart (deploy & run): `databricks_linkedin_analytics/docs/quickstart.md`
- Code and artifacts: `databricks_linkedin_analytics/src/` and `databricks_linkedin_analytics/resources/`
- Contributing: `databricks_linkedin_analytics/CONTRIBUTING.md`
- TODO / prioritized tasks: `databricks_linkedin_analytics/docs/TODO.md`
- Changelog: `CHANGELOG.md`

## Test the project

Pull requests and pushes to `main` run [unit tests and a separate local Spark/Delta suite](.github/workflows/ci_cd_bundle.yml). Both use synthetic inputs. Public CI has no Databricks credentials and never deploys.

Run the unit tests from the repository root with [uv](https://docs.astral.sh/uv/).

```bash
uv sync
cd databricks_linkedin_analytics
uv run pytest tests/unit
```

## Prepare your own workspace

Follow the [quickstart](databricks_linkedin_analytics/docs/quickstart.md) to supply your own LinkedIn profile name and SQL warehouse ID privately. Review the [target migration](databricks_linkedin_analytics/docs/migrations/2026-12-04-bundle-target-context.md) before validating or deploying with Databricks CLI 0.283.0 or newer.

## Repository guidance
- Code-first: open the notebooks in `databricks_linkedin_analytics/src/` and SQL files under `src/.../3. gold modelling/` for concrete logic.
- Keep docs short: `databricks_linkedin_analytics/docs/` contains high-level guidance and pointers; follow the documentation hygiene rules in `databricks_linkedin_analytics/docs/documentation_hygiene.md`.
- When changing configuration or behavior, add a short entry under the latest dated section in `CHANGELOG.md`.

## Support
- Open a GitHub issue for bugs or feature requests and tag the area (ingestion, transformation, modeling, orchestration).

## License
- See `LICENSE` for license details.
