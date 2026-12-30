"""Reuse pipeline post/patch data without fetching URLs from imported workbooks.

Requires exclusive target ownership for the duration of each ingest batch.
Existing observations are retained; contradictory metadata needs review.
"""

POSTS_TYPES = {
    'post_url': 'string', 'post_publish_date': 'date',
    'ingestion_timestamp': 'timestamp', 'source_file': 'string',
    'source_file_timestamp': 'timestamp', 'html_content': 'binary',
    'link': 'string', 'title': 'string', 'content': 'string',
}
METADATA_SCHEMA = 'post_url string, post_publish_date date, link string, title string, content string'


def _post_rows(frame, *, patch=False):
    from pyspark.sql import functions as F

    types = {field.name: field.dataType.simpleString() for field in frame.schema}
    if types.get('post_url') != 'string':
        raise ValueError('Pipeline post data requires a STRING post_url')
    if frame.where(F.col('post_url').isNull() | (F.trim('post_url') == '')
                   | (F.trim('post_url') != F.col('post_url'))).limit(1).count():
        raise ValueError('Missing or padded pipeline post identity requires review')
    columns = [F.col('post_url')]
    for name in ('link', 'title', 'content'):
        source = 'true_url' if patch and name == 'link' else name
        if source in types and types[source] != 'string':
            raise ValueError('Pipeline metadata must use STRING columns: ' + source)
        value = F.col(source) if source in types else F.lit(None).cast('string')
        columns.append(F.when(F.trim(value) != '', value).alias(name))
    if 'post_publish_date' not in types:
        date = F.lit(None).cast('date')
    elif types['post_publish_date'] in ('date', 'timestamp'):
        date = F.to_date('post_publish_date')
    elif types['post_publish_date'] == 'string':
        raw = F.col('post_publish_date')
        date = F.when(raw.rlike(r'^\d{4}-\d{2}-\d{2}$'), F.to_date(raw, 'yyyy-MM-dd')).when(
            raw.rlike(r'^\d{1,2}/\d{1,2}/\d{4}$'), F.to_date(raw, 'M/d/yyyy'))
        if frame.where(raw.isNotNull() & date.isNull()).limit(1).count():
            raise ValueError('Unsupported publication date requires a source-specific adapter')
    else:
        raise ValueError('Unsupported pipeline publication date type')
    return frame.select(*columns, date.alias('post_publish_date'))


def _collapse_post_rows(frame, label):
    from pyspark.sql import functions as F

    fields = ['post_publish_date', 'link', 'title', 'content']
    grouped = frame.groupBy('post_url').agg(*[F.collect_set(name).alias(name) for name in fields])
    conflict = F.lit(False)
    for name in fields:
        conflict = conflict | (F.size(name) > 1)
    if grouped.where(conflict).limit(1).count():
        raise ValueError('Conflicting pipeline post metadata requires review: ' + label)
    return grouped.select('post_url', *[
        F.when(F.size(name) > 0, F.element_at(name, 1)).alias(name) for name in fields
    ])


def require_pipeline_sources(spark, *tables):
    """Missing configured tables are unavailable evidence, not empty sources."""
    for table in tables:
        if not spark.catalog.tableExists(table):
            raise ValueError("Required pipeline metadata source is missing: " + table)


def resolve_pipeline_posts(spark, posts_table, patch_table):
    """Use existing pipeline metadata, with nonblank patch values taking priority.

    Identical duplicates and complementary missing fields are safe to collapse.
    Conflicting non-null values within either source refuse before any writes.
    Patch-only identities survive; a title is never manufactured into body text.
    Both configured sources must exist; explicitly initialized empty tables work.
    """
    from pyspark.sql import functions as F

    require_pipeline_sources(spark, posts_table, patch_table)
    posts = _collapse_post_rows(_post_rows(spark.table(posts_table)), posts_table)
    patches = _collapse_post_rows(_post_rows(spark.table(patch_table), patch=True), patch_table)
    return posts.alias('p').join(patches.alias('r'), on='post_url', how='full_outer').select(
        'post_url', F.coalesce('r.post_publish_date', 'p.post_publish_date').alias('post_publish_date'),
        *[F.coalesce(F.col('r.' + name), F.col('p.' + name)).alias(name)
          for name in ('link', 'title', 'content')])


class PostDateConflict(ValueError):
    """The same post URL has two known publication dates."""


def prepare_pipeline_posts(spark, posts_table, observations):
    """Validate both rankings against existing posts before any daily write."""
    from pyspark.sql import functions as F, Window

    normalized = _post_rows(observations)
    dates = _collapse_post_rows(normalized, 'ranked observations').select('post_url', 'post_publish_date')
    target_types = dict(POSTS_TYPES)
    if spark.catalog.tableExists(posts_table):
        target = spark.table(posts_table)
        target_types = {field.name: field.dataType.simpleString() for field in target.schema}
        required = {'post_url', 'post_publish_date', 'link', 'title', 'content'}
        if not required.issubset(target_types) or set(target_types) - set(POSTS_TYPES):
            raise ValueError('Existing posts schema requires reviewed migration')
        for name, kind in target_types.items():
            permitted = {POSTS_TYPES[name]}
            if name == 'post_publish_date':
                permitted.add('timestamp')
            if name == 'html_content':
                permitted.add('string')
            if kind not in permitted:
                raise ValueError('Existing posts column requires reviewed migration: ' + name)
        current = _collapse_post_rows(_post_rows(target), posts_table)
        if dates.alias('s').join(current.alias('t'), 'post_url').where(
                F.col('s.post_publish_date').isNotNull() & F.col('t.post_publish_date').isNotNull()
                & (F.col('s.post_publish_date') != F.col('t.post_publish_date'))).limit(1).count():
            raise PostDateConflict('Changed publication date requires review')
    if not dates.limit(1).count():
        return None

    source_types = {field.name: field.dataType.simpleString() for field in observations.schema}
    provenance_names = ('ingestion_timestamp', 'source_file', 'source_file_timestamp')
    provenance = []
    for name in provenance_names:
        kind = POSTS_TYPES[name]
        if name in source_types and source_types[name] != kind:
            raise ValueError('Unsupported source provenance type: ' + name)
        provenance.append((F.col(name) if name in source_types else F.lit(None).cast(kind)).alias(name))
    source = observations.select('post_url', *provenance)
    source = source.withColumn('_rank', F.row_number().over(Window.partitionBy('post_url').orderBy(
        *[F.col(name).asc_nulls_last() for name in provenance_names]))).where('_rank = 1').drop('_rank')
    incoming = dates.join(source, 'post_url')
    for name in ('html_content', 'link', 'title', 'content'):
        incoming = incoming.withColumn(name, F.lit(None).cast(POSTS_TYPES[name]))
    return incoming.select(*[F.col(name).cast(kind).alias(name) for name, kind in target_types.items()])


def write_pipeline_posts(spark, posts_table, incoming):
    """Insert prepared new identities after staging. Leave existing enrichment intact."""
    from delta.tables import DeltaTable

    exists = spark.catalog.tableExists(posts_table)
    if incoming is None:
        if not exists:
            spark.createDataFrame([], ', '.join(f'{name} {kind}' for name, kind in POSTS_TYPES.items())).write.format('delta').saveAsTable(posts_table)
        return 0

    if exists:
        inserted = incoming.join(spark.table(posts_table).select('post_url'), 'post_url', 'left_anti').count()
        DeltaTable.forName(spark, posts_table).alias('t').merge(
            incoming.alias('s'), 't.post_url = s.post_url').whenNotMatchedInsertAll().execute()
    else:
        inserted = incoming.count()
        incoming.write.format('delta').saveAsTable(posts_table)
    return inserted


def seed_pipeline_posts(spark, posts_table, observations):
    """Prepare and insert together when no other daily writes need to intervene."""
    incoming = prepare_pipeline_posts(spark, posts_table, observations)
    return write_pipeline_posts(spark, posts_table, incoming)
