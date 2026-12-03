# Upload app: preserve existing landing files

The [app](../../src/excel_ingestion_app/app.py) is a daily-content uploader, not a complete ingestion or recovery interface. It checks daily filenames and required sheet names; row semantics and the configured profile remain downstream admission checks.

## Changed behavior

- All four landing destination environment settings must be explicitly populated; missing or blank configuration stops the UI before a workspace client is created. No default target is selected.

- Uploads use a binary stream and explicit service-side overwrite refusal. No existence-check/delete/re-upload sequence is used.
- Filename separators, control characters and non-leaf landing components are refused before the file service call.
- A failed or uncertain upload stops the batch. The UI counts only acknowledged uploads and distinguishes landing from pipeline processing.
- Existing files are not replaced, including when a same-name export has changed bytes. Preserve both originals outside the landing tree and ask the operator to reconcile a revision. Do not rename files just to bypass a conflict.

## Acceptance before enabling the app

1. In an isolated volume, verify app identity/grants and daily filename/sheet acceptance, using synthetic workbooks.
2. Upload the same filename twice with different bytes. Confirm the original remains unchanged, then rehearse a lost reply and reconcile the actual remote object before retrying.
3. Confirm the uploader cannot write other volumes or workflow state; validate coordination with file arrival and immutable snapshot acquisition. A filename becoming free after consumption does not authorize a new revision automatically.
4. Rehearse failed/partial uploads with the installed SDK and service. Preserve evidence; do not assume one API call makes file visibility atomic to concurrent readers.
5. Keep the app unavailable to routine users until these checks and [coordinator acceptance](2026-12-04-coordinated-writer.md) pass. Historical-range and individual-post workbooks are outside this UI's current scope.

Local fake-service tests cover conflict preservation, unconfirmed acknowledgements, unsafe paths and stopping the rendered app flow. They do not prove native storage atomicity, permissions or successful pipeline processing. See the [SDK upload contract](https://databricks-sdk-py.readthedocs.io/en/latest/workspace/files/files.html) and [data contract](../data_sources.md).

Rollback must not restore overwrite-enabled uploading; disable the app while investigating a compatibility issue.
