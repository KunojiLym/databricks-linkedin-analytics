# Require available pipeline metadata sources

Date: 2026-12-04

## Summary and impact

Enrichment previously treated missing configured tables as empty inputs. After a
successful run, a missing patch table could replace reviewed title/body values
with older posts data. Enrichment now refuses before its silver write or success
log when a required source is missing. Tables that exist and contain zero rows
remain valid. No configuration keys, defaults, schedules or live data are changed.

## Migration and initialization

1. Pause jobs and manual writers sharing these sources/targets. Preserve original
   exports, patches and source/target table identities, schemas and Delta versions.
2. Inventory every configured source and verify read access under the runtime
   identity. Restore a disappeared source or correct its routing/permissions;
   do not recreate it as empty to bypass the refusal. A newly empty or recreated
   table can still be misleading: existence alone does not prove completeness.
3. For a new installation or isolated candidate, explicitly review and initialize
   typed empty inputs only when no source records are expected. Posts use the
   shared helper's METADATA_SCHEMA; patches use STRING post_url, true_url, title
   and content. Optional fields remain unknown. Existing schemas are not migrated
   or rewritten by this change.
4. Run representative metadata, patch-only, empty-source, replay and missing-source
   cases on Databricks candidate tables before restoring schedules. Compare silver
   values and versions and verify downstream consumers. Native acceptance is open.

## Recovery and remaining gates

No backfill is automatic. Previously reverted values require source evidence and
reviewed candidate replay. Preserve failed-run evidence; restore reviewed code and
table versions together for rollback, keeping schedules held if source availability
cannot be established. Do not accept the older missing-source fallback as recovery.

This check is scoped to enrichment. It does not pin source versions across tables,
prove immutable acquisition, detect a table recreated before the check, coordinate
writers, or implement metadata retractions. Identity seeding still creates a posts
table when absent; it cannot distinguish first installation from historical loss.
Target schema/key reconciliation and end-to-end recovery remain acceptance gates.

## Tests

Actual notebook transformation cells execute against local Delta tables. Each
required source is removed in turn, both before initial publication and after a
successful enrichment. Refusal must preserve silver values/version, surviving
source versions and success-log count. Existing empty-source tests prove that
reviewed empty tables still publish. These are offline regression tests, not a
Databricks deployment or historical repair claim.

## Reference bundle scope

Required sources are the configured posts, patch and post-details tables. New
empty details inputs use STRING post_url and TIMESTAMP post_timestamp. Review the
[enrichment notebook](../../src/linkedin_analytics_jobs/2.%20silver%20transformation/silver%20post%20enrichment.ipynb),
[shared helper](../../src/linkedin_analytics_jobs/utils/pipeline_posts.py) and
[earlier metadata migration](2026-12-04-pipeline-post-metadata.md).

Changelog: refuse missing configured enrichment sources before silver publication.
Migration owner: repository maintainer; schedule restoration requires native acceptance.
