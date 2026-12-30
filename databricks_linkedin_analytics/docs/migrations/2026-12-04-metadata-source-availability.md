# Require available pipeline metadata sources

Date: 2026-12-04

## Summary and impact

After a successful run, a missing patch table could replace reviewed title/body
values with older posts data. Bronze ingestion could recreate the table before
silver had a chance to notice. The coordinator now checks all three configured
bronze metadata sources before claiming a run. A missing source leaves the control
row unchanged and stops dispatch before historical or daily ingestion. Silver
also checks its inputs immediately before enrichment. Reviewed empty tables
remain valid. The claim task uses the same table variables as enrichment.

Before looking up the three sources, the claim task checks all managed bronze
and silver destination settings against the notebook rules. For example,
`post_updates` is valid. The retained `xp_` restriction rejects `exp_patch` even if
the table exists. Invalid settings leave the control row unchanged. Correct them
before retrying. This check does not verify that every destination exists or is writable.

The [profile check](../orchestration.md#execution-contract) runs first.
Only that task and the historical, daily and single-post readers receive the
profile name. The claim and completion tasks receive no profile name.

## Migration and initialization

1. Pause jobs and manual writers sharing these sources/targets. Preserve original
   exports, patches and source/target table identities, schemas and Delta versions.
2. Inventory every configured source and verify read access under the runtime
   identity. Restore a disappeared source or correct its routing/permissions;
   do not recreate it as empty to bypass the refusal. A newly empty or recreated
   table can still be misleading: existence alone does not prove completeness.
3. For a new installation or isolated candidate, explicitly review and initialize
   typed empty inputs only when no source records are expected. Use the configured
   bronze catalog, schema and names. Create these tables as Delta tables once,
   with arrivals paused. Use the schemas below and verify them under the run
   identity before submitting the first claim. Existing schemas require review.
4. Run representative metadata, patch-only, empty-source, replay and missing-source
   cases on Databricks candidate tables before restoring schedules. Compare silver
   values and versions and verify downstream consumers. Native acceptance is open.

## Recovery and remaining gates

No backfill is automatic. Previously reverted values require source evidence and
reviewed candidate replay. Preserve failed-run evidence; restore reviewed code and
table versions together for rollback, keeping schedules held if source availability
cannot be established. Do not accept the older missing-source fallback as recovery.

Admission checks existence. It cannot detect replacement before the check or
protect against concurrent changes after it. Standalone bronze helpers can still
create absent tables. Exclude direct notebook runs, partial repairs and other
writers throughout the coordinated run. Target schema/key reconciliation and
end-to-end recovery remain acceptance gates.

## Tests

The custody notebook test claims and completes a run with explicitly initialized
Delta tables, removes each source in turn and verifies the next claim refuses
without recreating it or changing custody. Actual notebook transformation cells
also execute against local Delta tables. Each
required source is removed in turn, both before initial publication and after a
successful enrichment. Refusal must preserve silver values/version, surviving
source versions and success-log count. Existing empty-source tests prove that
reviewed empty tables still publish. These are offline regression tests, not a
Databricks deployment or historical repair claim.

## Reference bundle scope

Required sources for coordinated ingestion are the following.

- Posts use [METADATA_SCHEMA](../../src/linkedin_analytics_jobs/utils/pipeline_posts.py)
  or the reviewed full POSTS_TYPES schema with provenance.
- Patches use STRING post_url, true_url, title and content.
- Post details require all 13 columns of
  [POST_DETAILS_SCHEMA](../../src/linkedin_analytics_jobs/utils/post_snapshot.py).
  The two columns read by silver alone (STRING post_url and TIMESTAMP post_timestamp)
  are insufficient for the bronze snapshot writer.

Review the
[enrichment notebook](../../src/linkedin_analytics_jobs/2.%20silver%20transformation/silver%20post%20enrichment.ipynb),
[shared helper](../../src/linkedin_analytics_jobs/utils/pipeline_posts.py) and
[earlier metadata migration](2026-12-04-pipeline-post-metadata.md).

Changelog: refuse missing configured enrichment sources before silver publication.
Migration owner: repository maintainer; schedule restoration requires native acceptance.
