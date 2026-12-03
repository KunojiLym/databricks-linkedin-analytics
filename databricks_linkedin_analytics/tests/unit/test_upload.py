"""Exercise existing-file refusal and lost-reply custody without a workspace."""
from pathlib import Path
from types import SimpleNamespace
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from excel_ingestion_app.utils.upload import upload_workbook
from excel_ingestion_app.utils.file_validation import FilenameValidator

NAME = "AggregateAnalytics_My Profile_2026-06-18_2026-06-18.xlsx"
CONFIG = dict(catalog="landing", schema="linkedin_dev", volume="content_daily", folder="pending")
PATH = "/Volumes/landing/linkedin_dev/content_daily/pending/" + NAME


class Files:
    def __init__(self, lost_reply=False):
        self.data = {}
        self.calls = 0
        self.lost_reply = lost_reply

    def upload(self, path, stream, *, overwrite):
        self.calls += 1
        if path in self.data and not overwrite:
            raise FileExistsError(path)
        self.data[path] = stream.read()
        if self.lost_reply:
            raise TimeoutError("response lost after storage")


def test_repeat_upload_preserves_original_even_when_new_bytes_differ():
    files = Files()
    client = SimpleNamespace(files=files)
    assert upload_workbook(client, NAME, b"original", **CONFIG) == PATH
    with pytest.raises(FileExistsError):
        upload_workbook(client, NAME, b"revision", **CONFIG)
    assert files.data == {PATH: b"original"}
    assert files.calls == 2


def test_lost_reply_is_unconfirmed_without_cleanup_or_retry():
    files = Files(lost_reply=True)
    with pytest.raises(TimeoutError):
        upload_workbook(SimpleNamespace(files=files), NAME, b"original", **CONFIG)
    assert files.calls == 1
    assert files.data == {PATH: b"original"}


@pytest.mark.parametrize("name", [
    "AggregateAnalytics_../escape_2026-06-18_2026-06-18.xlsx",
    "AggregateAnalytics_..\\escape_2026-06-18_2026-06-18.xlsx",
    NAME + "\n", NAME.replace("My Profile", "My\x00Profile"),
])
def test_unsafe_filename_refused_before_network(name):
    files = Files()
    assert not FilenameValidator(name).is_valid_format()
    with pytest.raises(ValueError):
        upload_workbook(SimpleNamespace(files=files), name, b"data", **CONFIG)
    assert files.calls == 0


@pytest.mark.parametrize("field,value", [("catalog", "a/b"), ("schema", ".."),
    ("volume", "a\\b"), ("folder", "../other"), ("folder", ""), ("folder", "pending\n")])
def test_unsafe_destination_refused_before_network(field, value):
    files = Files()
    with pytest.raises(ValueError):
        upload_workbook(SimpleNamespace(files=files), NAME, b"data", **(CONFIG | {field: value}))
    assert files.calls == 0


def test_app_stops_batch_and_reports_unconfirmed_upload(monkeypatch):
    import io
    import runpy
    from contextlib import nullcontext
    from unittest.mock import Mock
    import excel_ingestion_app.utils as utils
    import excel_ingestion_app.utils.excel_validator as excel_validator
    import excel_ingestion_app.utils.file_validation as file_validation
    import excel_ingestion_app.utils.upload as upload

    files = Files(lost_reply=True)
    first = io.BytesIO(b"first")
    first.name = NAME
    second = io.BytesIO(b"second")
    second.name = NAME.replace("2026-06-18", "2026-06-19")
    progress = Mock()
    ui = Mock()
    ui.file_uploader.return_value = [first, second]
    ui.expander.side_effect = lambda *a, **kw: nullcontext()
    ui.button.return_value = True
    ui.progress.return_value = progress
    monkeypatch.setitem(sys.modules, "streamlit", ui)
    monkeypatch.setitem(sys.modules, "databricks.sdk", SimpleNamespace(WorkspaceClient=lambda: SimpleNamespace(files=files)))
    for name, module in [("utils", utils), ("utils.file_validation", file_validation),
                         ("utils.upload", upload), ("utils.excel_validator", excel_validator)]:
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(excel_validator, "validate_excel_sheets", lambda *a: (True, None))
    for name, value in zip(("LANDING_CATALOG", "LANDING_SCHEMA", "LANDING_VOLUME", "INGESTION_FOLDER"), CONFIG.values()):
        monkeypatch.setenv(name, value)
    runpy.run_path(str(Path(__file__).resolve().parents[2] / "src/excel_ingestion_app/app.py"))
    assert files.calls == 1
    assert files.data == {PATH: b"first"}
    assert "Upload not confirmed" in ui.error.call_args.args[0]
    assert "reconcile" in ui.warning.call_args.args[0]
    assert "Uploads confirmed: 0/2" in progress.progress.call_args.kwargs["text"]


@pytest.mark.parametrize("setting", ["LANDING_CATALOG", "LANDING_SCHEMA", "LANDING_VOLUME", "INGESTION_FOLDER"])
@pytest.mark.parametrize("value", [None, "", "   "])
def test_app_missing_destination_refuses_before_client_creation(monkeypatch, setting, value):
    import io
    import runpy
    from contextlib import nullcontext
    from unittest.mock import Mock
    import excel_ingestion_app.utils as utils
    import excel_ingestion_app.utils.excel_validator as excel_validator
    import excel_ingestion_app.utils.file_validation as file_validation
    import excel_ingestion_app.utils.upload as upload

    workbook = io.BytesIO(b"synthetic")
    workbook.name = NAME
    ui = Mock()
    ui.file_uploader.return_value = [workbook]
    ui.expander.side_effect = lambda *a, **kw: nullcontext()
    ui.button.return_value = True
    ui.stop.side_effect = RuntimeError("UI stopped")
    client_factory = Mock()
    monkeypatch.setitem(sys.modules, "streamlit", ui)
    monkeypatch.setitem(sys.modules, "databricks.sdk", SimpleNamespace(WorkspaceClient=client_factory))
    for name, module in [("utils", utils), ("utils.file_validation", file_validation),
                         ("utils.upload", upload), ("utils.excel_validator", excel_validator)]:
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(excel_validator, "validate_excel_sheets", lambda *a: (True, None))
    for name, configured in zip(("LANDING_CATALOG", "LANDING_SCHEMA", "LANDING_VOLUME", "INGESTION_FOLDER"), CONFIG.values()):
        monkeypatch.setenv(name, configured)
    if value is None:
        monkeypatch.delenv(setting)
    else:
        monkeypatch.setenv(setting, value)
    with pytest.raises(RuntimeError, match="UI stopped"):
        runpy.run_path(str(Path(__file__).resolve().parents[2] / "src/excel_ingestion_app/app.py"))
    client_factory.assert_not_called()
    assert "configure the landing destination" in ui.error.call_args.args[0]
