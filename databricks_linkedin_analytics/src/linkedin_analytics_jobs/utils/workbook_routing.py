"""Read LinkedIn exports and route rejected workbooks in the bronze notebooks."""
from io import BytesIO
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

import pandas as pd


class ExportError(ValueError):
    """A safe explanation that uses only the expected sheet name."""


def open_export(source):
    """Open one snapshot for every sheet. Keep formulas visible for validation."""
    if not isinstance(source, bytes):
        with open(source, 'rb') as stream:
            source = stream.read()
    return pd.ExcelFile(BytesIO(source), engine='openpyxl', engine_kwargs={'data_only': False})


def read_export_sheet(book, sheet_name, *, skiprows=0, header=0):
    """Check just the rows we import before pandas converts Excel errors to blanks."""
    if sheet_name not in book.sheet_names:
        raise ExportError(f'Missing required {sheet_name} worksheet.')
    sheet = book.book[sheet_name]
    sheet.reset_dimensions()  # Some exporters report incomplete worksheet bounds.
    for row in sheet.iter_rows(min_row=skiprows + 1):
        for cell in row:
            if cell.data_type in ('e', 'f'):
                raise ExportError(f'Excel error or formula in {sheet_name}. Use the original export.')
    return book.parse(sheet_name, skiprows=skiprows, header=header, dtype=object,
                      keep_default_na=False, na_values=[''])


def report_rejection(file_number, error, step):
    # Never print the workbook path, cell values or raw library exceptions.
    reason = str(error) if isinstance(error, ExportError) else f'Check {step}.'
    print(f'File {file_number} rejected. {reason}')


def invalid_workbook(error, parsing):
    """Only recognise data and format errors while reading workbook content."""
    return parsing and isinstance(error, (ValueError, BadZipFile, ParseError))


def move_rejected_workbook(dbutils, source, destination, file_number):
    """A lost or negative acknowledgement must hold the coordinator for review."""
    try:
        moved = dbutils.fs.mv(source, destination)
    except Exception as exc:
        raise RuntimeError(
            f"Errors-folder move for file {file_number} needs reconciliation ({type(exc).__name__})"
        ) from None
    if moved is not True:
        raise RuntimeError(f"Errors-folder move for file {file_number} needs reconciliation")
