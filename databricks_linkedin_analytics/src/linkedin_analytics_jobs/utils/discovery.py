"""Parse the reviewed two-column DISCOVERY sheet without dropping partial rows."""
from numbers import Integral, Real

import pandas as pd


def parse_discovery(frame):
    """Read header=None data; missing reached counts are unknown, never zero.

    The first header is Overall Performance. The value-column header is not a
    metric. Only Impressions and Members reached rows are part of this contract;
    a changed layout requires explicit review instead of silently discarding it.
    """
    if frame.empty or frame.shape[1] not in (1, 2):
        raise ValueError('DISCOVERY requires one label column and one value column')
    if not isinstance(frame.iloc[0, 0], str) or frame.iloc[0, 0] != 'Overall Performance':
        raise ValueError('DISCOVERY header differs from the reviewed contract')
    if frame.shape[1] == 2 and isinstance(frame.iloc[0, 1], str) and frame.iloc[0, 1] == 'Overall Performance':
        raise ValueError('DISCOVERY header is ambiguous')
    observations = {}
    for row in frame.iloc[1:].itertuples(index=False, name=None):
        label, value = row[0], row[1] if len(row) == 2 else None
        if pd.isna(label) and pd.isna(value):
            continue
        if not isinstance(label, str) or label.casefold() not in ('impressions', 'members reached'):
            raise ValueError('Unsupported or missing DISCOVERY metric label')
        label = label.casefold()
        if label in observations:
            raise ValueError('Duplicate DISCOVERY metric requires reconciliation')
        if pd.isna(value):
            observations[label] = None
            continue
        if isinstance(value, bool) or not isinstance(value, (Integral, Real)):
            raise ValueError('DISCOVERY metrics must be integer counts or missing')
        if not isinstance(value, Integral) and (not float(value).is_integer() or abs(value) >= 2**53):
            raise ValueError('DISCOVERY count is fractional or an unsafe floating-point value')
        count = int(value)
        if not 0 <= count < 2**63:
            raise ValueError('DISCOVERY count must be a nonnegative bigint')
        observations[label] = count
    if 'members reached' not in observations:
        raise ValueError('DISCOVERY has no Members reached row')
    return pd.DataFrame([[observations['members reached']]], columns=['members_reached'], dtype=object)
