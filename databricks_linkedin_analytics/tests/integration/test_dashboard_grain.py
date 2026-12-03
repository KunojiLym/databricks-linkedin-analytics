"""Execute exported dashboard queries against deliberately different fact grains.

Local Spark checks SQL/data bindings; it does not replace a native dashboard import.
"""
from datetime import date
from pathlib import Path
import json
import re
import uuid
import pytest
from test_post_snapshot_delta import spark

ROOT = Path(__file__).resolve().parents[2] / 'src/linkedin_analytics_jobs'
DASHBOARD = ROOT / '4. data product/LinkedIn Statistics.lvdash.json'


@pytest.fixture(scope='module')
def dashboard_data(spark):
    dashboard = json.loads(DASHBOARD.read_text(encoding='utf-8'))
    names = {key: 'dashboard_' + uuid.uuid4().hex for key in (
        'SILVER_IMPRESSIONS_TABLE', 'SILVER_ENGAGEMENTS_TABLE', 'SILVER_POSTS_TABLE',
        'SILVER_TOTALS_TABLE', 'SILVER_FOLLOWERS_TABLE', 'FCT_DAILY_POST_STATS_TABLE',
        'FCT_DAILY_PROFILE_STATS_TABLE', 'DIM_DATE_TABLE', 'DIM_TIMESTAMP_TABLE')}
    dates = [date(2025, 10, day) for day in (1, 8, 15, 22)]
    a, b = 'https://example.test/a', 'https://example.test/b'
    try:
        spark.createDataFrame([(a,date(2025,9,30),10,dates[0]), (a,date(2025,9,30),30,dates[1]),
                               (a,date(2025,9,30),0,dates[2])],
            'post_url string, post_publish_date date, impressions bigint, analytics_date date').createOrReplaceTempView(names['SILVER_IMPRESSIONS_TABLE'])
        spark.createDataFrame([(a,date(2025,9,30),1,dates[0]), (a,date(2025,9,30),6,dates[1]),
                               (a,date(2025,9,30),0,dates[2]), (b,None,5,dates[1])],
            'post_url string, post_publish_date date, engagements bigint, analytics_date date').createOrReplaceTempView(names['SILVER_ENGAGEMENTS_TABLE'])
        spark.createDataFrame([(a,None,None,date(2025,9,30),'Pipeline title','Pipeline text'), (b,None,None,None,None,None)],
            'post_url string, link string, post_publish_timestamp timestamp, post_publish_date date, title string, content string').createOrReplaceTempView(names['SILVER_POSTS_TABLE'])
        spark.createDataFrame([(dates[0],1000,100),(dates[1],2000,400),(dates[3],4000,800)],
            'date date, impressions bigint, engagements bigint').createOrReplaceTempView(names['SILVER_TOTALS_TABLE'])
        spark.createDataFrame([(d,1) for d in dates], 'date date, new_followers bigint').createOrReplaceTempView(names['SILVER_FOLLOWERS_TABLE'])
        for filename,key in [('create_fct_daily_post_stats_table.sql','FCT_DAILY_POST_STATS_TABLE'),
                             ('create_fct_daily_profile_stats_table.sql','FCT_DAILY_PROFILE_STATS_TABLE'),
                             ('create_dim_date_table.sql','DIM_DATE_TABLE')]:
            sql=(ROOT/'3. gold modelling/pipeline_gold_create'/filename).read_text(encoding='utf-8').split(' AS',1)[1]
            for variable,name in names.items():
                sql=sql.replace('${SILVER_CATALOG}.${SILVER_SCHEMA}.${'+variable+'}',name)
            spark.sql(sql).createOrReplaceTempView(names[key])
        views={}
        for dataset in dashboard['datasets']:
            if dataset['displayName']=='dim_timestamp': continue
            sql=''.join(dataset['queryLines'])
            for variable,name in names.items():
                sql=sql.replace("IDENTIFIER (:"+variable+")",name)
            view='dashboard_dataset_'+uuid.uuid4().hex
            spark.sql(sql).createOrReplaceTempView(view)
            views[dataset['name']]=view
        yield dashboard, names, views, dates
    finally:
        for view in list(names.values())+list(locals().get('views',{}).values()):
            spark.catalog.dropTempView(view)


def widget(dashboard, name):
    return next(item['widget'] for page in dashboard['pages'] for item in page['layout'] if item['widget']['name']==name)


def run_widget(spark, data, name, predicate=None):
    dashboard, _, views, _=data
    query=widget(dashboard,name)['queries'][0]['query']
    dataset=next(d for d in dashboard['datasets'] if d['name']==query['datasetName'])
    measures={c['displayName']:c['expression'] for c in dataset.get('columns',[])}
    fields=[]; group=[]
    for field in query['fields']:
        expression=re.sub(r'MEASURE\(`([^`]+)`\)',lambda m:measures[m[1]],field['expression'])
        fields.append(expression+' AS `'+field['name']+'`')
        if not re.search(r'\b(SUM|AVG|COUNT|MIN|MAX)\s*\(',expression,re.I): group.append(expression)
    filters=[f['expression'] for f in query.get('filters',[]) if not f['expression'].endswith(' OR TRUE')]
    if predicate: filters.append(predicate)
    filters=[re.sub(r'IN_RANGE\(([^,]+), ([^,]+), ([^)]+)\)',r'(\1 BETWEEN \2 AND \3)',f) for f in filters]
    sql='SELECT '+', '.join(fields)+' FROM '+views[query['datasetName']]
    if filters:sql+=' WHERE '+' AND '.join('('+f+')' for f in filters)
    if not query['disaggregated'] and group:sql+=' GROUP BY '+', '.join(group)
    return spark.sql(sql).collect()


def test_post_fact_excludes_profile_totals(spark,dashboard_data):
    _,names,_,_=dashboard_data
    rows=spark.table(names['FCT_DAILY_POST_STATS_TABLE']).collect()
    assert len(rows)==4
    assert {r.post_id for r in rows}=={'https://example.test/a','https://example.test/b'}


def test_summary_uses_profile_totals_and_keeps_follower_only_days(spark,dashboard_data):
    rows=run_widget(spark,dashboard_data,'29502871')
    by_date={r[0].date():r for r in rows}
    dates=dashboard_data[3]
    assert len(rows)==4
    assert by_date[dates[0]][2]==1000
    assert by_date[dates[2]][1] is None and by_date[dates[2]][2] is None
    assert by_date[dates[3]][2]==4000
    assert run_widget(spark,dashboard_data,'4a51b1e4')[0][0] is None
    known=run_widget(spark,dashboard_data,'4a51b1e4',"analytics_date = DATE '2025-10-08'")[0][0]
    assert known==pytest.approx(.2)


def test_by_day_profile_counters_and_full_history_baseline(spark,dashboard_data):
    dashboard=dashboard_data[0]
    date_filter=widget(dashboard,'f6d6a1f8')
    targets={q['query']['datasetName'] for q in date_filter['queries']}
    for name,expected in [('e43e3e0d',4000),('984602ef',800)]:
        assert widget(dashboard,name)['queries'][0]['query']['datasetName'] in targets
        rows=run_widget(spark,dashboard_data,name,"analytics_date = DATE '2025-10-22'")
        assert rows[0][0]==expected
    # A follower-only day still has a weekday baseline; selecting its date must
    # not reduce that baseline to the selected day's value.
    assert run_widget(spark,dashboard_data,'3aec9f02',"analytics_date = DATE '2025-10-15'")[0][0]==pytest.approx(7000/3)
    assert run_widget(spark,dashboard_data,'2f8941b8',"analytics_date = DATE '2025-10-15'")[0][0]==pytest.approx(1300/3)


def test_peak_rate_is_peak_of_known_positive_denominator_days(spark,dashboard_data):
    assert run_widget(spark,dashboard_data,'9d9e9acd')[0][0]==pytest.approx(.2)
    assert run_widget(spark,dashboard_data,'9d9e9acd',"analytics_date = DATE '2025-10-01'")[0][0]==pytest.approx(.1)
    assert run_widget(spark,dashboard_data,'9d9e9acd',"analytics_date = DATE '2025-10-15'")[0][0] is None


def test_metadata_does_not_require_a_publication_day_observation(spark,dashboard_data):
    dashboard=dashboard_data[0]
    rows=run_widget(spark,dashboard_data,'d38d694a',"post_id = 'https://example.test/a'")
    assert len(rows)==1 and 'Pipeline title' in list(rows[0])
    rows=run_widget(spark,dashboard_data,'56b6633d',"post_id = 'https://example.test/a'")
    assert len(rows)==1 and rows[0][0]=='Pipeline text'
    assert run_widget(spark,dashboard_data,'56b6633d',"post_id = 'https://example.test/b'")[0][0] is None
    assert widget(dashboard,'56b6633d')['spec']['encodings']['columns'][0]['style']['type']=='basic'
    selector=widget(dashboard,'44497927')
    assert widget(dashboard,'56b6633d')['queries'][0]['query']['datasetName'] in {q['query']['datasetName'] for q in selector['queries']}


def test_observed_post_aggregates_respect_filter_and_count_each_row_once(spark,dashboard_data):
    for name in ('d0165024','fa3a2e2a'):
        rows=run_widget(spark,dashboard_data,name)
        by_post={r['post_id']:r for r in rows}
        assert len(rows)==2
        assert by_post['https://example.test/a']['total_impressions']==40
        assert by_post['https://example.test/b']['total_impressions'] is None
        filtered=run_widget(spark,dashboard_data,name,"analytics_date = DATE '2025-10-08'")
        assert next(r for r in filtered if r['post_id'].endswith('/a'))['total_impressions']==30
    rows=run_widget(spark,dashboard_data,'d0165024')
    assert next(r for r in rows if r['post_id'].endswith('/b'))['engagement_rate'] is None


def test_filter_bindings_and_publication_filter_scope(dashboard_data):
    dashboard=dashboard_data[0]
    datasets={d['name'] for d in dashboard['datasets']}
    for page in dashboard['pages']:
        for item in page['layout']:
            w=item['widget'];queries={q['name']:q['query'] for q in w.get('queries',[])}
            assert all(q['datasetName'] in datasets for q in queries.values())
            for field in w.get('spec',{}).get('encodings',{}).get('fields',[]):
                names={f['name'] for f in queries[field['queryName']]['fields']}
                if w['spec']['widgetType']=='range-slider':
                    assert {'min('+field['fieldName']+')','max('+field['fieldName']+')'} <= names
                else:
                    assert field['fieldName'] in names
    publication=widget(dashboard,'232133be')
    assert 'selection' not in publication['spec']
    targets={q['query']['datasetName'] for q in publication['queries']}
    assert {'c2b17097','2df03904'} <= targets
    assert '79027dcc' not in targets


def test_dashboard_queries_follow_the_selected_schema(spark, dashboard_data):
    """Execute original query text in two real SQL namespaces.

    Spark models query context; native CLI/dashboard propagation remains a gate.
    """
    from pyspark.sql import functions as F
    dashboard,names,_,_=dashboard_data
    original=spark.catalog.currentDatabase()
    schemas=['dashboard_target_'+uuid.uuid4().hex for _ in range(2)]
    outputs=[]
    try:
        for index,schema in enumerate(schemas):
            spark.sql('CREATE DATABASE '+schema)
            for parameter,fixture in [('FCT_DAILY_POST_STATS_TABLE',names['FCT_DAILY_POST_STATS_TABLE']),
                                      ('FCT_DAILY_PROFILE_STATS_TABLE',names['FCT_DAILY_PROFILE_STATS_TABLE']),
                                      ('DIM_DATE_TABLE',names['DIM_DATE_TABLE'])]:
                definition=next(p for d in dashboard['datasets'] for p in d['parameters'] if p['keyword']==parameter)
                table=definition['defaultSelection']['values']['values'][0]['value']
                frame=spark.table(fixture)
                if 'impressions' in frame.columns:
                    frame=frame.withColumn('impressions',F.col('impressions')*(index+1))
                frame.write.format('delta').saveAsTable(schema+'.'+table)
            stamp=next(d for d in dashboard['datasets'] if d['displayName']=='dim_timestamp')
            stamp_name=next(p for p in stamp['parameters'] if p['keyword']=='DIM_TIMESTAMP_TABLE')['defaultSelection']['values']['values'][0]['value']
            spark.createDataFrame([(index,)],'timestamp_key bigint').write.format('delta').saveAsTable(schema+'.'+stamp_name)
            spark.catalog.setCurrentDatabase(schema)
            rows={}
            for dataset in dashboard['datasets']:
                parameters={p['keyword']:p['defaultSelection']['values']['values'][0]['value'] for p in dataset['parameters']}
                # Map the old fixed UC namespace to the first local fixture only.
                # This avoids OSS catalog limits without following the active schema.
                if 'GOLD_CATALOG' in parameters:parameters['GOLD_CATALOG']='spark_catalog'
                if 'GOLD_SCHEMA' in parameters:parameters['GOLD_SCHEMA']=schemas[0]
                rows[dataset['displayName']]=spark.sql(''.join(dataset['queryLines']),args=parameters).collect()
            outputs.append(rows)
        for dataset in ('fct_daily_post_statistics','enriched_daily_posts','fct_daily_profile_statistics'):
            sums=[sum(r.impressions or 0 for r in result[dataset]) for result in outputs]
            assert sums[0]>0 and sums[1]==2*sums[0],(dataset,sums)
        assert outputs[0]['dim_timestamp'][0].timestamp_key==0
        assert outputs[1]['dim_timestamp'][0].timestamp_key==1
        assert len(outputs[0]['observed_post_metadata'])==len(outputs[1]['observed_post_metadata'])==2
    finally:
        spark.catalog.setCurrentDatabase(original)
        for schema in schemas:spark.sql('DROP DATABASE IF EXISTS '+schema+' CASCADE')
