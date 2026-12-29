"""Nigerian bank and wallet CSV statement importer, and receipt text parser."""

from __future__ import annotations

import csv
from datetime import date, datetime
import io
import math
import re
from typing import Any

from ml.data import generate_receipt_benchmark


def parse_ngn_amount(raw_val: str | float | int | None) -> float:
    """Parse Nigerian currency string ('₦19,887.50', 'NGN 42,750.00', '(1,500.00)') to float."""
    if raw_val is None:
        return 0.0
    if isinstance(raw_val, (int, float)):
        return round(float(raw_val), 2)
    text = str(raw_val).strip()
    if not text or text in ("-", "--", "N/A", "nil"):
        return 0.0

    is_negative = False
    if text.startswith("(") and text.endswith(")"):
        is_negative = True
        text = text[1:-1]
    if "-" in text:
        is_negative = True

    cleaned = re.sub(r"(?i)(ngn|₦|n(?=\d)|\s|,|\+|-)", "", text)
    match = re.search(r"\d+(?:\.\d+)?", cleaned)
    if not match:
        return 0.0
    val = float(match.group(0))
    if not math.isfinite(val):  # e.g. a 400-digit string overflows to inf
        return 0.0
    return round(-val if is_negative else val, 2)


def normalize_date_str(raw_date: str) -> str:
    """Normalize diverse Nigerian bank/receipt date strings into ISO 'YYYY-MM-DD'."""
    text = str(raw_date).strip()
    if not text:
        return ""  # no date: callers decide (CSV rows are skipped, never given today's date)
    # Strip trailing time if present
    date_part = text.split()[0].strip()

    formats = (
        "%Y-%m-%d",
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%d-%b-%Y",
        "%d %b %Y",
        "%d/%m/%y",
        "%Y/%m/%d",
        "%d-%b-%y",
        "%d-%B-%Y",
        "%d/%b/%Y",
        "%d-%m-%y",
        "%d.%m.%Y",
        "%d.%m.%y",
        "%Y-%m-%dT%H:%M:%S",
    )
    for fmt in formats:
        try:
            return datetime.strptime(date_part, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue

    # Try full text with time or 2-token date
    for fmt in ("%d %b %Y", "%d %B %Y", "%d %b %y", "%b %d, %Y", "%B %d, %Y"):
        try:
            tokens = " ".join(text.split()[:3])
            return datetime.strptime(tokens, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue

    return date_part


def infer_channel_and_merchant(narration: str) -> tuple[str, str]:
    """Extract payment channel and clean merchant name from a Nigerian bank narration string."""
    upper = narration.upper().strip()
    channel = "NIP"
    if any(k in upper for k in ("POS PUR", "POS/", "MONIEPOINT POS", "TERMINAL")):
        channel = "POS"
    elif any(k in upper for k in ("USSD", "*737*", "*901*", "*894*")):
        channel = "USSD"
    elif any(k in upper for k in ("WEB PUR", "CARD PUR", "PAYSTACK", "FLUTTERWAVE")):
        channel = "WEB"
    elif any(k in upper for k in ("STAMP DUTY", "SMS ALERT", "MAINTENANCE FEE", "EMTL", "TRANSFER FEE")):
        channel = "BANK_FEE"

    # Extract clean merchant segment
    cleaned = re.sub(r"^(NIP/[A-Z]+/|POS PUR\s+|WEB PUR\s+|CARD PUR\s+|TRSF TO\s+|USSD/)", "", upper)
    cleaned = re.sub(r"/\d+$", "", cleaned)
    cleaned = re.sub(r"\bREF\s*\d+\b", "", cleaned).strip()
    merchant = " ".join(cleaned.split()[:4]) if cleaned else "UNKNOWN MERCHANT"
    return channel, merchant


EARLIEST_DATE = date(2000, 1, 1)
MAX_FUTURE_DAYS = 1


def valid_iso_date(value: str, today: date | None = None) -> bool:
    """True when value is a real YYYY-MM-DD date between 2000-01-01 and tomorrow."""
    try:
        d = date.fromisoformat(value)
    except (TypeError, ValueError):
        return False
    today = today or date.today()
    return EARLIEST_DATE <= d <= date.fromordinal(today.toordinal() + MAX_FUTURE_DAYS)


SUPPORTED_BANKS = (
    "GTBank", "Access Bank", "OPay", "Kuda", "Zenith Bank", "UBA", "First Bank", "Moniepoint", "PalmPay",
    "Wema/ALAT",
)

# Bank names as they appear in the lines above an export's header row (account summary blocks).
_BANK_NAMES = (
    ("guaranty trust", "GTBank"), ("gtbank", "GTBank"), ("gtco", "GTBank"), ("access bank", "Access Bank"),
    ("opay", "OPay"), ("kuda", "Kuda"), ("zenith", "Zenith Bank"), ("united bank for africa", "UBA"),
    ("uba", "UBA"), ("first bank", "First Bank"), ("firstbank", "First Bank"), ("moniepoint", "Moniepoint"),
    ("palmpay", "PalmPay"), ("wema", "Wema/ALAT"), ("alat", "Wema/ALAT"),
)

# Column names seen across Nigerian bank and wallet exports, in priority order. Real exports vary
# by bank, channel (internet banking, app, branch) and year, so names are matched after
# normalising (lower case, no "(₦)"/"(NGN)" suffix, single spaces).
COLUMN_SYNONYMS: dict[str, tuple[str, ...]] = {
    "date": (
        "trans. date", "trans date", "transaction date", "trans. time", "date", "posting date", "post date",
        "date posted", "tran date", "txn date", "transaction time", "date/time", "date & time", "date and time", "datetime",
        "transaction date/time", "value date", "value. date",
    ),
    "narration": (
        "remarks", "narration", "description", "details", "transaction details", "transaction description",
        "narrative", "particulars", "reference",
    ),
    "debit": ("debit", "money out", "withdrawal", "withdrawals", "dr", "debit amount", "debits", "paid out"),
    "credit": ("credit", "money in", "deposit", "deposits", "cr", "credit amount", "credits", "paid in"),
    "amount": ("amount", "transaction amount", "value", "amount ngn"),
    "type": ("trans. type", "transaction type", "type", "dr/cr", "debit/credit", "direction"),
    "balance": (
        "balance", "balance after", "running balance", "available balance", "closing balance", "book balance",
        "account balance", "current balance", "bal",
    ),
    "channel": ("channel",),
    "merchant": ("merchant",),
}
MAPPABLE = ("date", "narration", "debit", "credit", "amount", "type")
_HEADER_SCAN_LINES = 40


def _norm_header(h: str) -> str:
    text = re.sub(r"\(.*?\)", "", str(h or "")).lower().replace("\u00a0", " ")
    text = " ".join(text.split()).strip(" :")
    return re.sub(r"\s*(₦|ngn)$", "", text).strip()


def _find_header(lines: list[str]) -> int:
    """Index of the header row: exports often start with account details above the table."""
    wanted = set(COLUMN_SYNONYMS["date"])
    money = set(COLUMN_SYNONYMS["debit"] + COLUMN_SYNONYMS["credit"] + COLUMN_SYNONYMS["amount"])
    for i, line in enumerate(lines[:_HEADER_SCAN_LINES]):
        try:
            cells = {_norm_header(c) for c in next(csv.reader([line]))}
        except (csv.Error, StopIteration):
            continue
        if cells & wanted and cells & money:
            return i
    return 0


def _bank_from_preamble(lines: list[str]) -> str | None:
    text = " ".join(lines).lower()
    for needle, bank in _BANK_NAMES:
        if re.search(rf"\b{re.escape(needle)}\b", text):
            return bank
    return None


def _bank_from_headers(header_set: set[str]) -> str | None:
    if "trans. date" in header_set or "value date" in header_set and "remarks" in header_set:
        return "GTBank"
    if "transaction date" in header_set and "narration" in header_set and "debit" in header_set:
        return "Access Bank"
    if "trans. time" in header_set or "channel" in header_set and "trans. type" in header_set:
        return "OPay"
    if "money out" in header_set or "money in" in header_set:
        return "Kuda"
    return None


def parse_bank_csv(csv_text: str, bank_hint: str = "auto") -> list[dict[str, Any]]:
    """Parse a Nigerian bank or wallet CSV export into normalized records."""
    return parse_bank_csv_report(csv_text, bank_hint)[0]


def parse_bank_csv_report(
    csv_text: str,
    bank_hint: str = "auto",
    mapping: dict[str, str] | None = None,
    balances: list[float | None] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Like parse_bank_csv, but also return the rows that were skipped and why.

    ``mapping`` names the file's own columns for an unfamiliar layout, e.g.
    ``{"date": "Txn Dt", "narration": "Memo", "debit": "Out"}``; it wins over the built-in names.
    Skipped rows carry only their line number and a reason, never their contents. ``balances``, when
    given, is filled with each record's running balance (None where the row has none)."""
    skipped: list[dict[str, Any]] = []
    # Excel exports often start with a UTF-8 BOM, which would hide the first header (the date).
    lines = csv_text.strip().lstrip("\ufeff").splitlines()
    if not lines:
        return [], skipped
    mapping = {k: _norm_header(v) for k, v in (mapping or {}).items() if k in MAPPABLE and v}
    header_at = _find_header(lines)
    if mapping:  # the named columns locate the header row
        for i, line in enumerate(lines[:_HEADER_SCAN_LINES]):
            try:
                cells = {_norm_header(c) for c in next(csv.reader([line]))}
            except (csv.Error, StopIteration):
                continue
            if set(mapping.values()) <= cells:
                header_at = i
                break
    reader = csv.DictReader(io.StringIO("\n".join(lines[header_at:])))
    if not reader.fieldnames:
        return [], skipped

    headers_map: dict[str, str] = {}
    for h in reader.fieldnames:
        if h and _norm_header(h) not in headers_map:
            headers_map[_norm_header(h)] = h

    def keys(role: str) -> tuple[str, ...]:
        return ((mapping[role],) if role in mapping else ()) + COLUMN_SYNONYMS[role]

    if bank_hint.lower() != "auto":
        detected_bank = bank_hint
    else:
        detected_bank = (
            _bank_from_preamble(lines[:header_at]) or _bank_from_headers(set(headers_map)) or "Unknown"
        )

    records: list[dict[str, Any]] = []
    for line_no, row in enumerate(reader, start=header_at + 2):  # +1 for the header, +1 for 1-based
        def first(role: str) -> str:
            for k in keys(role):
                if k in headers_map and row.get(headers_map[k]):
                    return str(row[headers_map[k]])
            return ""

        raw_date = first("date")
        narration = first("narration").strip()

        debit_val = 0.0
        for k in keys("debit"):
            if k in headers_map and row.get(headers_map[k]):
                debit_val = abs(parse_ngn_amount(row[headers_map[k]]))
                if debit_val > 0:
                    break

        credit_val = 0.0
        for k in keys("credit"):
            if k in headers_map and row.get(headers_map[k]):
                credit_val = abs(parse_ngn_amount(row[headers_map[k]]))
                if credit_val > 0:
                    break

        tx_type = "expense"
        amount_ngn = debit_val
        if debit_val == 0.0 and credit_val > 0.0:
            tx_type = "income"
            amount_ngn = credit_val
        elif debit_val == 0.0 and credit_val == 0.0:
            raw_amount = first("amount")
            if raw_amount:
                signed = parse_ngn_amount(raw_amount)
                tx_type_col = first("type").strip().lower()
                suffix = raw_amount.strip().upper()
                if suffix.endswith("CR") or tx_type_col in ("cr", "c", "credit", "in", "inflow"):
                    tx_type = "income"
                elif suffix.endswith("DR") or tx_type_col in ("dr", "d", "debit", "out", "outflow"):
                    tx_type = "expense"
                elif signed < 0 or "debit" in tx_type_col or "out" in tx_type_col or "dr" in tx_type_col:
                    tx_type = "expense"
                elif signed > 0 and ("credit" in tx_type_col or "in" in tx_type_col or "cr" in tx_type_col):
                    tx_type = "income"
                amount_ngn = abs(signed)

        if amount_ngn <= 0 or not narration:
            continue

        iso_date = normalize_date_str(raw_date)
        if not iso_date:
            skipped.append({"line": line_no, "reason": "no date"})
            continue
        if not valid_iso_date(iso_date):
            skipped.append({"line": line_no, "reason": "date not readable or out of range"})
            continue

        channel, merchant = infer_channel_and_merchant(narration)
        if "channel" in headers_map and row.get(headers_map["channel"]):
            channel = str(row[headers_map["channel"]]).strip().upper()
        if "merchant" in headers_map and row.get(headers_map["merchant"]):
            merchant = str(row[headers_map["merchant"]]).strip().upper()

        if balances is not None:
            raw_balance = first("balance")
            overdrawn = raw_balance.strip().upper().endswith("DR")
            value = parse_ngn_amount(re.sub(r"(?i)\s*(cr|dr)$", "", raw_balance.strip())) if raw_balance else None
            balances.append(-value if value and overdrawn else value)
        records.append(
            {
                "date": iso_date,
                "bank": detected_bank,
                "channel": channel,
                "merchant": merchant,
                "narration": narration,
                "amount_ngn": round(amount_ngn, 2),
                "tx_type": tx_type,
            }
        )

    return records, skipped


def fingerprint_rows(rows: list[dict[str, Any]]) -> list[str]:
    """A stable id per imported row, so importing the same statement twice saves nothing new.

    Two identical transactions on the same day (two ₦500 POS buys at one shop) are both real, so
    each repeat within a file gets its own number: re-importing gives the same numbers."""
    import hashlib

    seen: dict[str, int] = {}
    out: list[str] = []
    for r in rows:
        narration = " ".join(str(r.get("narration", "")).upper().split())
        base = f"{r.get('date')}|{round(float(r.get('amount_ngn', 0)) * 100)}|{narration}|{r.get('tx_type')}"
        n = seen.get(base, 0)
        seen[base] = n + 1
        out.append(hashlib.sha256(f"{base}|{n}".encode()).hexdigest()[:32])
    return out


def extract_receipt_fields(raw_text: str) -> dict[str, Any]:
    """Parse noisy receipt text (pasted or from an external OCR tool; this code does no OCR) from a Nigerian receipt/POS slip into structured fields.

    Returns `{merchant, date, total_ngn, vat_ngn, payment_channel, confidence}`.
    """
    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
    if not lines:
        return {
            "merchant": "UNKNOWN",
            "date": "",
            "total_ngn": 0.0,
            "vat_ngn": 0.0,
            "payment_channel": "POS",
            "confidence": 0.0,
        }

    # 1. Extract Merchant: check explicit 'Merchant:' or 'Beneficiary:' tag first, else top non-header line
    merchant = ""
    for ln in lines:
        m_tag = re.search(r"(?i)^(?:merchant|beneficiary|store|biller)\s*:\s*(.+)$", ln)
        if m_tag:
            merchant = m_tag.group(1).strip().upper()
            break
    if not merchant:
        skip_headers = ("OPAY TRANSACTION", "GTBANK NIP", "MONIEPOINT POS RECEIPT", "*** THERMAL")
        for ln in lines:
            up = ln.upper().strip("* -")
            if not up or any(up.startswith(sh) for sh in skip_headers):
                continue
            merchant = up
            break

    # 2. Extract Date
    extracted_date = ""
    # The "Date:" label is optional and not captured, so search for the date alone. The old
    # optional prefix "(?:date|dt)?\s*:?\s*" backtracked cubically on long runs of spaces.
    date_regex = re.compile(r"(\d{4}-\d{2}-\d{2}|\d{2}[/-]\d{2}[/-]\d{4})")
    for ln in lines:
        m_dt = date_regex.search(ln)
        if m_dt:
            extracted_date = normalize_date_str(m_dt.group(1))
            break

    # 3. Extract VAT (NGN)
    vat_ngn = 0.0
    vat_found = False
    # Possessive quantifiers (*+) stop catastrophic backtracking on long whitespace runs.
    vat_regex = re.compile(r"(?i)\b(?:vat|tax)\b[^:\n]*+:\s*+(?:ngn|₦|n)?\s*+([\d,]+(?:\.\d{1,2})?)")
    for ln in lines:
        m_vat = vat_regex.search(ln)
        if m_vat:
            vat_ngn = parse_ngn_amount(m_vat.group(1))
            vat_found = True
            break

    # 4. Extract Total (NGN)
    total_ngn = 0.0
    total_found = False
    total_regex = re.compile(
        r"(?i)(?:grand\s+total|total\s+amount|total\s+paid|total\s+charged|amount\s+paid|net\s+payable|^total)\s*+:?\s*+(?:ngn|₦|n)?\s*+([\d,]+(?:\.\d{1,2})?)"
    )
    for ln in lines:
        if re.search(r"(?i)sub[\s-]*total", ln):
            continue
        m_tot = total_regex.search(ln)
        if m_tot:
            total_ngn = parse_ngn_amount(m_tot.group(1))
            total_found = True
            break

    # 5. Extract Payment Channel
    payment_channel = "POS"
    channel_found = False
    joined_upper = raw_text.upper()
    if any(k in joined_upper for k in ("NIP TRANSFER", "CHANNEL: NIP", "PAYMENT CHANNEL: NIP", "MODE: NIP")):
        payment_channel = "NIP"
        channel_found = True
    elif any(k in joined_upper for k in ("USSD", "CHANNEL: USSD", "MODE: USSD")):
        payment_channel = "USSD"
        channel_found = True
    elif any(k in joined_upper for k in ("WEB CARD", "CHANNEL: WEB", "PAYMENT CHANNEL: WEB", "MODE: WEB")):
        payment_channel = "WEB"
        channel_found = True
    elif any(k in joined_upper for k in ("POS", "TERMINAL", "DEBIT CARD")):
        payment_channel = "POS"
        channel_found = True

    # Confidence calculation across the 5 extracted fields
    signals = [
        bool(merchant and merchant != "UNKNOWN"),
        bool(extracted_date),
        total_found and total_ngn > 0,
        vat_found,
        channel_found,
    ]
    confidence = round(sum(signals) / len(signals), 2)

    return {
        "merchant": merchant,
        "date": extracted_date,
        "total_ngn": round(total_ngn, 2),
        "vat_ngn": round(vat_ngn, 2),
        "payment_channel": payment_channel,
        "confidence": confidence,
    }


def evaluate_receipt_parser() -> dict[str, Any]:
    """Evaluate `extract_receipt_fields` on the 40-receipt Nigerian benchmark set."""
    benchmark = generate_receipt_benchmark()
    fields = ("merchant", "date", "total_ngn", "vat_ngn", "payment_channel")
    field_hits = {f: 0 for f in fields}
    full_receipt_hits = 0
    total_fields = len(benchmark) * len(fields)

    for item in benchmark:
        parsed = extract_receipt_fields(item["raw_text"])
        exp = item["expected"]
        all_match = True
        for f in fields:
            if f in ("total_ngn", "vat_ngn"):
                match = abs(float(parsed[f]) - float(exp[f])) < 1e-2
            else:
                match = str(parsed[f]).strip().upper() == str(exp[f]).strip().upper()
            if match:
                field_hits[f] += 1
            else:
                all_match = False
        if all_match:
            full_receipt_hits += 1

    total_matched_fields = sum(field_hits.values())
    per_field_acc = {f: round(field_hits[f] / len(benchmark), 4) for f in fields}

    return {
        "benchmark_receipts": len(benchmark),
        "total_evaluated_fields": total_fields,
        "receipt_field_exact_match_rate": round(total_matched_fields / total_fields, 4),
        "receipt_full_exact_match_rate": round(full_receipt_hits / len(benchmark), 4),
        "per_field_accuracy": per_field_acc,
    }
