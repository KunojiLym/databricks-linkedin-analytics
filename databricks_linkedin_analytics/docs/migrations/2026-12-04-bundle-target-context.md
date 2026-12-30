# Bundle target identity and dashboard context migration

Status: candidate only; no live deployment, binding, data move or credential change.

## Changed contract

The old dashboard identifier parameters defaulted every dataset to gold.linkedin,
even when the deployed gold resources used another schema.
[Dashboard resources](../../resources/dashboards.yml) now set dataset_catalog and
dataset_schema from the gold configuration and resolved schema resource. Queries
retain table-name parameters but remove catalog/schema parameters. CLI 0.283.0 is
the minimum supporting these fields; the bundle declares that minimum. Older
local CLI schema output is not evidence that these fields are unsupported.

[Targets](../../databricks.yml) now use linkedin_dev as the development schema
input, keep its deployment lock enabled, and select main for the production branch
check. Production's workspace root is /Workspace/Shared/.bundle/<bundle>/<target>,
independent of the deploying user. Its monitoring folder is also shared. The
pipeline_runner variable has no global default: production requires the actual
service-principal application ID. Dev supplies an unused empty value because it
does not configure service-principal run_as. Authentication of the deploying
identity is separate; no OAuth secret belongs in bundle variables. The unused
client_id and client_secret declarations were removed.

## Before applying to an existing installation

1. Keep triggers paused and drain writers, queues and repairs. Capture bundle
   version, resolved target configuration, current resource IDs, state/root paths,
   data and volume locations, permissions, dashboard JSON and control-row history.
   Changing the root or schema can address a different deployment and new data.
   Do not deploy to the new root hoping that existing resources will move.
2. Select one authoritative production deployment identity and state location.
   Prepare reviewed state/resource binding or an isolated migration with the
   supported CLI procedure. Reconcile duplicate historical deployments first.
   Preserve original state separately; do not destroy resources to remove a conflict.
3. Set explicit nonsecret values for the target. Confirm the production runner is
   a service principal, its allowed run permissions and data grants, and the
   deployer's permissions. run_as does not automatically authorize apps, dashboards
   or every other resource; verify their identities separately. Do not supply a
   human email as a service-principal name.
4. Validate using CLI >=0.283.0 and inspect the resolved result/plan. Verify every
   input/output schema, volume, job, pipeline, monitor, app binding and dashboard
   context. Dev and prod must not share writable targets or control ownership.
   Mode prefixes are not evidence of data or permission isolation.
5. Compare each dashboard table-parameter default with the configured gold table
   names. Catalog/schema settings do not rewrite fully qualified SQL or custom
   table parameters. If table names are customized, update the dashboard defaults
   in the same reviewed change. Remove stale GOLD_CATALOG/GOLD_SCHEMA overrides
   from the deployed dashboard; do not carry them over from the historical export.
6. In isolated native targets with deliberately different fixture totals, run all
   datasets and widgets, switch target, and verify the other target's values.
   Confirm materialized-view definitions, dataset context propagation, ACL denials,
   app/monitor addresses and subscription recipients. Test reviewed recovery and
   rollback before accepting any live activation.

## Evidence and limits

A local two-schema test executes the exported SQL with actual parameter bindings.
For the old query, the fixed Unity Catalog namespace is mapped once to the first
local fixture (OSS Spark has no gold catalog); changing the active schema still
returns the first fixture's totals. The corrected query reads each active schema.
This verifies SQL resolution, not native dashboard or bundle behavior. Resource
checks cover context bindings, CLI minimum, production identity defaults and
deployer-independent state. Credentialed validation/plan/import and permissions
remain native acceptance gates.

Restoring previous YAML/JSON is only the code part of rollback. Restore compatible
resource/state mappings, data versions, input files and control state under writer
exclusion; keep both entry points paused until reconciled. Delta history depends
on retention and is not an independent backup. No production-isolation or safe
rollback closure is claimed from these local tests.
