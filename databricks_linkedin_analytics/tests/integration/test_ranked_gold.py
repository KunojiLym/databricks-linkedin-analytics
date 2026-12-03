from datetime import date
from pathlib import Path
import uuid
import json
import re
from test_post_snapshot_delta import spark


def test_gold_retains_single_metric_posts_unknowns_and_calendar_gaps(spark):
    root=Path(__file__).resolve().parents[2]/'src/linkedin_analytics_jobs'
    query=(root/'3. gold modelling/pipeline_gold_create/create_fct_daily_post_stats_table.sql').read_text(encoding='utf-8').split(' AS',1)[1]
    names={k:'ranked_gold_'+uuid.uuid4().hex for k in ('impressions','engagements','posts','totals','gold','dates')}
    a,b,c='https://example.test/a','https://example.test/b','https://example.test/zero'
    try:
        spark.createDataFrame([(a,None,10,date(2025,10,1)),(a,None,None,date(2025,10,2)),(a,None,9,date(2025,10,4)),(c,None,0,date(2025,10,2))],
            'post_url string, post_publish_date date, impressions bigint, analytics_date date').createOrReplaceTempView(names['impressions'])
        spark.createDataFrame([(a,None,5,date(2025,10,1)),(b,date(2025,9,1),7,date(2025,10,2)),(c,None,0,date(2025,10,2))],
            'post_url string, post_publish_date date, engagements bigint, analytics_date date').createOrReplaceTempView(names['engagements'])
        spark.createDataFrame([], 'post_url string, link string, post_publish_timestamp timestamp, title string, content string').createOrReplaceTempView(names['posts'])
        spark.createDataFrame([], 'date date, impressions bigint, engagements bigint').createOrReplaceTempView(names['totals'])
        for var,key in [('SILVER_IMPRESSIONS_TABLE','impressions'),('SILVER_ENGAGEMENTS_TABLE','engagements'),('SILVER_POSTS_TABLE','posts'),('SILVER_TOTALS_TABLE','totals')]:
            query=query.replace('$'+'{SILVER_CATALOG}.$'+'{SILVER_SCHEMA}.$'+'{'+var+'}',names[key])
        rows=spark.sql(query).collect()
        assert len(rows)==5
        by_key={(r.post_id,r.analytics_date):r for r in rows}
        only_engagement=by_key[(b,date(2025,10,2))]
        assert only_engagement.engagements==7 and only_engagement.impressions is None
        missing=by_key[(a,date(2025,10,2))]
        assert missing.impressions is None and missing.engagements is None
        assert missing.change_in_impressions is None and missing.change_in_engagements is None
        assert by_key[(a,date(2025,10,4))].change_in_impressions is None
        assert not any(r.post_id=='others' for r in rows)
        spark.sql(query).createOrReplaceTempView(names['gold'])
        spark.createDataFrame([(date(2025,10,d),2,d,10,2025,40,'Wednesday',False) for d in (1,2,4)],
            'date date, weekday int, day int, month int, year int, week int, weekday_str string, is_weekend boolean').createOrReplaceTempView(names['dates'])
        dashboard=json.loads((root/'4. data product/LinkedIn Statistics.lvdash.json').read_text(encoding='utf-8'))
        dataset=next(d for d in dashboard['datasets'] if d['displayName']=='enriched_daily_posts')
        enriched=''.join(dataset['queryLines'])
        for variable,key in [('FCT_DAILY_POST_STATS_TABLE','gold'),('DIM_DATE_TABLE','dates')]:
            enriched=enriched.replace("IDENTIFIER (:GOLD_CATALOG || '.' || :GOLD_SCHEMA || '.' || :"+variable+")",names[key])
        assert 'IDENTIFIER' not in enriched and 'gold.linkedin.' not in enriched
        enriched_rows=spark.sql(enriched).collect()
        assert len(enriched_rows)==5
        rate=next(c['expression'] for c in dataset['columns'] if c['displayName']=='Aggregated Engagement Rate')
        assert all(r.rate is None for r in spark.sql('SELECT '+rate+' AS rate FROM '+names['gold']+' GROUP BY post_id').collect())
        assert all(r.change_in_impressions is None and r.change_in_engagements is None for r in enriched_rows)
        expression=next(c['expression'] for c in dataset['columns'] if c['displayName']=='Aggregate Count of Posts with Impressions')
        assert spark.sql('SELECT '+expression+' AS observed FROM '+names['gold']).first().observed==2

    finally:
        for name in names.values():spark.catalog.dropTempView(name)


def test_profile_definition_and_dashboard_binding_match_profile_grain(spark):
    root=Path(__file__).resolve().parents[2]/'src/linkedin_analytics_jobs'
    sql=(root/'3. gold modelling/pipeline_gold_create/create_fct_daily_profile_stats_table.sql').read_text(encoding='utf-8')
    assert '$'+'{FCT_DAILY_PROFILE_STATS_TABLE}' in sql.split(' AS',1)[0]
    post_sql=(root/'3. gold modelling/pipeline_gold_create/create_fct_daily_post_stats_table.sql').read_text(encoding='utf-8')
    assert '$'+'{FCT_DAILY_POST_STATS_TABLE}' in post_sql.split(' AS',1)[0]
    query=sql.split(' AS',1)[1]
    names={k:'profile_gold_'+uuid.uuid4().hex for k in ('totals','followers','gold')}
    try:
        spark.createDataFrame([(date(2025,10,1),10,None),(date(2025,10,2),0,2)],
            'date date, impressions bigint, engagements bigint').createOrReplaceTempView(names['totals'])
        spark.createDataFrame([(date(2025,10,1),None),(date(2025,10,2),3)],
            'date date, new_followers bigint').createOrReplaceTempView(names['followers'])
        for variable,key in [('SILVER_TOTALS_TABLE','totals'),('SILVER_FOLLOWERS_TABLE','followers')]:
            query=query.replace('$'+'{SILVER_CATALOG}.$'+'{SILVER_SCHEMA}.$'+'{'+variable+'}',names[key])
        spark.sql(query).createOrReplaceTempView(names['gold'])
        dashboard=json.loads((root/'4. data product/LinkedIn Statistics.lvdash.json').read_text(encoding='utf-8'))
        dataset=next(d for d in dashboard['datasets'] if d['displayName']=='fct_daily_profile_statistics')
        bound=''.join(dataset['queryLines']).replace("IDENTIFIER (:GOLD_CATALOG || '.' || :GOLD_SCHEMA || '.' || :FCT_DAILY_PROFILE_STATS_TABLE)",names['gold'])
        rows=spark.sql(bound).orderBy('analytics_date').collect()
        assert len(rows)==2 and rows[0].engagements is None and rows[0].new_followers is None
        assert rows[1].new_followers==3 and rows[1].change_in_impressions==-10
        assert rows[1].change_in_engagements is None
    finally:
        for name in names.values():spark.catalog.dropTempView(name)
