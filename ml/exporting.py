"""Safe text for spreadsheet exports.

Bank narrations come from outside (anyone can send a transfer with any narration). A cell that
starts with = + - @ or a tab/carriage return can run as a formula when the file is opened in
Excel or Google Sheets (CSV injection). Every exported text cell goes through safe_cell.
"""

from __future__ import annotations

import csv
import io
from typing import Any, Iterable

_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(value: Any) -> Any:
    """Return value unchanged unless it is text that a spreadsheet could read as a formula."""
    if not isinstance(value, str) or not value:
        return value
    if value.startswith(_FORMULA_STARTS):
        return "'" + value
    return value


def rows_to_csv(rows: Iterable[dict[str, Any]], columns: list[str]) -> str:
    """Write rows to CSV text with every text cell made formula-safe."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow([safe_cell(row.get(c, "")) for c in columns])
    return buf.getvalue()
