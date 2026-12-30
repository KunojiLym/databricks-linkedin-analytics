"""Post-workbook byte identity and insert-only bronze snapshots.

This is source-payload identity, not acquisition time or an atomic filesystem/
Delta transaction. The landing folder requires one writer and immutable inputs.
"""

import hashlib
import json
import os
import re


MAX_POST_WORKBOOK_BYTES = 32 * 1024 * 1024
POST_DETAILS_TYPES = {
    "snapshot_id": "string",
    "source_sha256": "string",
    "source_size_bytes": "bigint",
    "source_profile": "string",
    "post_url": "string",
    "link": "string",
    "post_timestamp": "timestamp",
    "analytics_date": "date",
    "performance_metrics": "string",
    "demographics_metrics": "string",
    "ingestion_timestamp": "timestamp",
    "source_file": "string",
    "source_file_timestamp": "timestamp",
}
POST_DETAILS_SCHEMA = ", ".join(f"{name} {kind}" for name, kind in POST_DETAILS_TYPES.items())


class PostSourceChanged(ValueError):
    """The captured input no longer matches the file being routed."""


def snapshot_profile_v1(profile):
    """Keep the original v1 key spelling when replaying a validated profile."""
    # Changing this spacing would give the same workbook a new snapshot ID.
    return re.sub(r"(?<!^)(?=[A-Z])", " ", profile.replace(" ", ""))


def post_snapshot_metadata(raw, profile):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_POST_WORKBOOK_BYTES:
        raise ValueError("Post workbook is empty or exceeds the 32 MiB capture limit")
    if not isinstance(profile, str) or not profile.strip() or profile != profile.strip() or len(profile) > 200:
        raise ValueError("A stable configured profile identity is required")
    digest = hashlib.sha256(raw).hexdigest()
    identity = json.dumps(["linkedin-post-workbook-v1", profile, digest], ensure_ascii=False,
                          separators=(",", ":")).encode("utf-8")
    return {
        "snapshot_id": "post-v1:" + hashlib.sha256(identity).hexdigest(),
        "source_sha256": digest,
        "source_size_bytes": len(raw),
        "source_profile": profile,
    }


def read_post_snapshot(path, profile):
    with open(path, "rb") as stream:
        before = os.fstat(stream.fileno())
        raw = stream.read(MAX_POST_WORKBOOK_BYTES + 1)
        after = os.fstat(stream.fileno())
    if ((before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
            != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)):
        raise PostSourceChanged("Post workbook changed during capture")
    return raw, post_snapshot_metadata(raw, profile)


def verify_post_source(path, expected):
    _, observed = read_post_snapshot(path, expected["source_profile"])
    if observed != expected:
        raise PostSourceChanged("Post workbook changed; leave input in place for reconciliation")


def require_post_snapshot_table(spark, table):
    if not spark.catalog.tableExists(table):
        return
    target = spark.table(table)
    actual = {field.name: field.dataType.simpleString() for field in target.schema.fields}
    if actual != POST_DETAILS_TYPES:
        raise ValueError("Post-details schema requires the reviewed source-snapshot migration")
    # Adding nullable columns to an old table is not a completed migration.
    invalid = ("snapshot_id IS NULL OR snapshot_id NOT RLIKE '^post-v1:[0-9a-f]{64}$' "
               "OR source_sha256 IS NULL OR source_sha256 NOT RLIKE '^[0-9a-f]{64}$' "
               "OR source_profile IS NULL OR length(trim(source_profile)) = 0 "
               "OR source_size_bytes IS NULL OR source_size_bytes <= 0")
    if target.where(invalid).limit(1).count():
        raise ValueError("Post-details rows lack valid source-snapshot provenance")
    if target.groupBy("snapshot_id").count().where("count > 1").limit(1).count():
        raise ValueError("Duplicate source snapshots require reconciliation")


def write_post_snapshot(spark, table, record, *, validate_target=True):
    from delta.tables import DeltaTable

    if not isinstance(record, dict) or set(record) != set(POST_DETAILS_TYPES):
        raise ValueError("Unexpected post snapshot record")
    # The notebook validates once before its exclusively owned batch. Other
    # callers retain validation unless they explicitly accept that precondition.
    if validate_target:
        require_post_snapshot_table(spark, table)
    frame = spark.createDataFrame([record], schema=POST_DETAILS_SCHEMA)
    if spark.catalog.tableExists(table):
        # Same bytes/profile retain their first committed metadata. A revised
        # workbook gets a new key, even for the same URL and report date.
        DeltaTable.forName(spark, table).alias("t").merge(
            frame.alias("s"), "t.snapshot_id = s.snapshot_id"
        ).whenNotMatchedInsertAll().execute()
    else:
        frame.write.format("delta").saveAsTable(table)
