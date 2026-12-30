"""Daily count conversion rejects ambiguous inputs before any write."""
from datetime import datetime, timezone
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

PATH = Path(__file__).resolve().parents[2] / 'src/linkedin_analytics_jobs/utils/daily_write.py'
spec = importlib.util.spec_from_file_location('daily_write_tested', PATH)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def frame(value=12):
    return pd.DataFrame({'date': [datetime(2025, 10, 1)], 'impressions': pd.Series([value], dtype=object),
                         'engagements': [None], 'ingestion_timestamp': [datetime(2026, 12, 4, tzinfo=timezone.utc)],
                         'source_file': ['source.xlsx'], 'source_file_timestamp': [datetime(2026, 12, 3, tzinfo=timezone.utc)]})


def convert(data):
    return module.daily_count_frame(SimpleNamespace(createDataFrame=lambda rows, schema: (rows, schema)), data, 'totals')


def test_missing_bigint_precision_and_explicit_types():
    rows, schema = convert(frame(2**53+1))
    assert rows[0][1] == 2**53+1 and rows[0][2] is None
    assert schema['date'].dataType.simpleString() == 'date'
    assert schema['impressions'].dataType.simpleString() == 'bigint'
    rows, _ = convert(frame(float('nan')))
    assert rows[0][1] is None


@pytest.mark.parametrize('value', [True, '12', 1.5, float('inf'), float(2**53), 2**63, -(2**63)-1])
def test_lossy_count_refuses(value):
    with pytest.raises(ValueError): convert(frame(value))


def test_impressions_refuse_negative_counts_without_rejecting_signed_engagements_or_followers():
    with pytest.raises(module.DailyInputError, match='Impressions must be nonnegative'):
        convert(frame(-1))
    data = frame(0)
    data['engagements'] = -1
    assert convert(data)[0][0][1:3] == (0, -1)
    followers = data.drop(columns='impressions').rename(columns={'engagements': 'new_followers'})
    spark = SimpleNamespace(createDataFrame=lambda rows, schema: rows)
    assert module.daily_count_frame(spark, followers, 'followers')[0][1] == -1


@pytest.mark.parametrize('problem', ['extra-column', 'missing-column', 'duplicate-column', 'empty', 'duplicate-date',
                                    'date-time', 'date-zone', 'date-string', 'missing-date', 'naive-provenance', 'missing-file'])
def test_invalid_schema_dates_and_provenance_refuse(problem):
    data = frame()
    if problem == 'extra-column': data['rate'] = 0.5
    elif problem == 'missing-column': data = data.drop(columns='engagements')
    elif problem == 'duplicate-column': data = pd.concat([data, data[['date']]], axis=1)
    elif problem == 'empty': data = data.iloc[:0]
    elif problem == 'duplicate-date': data = pd.concat([data, data])
    elif problem == 'date-time': data['date'] = datetime(2025, 10, 1, 12)
    elif problem == 'date-zone': data['date'] = datetime(2025, 10, 1, tzinfo=timezone.utc)
    elif problem == 'date-string': data['date'] = '10/1/2025'
    elif problem == 'missing-date': data['date'] = None
    elif problem == 'naive-provenance': data['ingestion_timestamp'] = datetime(2026, 12, 4)
    elif problem == 'missing-file': data['source_file'] = ''
    with pytest.raises(ValueError): convert(data)


@pytest.mark.parametrize('value', [None, 0, 12, 2**53+1, -1])
def test_discovery_writer_requires_nonnegative_nullable_bigint(value):
    data = frame(value).drop(columns='engagements').rename(columns={'impressions':'members_reached'})
    spark = SimpleNamespace(createDataFrame=lambda rows, schema:(rows,schema))
    if value == -1:
        with pytest.raises(ValueError, match='nonnegative'):
            module.daily_count_frame(spark,data,'discovery')
    else:
        rows,schema = module.daily_count_frame(spark,data,'discovery')
        assert rows[0][1] == value
        assert schema['members_reached'].dataType.simpleString() == 'bigint'


def test_prepared_sheets_preserve_signed_exact_counts_and_unknowns():
    dates = pd.to_datetime(['2025-10-01', '2025-10-02'])
    counts = pd.DataFrame({'Date': dates, 'Impressions': [0, 1],
                           'Engagements': pd.Series([-(2**53 + 1), None], dtype=object)})
    totals = module.prepare_daily_sheet(counts, 'totals')
    assert totals['engagements'].tolist() == [-(2**53 + 1), None]
    assert totals['impressions'].tolist() == [0, 1]
    followers = module.prepare_daily_sheet(
        pd.DataFrame({'Date': dates, 'New followers': [-2, 0]}), 'followers')
    assert followers['new_followers'].tolist() == [-2, 0]
