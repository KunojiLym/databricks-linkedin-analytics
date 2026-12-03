# Full-table profiles for retained records

Status: candidate configuration only; no live monitor update or activation.

## Changed contract

[monitoring.yml](../../resources/monitoring.yml) changes bronze_post_metrics
(post_details), bronze_post_metadata and silver_post_metadata from time_series
to snapshot. Workbook report dates and metadata publication dates may be null or
old while the records remain valid. Full-table profiling is intended to cover
those records instead of organizing them by a possibly unavailable event date.
Eight dated observation/fact monitors retain daily time-series profiles. Source
data, schedules, recipients, namespaces and dashboard warehouse IDs are unchanged.

## Before changing installed monitors

1. Inventory the existing monitor type/identity, table IDs and schemas, refresh
   history, generated metric tables/dashboard, output locations and permissions.
   Verify all source tables already exist. Resolve the target before creation;
   monitor declarations cannot create pipeline output tables.
2. Preserve existing profiling history and consumer definitions. Determine whether
   the installed API/provider supports updating the analysis type or requires a
   reviewed recreation. Do not delete generated assets or assume old time-series
   metrics have snapshot semantics. A table supports only one profile; do not
   create a competing monitor as an experiment on the live table.
3. Use disposable native source tables containing recent, old and null-dated
   records. Validate actual timestamp-compatible types for the eight time-series
   monitors. For the three snapshots, reconcile full input counts and null
   statistics with refreshed metrics; verify empty and missing-source behavior.
   Local YAML checks are not evidence of native profile coverage.
4. Validate profile refresh and dashboard refresh separately. Materialized-view
   profiles do not support incremental processing; confirm actual view support
   and historical coverage for the installed runtime/API. Initial time-series
   coverage may be limited to recent data. Measure refresh cost before scheduling.
5. Test notification delivery using a disposable failed refresh and confirm the
   recipient and incident owner. on_failure describes monitor execution failure,
   not source lateness or a quality threshold. Test ingestion/job/pipeline alerts
   independently. Preserve an external route for platform-wide failures.
6. Approve activation and compatible rollback only after comparing metric outputs,
   access denials, history retention and subscriptions. Restore prior configuration
   and compatible monitor/assets state if needed; do not discard source records.

## API and deployment boundary

This candidate retains the legacy quality_monitors resource. Current Databricks
documentation also provides data_quality_monitors, including schema anomaly
detection, with CLI >=1.24.0 and the direct deployment engine. That is a separate
engine/resource migration, not a field rename. Do not deploy both resource types
against the same table or silently upgrade existing state ownership.

The minimum CLI declared for this bundle is still 0.283.0. Its schema supports
snapshot profiles. Credentialed validation and provider/API behavior remain native
gates. Profiling creates no guarantee about workbook acquisition completeness,
source timestamps, freshness SLAs or notification acknowledgement.

References: [profile behavior](https://docs.databricks.com/aws/en/data-governance/unity-catalog/data-quality-monitoring/data-profiling/create-monitor-api),
[bundle resources](https://docs.databricks.com/aws/en/dev-tools/bundles/resources),
[notification semantics](https://docs.databricks.com/aws/en/jobs/notifications).
