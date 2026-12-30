"""Synthetic XLSX regressions for both LinkedIn daily export layouts."""
from datetime import date
import json
from pathlib import Path

import pandas as pd
import pytest


ROOT = Path(__file__).resolve().parents[2] / "src/linkedin_analytics_jobs"


def readers():
    notebook = next(ROOT.rglob("bronze daily ingest.ipynb"))
    cells = ["".join(c["source"]) for c in json.loads(notebook.read_bytes())["cells"]]
    namespace = {}
    for filename in ("daily_metrics.py", "discovery.py", "ranked_posts.py"):
        module = (ROOT / "utils" / filename).read_text(encoding="utf-8")
        cell = next(c for c in cells if c.endswith(module))
        exec(compile(cell, filename, "exec"), namespace)
    return namespace


@pytest.mark.parametrize("current", [False, True], ids=["Content", "AggregateAnalytics"])
def test_export_readers_keep_signed_engagements_unknowns_and_exact_counts(tmp_path, current):
    parse = readers()
    path = tmp_path / "synthetic.xlsx"
    heading = "Post Publish Date" if current else "Post publish date"
    number = str if current else int
    url = "https://example.test/item"
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        pd.DataFrame([["Overall Performance", "1/2/2026 - 1/2/2026"],
                      ["Impressions", number(15)], ["Members reached", number(7)]]).to_excel(
            writer, sheet_name="DISCOVERY", index=False, header=False)
        pd.DataFrame([["01/02/2026", number(15), number(-1)]],
                     columns=["Date", "Impressions", "Engagements"]).to_excel(
            writer, sheet_name="ENGAGEMENT", index=False)
        pd.DataFrame([["1/2/2026", number(0)]], columns=["Date", "New followers"]).to_excel(
            writer, sheet_name="FOLLOWERS", startrow=2, index=False)
        pd.DataFrame([[url, "12/31/2025", number(-2), None, url, "12/31/2025", number(15)],
                      ["https://example.test/partial", None, None, None, None, None, None]],
                     columns=["Post URL", heading, "Engagements", "", "Post URL", heading, "Impressions"]).to_excel(
            writer, sheet_name="TOP POSTS", startrow=2, index=False)
    with pd.ExcelFile(path) as book:
        discovery = parse["parse_discovery"](pd.read_excel(book, sheet_name="DISCOVERY", header=None, dtype=object))
        totals = parse["parse_daily_metrics"](pd.read_excel(book, sheet_name="ENGAGEMENT", dtype=object))
        followers = parse["parse_daily_metrics"](pd.read_excel(book, sheet_name="FOLLOWERS", skiprows=2, dtype=object))
        top = parse["parse_ranked_posts"](pd.read_excel(book, sheet_name="TOP POSTS", skiprows=2, dtype=object))
    assert discovery.iloc[0, 0] == 7
    assert totals.iloc[0].tolist() == [pd.Timestamp("2026-01-02"), 15, -1]
    assert followers.iloc[0].tolist() == [pd.Timestamp("2026-01-02"), 0]
    assert top["engagements"].iloc[0].tolist() == [url, date(2025, 12, 31), -2]
    assert top["engagements"].iloc[1].engagements is None
    assert top["impressions"].iloc[0].impressions == 15


def test_historical_month_first_dates_and_exact_integers_with_gaps():
    parse = readers()["parse_daily_metrics"]
    frame = pd.DataFrame({"Date": ["1/2/2026", "1/13/2026", "Totals"],
                          "Impressions": [str(2**53 + 1), None, "unused"],
                          "Engagements": ["-1", "0", None]})
    result = parse(frame)
    assert result["Date"].dt.date.tolist() == [date(2026, 1, 2), date(2026, 1, 13)]
    assert result["Impressions"].tolist() == [2**53 + 1, None]
    assert result["Engagements"].tolist() == [-1, 0]
    with pytest.raises(ValueError, match="duplicate"):
        parse(pd.DataFrame({"Date": ["1/2/2026", "2026-01-02"]}))


@pytest.mark.parametrize("invalid", [" 12", "1,200", "3%", "1e6", "3.0", "+1", str(2**63), str(-2**63 - 1)])
def test_text_count_requires_exact_decimal_digits(invalid):
    with pytest.raises(ValueError):
        readers()["parse_daily_metrics"](pd.DataFrame({"Date": ["2/3/2025"], "Engagements": [invalid]}))


@pytest.mark.parametrize("negative", [-2, "-2"])
def test_negative_impressions_and_mixed_ranked_headers_refuse(negative):
    parse = readers()["parse_ranked_posts"]
    frame = pd.DataFrame([[None, None, None, None, "https://example.test/one", None, negative]],
                         columns=["Post URL", "Post Publish Date", "Engagements", "",
                                  "Post URL.1", "Post Publish Date.1", "Impressions"], dtype=object)
    with pytest.raises(ValueError):
        parse(frame)
    frame.iloc[0, 6] = "1"
    with pytest.raises(ValueError, match="layout"):
        parse(frame.rename(columns={"Post Publish Date.1": "Post publish date.1"}))
