"""Read pasted bank alert texts (SMS or email) into transactions.

Most Nigerians get a text or email for every debit and credit. Pasting a week of them is faster
than downloading a statement, and works for banks whose export is a PDF. The formats below are
the common ones (Dec 2026); anything else falls back to a generic reader that needs an amount,
a debit or credit word, and a date.

    GTBank   Acct: 0123****89 Amt: NGN5,400.00 DR Desc: POS PUR ... Avail Bal: NGN120,000.00 Date: 11-Mar-2026 16:48
    Access   Debit Amt: NGN2,000.00 Acc: 123****789 Desc: ... Time: 13/03/2026 16:09 Avail Bal: NGN...
    Zenith   Acct: 227**955 DT: 13/03/2026 16:09 NIP TRF TO ... DR Amt: 2,000.00 Bal: 50,000.00 REF: ...
    UBA      Txn: Debit Amt: NGN 2,000.00 Des: ... Date: 13-March-2026 16:09 Bal: NGN ...

Alerts are split on blank lines, or on a line that starts a new alert ("Acct", "Txn:", "Debit",
"Credit"). Nothing is sent anywhere; the text is read here and only the transactions are kept.
"""

from __future__ import annotations

import re
from typing import Any

from ml import ngdata
from ml.ingestion import infer_channel_and_merchant, valid_iso_date

MAX_ALERTS = 2000

_STARTS = re.compile(r"^\s*(acct|acc|account|txn|debit|credit|dr\b|cr\b|money (in|out)|transaction alert)", re.I)
_AMOUNT = re.compile(
    r"(?:\b(?:amt|amount|dr amt|cr amt|debit amt|credit amt)\b\s*[:=]?\s*)"
    r"((?:ngn|n|₦)?\s*[\d,]+(?:\.\d{1,2})?(?:\s*[kmb]\b)?\s*(?:dr|cr)?\b)", re.I)
_BALANCE = re.compile(r"\b(?:avail(?:able)?\s*bal(?:ance)?|bal(?:ance)?)\b\s*[:=]?\s*((?:ngn|n|₦)?\s*-?[\d,]+(?:\.\d{1,2})?)",
                      re.I)
_DATE = re.compile(r"\b(?:date|dt|time)\b\s*[:=]?\s*([0-9]{1,2}[-/ ][A-Za-z0-9]{1,9}[-/ ][0-9]{2,4})", re.I)
_ANY_DATE = re.compile(r"\b([0-9]{1,2}[-/][A-Za-z0-9]{2,9}[-/][0-9]{2,4}|\d{4}-\d{2}-\d{2})\b")
_DESC = re.compile(r"\b(?:desc|des|description|narration|remarks?|details)\b\s*[:=]\s*(.+?)"
                   r"(?=\s+\b(?:avail(?:able)?\s*bal(?:ance)?|bal|balance|date|dt|time|ref|amt|acct|acc|total)\b\s*[:=]|$)",
                   re.I | re.S)
# Labelled pieces that aren't the description, for alerts (Zenith) that write it with no label.
_LABELLED = re.compile(
    r"\b(?:acct|acc|account|dt|date|time|ref|reference|txn|(?:dr|cr|debit|credit)?\s*amt|amount|"
    r"avail(?:able)?\s*bal(?:ance)?|bal(?:ance)?|total)\b\s*[:=]\s*\S+(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?(?:\s*(?:dr|cr)\b)?",
    re.I)
_DEBIT = re.compile(r"\b(debit|dr|money out|withdrawal|txn:\s*debit)\b", re.I)
_CREDIT = re.compile(r"\b(credit|cr|money in|deposit|txn:\s*credit)\b", re.I)
_BANKS = (("gtbank", "GTBank"), ("gtco", "GTBank"), ("access", "Access Bank"), ("zenith", "Zenith Bank"),
          ("uba", "UBA"), ("first bank", "First Bank"), ("firstbank", "First Bank"), ("opay", "OPay"),
          ("moniepoint", "Moniepoint"), ("kuda", "Kuda"), ("palmpay", "PalmPay"), ("wema", "Wema/ALAT"),
          ("fidelity", "Fidelity Bank"), ("fcmb", "FCMB"), ("sterling", "Sterling Bank"), ("stanbic", "Stanbic IBTC"),
          ("union bank", "Union Bank"), ("ecobank", "Ecobank"), ("polaris", "Polaris Bank"))


def split_alerts(text: str) -> list[str]:
    """One string per alert."""
    blocks: list[list[str]] = []
    current: list[str] = []
    for line in text.replace("\r", "").split("\n"):
        if not line.strip():
            if current:
                blocks.append(current)
                current = []
            continue
        so_far = " ".join(current)
        if current and _STARTS.match(line) and _AMOUNT.search(so_far) and (_DATE.search(so_far) or _ANY_DATE.search(so_far)):
            blocks.append(current)
            current = []
        current.append(line.strip())
    if current:
        blocks.append(current)
    return [" ".join(b) for b in blocks][:MAX_ALERTS]


def _bank(alert: str, hint: str) -> str:
    if hint and hint.lower() != "auto":
        return hint
    low = alert.lower()
    for needle, name in _BANKS:
        if re.search(rf"\b{re.escape(needle)}\b", low):
            return name
    return "Unknown"


def parse_alert(alert: str, bank_hint: str = "auto") -> dict[str, Any] | None:
    """One alert as a transaction, or None when it has no amount, direction or date."""
    m = _AMOUNT.search(alert)
    if not m:
        return None
    value, side = ngdata.parse_amount(m.group(1))
    if value is None or value == 0:
        return None
    if side is None:
        # "Debit Amt", "DR Amt", "Txn: Debit": the word nearest before the amount decides.
        before = alert[: m.start(1)]
        last_dr = max((x.end() for x in _DEBIT.finditer(before)), default=-1)
        last_cr = max((x.end() for x in _CREDIT.finditer(before)), default=-1)
        if last_dr < 0 and last_cr < 0:
            whole_dr, whole_cr = bool(_DEBIT.search(alert)), bool(_CREDIT.search(alert))
            if whole_dr == whole_cr:
                return None
            side = "dr" if whole_dr else "cr"
        else:
            side = "dr" if last_dr > last_cr else "cr"
    d = _DATE.search(alert) or _ANY_DATE.search(alert)
    when = ngdata.parse_date(d.group(1)) if d else None
    if when is None or not valid_iso_date(when.isoformat()):
        return None
    desc = _DESC.search(alert)
    narration = " ".join((desc.group(1) if desc else "").split())[:200]
    if not narration:
        rest = _LABELLED.sub(" ", alert)
        rest = re.sub(r"\b(debit|credit|dr|cr|ngn)\b|[*:]+", " ", rest, flags=re.I)
        narration = " ".join(w for w in rest.split() if not re.fullmatch(r"[\d,./-]+", w))[:200]
    if not narration:
        narration = "BANK ALERT"
    bal = _BALANCE.search(alert[m.end():]) or _BALANCE.search(alert)
    balance = ngdata.parse_amount(bal.group(1))[0] if bal else None
    channel, merchant = infer_channel_and_merchant(narration)
    return {
        "date": when.isoformat(),
        "bank": _bank(alert, bank_hint),
        "channel": channel,
        "merchant": merchant,
        "narration": narration.upper(),
        "amount_ngn": round(abs(value), 2),
        "tx_type": "expense" if side == "dr" else "income",
        "balance": round(balance, 2) if balance is not None else None,
    }


def parse_alerts(text: str, bank_hint: str = "auto") -> tuple[list[dict[str, Any]], int]:
    """(transactions, alerts that couldn't be read)."""
    rows, unread = [], 0
    for alert in split_alerts(text):
        r = parse_alert(alert, bank_hint)
        if r is None:
            unread += 1
        else:
            rows.append(r)
    return rows, unread
