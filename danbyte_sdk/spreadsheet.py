"""CSV cells that never read as formulas.

A text cell that starts with ``=``, ``+``, ``-``, ``@``, a tab or a carriage
return is a formula to a spreadsheet program, so an object named
``=HYPERLINK(...)`` would run in the file of whoever opens the export. Such a
cell gets a leading apostrophe, which spreadsheets read as "text";
:func:`csv_unescape` takes it off again on import.

This is the one server-side copy: it lives in the standard-library SDK so a
sandboxed script's ``run.output_csv`` uses it too, and ``api.spreadsheet``
re-exports it for the rest of Danbyte. The browser's copy is ``csvEscape``
in ``frontend/src/lib/table-export.ts``.
"""
from __future__ import annotations

FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def csv_cell(value):
    if isinstance(value, str) and value[:1] in FORMULA_START:
        return "'" + value
    return value


def csv_row(values) -> list:
    return [csv_cell(v) for v in values]


def csv_unescape(value):
    if isinstance(value, str) and len(value) > 1 and value[0] == "'" \
            and value[1] in FORMULA_START:
        return value[1:]
    return value
