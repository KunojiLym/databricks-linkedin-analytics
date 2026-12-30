"""Validate daily metric rows without position-based deletion or zero filling."""
from datetime import date as _daily_date, datetime as _daily_datetime
import re

import pandas as pd


def parse_daily_metrics(frame: pd.DataFrame) -> pd.DataFrame:
    """Keep every dated row and missing metric; reject ambiguous/invalid input.

    Only entirely empty rows and explicitly labelled Total/Totals footer rows
    are omitted. LinkedIn M/D/YYYY dates are always month-first, including
    ambiguous days. Excel dates and ISO YYYY-MM-DD remain supported.
    """
    if not frame.columns.is_unique or "Date" not in frame.columns:
        raise ValueError("Daily metrics require unique columns including Date")
    result = frame.dropna(how="all").copy()
    footer = result["Date"].map(
        lambda value: isinstance(value, str) and value.strip().casefold() in {"total", "totals"}
    )
    result = result.loc[~footer].copy()
    if result.empty:
        raise ValueError("Daily metrics contain no dated rows")
    parsed = []
    for value in result["Date"]:
        if pd.isna(value):
            raise ValueError("Daily metric row has no date")
        if isinstance(value, str):
            value = value.strip()
            if re.fullmatch(r"[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}", value):
                stamp = pd.Timestamp(_daily_datetime.strptime(value, "%m/%d/%Y"))
            elif re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
                stamp = pd.Timestamp(value)
            else:
                raise ValueError("Expected an Excel date, YYYY-MM-DD or LinkedIn M/D/YYYY")
        elif isinstance(value, (_daily_date, _daily_datetime, pd.Timestamp)):
            stamp = pd.Timestamp(value)
        else:
            raise ValueError("Daily metric date must not be an untyped number")
        if stamp.tzinfo is not None or stamp != stamp.normalize():
            raise ValueError("Daily metric date must be timezone-free and have no time component")
        parsed.append(stamp)
    result["Date"] = pd.to_datetime(parsed)
    if result["Date"].duplicated().any():
        raise ValueError("Daily metrics contain duplicate dates; reconcile source rows first")
    # Some exports store entire columns as text. Avoid float conversion when
    # an exact integer shares its column with an unknown observation.
    for column in result.columns:
        metric = str(column).lower().replace(" ", "_")
        if metric not in ("impressions", "engagements", "new_followers"):
            continue
        values = []
        for value in result[column]:
            if isinstance(value, str):
                pattern = r"-?[0-9]+" if metric in ("engagements", "new_followers") else r"[0-9]+"
                if not re.fullmatch(pattern, value):
                    raise ValueError("Expected an integer count in the daily export")
                value = int(value)
                if not -(2**63) <= value < 2**63:
                    raise ValueError("Daily count exceeds bigint range")
            values.append(value)
        result[column] = pd.Series(values, index=result.index, dtype=object)
    return result


def validate_report_dates(totals, followers, start, end):
    """Check dated rows before any write. Historical sheets can have gaps.

    The follower total above the header is an extraction-time observation.
    It is not the reporting date of the individual rows.
    """
    first, last = _daily_date.fromisoformat(start), _daily_date.fromisoformat(end)
    if first > last:
        raise ValueError("Invalid content report window")
    for label, frame in (("ENGAGEMENT", totals), ("FOLLOWERS", followers)):
        dates = frame["Date"].dt.date
        if dates.empty or not dates.between(first, last).all():
            raise ValueError(label + " dates must fall inside the filename report window")
