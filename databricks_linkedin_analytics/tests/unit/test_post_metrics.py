from datetime import datetime, time, timezone
import importlib.util
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

path = Path(__file__).resolve().parents[2] / 'src/linkedin_analytics_jobs/utils/post_metrics.py'
spec = importlib.util.spec_from_file_location('post_metrics_tested', path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_json_keeps_duplicate_columns_and_rows_and_typed_scalars_without_mutating_input():
    frame = pd.DataFrame([[None, pd.NA, pd.NaT, float('nan')],
                          [np.int64(0), np.float64(0.125), np.bool_(False), '中文 "quoted"'],
                          [datetime(2025, 10, 1, tzinfo=timezone.utc), time(12, 30), 'repeat', 'repeat']],
                         columns=['same', 'same', 'third', 'fourth'], dtype=object)
    before = frame.copy(deep=True)
    parsed = json.loads(module.post_metrics_json(frame))
    assert parsed == {'version': 1, 'columns': list(frame.columns), 'rows': [
        [None, None, None, None], [0, 0.125, False, '中文 "quoted"'],
        ['2025-10-01T00:00:00+00:00', '12:30:00', 'repeat', 'repeat']]}
    pd.testing.assert_frame_equal(frame, before)


@pytest.mark.parametrize('value', [float('inf'), -float('inf'), {'nested': 'object'}, ['nested'], object()])
def test_unsupported_values_refuse_instead_of_silent_string_conversion(value):
    with pytest.raises(ValueError):
        module.post_metrics_json(pd.DataFrame({'metric': [value]}))


@pytest.mark.parametrize('values', [[], [None], [''], ['  '], ['one', 'two']])
def test_missing_or_ambiguous_identity_fields_refuse(values):
    frame = pd.DataFrame({'key': ['Post URL'] * len(values), 'value': values})
    with pytest.raises(ValueError): module.required_post_metric(frame, 'Post URL')


def test_identity_selection_does_not_collapse_repeated_ordinary_metrics():
    frame = pd.DataFrame({'key': [' Post URL ', 'Impressions', 'Impressions'], 'value': ['url', 1, 2]})
    assert module.required_post_metric(frame, 'Post URL') == 'url'
    assert json.loads(module.post_metrics_json(frame))['rows'][-2:] == [['Impressions', 1], ['Impressions', 2]]
