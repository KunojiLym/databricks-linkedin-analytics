"""Typed pipeline metadata patches; missing cells do not erase known values."""
from urllib.parse import urlsplit

import pandas as pd

PATCH_COLUMNS = ('post_url', 'true_url', 'title', 'content')


class PatchInputError(ValueError):
    """Reject invalid workbook values before dispatching a patch write."""


def read_patch_sheet(path):
    """Manual patches can use formulas. Read their saved results without recalculation."""
    from io import BytesIO

    with open(path, 'rb') as stream:
        raw = stream.read()
    # Compare the formula and saved-value views of the same patch before parsing.
    with pd.ExcelFile(BytesIO(raw), engine='openpyxl', engine_kwargs={'data_only': False}) as source, \
            pd.ExcelFile(BytesIO(raw), engine='openpyxl') as saved:
        sheet = source.book.worksheets[0]
        results = saved.book.worksheets[0]
        sheet.reset_dimensions()
        results.reset_dimensions()
        for row, values in zip(sheet.rows, results.rows, strict=True):
            for cell, result in zip(row, values, strict=True):
                if result.data_type == 'e':
                    raise PatchInputError('Excel error in the patch worksheet.')
                if cell.data_type == 'f' and result.value is None:
                    raise PatchInputError('Patch formula has no cached result.')
        return saved.parse(0, dtype=object, keep_default_na=False, na_values=[''])


def patch_frame(spark, frame):
    from pyspark.sql.types import StringType, StructField, StructType

    if not frame.columns.is_unique or set(frame.columns) != set(PATCH_COLUMNS) or frame.empty:
        raise PatchInputError('Patch requires exactly post_url, true_url, title, content and at least one row')
    rows, keys = [], set()
    for values in frame[list(PATCH_COLUMNS)].itertuples(index=False, name=None):
        row = []
        for value in values:
            if pd.isna(value) or (isinstance(value, str) and not value.strip()):
                row.append(None)
            elif isinstance(value, str):
                row.append(value)
            else:
                raise PatchInputError('Patch fields must be strings or missing')
        if row[0] is None or row[0] in keys:
            raise PatchInputError('Patch requires distinct nonempty source URLs')
        for url in row[:2]:
            if url is None:
                continue
            try:
                link = urlsplit(url)
            except ValueError:
                raise PatchInputError('Invalid patch URL') from None
            if link.scheme not in ('http', 'https') or not link.hostname or any(c.isspace() for c in url):
                raise PatchInputError('Patch URLs require HTTP or HTTPS links without whitespace')
        keys.add(row[0])
        rows.append(tuple(row))
    return spark.createDataFrame(rows, StructType([StructField(c, StringType(), c != 'post_url') for c in PATCH_COLUMNS]))


def write_post_patch(spark, table, frame, before_write=None):
    from delta.tables import DeltaTable
    from pyspark.sql.functions import coalesce, col, count, lit, when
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
        # Match Unicode whitespace in the JVM as well as in Python.
        invalid_key = col('post_url').isNull() | (col('post_url') == '') | col('post_url').rlike(r'(?U)\s')
        invalid_link = col('true_url').rlike(r'(?U)\S') & col('true_url').rlike(r'(?U)\s')
        if target.where(invalid_key | invalid_link).limit(1).count():
            raise ValueError('Patch target contains empty source keys or whitespace in URLs')
        if target.groupBy('post_url').agg(count(lit(1)).alias('n')).where(col('n') > 1).limit(1).count():
            raise ValueError('Patch target contains duplicate source URLs')
        delta = DeltaTable.forName(spark, table)
    if before_write is not None:
        before_write()
    if exists:
        updates = {c: coalesce(col('s.' + c), when(col('t.' + c).rlike(r'(?U)\S'), col('t.' + c)))
                   for c in PATCH_COLUMNS if c != 'post_url'}
        (delta.alias('t').merge(source.alias('s'), 't.post_url = s.post_url')
         .whenMatchedUpdate(set=updates)
         .whenNotMatchedInsertAll().execute())
    else:
        source.write.format('delta').mode('errorifexists').saveAsTable(table)
