"""Lossless row-oriented JSON for the scalar cells read from post workbooks."""
import datetime as _post_dt
import json
import math
import re
from urllib.parse import urlsplit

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
    if isinstance(value, (_post_dt.date, _post_dt.time)):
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
    if key == 'Post URL':
        if not isinstance(value, str) or any(c.isspace() for c in value):
            raise ValueError('Post URL must be text without whitespace')
        link = urlsplit(value)
        if link.scheme not in ('http', 'https') or not link.hostname:
            raise ValueError('Post URL requires an HTTP or HTTPS link')
    return value


def _post_clock(text: str) -> _post_dt.time:
    # Free-form parsers can warn and silently drop unknown zone names such as SGT.
    match = re.fullmatch(
        r'(\d{1,2}):([0-5]\d)(?::([0-5]\d)(?:\.(\d{1,6}))?)?\s*(AM|PM)?'
        r'\s*(Z|UTC|GMT|[+-](?:[01]\d|2[0-3])(?::?[0-5]\d)?)?',
        text.strip(), re.IGNORECASE,
    )
    if not match:
        raise ValueError('Unsupported post publication time or timezone')
    hour, minute, second, fraction, period, zone = match.groups()
    hour = int(hour)
    if period:
        if not 1 <= hour <= 12:
            raise ValueError('Invalid 12-hour post publication time')
        hour = hour % 12 + (12 if period.upper() == 'PM' else 0)
    tz = _post_dt.timezone.utc
    if zone and zone[0] in '+-':
        offset = zone.replace(':', '').ljust(5, '0')
        tz = _post_dt.datetime.strptime(offset, '%z').tzinfo
    return _post_dt.time(hour, int(minute), int(second or 0), int((fraction or '').ljust(6, '0')), tzinfo=tz)


def parse_post_timestamp(frame: pd.DataFrame) -> _post_dt.datetime:
    """Convert explicit offsets to UTC and retain the UTC convention for naive clocks."""
    day = required_post_metric(frame, 'Post Date')
    clock = required_post_metric(frame, 'Post Publish Time')
    if not isinstance(day, (str, _post_dt.date)) or not isinstance(clock, (str, _post_dt.time)):
        raise ValueError('Expected a post date and a publication time')
    # Require a complete date. Partial dates and time-only strings can invent a day.
    if isinstance(day, str) and not re.fullmatch(
        r'(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}|[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4})'
        r'(?:[ T]00:00(?::00(?:\.0+)?)?)?', day.strip(),
    ):
        raise ValueError('Post Date must be a calendar day')
    day = pd.Timestamp(day)
    if pd.isna(day) or day.tzinfo is not None or day != day.normalize():
        raise ValueError('Post Date must be a calendar day')
    if isinstance(clock, str):
        clock = _post_clock(clock)
    stamp = _post_dt.datetime.combine(day.date(), clock)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=_post_dt.timezone.utc)
    elif stamp.utcoffset() is None:
        raise ValueError('Unresolved post publication timezone')
    return stamp.astimezone(_post_dt.timezone.utc)
