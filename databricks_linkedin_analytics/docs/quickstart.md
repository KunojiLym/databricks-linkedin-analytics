# Prepare an isolated development candidate

Start from the reviewed [target migration](migrations/2026-12-04-bundle-target-context.md)
and [coordinator recovery procedure](migrations/2026-12-04-coordinated-writer.md).
Existing installations require state/resource reconciliation before changing the
workspace root or schema. This guide does not authorize live deployment.

## Prerequisites

Use Databricks CLI >=0.283.0 and an explicitly selected workspace/profile.
Authenticate through [unified authentication](https://docs.databricks.com/aws/en/dev-tools/cli/authentication);
deployment authentication and workflow run_as are separate. The workbook pipeline
does not need LinkedIn API credentials.

From the repository root, enter databricks_linkedin_analytics. Review
[variables](../resources/variables.yml); provide nonsecret target values in
.databricks/bundle/<target>/variable-overrides.json or the documented variable
mechanisms. Keep credentials out of overrides, source control and rendered plans.
The production pipeline_runner is the service principal's application ID.

## Validate before deployment

Run databricks bundle validate --target dev, then inspect the resolved job paths,
resource IDs, gold/dashboard context and input/output locations. Defaults are
starting configuration, not proof of isolation. Dev selects linkedin_dev; native
resource prefixes, permission boundaries and all dependent resources still need
inspection. Custom gold table names require matching dashboard parameter defaults.

Keep ingestion_pause_status = PAUSED. Verify native grants, intentionally initialized
sources, pending/processed/errors folders and the operator-initialized control row.
Once the isolated plan is reviewed, databricks bundle deploy --target dev applies
it. Deployment success is not permission to start jobs or enable triggers; complete
the native queue, failure, notification and recovery checks first. Direct notebook
runs and partial repairs can bypass coordinator admission and are not unattended
alternatives.

Production requires its own reviewed target and migration, an explicit run identity,
independent approval, resource/state custody and accepted recovery. Do not use a
production deployment as a test of whether development was isolated.

## Local checks

Run uv sync and uv run pytest tests/unit from the bundle directory. Integration
tests need the pinned Spark/Delta environment in the
[CI workflow](../../.github/workflows/ci_cd_bundle.yml). They exercise local SQL and
notebook logic without authenticating to a workspace. Credentialed bundle validation
may be skipped in CI; inspect that step's actual result.

See [maintainability](maintainability.md), [orchestration](orchestration.md), and
[dashboard acceptance](dashboard_design.md).
