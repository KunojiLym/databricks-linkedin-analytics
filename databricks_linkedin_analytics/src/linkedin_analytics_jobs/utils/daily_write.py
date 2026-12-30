"""Typed daily count updates for the reference bundle's totals, followers and discovery."""
from datetime import date, datetime, timezone
from numbers import Integral, Real

import pandas as pd


DAILY_METRICS = {'totals': ('impressions', 'engagements'), 'followers': ('new_followers',), 'discovery': ('members_reached',)}
DAILY_PROVENANCE = ('ingestion_timestamp', 'source_file', 'source_file_timestamp')


class DailyInputError(ValueError):
    """Only invalid workbook values may be rejected before the first write."""


def _checked_daily_count(value, metric):
    if pd.isna(value):
        return None
    if isinstance(value, bool) or not isinstance(value, (Integral, Real)):
        raise DailyInputError('Daily metrics must be integer counts or missing')
    if not isinstance(value, Integral) and (not float(value).is_integer() or abs(value) >= 2**53):
        raise DailyInputError('Daily count is fractional or an unsafe floating-point value')
    count = int(value)
    if not -(2**63) <= count < 2**63:
        raise DailyInputError('Daily count exceeds bigint range')
    if metric == 'impressions' and count < 0:
        raise DailyInputError('Impressions must be nonnegative')
    if metric == 'members_reached' and count < 0:
        raise DailyInputError('Members reached must be nonnegative')
    return count


def prepare_daily_sheet(frame, kind):
    """Validate parsed rows before adding provenance or dispatching any table writes."""
    metrics = DAILY_METRICS[kind]
    data = frame.rename(columns=lambda name: str(name).lower().replace(' ', '_'))
    if data.empty or not data.columns.is_unique or set(data.columns) != {'date', *metrics}:
        raise DailyInputError('Daily sheet columns differ from the reviewed contract, or input is empty')
    for metric in metrics:
        # Keep exact integers even in columns with missing values.
        values = [_checked_daily_count(value, metric) for value in data[metric]]
        data[metric] = pd.Series(values, index=data.index, dtype=object)
    return data


def daily_count_frame(spark, frame, kind, schema=None):
    """Missing counts are unknown; reject schema drift and lossy numeric casts."""
    from pyspark.sql.types import DateType, LongType, StringType, StructField, StructType, TimestampType

    if kind not in DAILY_METRICS:
        raise ValueError('Unknown daily metric kind')
    metrics = DAILY_METRICS[kind]
    columns = ('date',) + metrics + DAILY_PROVENANCE
    if not frame.columns.is_unique or set(frame.columns) != set(columns) or frame.empty:
        raise DailyInputError('Daily count columns differ from the reviewed contract, or input is empty')
    if schema is None:
        schema = StructType([StructField(c, DateType() if c == 'date' else
                           LongType() if c in metrics else StringType() if c == 'source_file' else TimestampType(), True)
                             for c in columns])
    if set(schema.fieldNames()) != set(columns) or len(schema) != len(columns):
        raise ValueError('Daily count target requires explicit schema migration')
    for f in schema:
        expected = ((DateType, TimestampType) if f.name == 'date' else (LongType,) if f.name in metrics
                    else (StringType,) if f.name == 'source_file' else (TimestampType,))
        if not isinstance(f.dataType, expected):
            raise ValueError('Daily count target requires date/timestamp, bigint counts and typed provenance')
    if isinstance(schema['date'].dataType, TimestampType) and spark.conf.get('spark.sql.session.timeZone') not in ('UTC', 'Etc/UTC', 'Z'):
        raise ValueError('Legacy timestamp daily keys require an explicit UTC Spark session')
    rows, dates = [], set()
    for values in frame[schema.fieldNames()].itertuples(index=False, name=None):
        row = []
        for f, value in zip(schema, values):
            if f.name == 'date':
                if pd.isna(value) or not isinstance(value, (date, datetime, pd.Timestamp)):
                    raise DailyInputError('Daily counts require parsed dates')
                stamp = pd.Timestamp(value)
                if stamp.tzinfo is not None or stamp != stamp.normalize() or stamp in dates:
                    raise DailyInputError('Daily counts require unique timezone-free daily dates')
                dates.add(stamp)
                row.append(stamp.date() if isinstance(f.dataType, DateType) else stamp.to_pydatetime().replace(tzinfo=timezone.utc))
            elif f.name in metrics:
                row.append(_checked_daily_count(value, f.name))
            elif f.name == 'source_file':
                if not isinstance(value, str) or not value.strip():
                    raise ValueError('Daily counts require source filename provenance')
                row.append(value)
            else:
                if pd.isna(value) or not isinstance(value, (datetime, pd.Timestamp)):
                    raise ValueError('Daily counts require ingestion and file timestamps')
                stamp = pd.Timestamp(value)
                if stamp.tzinfo is None:
                    raise ValueError('Daily provenance timestamps require an explicit timezone')
                row.append(stamp.to_pydatetime().astimezone(timezone.utc))
        rows.append(tuple(row))
    return spark.createDataFrame(rows, schema=schema)


def write_daily_counts(spark, table, frame, kind, *, before_write=None):
    """Coalesce unknown counts; apply explicit zero and downward revisions.

    This is a current-value projection, not raw observation history. Row-level
    provenance identifies the latest applied input, not every retained field.
    Requires exclusive writers and separate immutable input retention.
    """
    from delta.tables import DeltaTable

    if not spark.catalog.tableExists(table):
        source = daily_count_frame(spark, frame, kind)
        if before_write is not None:
            before_write()
        source.write.format('delta').saveAsTable(table)
        return
    target = DeltaTable.forName(spark, table)
    existing = target.toDF()
    source = daily_count_frame(spark, frame, kind, existing.schema)
    if existing.where('date IS NULL OR date != CAST(CAST(date AS DATE) AS TIMESTAMP)').limit(1).count():
        raise ValueError('Daily count target contains missing or non-daily keys')
    if existing.groupBy('date').count().where('count > 1').limit(1).count():
        raise ValueError('Daily count target contains duplicate dates')
    if kind == 'totals' and existing.where('impressions < 0').limit(1).count():
        raise ValueError('Daily totals target contains negative impressions; migration required')
    if kind == 'discovery' and existing.where('members_reached < 0').limit(1).count():
        raise ValueError('Discovery target contains negative counts; migration required')
    metrics = DAILY_METRICS[kind]
    updates = {c: 'coalesce(s.' + c + ', t.' + c + ')' for c in metrics}
    updates.update({c: 's.' + c for c in DAILY_PROVENANCE})
    supplied = ' OR '.join('s.' + c + ' IS NOT NULL' for c in metrics)
    operation = target.alias('t').merge(source.alias('s'), 't.date = s.date').whenMatchedUpdate(
        condition=supplied, set=updates
    ).whenNotMatchedInsertAll()
    if before_write is not None:
        before_write()
    operation.execute()
