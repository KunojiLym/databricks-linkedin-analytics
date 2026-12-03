# Maintainability and deployment contracts

Version notebooks, resource definitions and dashboard JSON together. Git restores
code; it does not restore input files, table contents, permissions or bundle state.
Read the [target migration](migrations/2026-12-04-bundle-target-context.md) and
[coordinator recovery](migrations/2026-12-04-coordinated-writer.md) before deployment.

## Configuration and identities

[Targets](../databricks.yml) require CLI 0.283.0 or newer. Dev selects linkedin_dev
and retains the deployment lock; production uses a deployer-independent Shared
workspace root and requires an explicit pipeline_runner service-principal
application ID. The deployer authenticates separately through Databricks unified
authentication. Removed client_id/client_secret bundle variables were unused;
local override files are not a secret store. Production branch checking is a
convenience guard, not a substitute for protected review and deployment access.

[Dashboard context](../resources/dashboards.yml) follows the configured gold
catalog and the resolved schema resource name. Its SQL uses unqualified table
identifier parameters; stale gold/linkedin parameters no longer override context.
Custom gold table names still require matching dashboard table-parameter defaults
and native verification. Catalog/schema context does not restrict data privileges.

Development resource prefixes and target labels do not establish full isolation.
Inspect resolved jobs, volumes, tables, monitors, app resources, dashboard queries
and permissions. Native tests must prove non-overlap and deny unintended access.
The target migration changes resource/state addresses; never use it as an automatic
move or duplicate deployment over an existing installation.

## Code and tests

Keep reusable code in [utils](../src/linkedin_analytics_jobs/utils/) and compare
embedded notebook helpers with the tested modules. Required configuration errors
stop active notebooks instead of selecting fallback destinations. A task boundary
does not itself make partial effects replayable.

Unit tests inspect parsing and resource contracts; local Spark/Delta tests execute
actual notebook and dashboard logic, including lost acknowledgements and different
SQL namespaces. CI runs both suites. Credentialed bundle validation is conditional
and can be skipped; a green PR is not evidence of native validation or deployment.
See the [workflow](../../.github/workflows/ci_cd_bundle.yml) and
[target regression](../tests/integration/test_dashboard_grain.py).

For schema/resource changes, add a migration with original bytes/versions,
compatible targets, acceptance and rollback. Restoring a Git commit or one Delta
table cannot atomically undo a multi-table/file run. Independent backups and
reviewed recovery remain necessary.

[Tutorial Part 9](https://www.yzouyang.com/build-your-own-linkedin-analytics-part-9-making-a-maintainable-pipeline/)
and [documentation conventions](documentation_hygiene.md).
