from datetime import date, datetime, timezone
import importlib.util
from pathlib import Path

import pandas as pd
import pytest

HERE = Path(__file__).resolve()
PATH = next(p for p in (HERE.parents[1]/'ranked_posts.py', HERE.parents[2]/'src/linkedin_analytics_jobs/utils/ranked_posts.py') if p.exists())
spec = importlib.util.spec_from_file_location('ranked_tested', PATH)
ranked = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ranked)
HEADERS = ['Post URL', 'Post publish date', 'Engagements', 'Unnamed: 3', 'Post URL.1', 'Post publish date.1', 'Impressions']


def workbook(rows):
    return pd.DataFrame(rows, columns=HEADERS, dtype=object)


def test_partial_rows_null_counts_zero_and_distinct_source_urls_survive():
    frame = workbook([
        ['https://example.test/one', None, 0, None, 'https://example.test/two', '10/1/2025', None],
        ['https://example.test/two', '2025-10-01', None, None, 'https://example.test/one', None, 5],
        [None]*7])
    before = frame.copy(deep=True)
    got = ranked.parse_ranked_posts(frame)
    assert got['engagements'].to_dict('records') == [
        dict(post_url='https://example.test/one', post_publish_date=None, engagements=0),
        dict(post_url='https://example.test/two', post_publish_date=date(2025,10,1), engagements=None)]
    assert got['impressions'].iloc[0].impressions is None
    assert len(got['impressions']) == 2
    pd.testing.assert_frame_equal(frame, before)


def test_actual_xlsx_reads_preserve_partial_rows_and_empty_layout(tmp_path):
    path=tmp_path/'ranked.xlsx'
    for rows in ([[None]*7], [['https://example.test/one', None, 3, None, 'https://example.test/two', datetime(2025,10,1), None]]):
        workbook(rows).to_excel(path, index=False, startrow=2, engine='openpyxl')
        result=ranked.parse_ranked_posts(pd.read_excel(path, skiprows=2, dtype=object))
        assert len(result['engagements']) == (0 if rows[0][0] is None else 1)
        assert list(result['impressions'].columns) == ['post_url','post_publish_date','impressions']


@pytest.mark.parametrize('value',[True, '12.0', ' 3', '1e3', -(2**63)-1, 1.5, float('inf'), float('-inf'), float(2**53), 2**63])
def test_invalid_counts_refuse_without_silent_drop(value):
    with pytest.raises(ValueError):
        ranked.parse_ranked_posts(workbook([['https://example.test/one', None, value, None, None, None, None]]))


@pytest.mark.parametrize('value',[45931, 'garbage', '2025-02-30', '31/12/2025', datetime(2025,10,1,1), datetime(2025,10,1,tzinfo=timezone.utc)])
def test_unreviewed_dates_refuse(value):
    with pytest.raises(ValueError):
        ranked.parse_ranked_posts(workbook([['https://example.test/one', value, 1, None, None, None, None]]))


@pytest.mark.parametrize('url',[None, '', ' https://example.test/one', 'others', 'https://example.test/a b'])
def test_populated_rows_without_valid_identity_refuse(url):
    with pytest.raises(ValueError):
        ranked.parse_ranked_posts(workbook([[url, None, 1, None, None, None, None]]))


def test_duplicates_and_conflicting_cross_block_dates_refuse():
    row=['https://example.test/one','10/1/2025',1,None,None,None,None]
    with pytest.raises(ValueError,match='Duplicate'):
        ranked.parse_ranked_posts(workbook([row,row]))
    with pytest.raises(ValueError,match='Conflicting'):
        ranked.parse_ranked_posts(workbook([row[:4]+['https://example.test/one','10/2/2025',3]]))


@pytest.mark.parametrize('change',['missing','extra','renamed','separator'])
def test_unreviewed_shape_or_populated_separator_refuses(change):
    frame=workbook([['https://example.test/one',None,1,None,None,None,None]])
    if change=='missing':frame=frame.iloc[:,:6]
    if change=='extra':frame['extra']=None
    if change=='renamed':frame=frame.rename(columns={'Engagements':'Engagement rate'})
    if change=='separator':frame.iloc[0,3]='unexpected'
    with pytest.raises(ValueError):ranked.parse_ranked_posts(frame)


def test_big_integer_is_not_coerced_to_float():
    got=ranked.parse_ranked_posts(workbook([['https://example.test/one',None,2**53+1,None,None,None,None]]))
    assert got['engagements'].iloc[0].engagements == 2**53+1


@pytest.mark.parametrize('stages',[[('one','2025-10-01'),('two','2025-10-01')],[('one','2025-10-01'),('one','2025-10-02')]])
def test_ambiguous_batch_selection_refuses_before_any_spark_access(stages):
    with pytest.raises(ValueError,match='Multiple stages'):
        ranked.replace_ranked_days(None,stages,'target','impressions')
