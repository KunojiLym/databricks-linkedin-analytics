from datetime import date, datetime
from pathlib import Path
import uuid
import pytest
from test_post_snapshot_delta import spark

GOLD = Path(__file__).resolve().parents[2] / 'src/linkedin_analytics_jobs/3. gold modelling/pipeline_gold_create'

def query(filename, names):
    sql = (GOLD / filename).read_text(encoding='utf-8').split(' AS', 1)[1]
    for variable, name in names.items():
        sql = sql.replace('$' + '{SILVER_CATALOG}.$' + '{SILVER_SCHEMA}.$' + '{' + variable + '}', name)
    return sql

@pytest.mark.parametrize('has_totals', [True, False])
def test_profile_keeps_follower_only_dates_and_unknown_counts(spark, has_totals):
    names={key:'gold_coverage_'+uuid.uuid4().hex for key in ('SILVER_TOTALS_TABLE','SILVER_FOLLOWERS_TABLE')}
    totals=[(date(2025,10,1),10,2),(date(2025,10,2),7,None)] if has_totals else []
    followers=[(date(2025,10,2),0),(date(2025,10,3),5),(date(2025,10,5),None)]
    try:
        spark.createDataFrame(totals,'date date, impressions bigint, engagements bigint').createOrReplaceTempView(names['SILVER_TOTALS_TABLE'])
        spark.createDataFrame(followers,'date date, new_followers bigint').createOrReplaceTempView(names['SILVER_FOLLOWERS_TABLE'])
        rows={r.analytics_date:r for r in spark.sql(query('create_fct_daily_profile_stats_table.sql',names)).collect()}
        assert set(rows)=={r[0] for r in totals+followers}
        assert rows[date(2025,10,3)].new_followers==5
        assert rows[date(2025,10,3)].impressions is None
        assert rows[date(2025,10,3)].engagements is None
        assert rows[date(2025,10,3)].change_in_impressions is None
        assert rows[date(2025,10,5)].new_followers is None
        assert rows[date(2025,10,2)].new_followers==0
        if has_totals:
            assert rows[date(2025,10,2)].change_in_impressions==-3
            assert rows[date(2025,10,2)].change_in_engagements is None
        assert spark.table(names['SILVER_TOTALS_TABLE']).count()==len(totals)
        assert spark.table(names['SILVER_FOLLOWERS_TABLE']).count()==len(followers)
    finally:
        for name in names.values():spark.catalog.dropTempView(name)

def test_date_dimension_covers_each_observation_and_publication_date(spark):
    names={key:'gold_dates_'+uuid.uuid4().hex for key in ('SILVER_TOTALS_TABLE','SILVER_FOLLOWERS_TABLE','SILVER_IMPRESSIONS_TABLE','SILVER_ENGAGEMENTS_TABLE','SILVER_POSTS_TABLE')}
    try:
        for key,day in [('SILVER_TOTALS_TABLE',1),('SILVER_FOLLOWERS_TABLE',2)]:
            spark.createDataFrame([(date(2025,10,day),),(None,)],'date date').createOrReplaceTempView(names[key])
        for key,day in [('SILVER_IMPRESSIONS_TABLE',3),('SILVER_ENGAGEMENTS_TABLE',4)]:
            spark.createDataFrame([(date(2025,10,day),date(2025,9,day)),(None,None)],'analytics_date date, post_publish_date date').createOrReplaceTempView(names[key])
        spark.createDataFrame([(date(2025,9,5),),(date(2025,10,1),),(None,)],'post_publish_date date').createOrReplaceTempView(names['SILVER_POSTS_TABLE'])
        rows=spark.sql(query('create_dim_date_table.sql',names)).collect()
        assert {r.date for r in rows}=={date(2025,10,d) for d in (1,2,3,4)}|{date(2025,9,d) for d in (3,4,5)}
        assert len(rows)==7
        saturday=next(r for r in rows if r.date==date(2025,10,4))
        assert saturday.weekday==5 and saturday.is_weekend
    finally:
        for name in names.values():spark.catalog.dropTempView(name)

@pytest.mark.parametrize('session_zone',['UTC','Asia/Singapore'])
def test_unverified_timestamp_never_claims_utc_or_singapore_time(spark, session_zone):
    name='gold_time_'+uuid.uuid4().hex
    original_zone=spark.conf.get('spark.sql.session.timeZone')
    try:
        spark.conf.set('spark.sql.session.timeZone',session_zone)
        source=spark.createDataFrame([(datetime(2025,10,1,23,30),),(datetime(2025,10,1,23,30),),(None,)],'post_publish_timestamp timestamp')
        source.createOrReplaceTempView(name)
        rows=spark.sql(query('create_dim_timestamp_table.sql',{'SILVER_POSTS_TABLE':name})).collect()
        assert len(rows)==1
        assert rows[0].timestamp==source.first().post_publish_timestamp
        for field in ('sg_timestamp','utc_date','utc_hour','utc_minute','sgt_date','sgt_hour','sgt_minute'):
            assert rows[0][field] is None,field
        assert rows[0].timezone_status=='unverified_source_timezone'
        assert spark.table(name).count()==3
    finally:
        spark.conf.set('spark.sql.session.timeZone',original_zone)
        spark.catalog.dropTempView(name)
