"""Lossless row-oriented JSON for the scalar cells read from post workbooks."""
from datetime import date, datetime, time
import json
import math

import pandas as pd


def _json_cell(value):
    if value is None or value is pd.NA or value is pd.NaT:
        return None
    # NumPy scalar values expose item(); nested arrays are not workbook cells.
    if hasattr(value, 'item') and getattr(value, 'ndim', 0) == 0:
        value = value.item()
    if isinstance(value, float):
        if math.isnan(value):
            return None
        if not math.isfinite(value):
            raise ValueError('non-finite post metric')
    if isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    raise ValueError('unsupported post metric cell type: ' + type(value).__name__)


def post_metrics_json(frame: pd.DataFrame) -> str:
    """Preserve column order, repeated labels, row order, and missing values.

    Labels remain values rather than dictionary keys, so duplicates cannot
    overwrite each other. Missing values are JSON null, never zero or NaN.
    """
    if any(not isinstance(column, str) for column in frame.columns):
        raise ValueError('post metric column names must be strings')
    payload = dict(version=1, columns=list(frame.columns),
                   rows=[[_json_cell(value) for value in row]
                         for row in frame.itertuples(index=False, name=None)])
    return json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def required_post_metric(frame: pd.DataFrame, key: str):
    """Identity fields must be present once; repeated ordinary metrics survive."""
    if not frame.columns.is_unique or not {'key', 'value'}.issubset(frame.columns):
        raise ValueError('post metadata needs unique key/value columns')
    matches = frame.loc[frame['key'].map(lambda value: isinstance(value, str) and value.strip() == key), 'value']
    if len(matches) != 1:
        raise ValueError('post metadata must contain exactly one ' + key)
    value = matches.iloc[0]
    if _json_cell(value) is None or isinstance(value, str) and not value.strip():
        raise ValueError('missing post metadata value: ' + key)
    return value
