"""Reviewed TOP POSTS parsing and current-ranking projections.

Requires coordinated exclusive writers and separately retained original exports.
A missing row/count is unknown coverage, never an observed zero. These tables
are projections, not acquisition history or proof of complete profile activity.
"""
from datetime import date as _ranked_date_type, datetime as _ranked_datetime_type, timezone as _ranked_timezone
from numbers import Integral, Real
import re
from urllib.parse import urlsplit

import pandas as pd

RANKED_METRICS = ("engagements", "impressions")
RANKED_PROVENANCE = ("ingestion_timestamp", "source_file", "source_file_timestamp")


def _ranked_missing(value):
    return value is None or (isinstance(value, str) and not value.strip()) or bool(pd.isna(value))


def _ranked_date(value, *, required=False):
    if _ranked_missing(value):
        if required:
            raise ValueError("Ranking requires an explicit report date")
        return None
    if isinstance(value, str):
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            value = _ranked_datetime_type.strptime(value, "%Y-%m-%d")
        elif re.fullmatch(r"[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}", value):
            value = _ranked_datetime_type.strptime(value, "%m/%d/%Y")
        else:
            raise ValueError("Unreviewed publication date format")
    if not isinstance(value, (_ranked_date_type, _ranked_datetime_type, pd.Timestamp)):
        raise ValueError("Ranking dates must be calendar dates")
    stamp = pd.Timestamp(value)
    if stamp.tzinfo is not None or stamp != stamp.normalize():
        raise ValueError("Ranking dates must be timezone-free calendar dates")
    return stamp.date()


def _ranked_url(value):
    if not isinstance(value, str) or value != value.strip() or any(c.isspace() for c in value):
        raise ValueError("Ranking row requires an unpadded source URL")
    parsed = urlsplit(value)
    if parsed.scheme not in ("https", "http") or not parsed.netloc:
        raise ValueError("Ranking row requires a source URL; synthetic identities are not accepted")
    return value


def _ranked_count(value):
    if _ranked_missing(value):
        return None
    if isinstance(value, bool) or not isinstance(value, (Integral, Real)):
        raise ValueError("Ranking counts must be integers or missing")
    if not isinstance(value, Integral) and (not float(value).is_integer() or abs(value) >= 2**53):
        raise ValueError("Ranking count is fractional or an unsafe float")
    count = int(value)
    if not 0 <= count < 2**63:
        raise ValueError("Ranking count is outside nonnegative bigint range")
    return count


def parse_ranked_posts(frame):
    """Parse the reviewed two-block TOP POSTS layout without dropping partial rows."""
    headers = list(frame.columns)
    expected = ["Post URL", "Post publish date", "Engagements", None,
                "Post URL.1", "Post publish date.1", "Impressions"]
    if len(headers) != 7 or any(headers[i] != expected[i] for i in (0, 1, 2, 4, 5, 6)):
        raise ValueError("Unreviewed TOP POSTS layout; retain the workbook for review")
    if any(not _ranked_missing(v) for v in frame.iloc[:, 3]):
        raise ValueError("TOP POSTS separator contains unreviewed data")
    result, known_dates = {}, {}
    for metric, offset in (("engagements", 0), ("impressions", 4)):
        rows, urls = [], set()
        for values in frame.iloc[:, offset:offset+3].itertuples(index=False, name=None):
            if all(_ranked_missing(v) for v in values):
                continue
            url = _ranked_url(values[0])
            published = _ranked_date(values[1])
            count = _ranked_count(values[2])
            if url in urls:
                raise ValueError("Duplicate source URL within ranking; review without choosing a winner")
            urls.add(url)
            if published is not None:
                if url in known_dates and published != known_dates[url]:
                    raise ValueError("Conflicting publication dates across rankings")
                known_dates[url] = published
            rows.append((url, published, count))
        result[metric] = pd.DataFrame(rows, columns=["post_url", "post_publish_date", metric], dtype=object)
    return result


def ranked_schema(metric, *, provenance=False):
    from pyspark.sql.types import DateType, LongType, StringType, StructField, StructType, TimestampType
    if metric not in RANKED_METRICS:
        raise ValueError("Unknown ranked metric")
    fields = [("post_url", StringType()), ("post_publish_date", DateType()),
              (metric, LongType()), ("analytics_date", DateType())]
    if provenance:
        fields += [(name, StringType() if name == "source_file" else TimestampType()) for name in RANKED_PROVENANCE]
    return StructType([StructField(name, dtype, True) for name, dtype in fields])


def _ranked_schema_check(actual, expected):
    if (len(actual) != len(expected) or
            {f.name: f.dataType for f in actual} != {f.name: f.dataType for f in expected}):
        raise ValueError("Ranked table requires explicit schema migration; no inferred casts or schema evolution")


def ranked_post_frame(spark, frame, metric, analytics_date, *, provenance=None):
    schema = ranked_schema(metric, provenance=provenance is not None)
    day = _ranked_date(analytics_date, required=True)
    columns = ["post_url", "post_publish_date", metric]
    if not frame.columns.is_unique or set(frame.columns) != set(columns):
        raise ValueError("Ranking columns differ from the reviewed contract")
    metadata = []
    if provenance is not None:
        if set(provenance) != set(RANKED_PROVENANCE):
            raise ValueError("Incomplete ranked source provenance")
        for name in RANKED_PROVENANCE:
            value = provenance[name]
            if name == "source_file":
                if not isinstance(value, str) or not value.strip():
                    raise ValueError("Ranking requires source filename")
                metadata.append(value)
            else:
                if not isinstance(value, (_ranked_datetime_type, pd.Timestamp)) or pd.isna(value) or value.tzinfo is None:
                    raise ValueError("Ranking provenance requires timezone-aware timestamps")
                metadata.append(value.astimezone(_ranked_timezone.utc))
    rows, seen = [], set()
    for url, published, count in frame[columns].itertuples(index=False, name=None):
        url = _ranked_url(url)
        if url in seen:
            raise ValueError("Duplicate source URL within ranking")
        seen.add(url)
        rows.append((url, _ranked_date(published), _ranked_count(count), day, *metadata))
    return spark.createDataFrame(rows, schema=schema)


def write_ranked_stage(spark, table, frame, metric, analytics_date, *, provenance=None, before_write=None):
    """Replace a date-specific staging projection, including reviewed empty input."""
    from delta.tables import DeltaTable
    source = ranked_post_frame(spark, frame, metric, analytics_date, provenance=provenance)
    if spark.catalog.tableExists(table):
        target = DeltaTable.forName(spark, table)
        existing = target.toDF()
        _ranked_schema_check(existing.schema, source.schema)
        from pyspark.sql import functions as F
        day = _ranked_date(analytics_date, required=True)
        validate_ranked_projection(existing.select(ranked_schema(metric).fieldNames()), metric)
        if existing.where(F.col("analytics_date") != F.lit(day)).limit(1).count():
            raise ValueError("Staging table contains another report date; review before replacement")
        operation = (target.alias("t").merge(source.alias("s"), "t.post_url = s.post_url")
                     .whenMatchedUpdateAll().whenNotMatchedInsertAll().whenNotMatchedBySourceDelete())
        if before_write is not None:
            before_write()
        operation.execute()
    else:
        if before_write is not None:
            before_write()
        source.write.format("delta").saveAsTable(table)


def validate_ranked_projection(frame, metric):
    """Refuse ambiguous keys and legacy synthetic rows instead of deleting a winner."""
    from pyspark.sql import functions as F
    _ranked_schema_check(frame.schema, ranked_schema(metric))
    bad = (F.col("post_url").isNull() | ~F.col("post_url").rlike(r"^https?://[^/\s]+") |
           F.col("post_url").rlike(r"\s") | F.col("analytics_date").isNull() | (F.col(metric) < 0))
    if frame.where(bad).limit(1).count():
        raise ValueError("Ranked projection has invalid keys/counts or legacy synthetic rows")
    if frame.groupBy("post_url", "analytics_date").count().where("count > 1").limit(1).count():
        raise ValueError("Ranked projection has duplicate source URL/day keys")


def replace_ranked_day(spark, source_table, target_table, metric, analytics_date):
    """Publish a pinned staging version as one day's current observed ranking.

    Empty rankings remove stale observations for that date, not other dates.
    No residual/zero filling, URL-alias deduplication or staging deletion occurs.
    The source remains available for reconciliation after uncertain commits.
    """
    from delta.tables import DeltaTable
    from pyspark.sql import functions as F
    day = _ranked_date(analytics_date, required=True)
    staging = DeltaTable.forName(spark, source_table)
    version = staging.history(1).select("version").first()[0]
    source = spark.read.option("versionAsOf", version).table(source_table)
    has_provenance = any(c in source.columns for c in RANKED_PROVENANCE)
    _ranked_schema_check(source.schema, ranked_schema(metric, provenance=has_provenance))
    source = source.select(ranked_schema(metric).fieldNames())
    validate_ranked_projection(source, metric)
    if source.where(F.col("analytics_date") != F.lit(day)).limit(1).count():
        raise ValueError("Staging report date differs from selected date")
    rows = source.count()
    if spark.catalog.tableExists(target_table):
        target = DeltaTable.forName(spark, target_table)
        validate_ranked_projection(target.toDF(), metric)
        (target.alias("t").merge(source.alias("s"), "t.post_url = s.post_url AND t.analytics_date = s.analytics_date")
         .whenMatchedUpdateAll().whenNotMatchedInsertAll()
         .whenNotMatchedBySourceDelete(condition=F.col("t.analytics_date") == F.lit(day)).execute())
    else:
        source.write.format("delta").saveAsTable(target_table)
    if staging.history(1).select("version").first()[0] != version:
        raise RuntimeError("Staging changed during publication; retain both tables and reconcile")
    return {"source_version": int(version), "rows": rows}
