"""DISCOVERY parsing retains unknown counts and refuses ambiguous worksheets."""
import importlib.util
from pathlib import Path

import pandas as pd
import pytest

PATH = Path(__file__).resolve().parents[2]/'src/linkedin_analytics_jobs/utils/discovery.py'
spec = importlib.util.spec_from_file_location('discovery_tested', PATH)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def sheet(reached=12, impressions=30):
    return pd.DataFrame([['Overall Performance', 'Value'], ['Impressions', impressions],
                         ['Members reached', reached]], dtype=object)


@pytest.mark.parametrize('reached,impressions', [(12,None),(None,30),(None,None),(0,0),(2**53+1,30)])
def test_partial_counts_are_preserved(reached, impressions):
    parsed = module.parse_discovery(sheet(reached, impressions))
    assert parsed.shape == (1,1)
    assert parsed.iloc[0,0] == reached if reached is not None else parsed.iloc[0,0] is None
    assert parsed.dtypes.iloc[0] == object


def test_completely_empty_rows_are_ignored_and_empty_value_column_is_unknown():
    assert module.parse_discovery(pd.concat([sheet(),pd.DataFrame([[None,None]])])).iloc[0,0] == 12
    only_labels = pd.DataFrame([['Overall Performance'],['Members reached']], dtype=object)
    assert module.parse_discovery(only_labels).iloc[0,0] is None


@pytest.mark.parametrize('value', [True, '1.2', ' 12', '2e3', '1,200', '-1', -1, 1.5, float('inf'), float(2**53), 2**63])
def test_invalid_counts_refuse(value):
    with pytest.raises(ValueError): module.parse_discovery(sheet(value))
    with pytest.raises(ValueError): module.parse_discovery(sheet(12, value))


@pytest.mark.parametrize('problem', ['empty','header','null-header','duplicate-header','extra-column','missing-metric',
                                    'duplicate-metric','unknown-metric','missing-label','padded-label'])
def test_unreviewed_layout_refuses(problem):
    frame = sheet()
    if problem == 'empty': frame = frame.iloc[0:0]
    elif problem == 'header': frame.iloc[0,0] = 'Changed header'
    elif problem == 'null-header': frame.iloc[0,0] = pd.NA
    elif problem == 'duplicate-header': frame.iloc[0,1] = 'Overall Performance'
    elif problem == 'extra-column': frame[2] = [None,None,9]
    elif problem == 'missing-metric': frame = frame.iloc[:2]
    elif problem == 'duplicate-metric': frame = pd.concat([frame,frame.iloc[2:]])
    elif problem == 'unknown-metric': frame.iloc[1,0] = 'New metric'
    elif problem == 'missing-label': frame.iloc[1,0] = None
    elif problem == 'padded-label': frame.iloc[2,0] = ' Members reached'
    with pytest.raises(ValueError): module.parse_discovery(frame)


@pytest.mark.parametrize('reached,impressions', [(12,None),(None,30),(None,None),(0,30)])
def test_actual_xlsx_roundtrip_preserves_partial_rows(tmp_path, reached, impressions):
    file = tmp_path/'discovery.xlsx'
    sheet(reached, impressions).to_excel(file, sheet_name='DISCOVERY', header=False, index=False)
    parsed = module.parse_discovery(pd.read_excel(file, sheet_name='DISCOVERY', header=None, dtype=object))
    assert parsed.iloc[0,0] == reached if reached is not None else parsed.iloc[0,0] is None


def test_previous_dropna_chain_loses_valid_members_reached():
    legacy = sheet(12,None).iloc[1:].copy()
    legacy.columns = ['Overall Performance','Value']
    assert legacy.set_index('Overall Performance').transpose().dropna().empty
    assert module.parse_discovery(sheet(12,None)).iloc[0,0] == 12


def test_existing_metric_label_capitalization_remains_supported():
    frame = sheet()
    frame.iloc[1,0] = 'IMPRESSIONS'
    frame.iloc[2,0] = 'Members Reached'
    assert module.parse_discovery(frame).iloc[0,0] == 12


def test_case_variants_do_not_bypass_duplicate_metric_refusal():
    frame = pd.concat([sheet(),pd.DataFrame([['Members Reached',12]])])
    with pytest.raises(ValueError,match='Duplicate'):
        module.parse_discovery(frame)


@pytest.mark.parametrize("header", ["10/2/2025 - 10/2/2025", "10/1/2025 - 10/2/2025", "2/30/2025 - 2/30/2025"])
def test_discovery_refuses_window_other_than_the_filename_day(header):
    frame = sheet()
    frame.iloc[0, 1] = header
    with pytest.raises(ValueError):
        module.parse_discovery(frame, report_date=pd.Timestamp("2025-10-01").date())


@pytest.mark.parametrize("header", ["Value", None, "10/1/2025 - 10/1/2025", "2025-10-01 - 2025-10-01"])
def test_discovery_accepts_matching_and_undated_value_columns(header):
    frame = sheet()
    frame.iloc[0, 1] = header
    assert module.parse_discovery(frame, report_date=pd.Timestamp("2025-10-01").date()).iloc[0, 0] == 12
