"""Typed pipeline metadata patches; missing cells do not erase known values."""
import pandas as pd

PATCH_COLUMNS = ('post_url', 'true_url', 'title', 'content')


def patch_frame(spark, frame):
    from pyspark.sql.types import StringType, StructField, StructType

    if not frame.columns.is_unique or set(frame.columns) != set(PATCH_COLUMNS) or frame.empty:
        raise ValueError('Patch requires exactly post_url, true_url, title, content and at least one row')
    rows, keys = [], set()
    for values in frame[list(PATCH_COLUMNS)].itertuples(index=False, name=None):
        row = []
        for value in values:
            if pd.isna(value):
                row.append(None)
            elif isinstance(value, str):
                row.append(value)
            else:
                raise ValueError('Patch fields must be strings or missing')
        if row[0] is None or not row[0].strip() or row[0] in keys:
            raise ValueError('Patch requires distinct nonempty source URLs')
        keys.add(row[0])
        rows.append(tuple(row))
    return spark.createDataFrame(rows, StructType([StructField(c, StringType(), c != 'post_url') for c in PATCH_COLUMNS]))


def write_post_patch(spark, table, frame, before_write=None):
    from delta.tables import DeltaTable
    from pyspark.sql.functions import col, count, lit
    from pyspark.sql.types import StringType
    import re

    if not isinstance(table, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*){0,2}', table):
        raise ValueError('Invalid patch target identifier')
    source = patch_frame(spark, frame)
    exists = spark.catalog.tableExists(table)
    if exists:
        target = spark.table(table)
        if (len(target.schema) != len(PATCH_COLUMNS) or set(target.columns) != set(PATCH_COLUMNS) or
                any(not isinstance(f.dataType, StringType) for f in target.schema)):
            raise ValueError('Patch target requires explicit schema migration')
        if target.where(col('post_url').isNull() | (col('post_url').rlike(r'^\s*$'))).limit(1).count():
            raise ValueError('Patch target contains empty source URLs')
        if target.groupBy('post_url').agg(count(lit(1)).alias('n')).where(col('n') > 1).limit(1).count():
            raise ValueError('Patch target contains duplicate source URLs')
        delta = DeltaTable.forName(spark, table)
    if before_write is not None:
        before_write()
    if exists:
        (delta.alias('t').merge(source.alias('s'), 't.post_url = s.post_url')
         .whenMatchedUpdate(set={c: f'coalesce(s.{c}, t.{c})' for c in PATCH_COLUMNS if c != 'post_url'})
         .whenNotMatchedInsertAll().execute())
    else:
        source.write.format('delta').mode('errorifexists').saveAsTable(table)
