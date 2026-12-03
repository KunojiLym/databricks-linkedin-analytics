# Remaining work and acceptance priorities

The review branch includes local fixes and tests; a checked implementation item is not native deployment acceptance. See [quickstart](quickstart.md) and the [migration index](README.md).

## P1 — Integrity and recovery before routine ingestion

- [x] Retain post workbook snapshots, nullable counts and source URLs; seed metadata from configured pipeline records without web scraping.
- [x] Add typed daily/ranked writes, source stages and an unfinished-run coordinator hold; default arrival triggers to paused.
- [x] Refuse upload replacement and unsafe paths; stop the app batch on an uncertain acknowledgement.
- [ ] Accept native writer exclusion, app access/grants, partial-file visibility and coordinated acquisition in an isolated workspace. [Coordinator](migrations/2026-12-04-coordinated-writer.md), [upload custody](migrations/2026-12-04-upload-custody.md).
- [ ] Reconcile legacy identities/schemas, duplicate source admission and cross-file/table recovery using retained versions. A guarded run is not an atomic transaction across outputs.
- [ ] Verify current export coverage, aliases, follower history and timezone provenance. Unknown values and partial rankings must not become fabricated zeros or complete totals. [Data contract](data_sources.md).

## P2 — Native deployment and operation

- [x] Bind dashboard datasets to the resolved gold namespace; require explicit production identity and stable state paths.
- [ ] Reconcile existing deployment/resource bindings and run identity-scoped dev/prod validation before applying. [Target migration](migrations/2026-12-04-bundle-target-context.md).
- [ ] Accept materialized-view definitions, dashboard import/layout/filters and refresh behavior. [Dashboard migration](migrations/2026-12-04-dashboard-grain.md).
- [x] Profile retained workbook records and metadata as full snapshots; document failure delivery and recovery boundaries.
- [ ] Preserve monitor history and verify actual source coverage, permissions, failure delivery and separate dashboard refresh. Agree source-delivery deadlines and ownership before adding no-arrival, duration, unfinished-run-age and quality-threshold alerts. [Observability](observability.md).
- [x] Run unit and Delta integration suites through GitHub Actions.
- [ ] Obtain independent review and native validation; passing offline CI or a skipped deploy step is not a release.

## P3 — Reader and contributor usability

- [ ] Rehearse the standalone quickstart with synthetic workbooks and a clean workspace; document native results and remaining constraints.
- [ ] Update historical architecture diagrams to show acquisition identity, immutable versions and the coordinator.
- [ ] Evaluate the existing daily-upload app as a limited UI; extend supported workbook families only with matching admission and recovery tests.
- [ ] Keep article claims, source links and release status synchronized. Link implementation rather than copying long code blocks.

## P4 — Optional analytics after acceptance

- [ ] Add authorized article/multimedia sources and useful dashboard questions with explicit coverage and provenance.
- [ ] Evaluate forecasting/topic analysis only with sufficient representative data, held-out time periods and leakage controls.
- [ ] Prototype a curated Genie space; [genie.yml](../resources/genie.yml) is reference guidance only, not an installed resource. Verify table grains, SQL, source coverage and access before trusting answers.
