"""How the Excel files this tool writes are formatted: every data sheet is an Excel Table.

Shared by the data dictionary (``docs/render.py``) and the Run's ``dataset.xlsx`` (``writers.py``)
so the two look the same: one table style, banded rows, filters, sized columns, a frozen header.
"""

from __future__ import annotations

import re
import warnings
from collections.abc import Iterable, Sequence
from itertools import islice
from typing import Any

from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableColumn, TableStyleInfo

TABLE_STYLE = "TableStyleMedium2"
WIDTH_MIN, WIDTH_MAX = 8, 60
WIDTH_SAMPLE = 1000             # rows looked at to size a column
_NAME_UNSAFE = re.compile(r"[^A-Za-z0-9_]+")


def table_name(sheet_title: str, used: set[str]) -> str:
    """A table name for a sheet: letters, digits and underscores, unique among ``used``.

    The name is added to ``used``."""
    base = "tbl" + _NAME_UNSAFE.sub("_", sheet_title)[:200]
    name, n = base, 1
    while name.lower() in used:
        n += 1
        name = f"{base}_{n}"
    used.add(name.lower())
    return name


def column_width(title: str, values: Iterable[Any]) -> float:
    """A width for a column: the longest of the title and the first values, padded and clamped."""
    longest = len(title)
    for value in islice(values, WIDTH_SAMPLE):
        longest = max(longest, len(str(value)) if value is not None else 0)
    return float(min(max(longest + 3, WIDTH_MIN), WIDTH_MAX))


def headers_ok(headers: Sequence[Any]) -> bool:
    """Whether Excel accepts these as table headings: text, not empty, none repeated (any case)."""
    if not headers or not all(isinstance(h, str) and h for h in headers):
        return False
    return len({h.lower() for h in headers}) == len(headers)


def cell_range(columns: int, rows: int) -> str:
    """The range of a sheet's header and ``rows`` data rows, e.g. ``A1:C21``."""
    return f"A1:{get_column_letter(columns)}{rows + 1}"


def add_table(sheet, name: str, headers: Sequence[str], rows: int) -> bool:
    """Make the header and ``rows`` rows of ``sheet`` an Excel Table; False when it must stay plain.

    A sheet with no rows, or headings Excel would refuse, is left as it is. The headings are given
    to the table explicitly, which a streaming (write-only) sheet needs."""
    if rows < 1 or not headers_ok(headers):
        return False
    table = Table(displayName=name, ref=cell_range(len(headers), rows))
    table.tableStyleInfo = TableStyleInfo(name=TABLE_STYLE, showRowStripes=True)
    table.tableColumns = [TableColumn(id=i, name=h) for i, h in enumerate(headers, start=1)]
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="In write-only mode you must add table columns")
        sheet.add_table(table)
    return True
