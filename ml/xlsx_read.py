"""Read the first sheet of an Excel (.xlsx) file with the standard library only (from Customer Intelligence).

Enough for the tables a shop exports: text, numbers and dates in one sheet. It refuses files
that are too large once unpacked and any XML that declares a document type, so a crafted file
can't blow up memory or pull in outside content.
"""

from __future__ import annotations

import io
import re
import zipfile
from datetime import datetime, timedelta
from xml.etree import ElementTree as ET

MAX_UNPACKED = 60 * 1024 * 1024
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
_DATE_FORMATS = {14, 15, 16, 17, 22, 27, 30, 36, 45, 46, 47, 50, 57}
_DATE_CODE = re.compile(r"[dmyhs]", re.I)


class XlsxError(ValueError):
    pass


def _xml(z: zipfile.ZipFile, name: str) -> ET.Element:
    data = z.read(name)
    if b"<!DOCTYPE" in data[:2048].upper() or b"<!ENTITY" in data.upper():
        raise XlsxError("The file contains XML features that aren't allowed.")
    return ET.fromstring(data)


def _col_index(ref: str) -> int:
    letters = re.match(r"[A-Z]+", ref).group(0)  # type: ignore[union-attr]
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def read_rows(raw: bytes, max_rows: int = 200_000) -> list[list[str]]:
    """All rows of the first sheet as lists of text (dates as YYYY-MM-DD)."""
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as exc:
        raise XlsxError("That isn't an Excel .xlsx file.") from exc
    if sum(i.file_size for i in z.infolist()) > MAX_UNPACKED:
        raise XlsxError("The file is too large once unpacked.")
    names = set(z.namelist())
    shared: list[str] = []
    if "xl/sharedStrings.xml" in names:
        for si in _xml(z, "xl/sharedStrings.xml").findall("m:si", NS):
            shared.append("".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t")))
    date_styles: set[int] = set()
    if "xl/styles.xml" in names:
        styles = _xml(z, "xl/styles.xml")
        custom = {int(f.get("numFmtId", "0")): f.get("formatCode", "")
                  for f in styles.findall("m:numFmts/m:numFmt", NS)}
        xfs = styles.find("m:cellXfs", NS)
        for i, xf in enumerate(xfs.findall("m:xf", NS) if xfs is not None else []):
            fid = int(xf.get("numFmtId", "0"))
            if fid in _DATE_FORMATS or (fid in custom and _DATE_CODE.search(custom[fid].split(";")[0].replace('"', ""))):
                date_styles.add(i)
    sheet = "xl/worksheets/sheet1.xml"
    if "xl/workbook.xml" in names and "xl/_rels/workbook.xml.rels" in names:
        first = _xml(z, "xl/workbook.xml").find("m:sheets/m:sheet", NS)
        rels = _xml(z, "xl/_rels/workbook.xml.rels")
        if first is not None:
            for r in rels:
                if r.get("Id") == first.get(REL):
                    target = r.get("Target", "").lstrip("/")
                    sheet = target if target.startswith("xl/") else "xl/" + target
    if sheet not in names:
        raise XlsxError("The workbook has no sheet to read.")
    rows: list[list[str]] = []
    for row in _xml(z, sheet).iter(f"{{{NS['m']}}}row"):
        cells: dict[int, str] = {}
        for c in row.findall("m:c", NS):
            ref, kind, style = c.get("r", "A1"), c.get("t", "n"), int(c.get("s", "0"))
            v = c.find("m:v", NS)
            if kind == "s" and v is not None:
                val = shared[int(v.text or 0)]
            elif kind == "inlineStr":
                val = "".join(t.text or "" for t in c.iter(f"{{{NS['m']}}}t"))
            elif v is None:
                val = ""
            elif kind == "n" and style in date_styles:
                try:
                    val = (datetime(1899, 12, 30) + timedelta(days=float(v.text))).strftime("%Y-%m-%d")
                except (TypeError, ValueError, OverflowError):
                    val = v.text or ""
            else:
                val = v.text or ""
            cells[_col_index(ref)] = val
        if cells:
            width = max(cells) + 1
            rows.append([cells.get(i, "") for i in range(width)])
        if len(rows) > max_rows:
            raise XlsxError(f"The sheet has more than {max_rows:,} rows.")
    return rows
