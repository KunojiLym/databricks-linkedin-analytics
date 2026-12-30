# DISCOVERY members-reached migration

Date: 2026-12-04. Prepared source change; no live migration or job deployment.

The reference daily notebook previously transposed DISCOVERY and dropped rows
containing any missing cell. A blank optional Impressions value could therefore
discard a known Members reached value; a missing reached count could be archived
without any observation. Inferred count types and unconditional updates also
allowed incompatible schema or missing-value behavior.

## Reviewed input contract

Read the sheet with `header=None, dtype=object`. The first header cell must be
`Overall Performance`; the second header names the value column and is not a
metric. A dated range must start and end on the daily report date from the
filename. Blank headings and the generic `Value` label are undated. Both dated
sheets are validated before the DISCOVERY write. Rows may contain `Impressions` and `Members reached`, case-insensitively and each at most once.
The Members reached row is required, but its count may be missing. Only completely
empty rows are ignored; unknown/missing labels, duplicate metrics, extra columns
and ambiguous headers refuse before writes. A wholly blank value column remains
unknown even when the Excel reader omits that column.

Counts must be nonnegative exact integers within bigint range. Text containing
only ASCII digits is accepted. Formatted numbers, booleans, fractions, infinity
and unsafe floating-point counts are rejected. The output is a
single nullable members_reached observation for the report date already validated
from the single-day filename. Optional Impressions is validated but not emitted
to this projection; retain the original worksheet for source evidence. Changed
export layouts require reviewed adapters.

## Writer behavior and migration

The existing typed daily writer now accepts discovery: DATE keys, nullable BIGINT
members_reached and the existing ingestion/source provenance columns. Missing
input preserves a known value and its provenance; explicit zero and revised
counts apply. A new date with an unknown count is retained as NULL. Valid legacy
midnight TIMESTAMP keys require the existing explicit UTC-session compatibility
path. Other target schemas, invalid/duplicate keys or negative historical reached counts
require reviewed migration.

1. Keep original workbooks and prior target versions independently recoverable.
   Stop all jobs/manual writers sharing the discovery target.
2. Inventory current schema and keys. Reconstruct missing or lossy history in a
   candidate table from reviewed original files; do not blindly cast prior floating
   counts or treat omitted rows as zeros. Use the configured discovery destination.
3. Verify partial, all-missing, zero/revised and invalid inputs on the actual
   Databricks runtime, including write/move interruption and current consumers.
   Restore the old code and target selection together if acceptance fails.

The discovery write is still one of several separate outputs. A workbook format
error before any dispatch requires a confirmed move to the errors folder.
Catalog, permission and target errors stop the run. Once an output may have
committed, later failure retains the input for reconciliation. A successful file
move does not prove durable acquisition history or atomic multi-output completion.
Source ordering, input read/move races, shared-writer exclusion and independent
recovery remain open. See [daily count recovery](2026-12-04-daily-count-writer.md).

## Verification

Parser tests use real XLSX input and reproduce the old dropna loss. Actual notebook
cells run against local Delta to verify unknown/known/zero/revised observations,
unrelated-date preservation, provenance retention and target-schema refusal before
dispatch. Local tests do not establish native deployment or historical repair.
