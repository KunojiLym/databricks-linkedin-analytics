# Observability and recovery

The [jobs](../resources/jobs.yml), [pipeline](../resources/pipelines.yml) and
[monitor declarations](../resources/monitoring.yml) are the configured mechanisms.
Deployment, delivery and recovery acceptance are still required. A successful job
or monitor refresh does not establish complete or current LinkedIn data.

## Operational signals

Four arrival jobs dispatch to the coordinator. Job failures notify support_email;
skipped runs are not muted. Pipeline notifications cover fatal update and flow
failures. Monitor on_failure notifications report profiling failures, not a breach
of a business data-quality threshold. The bundle does not configure a duration
warning, an independent no-arrival watchdog, a stuck-control-row alert or an
acknowledgement/escalation system. Do not report these as installed capabilities.

Keep job/run/task IDs, source revision, target configuration and input identities
with incident evidence. Inspect job history, the pipeline event log, monitor
refresh history and the coordinator control row. A RUNNING row means completion
was not confirmed; it cannot distinguish an active writer from an interrupted
one without run-state and custody checks. Capture this evidence before changes.

## Data profiles and coverage

Three monitors use snapshot profiles: retained post workbook records and bronze
and silver post metadata. Valid inputs can have unknown report/publication dates,
and relevant metadata can be older than a time-series initialization window.
Full-table profiles include those records; their refresh timestamps are not
source acquisition times. Review refresh cost and service limits before applying.

The remaining eight monitors use daily time-series profiles: bronze/silver
profile metrics and followers, silver impressions/engagements, and both gold
facts. Their date columns are observation/report dates. They do not prove landing
arrival, processing freshness, complete daily coverage or complete post rankings.
Unknown values remain unknown; do not replace null counts or missing dates with
zero/current time to improve a monitor's appearance.

Schedules are staggered from 08:00 through 09:40 UTC, independently of ingestion.
That is 16:00 through 17:40 SGT, not a dependency on coordinator completion. The
warehouse_id selects the profiling dashboard warehouse; it does not establish the
compute or permissions used to refresh profiles.

## Incident response

Follow the [coordinated recovery procedure](migrations/2026-12-04-coordinated-writer.md).
Pause admission, exclude writers and partial repairs, preserve source files and
Delta versions, then reconcile effects and custody under operator review. Do not
rerun a failed notebook task, reset a control row or replay files merely to
reproduce an error. A read-only query can still observe an intermediate state;
record versions and use the writer-exclusion procedure when consistency matters.

Missing configured sources, invalid keys and contradictory metadata are refusal
conditions. An intentionally initialized empty source is different from one that
has disappeared or been recreated. Preserve retained stages and error details.

## Acceptance and remaining work

Read the [profile migration checks](migrations/2026-12-04-observability-profiles.md)
before changing an installed monitor. Verify actual schemas, table IDs, grants,
refresh behavior, metric-table history and notification recipients. Existing
tables must exist before monitor creation; a bundle declaration does not bootstrap
pipeline outputs. Keep ingestion paused during deployment reconciliation.

Define an explicit source-delivery deadline, processing-lag bound, owner and
escalation route before implementing freshness alerts. Test no arrivals, missing
or empty sources, held/cancelled/queued runs, missing dates and profile failures.
A query for current_date alone is not a freshness policy for manually downloaded
workbooks. The former example etl_monitoring.job_runs table was illustrative; this
bundle does not create it. Native delivery, coverage and recovery remain open.
