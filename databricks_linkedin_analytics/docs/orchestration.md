# Coordinated Jobs and Pipelines

[Job definitions](../resources/jobs.yml) route the four file-arrival entry points
(daily, historical, post details and patch workbooks) to one coordinated job.
The existing resource key linkedin_transformation is retained, but it now owns
bronze through dashboard work. Dispatchers do not write data.

## Execution contract

The coordinator queues one active run at a time (`max_concurrent_runs = 1`).

1. The read-only [profile check](../src/linkedin_analytics_jobs/0.%20orchestration/check%20profile.ipynb)
   rejects blank, unsupported or unchanged example names before any claim.
2. The claim task validates destination settings and checks the
   [three metadata sources](migrations/2026-12-04-metadata-source-availability.md)
   before marking the initialised Delta control row `RUNNING`.
3. Bronze processes historical, daily, single-post and patch workbooks in order.
   All four silver tasks wait for bronze. Gold waits for silver.
4. After gold and the dashboard refresh succeed, the final task marks the
   control row `COMPLETE`.

Every arrival requests a scan of all four pending folders. This deliberately
trades selective work for a single managed writer boundary. Requests may be
redundant and queueing is not an exactly-once file delivery guarantee. Distinct
job queues in the older layout did not prevent cross-job writes to shared tables.

The [custody module](../src/linkedin_analytics_jobs/utils/pipeline_guard.py) uses
revision/state/owner-conditional Delta updates. An unfinished RUNNING row has no
expiry and blocks later requests, even if the original job has failed or stopped.
Missing, malformed, duplicate or wrong-job control rows refuse admission. The
notebook neither creates a control table nor steals a stale run. This is a durable
recovery boundary, not an atomic transaction over the data tables and files.

## Triggers, retries and recovery

The trigger pause variable defaults to PAUSED. Failure notifications retain the
configured support recipient and no longer suppress skipped-run alerts. Task retries and timeout retries
are disabled, including serverless auto-optimization. Automatic retry is not an
appropriate substitute for reconciling an uncertain multi-output write or file
move. The operator must review recorded inputs/outputs and all task states before
repair or a new run. A repair that bypasses custody or overlaps another run is
not supported; do not expose direct notebook/pipeline or partial-run execution
as an unattended entry point.

Active notebook configuration errors now stop instead of routing into fallback
catalogs and tables. Patch XLSX ingestion uses a typed four-string-column writer,
preserves existing values when incoming cells are missing, and rejects ambiguous
keys or schemas before writing. A failed/lost write or processed-move response
propagates as failure; a pre-write rejection is moved to errors only on confirmed
move success. Explicit field retraction needs a separate contract.

Follow the [migration and recovery procedure](migrations/2026-12-04-coordinated-writer.md)
before enabling triggers. Native acceptance must prove run identity, control-table
custody, queue behavior, disabled retries, permissions, notification delivery,
source initialization and recovery across every destination. Multiple deployments
must not use separate control rows for the same outputs. Manual/direct writers
and old jobs must be excluded while this coordinator owns those outputs.

## References

- [Gold pipeline](../resources/pipelines.yml) and [dashboard resource](../resources/dashboards.yml).
- [Job topology/configuration tests](../tests/unit/test_coordinated_jobs.py) and [real Delta failure tests](../tests/integration/test_pipeline_custody.py).
- [Databricks job configuration](https://docs.databricks.com/aws/en/jobs/configure-job), [Run Job tasks](https://docs.databricks.com/aws/en/jobs/tasks/run-job) and [deployment mode overrides](https://docs.databricks.com/aws/en/dev-tools/bundles/deployment-modes).
- [Tutorial Part 8](https://www.yzouyang.com/build-your-own-linkedin-analytics-part-8-orchestrating-and-automating-the-pipeline/).
