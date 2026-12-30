import ast
from datetime import datetime
from pathlib import Path
import importlib.util
import json

import pandas as pd
import pytest

MODULE_PATH = Path(__file__).resolve().parents[2] / "src/linkedin_analytics_jobs/utils/daily_metrics.py"
spec = importlib.util.spec_from_file_location("daily_metrics_tested", MODULE_PATH)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
parse_daily_metrics = module.parse_daily_metrics


def test_preserves_last_real_day_and_missing_metric():
    frame = pd.DataFrame({"Date": ["2025-10-01", "2025-10-02"], "Impressions": [10, 20], "Engagements": [None, 3]})
    before = frame.copy(deep=True)
    result = parse_daily_metrics(frame)
    assert len(result) == 2
    assert result["Date"].iloc[-1] == pd.Timestamp("2025-10-02")
    assert pd.isna(result["Engagements"].iloc[0])
    pd.testing.assert_frame_equal(frame, before)


def test_only_explicit_footer_and_empty_rows_are_omitted():
    frame = pd.DataFrame({"Date": [datetime(2025, 10, 1), None, " Total "], "Impressions": [12, None, 12]})
    result = parse_daily_metrics(frame)
    assert len(result) == 1 and result["Impressions"].iloc[0] == 12


@pytest.mark.parametrize("value", [None, "garbage", "31/01/2025", "02/29/2025", 45931, "2025-02-30", datetime(2025, 10, 1, 12), pd.Timestamp("2025-10-01", tz="UTC")])
def test_invalid_or_ambiguous_date_refuses_without_dropping(value):
    frame = pd.DataFrame({"Date": [value], "Impressions": [10]})
    with pytest.raises(ValueError):
        parse_daily_metrics(frame)
    assert len(frame) == 1


def test_duplicate_dates_refuse_before_merge():
    frame = pd.DataFrame({"Date": ["2025-10-01", datetime(2025, 10, 1)], "Impressions": [10, 11]})
    with pytest.raises(ValueError, match="duplicate dates"):
        parse_daily_metrics(frame)


@pytest.mark.parametrize("frame", [pd.DataFrame({"Other": [1]}), pd.DataFrame([["2025-10-01", 1]], columns=["Date", "Date"]), pd.DataFrame({"Date": [None], "Impressions": [None]}), pd.DataFrame({"Date": ["Total"], "Impressions": [10]})])
def test_missing_schema_or_no_daily_records_refuses(frame):
    with pytest.raises(ValueError):
        parse_daily_metrics(frame)


def test_real_xlsx_roundtrip_and_outer_join_preserve_unmatched_days(tmp_path):
    path = tmp_path / "synthetic.xlsx"
    engagement = pd.DataFrame({"Date": [datetime(2025, 10, 1), datetime(2025, 10, 2)], "Impressions": [10, 20], "Engagements": [None, 3]})
    followers = pd.DataFrame({"Date": [datetime(2025, 10, 2), datetime(2025, 10, 3)], "New followers": [1, 2]})
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        engagement.to_excel(writer, sheet_name="ENGAGEMENT", index=False)
        followers.to_excel(writer, sheet_name="FOLLOWERS", index=False, startrow=2)
    left = parse_daily_metrics(pd.read_excel(path, sheet_name="ENGAGEMENT"))
    right = parse_daily_metrics(pd.read_excel(path, sheet_name="FOLLOWERS", skiprows=2))
    merged = pd.merge(left, right, on="Date", how="outer", validate="one_to_one")
    assert len(merged) == 3
    assert pd.isna(merged.loc[merged.Date == pd.Timestamp("2025-10-01"), "New followers"]).all()
    assert pd.isna(merged.loc[merged.Date == pd.Timestamp("2025-10-03"), "Impressions"]).all()


def test_notebooks_embed_exact_parser_and_call_it():
    source = MODULE_PATH.read_text(encoding="utf-8")
    notebooks = [p for p in MODULE_PATH.parent.parent.rglob("*.ipynb") if "parse_daily_metrics" in p.read_text(encoding="utf-8")]
    assert len(notebooks) == 3
    for path in notebooks:
        nb = json.loads(path.read_text(encoding="utf-8"))
        code = ["".join(c.get("source", [])) for c in nb["cells"] if c["cell_type"] == "code"]
        assert sum(s.endswith(source) for s in code) == 1
        calls = [node for cell in code if not cell.lstrip().startswith('%')
                 for node in ast.walk(ast.parse(cell)) if isinstance(node, ast.Call)
                 and isinstance(node.func, ast.Name) and node.func.id == 'parse_daily_metrics']
        # The POC demonstrates both daily and historical imports.
        sheets = {item.value for call in calls for item in ast.walk(call)
                  if isinstance(item, ast.Constant) and isinstance(item.value, str)}
        assert {'ENGAGEMENT', 'FOLLOWERS'} <= sheets


def test_backfill_supports_partial_history_and_signed_followers():
    totals = parse_daily_metrics(pd.DataFrame({"Date": ["1/1/2026", "1/3/2026"], "Impressions": [1, 2]}))
    followers = parse_daily_metrics(pd.DataFrame({"Date": ["1/2/2026", "1/3/2026"], "New followers": [-1, "-1"]}))
    module.validate_report_dates(totals, followers, "2026-01-01", "2026-01-03")
    assert followers["New followers"].tolist() == [-1, -1]
    for start, end in [("2026-01-02", "2026-01-03"), ("2026-01-01", "2026-01-02"), ("2026-01-03", "2026-01-01")]:
        with pytest.raises(ValueError, match="window"):
            module.validate_report_dates(totals, followers, start, end)


def test_single_day_refuses_extra_report_days_even_when_sheets_agree():
    frame = parse_daily_metrics(pd.DataFrame({"Date": ["1/1/2026", "1/2/2026"]}))
    with pytest.raises(ValueError, match="window"):
        module.validate_report_dates(frame, frame, "2026-01-01", "2026-01-01")
