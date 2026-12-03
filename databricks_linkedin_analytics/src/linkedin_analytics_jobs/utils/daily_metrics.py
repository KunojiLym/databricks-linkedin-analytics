"""Validate daily metric rows without position-based deletion or zero filling."""
from datetime import date, datetime
import re

import pandas as pd


def parse_daily_metrics(frame: pd.DataFrame) -> pd.DataFrame:
    """Keep every dated row and missing metric; reject ambiguous/invalid input.

    Only entirely empty rows and explicitly labelled Total/Totals footer rows
    are omitted. Dates must be Excel dates or ISO YYYY-MM-DD strings. Localised
    string formats need an explicit source-contract adapter before this function.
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
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value.strip()):
                raise ValueError("Daily metric date must be an Excel date or ISO YYYY-MM-DD")
            stamp = pd.Timestamp(value.strip())
        elif isinstance(value, (date, datetime, pd.Timestamp)):
            stamp = pd.Timestamp(value)
        else:
            raise ValueError("Daily metric date must not be an untyped number")
        if stamp.tzinfo is not None or stamp != stamp.normalize():
            raise ValueError("Daily metric date must be timezone-free and have no time component")
        parsed.append(stamp)
    result["Date"] = pd.to_datetime(parsed)
    if result["Date"].duplicated().any():
        raise ValueError("Daily metrics contain duplicate dates; reconcile source rows first")
    return result
