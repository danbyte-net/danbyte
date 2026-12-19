"""Cells for the spreadsheets Danbyte writes.

A text cell that starts with ``=``, ``+``, ``-`` or ``@`` is a formula to a
spreadsheet program, so an object named ``=HYPERLINK(...)`` would run in the
file of whoever exports it. Exported text is always text:

* CSV cells get a leading apostrophe, which spreadsheets read as "text";
  :func:`csv_unescape` takes it off again on import, so a round trip keeps
  the name as it was. The CSV helpers live in :mod:`danbyte_sdk.spreadsheet`
  so a script's ``run.output_csv`` shares them; they are re-exported here.
* XLSX cells are stored as strings (:func:`xlsx_text_row`), which needs no
  marker at all.
"""
from __future__ import annotations

from danbyte_sdk.spreadsheet import FORMULA_START, csv_cell, csv_row, csv_unescape

__all__ = ["FORMULA_START", "csv_cell", "csv_row", "csv_unescape", "xlsx_text_row"]


def xlsx_text_row(ws) -> None:
    """Keep the worksheet's last appended row's text as text: openpyxl turns a
    string that starts with ``=`` into a formula."""
    for cell in ws[ws.max_row]:
        if cell.data_type == "f":
            cell.data_type = "s"
