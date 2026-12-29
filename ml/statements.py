"""Turn the files Nigerian banks really give people (PDF, Excel, CSV) and pasted bank alerts into rows.

Every reader here ends in the same CSV text or record shape that ``ml.ingestion`` already handles, so
column names, dates and amounts are worked out in one place. Nothing is stored: a file is read from
memory and dropped.
"""

from __future__ import annotations

import base64
import binascii
import csv
import io
import re
import time
import zipfile
from datetime import date, datetime
from html.parser import HTMLParser
from typing import Any

from ml.ingestion import (
    COLUMN_SYNONYMS,
    _bank_from_preamble,
    _norm_header,
    infer_channel_and_merchant,
    normalize_date_str,
    parse_ngn_amount,
    valid_iso_date,
)

MAX_FILE_BYTES = 6_000_000
MAX_BASE64_CHARS = MAX_FILE_BYTES * 4 // 3 + 8
MAX_PAGES = 120
MAX_UNZIPPED = 100_000_000
MAX_SHEET_ROWS = 20_000
READ_SECONDS = 25.0


class StatementError(ValueError):
    """The file can't be read. The message is written for the person who chose it."""


class PasswordNeeded(StatementError):
    """The PDF is locked and the password is missing or wrong."""


def decode_file(file_base64: str) -> bytes:
    try:
        content = base64.b64decode(file_base64, validate=True)
    except (binascii.Error, ValueError):
        raise StatementError("That file didn't arrive in one piece. Choose it again.") from None
    if not content:
        raise StatementError("That file is empty.")
    if len(content) > MAX_FILE_BYTES:
        raise StatementError("That file is over 6 MB. Download a shorter date range and try again.")
    return content


def to_csv_text(content: bytes, password: str = "") -> str:
    """The statement's rows as CSV text, whatever the file is. The type is read from the file itself."""
    if content[:1024].lstrip().startswith(b"%PDF"):
        return _pdf_to_csv(content, password)
    if content[:4] == b"PK\x03\x04":
        return _xlsx_to_csv(content)
    if content[:4] == b"\xd0\xcf\x11\xe0":
        raise StatementError("This is an old-style Excel file (.xls). Open it, save it as .xlsx, and choose that one.")
    if content[:4] in (b"\xff\xd8\xff\xe0", b"\xff\xd8\xff\xe1", b"\x89PNG"):
        raise StatementError("This is a picture. Download the statement itself from your bank as PDF or Excel.")
    text = _decode_text(content)
    # Several banks' ".xls" downloads are really a web page with a table in it.
    if re.search(r"<\s*table\b", text[:200_000], re.I):
        return _html_to_csv(text)
    return text


def _decode_text(content: bytes) -> str:
    if content[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return content.decode("utf-16", errors="replace")
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return content.decode("cp1252", errors="replace")


def _csv_text(rows: list[list[str]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerows([" ".join(str(c or "").split()) for c in r] for r in rows)
    return out.getvalue()


# ---- Excel -------------------------------------------------------------------------------


def _xlsx_to_csv(content: bytes) -> str:
    import openpyxl

    try:
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            if sum(i.file_size for i in zf.infolist()) > MAX_UNZIPPED:
                raise StatementError("That Excel file is too big to read. Download a shorter date range.")
        book = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except StatementError:
        raise
    except Exception:  # damaged or not really Excel; openpyxl raises many different types
        raise StatementError("That Excel file couldn't be opened. Download it from your bank again.") from None

    def show(value: Any) -> str:
        if isinstance(value, (datetime, date)):
            return value.strftime("%Y-%m-%d")
        return "" if value is None else str(value)

    best: list[list[str]] = []
    for sheet in book.worksheets:
        rows = [[show(c) for c in r] for r in sheet.iter_rows(max_row=MAX_SHEET_ROWS, max_col=60, values_only=True)]
        rows = [r for r in rows if any(c.strip() for c in r)]
        if any(_is_header(r) for r in rows[:40]) and len(rows) > len(best):
            best = rows
        elif not best:
            best = rows
    book.close()
    return _csv_text(best)


# ---- Web pages saved as .xls -------------------------------------------------------------


class _Tables(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th") and self.rows:
            self.rows[-1].append("")
            self._cell = []

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self._cell is not None and self.rows and self.rows[-1]:
            self.rows[-1][-1] = " ".join("".join(self._cell).split())
            self._cell = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


def _html_to_csv(text: str) -> str:
    parser = _Tables()
    parser.feed(text)
    return _csv_text([r for r in parser.rows[:MAX_SHEET_ROWS] if any(r)])


# ---- PDF ---------------------------------------------------------------------------------

_DATE_NAMES = set(COLUMN_SYNONYMS["date"])
_MONEY_NAMES = set(
    COLUMN_SYNONYMS["debit"] + COLUMN_SYNONYMS["credit"] + COLUMN_SYNONYMS["amount"] + COLUMN_SYNONYMS["balance"]
)
_TEXT_NAMES = set(COLUMN_SYNONYMS["narration"])
_MONEY = re.compile(r"^[₦#(+\-]{0,3}(?:NGN|N)?\d{1,3}(?:,?\d{3})*\.\d{2}\)?(?:CR|DR)?$|^-{1,2}$", re.I)
_DATE_WORD = re.compile(
    r"^(?:\d{1,4}|\d{1,2}(?:st|nd|rd|th)|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?,?\d{0,4}"
    r"|\d{1,4}[/.\-](?:\d{1,2}|[a-z]{3,9})[/.\-]\d{2,4}|\d{1,2}:\d{2}(?::\d{2})?|am|pm)[,.]?$",
    re.I,
)


def _is_header(cells: list[str]) -> bool:
    names = {_norm_header(c) for c in cells if c}
    return bool(names & _DATE_NAMES) and bool(names & _MONEY_NAMES) and len(names) >= 3


def _pdf_to_csv(content: bytes, password: str) -> str:
    import pdfplumber
    from pdfminer.pdfdocument import PDFPasswordIncorrect
    from pdfplumber.utils.exceptions import PdfminerException

    deadline = time.monotonic() + READ_SECONDS
    try:
        pdf = pdfplumber.open(io.BytesIO(content), password=password or "")
    except PDFPasswordIncorrect:
        raise PasswordNeeded(_password_message(password)) from None
    except PdfminerException as e:
        if e.args and isinstance(e.args[0], PDFPasswordIncorrect) or "PasswordIncorrect" in repr(e):
            raise PasswordNeeded(_password_message(password)) from None
        raise StatementError("That PDF couldn't be opened. Download it from your bank again.") from None
    except Exception:
        raise StatementError("That PDF couldn't be opened. Download it from your bank again.") from None

    with pdf:
        try:
            if len(pdf.pages) > MAX_PAGES:
                raise StatementError(f"That statement has {len(pdf.pages)} pages. Up to {MAX_PAGES} can be read at once: "
                                     "download a shorter date range.")
            preamble: list[str] = []
            header: list[str] | None = None
            columns: list[_Column] | None = None
            rows: list[list[str]] = []
            words_seen = 0
            for page in pdf.pages:
                if time.monotonic() > deadline:
                    raise StatementError("That statement took too long to read. Download a shorter date range.")
                table = _ruled_rows(page) if columns is None else []
                if header is None and not any(_is_header(r) for r in table):
                    table = []
                if table:
                    for r in table:
                        if _is_header(r):
                            header = header or r
                        elif header and len(r) == len(header):
                            rows.append(r)
                    if len(preamble) < 30:
                        preamble += (page.extract_text() or "").splitlines()[:15]
                    words_seen += 1
                elif header is None or columns is not None:
                    words = page.extract_words(x_tolerance=1.5, y_tolerance=2.5, extra_attrs=[])
                    words_seen += len(words)
                    found, before, page_rows = _spaced_rows(words, columns)
                    preamble += before
                    if found:
                        columns = found
                        header = [c.name for c in found]
                    rows += page_rows
                page.close()
        except StatementError:
            raise
        except Exception:
            raise StatementError("That PDF is laid out in a way this app can't read yet. Try your bank's Excel or CSV "
                                 "download, or tell us which bank it is.") from None
    if words_seen == 0:
        raise StatementError("This PDF is a scan or a photo, so there is no text in it to read. Download the statement "
                             "from your bank's app instead.")
    if header is None:
        raise StatementError("No table of transactions was found in that PDF. Check it is an account statement, or try "
                             "your bank's Excel or CSV download.")
    names = [re.sub(r"[^\w .:/&-]", "", " ".join(p.split())) for p in preamble[:30]]
    return _csv_text([[n] for n in names if n.strip()][:20] + [header] + rows)


def _password_message(password: str) -> str:
    if password:
        return "That password didn't open the PDF. Check the message or email your bank sent with it."
    return "This PDF is locked. Type the password your bank gave you for it."


def _ruled_rows(page: Any) -> list[list[str]]:
    """Rows from a table drawn with lines. A cell's wrapped lines are joined; a wrapped amount has no gap."""
    out: list[list[str]] = []
    for table in page.extract_tables():
        for raw in table:
            cells = []
            for c in raw:
                text = c or ""
                tight = "".join(text.split())
                cells.append(tight if _MONEY.match(tight) else " ".join(text.split()))
            if len(cells) >= 3:
                out.append(cells)
    return out


class _Column:
    def __init__(self, name: str, x0: float, x1: float) -> None:
        self.name, self.x0, self.x1 = name, x0, x1
        plain = _norm_header(name)
        self.kind = "date" if plain in _DATE_NAMES else "money" if plain in _MONEY_NAMES else "text"

    def edge(self, w: dict[str, Any]) -> float:
        """How far a word is from lining up with this column's left edge, right edge or middle."""
        return min(abs(w["x0"] - self.x0), abs(w["x1"] - self.x1),
                   abs((w["x0"] + w["x1"]) - (self.x0 + self.x1)) / 2)


def _lines(words: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    lines: list[list[dict[str, Any]]] = []
    for w in sorted(words, key=lambda w: (w["top"], w["x0"])):
        if lines and abs(lines[-1][0]["top"] - w["top"]) <= 2.5:
            lines[-1].append(w)
        else:
            lines.append([w])
    return [sorted(line, key=lambda w: w["x0"]) for line in lines]


def _cells(line: list[dict[str, Any]]) -> list[_Column]:
    """Group a heading line's words into headings: a wide gap starts the next one."""
    groups: list[list[dict[str, Any]]] = []
    for w in line:
        height = max(w["bottom"] - w["top"], 5.0)
        if groups and w["x0"] - groups[-1][-1]["x1"] <= 0.75 * height:
            groups[-1].append(w)
        else:
            groups.append([w])
    return [_Column(" ".join(w["text"] for w in g), g[0]["x0"], g[-1]["x1"]) for g in groups]


def _merge_heading(upper: list[_Column], lower: list[_Column]) -> list[_Column]:
    """Headings wrapped over two lines ("Trans." above "Date") become one heading each."""
    out = [_Column(c.name, c.x0, c.x1) for c in upper]
    for c in lower:
        over = [o for o in out if min(o.x1, c.x1) - max(o.x0, c.x0) > 0]
        if over:
            o = over[0]
            out[out.index(o)] = _Column(f"{o.name} {c.name}", min(o.x0, c.x0), max(o.x1, c.x1))
        else:
            out.append(c)
    return sorted(out, key=lambda c: c.x0)


def _find_columns(lines: list[list[dict[str, Any]]]) -> tuple[list[_Column] | None, int, int]:
    """The heading row as columns, with the index of its first line and of the first line after it."""
    for i, line in enumerate(lines[:80]):
        one = _cells(line)
        near = i + 1 < len(lines) and lines[i + 1][0]["top"] - line[0]["bottom"] < 8
        two = _merge_heading(one, _cells(lines[i + 1])) if near else []
        # Prefer the wrapped reading when it names more columns the app knows.
        def known(cols: list[_Column]) -> int:
            return sum(1 for c in cols if _norm_header(c.name) in _DATE_NAMES | _MONEY_NAMES | _TEXT_NAMES)

        if two and _is_header([c.name for c in two]) and known(two) > known(one):
            return two, i, i + 2
        if _is_header([c.name for c in one]):
            return one, i, i + 1
    return None, 0, 0


def _place(word: dict[str, Any], columns: list[_Column]) -> int:
    """Which column a word belongs to."""
    zone = 0
    for i, c in enumerate(columns):
        if c.x0 - 4 <= word["x0"]:
            zone = i
    if _MONEY.match(word["text"]):
        money = [(c.edge(word), i) for i, c in enumerate(columns) if c.kind == "money"]
        near, at = min(money)
        inside = columns[zone].kind == "text" and zone + 1 < len(columns) and word["x1"] <= columns[zone + 1].x0
        if near <= 6 or not inside:
            return at
    if columns[zone].kind == "date" and not _DATE_WORD.match(word["text"]):
        # A centred heading starts to the right of the text under it.
        after = [i for i in range(zone, len(columns)) if columns[i].kind == "text"]
        return after[0] if after else zone
    if columns[zone].kind == "money" and not _MONEY.match(word["text"]):
        before = [i for i in range(zone, -1, -1) if columns[i].kind == "text"]
        after = [i for i in range(zone, len(columns)) if columns[i].kind == "text"]
        return before[0] if before else after[0] if after else zone
    return zone


def _spaced_rows(
    words: list[dict[str, Any]], known: list[_Column] | None
) -> tuple[list[_Column] | None, list[str], list[list[str]]]:
    """Rows from a table laid out with spaces only, using where each word sits on the page."""
    lines = _lines(words)
    found, at, after = _find_columns(lines)
    before = [" ".join(w["text"] for w in line) for line in lines[: at if found else 0]]
    columns = found or known
    if columns is None:
        return None, [" ".join(w["text"] for w in line) for line in lines[:20]], []
    body = lines[after:] if found else lines

    entries: list[tuple[float, float, list[list[str]], bool]] = []  # top, bottom, cells, starts a row
    for line in body:
        cells: list[list[str]] = [[] for _ in columns]
        for w in line:
            cells[_place(w, columns)].append(w["text"])
        dated = any(c.kind == "date" and valid_iso_date(normalize_date_str(" ".join(cells[i])))
                    for i, c in enumerate(columns))
        paid = any(c.kind == "money" and cells[i] for i, c in enumerate(columns))
        if dated or not paid:  # an undated line with amounts is a total or an opening balance
            entries.append((line[0]["top"], line[0]["bottom"], cells, dated))
        else:
            entries.append((line[0]["top"], line[0]["bottom"], [[] for _ in columns], False))

    # Wrapped lines join the closer neighbour, so text centred around its date works too.
    owner: list[int | None] = [i if e[3] else None for i, e in enumerate(entries)]
    gaps = [entries[i + 1][0] - entries[i][1] for i in range(len(entries) - 1)]
    for _ in range(4):
        fresh = list(owner)
        for i, e in enumerate(entries):
            if owner[i] is not None:
                continue
            up = gaps[i - 1] if i and owner[i - 1] is not None else None
            down = gaps[i] if i < len(gaps) and owner[i + 1] is not None else None
            height = max(e[1] - e[0], 5.0)
            if up is not None and up <= 1.2 * height and (down is None or up <= down + 0.5):
                fresh[i] = owner[i - 1]
            elif down is not None and down <= 0.6 * height:
                fresh[i] = owner[i + 1]
        owner = fresh

    rows: dict[int, list[list[str]]] = {}
    for i, e in enumerate(entries):
        o = owner[i]
        if o is None:
            continue
        row = rows.setdefault(o, [[] for _ in columns])
        for c, cell in enumerate(e[2]):
            if e[3] or columns[c].kind == "text":  # only words wrap; dates and amounts are on the row's own line
                row[c] += cell
    return found, before, [[" ".join(c) for c in rows[k]] for k in sorted(rows)]


# ---- Checking against the statement's own balance ------------------------------------------


def check_balance(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Do the amounts add up to the statement's running balance? None when it has no balance column.

    Each row moves the balance by its amount. Statements run oldest first or newest first, so both
    are tried. Rows the balance showed the wrong way round are already corrected by then
    (``ingestion.check_with_balance``). ``off`` holds the positions of rows that don't fit, for the person to look at."""
    signed = [round(r["amount_ngn"] * (1 if r["tx_type"] == "income" else -1), 2) for r in rows]
    balances = [r.get("balance") for r in rows]
    pairs = [i for i in range(1, len(rows)) if balances[i] is not None and balances[i - 1] is not None]
    if not pairs:
        return None

    def misses(newest_first: bool) -> list[int]:
        out = []
        for i in pairs:
            row, moved = (i - 1, balances[i - 1] - balances[i]) if newest_first else (i, balances[i] - balances[i - 1])
            if abs(moved - signed[row]) > 0.011:
                out.append(row)
        return out

    off = min(misses(False), misses(True), key=len)
    return {"checked": len(pairs), "agree": len(pairs) - len(off), "off": off[:50]}


# ---- Pasted bank alerts ------------------------------------------------------------------

MAX_ALERTS = 300
_ALERT_MONEY = re.compile(r"(?i)(?:(?:NGN|₦|#|\bN(?=\s?\d))\s?|\b(?:amt|amount)\s*[:=]\s*)([\d,]+(?:\.\d{1,2})?(?:\s?[km]\b)?)")
_ALERT_BALANCE = re.compile(
    r"(?i)\b(?:avail(?:able)?\.?\s*bal(?:ance)?|cur(?:rent)?\.?\s*bal(?:ance)?|new\s+bal(?:ance)?|total\s+bal(?:ance)?"
    r"|bal(?:ance)?)\b\s*(?:is|now)?\s*[:=]?\s*(?:NGN|₦|N|#)?\s?-?([\d,]+(?:\.\d{1,2})?)\s?(?:CR|DR)?"
)
_ALERT_OUT = re.compile(r"(?i)\b(?:dr|debit(?:ed)?|sent|paid|withdraw(?:n|al)?|purchase(?:d)?|spent|bought|charged?)\b"
                        r"|\btransfer\w*\b[^\n]{0,60}?\bto\b")
_ALERT_IN = re.compile(r"(?i)\b(?:cr|credit(?:ed)?|received|deposit(?:ed)?|refund(?:ed)?|reversal)\b"
                       r"|\btransfer\w*\b[^\n]{0,60}?\bfrom\b")
_ALERT_TEXT = re.compile(
    r"(?im)\b(?:des(?:c(?:ription)?)?|remarks?|narration|details?|memo|ref(?:erence)?)\s*[:=]\s*(.+?)\s*"
    r"(?=$|\b(?:date|time|avail|bal|amt|amount|acct|a/c|txn|cur)\b\s*[\w.]*\s*[:=])"
)
_ALERT_PARTY = re.compile(r"(?i)\b(?:to|from|by|at|for|pay|paid)\s+((?!NGN|₦|N\d|\d|your\b|you\b|pay\b)[A-Za-z*][^.\n;]{2,80}?)(?=\s+(?:on|was|has|is|via|with)\b|[.\n;]|$)")
_ALERT_DATES = (
    re.compile(r"\b(\d{4}-\d{2}-\d{2})\b"),
    re.compile(r"\b(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})\b"),
    re.compile(r"(?i)\b(\d{1,2}[ -](?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]{0,6}[ ,-]{1,2}\d{2,4})\b"),
    re.compile(r"(?i)\b((?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]{0,6} \d{1,2},? \d{4})\b"),
)
_ALERT_LABEL = re.compile(
    r"(?i)^\s*(?:acct?|a/c|account)\b.{0,6}[:*\dX]|^\s*(?:txn|transaction)\s*[:]|^\s*(?:debit|credit)\s*(?:alert)?\s*[:!]?\s*$"
)
_ALERT_SENTENCE = re.compile(
    r"(?i)^\s*your\s+(?:acct?|account|a/c)\b|^\s*you(?:'ve|\s+have)?\s+(?:just\s+)?(?:sent|received|paid|spent)\b|^\s*(?:dear|hi|hello)\s"
)


def _alert_date(alert: str) -> str:
    for pattern in _ALERT_DATES:
        m = pattern.search(alert)
        iso = normalize_date_str(re.sub(r",\s*", ", ", m.group(1))) if m else ""
        if valid_iso_date(iso):
            return iso
    return ""


def split_alerts(text: str) -> list[str]:
    """One string per alert: a blank line, or a line that reads like the start of a new one, splits them."""
    alerts: list[list[str]] = []
    fresh = True
    for line in text.replace("\r", "").splitlines():
        if not line.strip():
            fresh = True
            continue
        # An opening line starts another alert only when the current one looks finished. Labels come in
        # any order ("Amt" before "Acc"), so a label also needs the date or balance to be there already.
        so_far = "\n".join(alerts[-1]) if alerts else ""
        started = bool(_ALERT_MONEY.search(so_far)) and (
            bool(_ALERT_SENTENCE.search(line))
            or bool(_ALERT_LABEL.search(line)) and (bool(_ALERT_BALANCE.search(so_far)) or bool(_alert_date(so_far)))
        )
        if fresh or started:
            alerts.append([])
        alerts[-1].append(line.strip()[:400])
        fresh = False
    joined = ["\n".join(a) for a in alerts]
    # A blank line inside one alert leaves a part with no amount: put it back with its neighbour.
    out: list[str] = []
    for part in joined:
        # Other texts pasted along with the alerts, such as a one-time code, stay apart and are left out.
        belongs = _alert_date(part) or _ALERT_BALANCE.search(part) or _ALERT_TEXT.search(part) or _ALERT_LABEL.search(part)
        if out and (not _ALERT_MONEY.search(part) and belongs or not _ALERT_MONEY.search(out[-1])):
            out[-1] += "\n" + part
        else:
            out.append(part)
    return out[: MAX_ALERTS + 1]


# Zenith and others put the description on a line of its own, in capitals and with no label.
_ALERT_BARE = re.compile(r"(?m)^(?!.*[:=]|.*ALERT|.*[a-z])[^A-Z\n]*[A-Z]{2,}[ /-].*$")


def _alert_narration(alert: str, spent: bool) -> str:
    said = _ALERT_TEXT.search(alert)
    text = said.group(1).strip(" -/.") if said else ""
    if len(text) > 2 and re.search(r"[A-Za-z]{2}", text):  # not only a reference number
        return text
    bare = _ALERT_BARE.search(alert)
    if bare and not _ALERT_MONEY.search(bare.group(0)):
        return bare.group(0)
    party = _ALERT_PARTY.search(alert)
    return party.group(1) if party else text or ("Bank alert" if spent else "Money in")


def parse_alerts(text: str, default_date: str = "", bank_hint: str = "auto") -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Expenses and income from pasted SMS or email alerts, and the ones left out with the reason.

    An alert with no date takes ``default_date``; without one it is left out, never given today's date."""
    rows: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    alerts = split_alerts(text)
    if len(alerts) > MAX_ALERTS:
        raise StatementError(f"That's more than {MAX_ALERTS} alerts. Paste fewer at a time.")
    for n, alert in enumerate(alerts, start=1):
        without_balance = _ALERT_BALANCE.sub(" ", alert)  # some banks write CR after the balance, even on a debit
        money = _ALERT_MONEY.search(without_balance)
        amount = parse_ngn_amount(money.group(1)) if money else 0.0
        if amount <= 0:
            skipped.append({"line": n, "reason": "no amount"})
            continue
        out, into = _ALERT_OUT.search(without_balance), _ALERT_IN.search(without_balance)
        if not out and not into:
            skipped.append({"line": n, "reason": "it doesn't say if money came in or went out"})
            continue
        if out and into:  # the word closest to the amount decides ("received a debit card refund of N500")
            def gap(m: re.Match[str]) -> int:
                return min(abs(m.start() - money.end()), abs(money.start() - m.end()))

            spent = gap(out) <= gap(into)
        else:
            spent = bool(out)
        iso = _alert_date(alert) or default_date
        if not valid_iso_date(iso):
            skipped.append({"line": n, "reason": "no date in the alert"})
            continue
        narration = " ".join(_alert_narration(without_balance, spent).strip(" -/.:").split())[:200]
        channel, merchant = infer_channel_and_merchant(narration)
        rows.append({
            "date": iso, "bank": bank_hint if bank_hint.lower() != "auto" else _bank_from_preamble([alert]) or "", "channel": channel, "merchant": merchant,
            "narration": narration, "amount_ngn": amount, "tx_type": "expense" if spent else "income",
        })
    return rows, skipped
