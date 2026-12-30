# Prepare an isolated development candidate

Start from the reviewed [target migration](migrations/2026-12-04-bundle-target-context.md)
and [coordinator recovery procedure](migrations/2026-12-04-coordinated-writer.md).
Existing installations require state/resource reconciliation before changing the
workspace root or schema. This guide does not authorize live deployment.

## Prerequisites

Use Databricks CLI >=0.283.0 and an explicitly selected workspace/profile.
Authenticate through [unified authentication](https://docs.databricks.com/aws/en/dev-tools/cli/authentication).
Deployment authentication and workflow `run_as` are separate. The workbook pipeline
does not need LinkedIn API credentials.

The [bundle](../resources/schemas.yml) creates schemas and volumes inside four
existing Unity Catalog catalogs. Check that the deployer can use the catalogs,
create the schemas and volumes and grant access. The defaults are `landing`,
`bronze`, `silver` and `gold`. To use other catalogs, set `landing_catalog`,
`bronze_catalog`, `silver_catalog` and `gold_catalog` in the private copy below.
Keep them distinct because the layers share a schema name and reuse table names.

The managed Excel notebooks use pandas from the runtime and openpyxl for
workbook reads. The [local tests](../tests/requirements.txt) use pandas 2.3.3
and openpyxl 3.1.5. For the original walkthrough, follow the
[standalone POC setup](data_sources.md#standalone-poc) instead.

## Private development settings

From the repository root, copy the [example](../variable-overrides.example.json) once.

```bash
cd databricks_linkedin_analytics
mkdir -p .databricks/bundle/dev
cp -n variable-overrides.example.json .databricks/bundle/dev/variable-overrides.json
```

Edit only the copy. Supply your SQL warehouse ID and replace `Your Profile Name Here`
with the name exactly as shown in a current export filename. For example, enter
`Alex McDonald` to match that spelling in current files and `AlexMcDonald` in
legacy files.

The managed pipeline accepts only `A–Z`, `a–z`, `0–9`, spaces, underscores,
periods and hyphens in `linkedin_profile_name`. See the
[profile name examples](data_sources.md#profile-names). The
[profile check](orchestration.md#execution-contract) rejects unsupported names
and the placeholder before claiming the run.

Git ignores the copy, but it stores plain text.
Keep credentials out of [bundle variables](../resources/variables.yml), rendered plans
and source control. Production requires the service principal's application ID in
`pipeline_runner`. The development target supplies its own unused value.

For private automation, pass `BUNDLE_VAR_linkedin_profile_name` and
`BUNDLE_VAR_warehouse_id` directly to the deployment process. These
[environment variables](https://docs.databricks.com/aws/en/dev-tools/bundles/variables)
take precedence over file overrides. Restrict access to job parameters, run output
and file lineage in the workspace.

## Validate before deployment

Replace `YOUR_DEV_PROFILE` with your authenticated development profile.

```bash
databricks bundle validate --target dev --profile YOUR_DEV_PROFILE
```

Inspect the resolved job paths, resource IDs, gold/dashboard context and input/output
locations. Dev selects `linkedin_dev`. Check resource prefixes, permission boundaries
and dependent resources for isolation. Custom gold table names require matching
dashboard parameter defaults.

Keep `ingestion_pause_status = PAUSED` throughout setup. This pauses the file
arrival jobs only. Monitor schedules are independent.

### Fresh installation

The default bundle includes all 11 [monitors](../resources/monitoring.yml).
Several sources are silver views or gold materialized views created by the
pipeline. Do not create placeholder tables under their names.

1. If the sources do not yet exist, prepare a separate initial plan for this
   empty development target with the monitor definitions omitted. In a private
   copy, temporarily exclude `resources/monitoring.yml` from the bundle's
   included resource files. Check the resolved plan contains no monitors.
   Keep the bundle name, target and workspace state path unchanged.
2. Validate and deploy that reviewed plan with the same profile. Use the
   deployed coordinator job ID to [initialise custody](migrations/2026-12-04-coordinated-writer.md).
   Check grants and the [three metadata inputs](migrations/2026-12-04-metadata-source-availability.md).
   Prepare the [landing folders](ingestion.md#landing-volume-setup) in all four
   volumes, even for a daily-only run. Under `content_daily`, `historical_daily`
   and `posts`, create `pending/`, `processed/` and `errors/`. Under `patch`,
   create `pending/posts/`, `processed/posts/` and `errors/posts/`.
3. Use an isolated daily workbook with both rankings populated for the first
   coordinated run. Verify the resulting bronze tables, silver tables and views,
   and gold materialized views. A post-only or historical-only batch may leave
   required daily sources absent.
4. Check [monitor compatibility and permissions](observability.md) for each
   actual object. Keep incompatible resources deferred pending review. Restore
   eligible monitor definitions, revalidate and check the same deployment state
   before applying. Verify queueing, failure notifications and recovery before
   enabling triggers.

### Existing installation

Keep installed monitors in the plan. Reconcile the source identities, monitor
history, grants, resource bindings and custody before deploying. Restore missing
historical sources from reviewed evidence. Never replace them with empty tables.
For either path, the deployment command for a validated development plan is
`databricks bundle deploy --target dev --profile YOUR_DEV_PROFILE`. Direct
notebook runs and partial repairs can bypass admission.

Production requires its own reviewed target and migration, an explicit run identity,
independent approval, resource/state custody and accepted recovery. Do not use a
production deployment as a test of whether development was isolated.

## Local checks

Run the [unit tests](../README.md#testing) from the bundle directory. Integration
tests need the pinned Spark/Delta environment in the
[CI workflow](../../.github/workflows/ci_cd_bundle.yml). They exercise local SQL and
notebook logic without authenticating to a workspace. Public CI performs neither
workspace validation nor deployment.

See [maintainability](maintainability.md), [orchestration](orchestration.md), and
[dashboard acceptance](dashboard_design.md).
