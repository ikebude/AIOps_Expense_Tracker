"""PDF, Excel and web-page statements, the balance check, and pasted bank alerts."""

from __future__ import annotations

import base64
import time

import pytest

from ml.ingestion import parse_bank_csv_report
from ml.statements import PasswordNeeded, StatementError, check_balance, decode_file, parse_alerts, split_alerts, to_csv_text
from tests import make_statements as make


def read(content: bytes, password: str = ""):
    balances: list[float | None] = []
    rows, skipped = parse_bank_csv_report(to_csv_text(content, password), balances=balances)
    return rows, skipped, check_balance(rows, balances)


def expected(repeat: int = 1):
    return [
        (f"2026-11-{day}", text, debit or credit, "expense" if debit else "income") for day, text, debit, credit in make.ROWS
    ] * repeat


def seen(rows):
    return [(r["date"], r["narration"], r["amount_ngn"], r["tx_type"]) for r in rows]


LAYOUTS = {
    "ruled": make.ruled,
    "spaced": make.spaced,
    "centred": lambda **k: make.spaced(centred=True, **k),
    "wrapped heading": lambda **k: make.spaced(wrapped_heading=True, **k),
}


@pytest.mark.parametrize("name", LAYOUTS)
@pytest.mark.parametrize("repeat", [1, 6])
def test_every_row_of_a_pdf_statement_is_read(name: str, repeat: int) -> None:
    rows, skipped, _ = read(LAYOUTS[name](repeat=repeat))
    assert seen(rows) == expected(repeat)
    assert skipped == []


@pytest.mark.parametrize("name,bank", [("ruled", "OPay"), ("spaced", "GTBank")])
def test_the_bank_and_balance_come_from_the_pdf(name: str, bank: str) -> None:
    rows, _, check = read(LAYOUTS[name]())
    assert {r["bank"] for r in rows} == {bank}
    assert check == {"checked": 8, "agree": 8, "off": []}


def test_locked_pdf_asks_for_the_password() -> None:
    locked = make.ruled(password="1234")
    with pytest.raises(PasswordNeeded, match="locked"):
        to_csv_text(locked)
    with pytest.raises(PasswordNeeded, match="didn't open"):
        to_csv_text(locked, "9999")
    rows, _, _ = read(locked, "1234")
    assert seen(rows) == expected()


@pytest.mark.parametrize("content,says", [
    (make.scan(), "scan or a photo"),
    (make.letter(), "No table of transactions"),
    (b"%PDF-1.7 not really", "couldn't be opened"),
    (b"PK\x03\x04 not really", "couldn't be opened"),
    (b"\xd0\xcf\x11\xe0" + b"0" * 50, "save it as .xlsx"),
    (b"\x89PNG" + b"0" * 50, "picture"),
])
def test_files_that_cannot_be_read_say_why(content: bytes, says: str) -> None:
    with pytest.raises(StatementError, match=says):
        to_csv_text(content)


def test_excel_statement_on_the_second_sheet() -> None:
    rows, _, check = read(make.excel())
    assert seen(rows) == expected()
    assert check["off"] == []


def test_a_web_page_called_xls() -> None:
    rows, _, check = read(make.web_page_xls())
    assert seen(rows) == expected()
    assert check["off"] == []


def test_balance_check_points_at_the_row_that_is_wrong() -> None:
    rows, _, _ = read(make.excel())
    balances: list[float | None] = []
    parse_bank_csv_report(to_csv_text(make.excel()), balances=balances)
    rows[4]["amount_ngn"] = 5000.0
    assert check_balance(rows, balances) == {"checked": 8, "agree": 7, "off": [4]}
    assert check_balance(list(reversed(rows)), list(reversed(balances)))["off"] == [4], "newest first works too"
    assert check_balance(rows, [None] * len(rows)) is None


def test_file_decoding_limits() -> None:
    assert decode_file(base64.b64encode(b"hello").decode()) == b"hello"
    for bad in ("!!!", ""):
        with pytest.raises(StatementError):
            decode_file(bad)


ALERTS = """Acct: ***4321
Amt: NGN5,000.00 DR
Desc: POS PURCHASE SHOPRITE LEKKI
Date: 14-NOV-2026 09:12
Avail Bal: NGN87,450.20

Your Acct 308XXXX369 Has Been Debited with NGN3,000.00 On 14-NOV-2026 09:53:32 By ATM WITHDRAWAL IKEJA. Bal: NGN84,450.20CR

Txn: Credit
Acct: 012****521
Amt: NGN450,000.00
Desc: NIP FROM ACME LTD SALARY
Date: 2026-11-25
Bal: 534,450.20

You have sent N2,500.00 to CHINEDU OKAFOR on 26 Nov 2026.

You have received ₦10,000 from ADA OBI

Your OTP is 445566. Do not share it."""


def test_pasted_alerts_become_expenses_and_income() -> None:
    rows, skipped = parse_alerts(ALERTS)
    assert seen(rows) == [
        ("2026-11-14", "POS PURCHASE SHOPRITE LEKKI", 5000.0, "expense"),
        ("2026-11-14", "ATM WITHDRAWAL IKEJA", 3000.0, "expense"),
        ("2026-11-25", "NIP FROM ACME LTD SALARY", 450000.0, "income"),
        ("2026-11-26", "CHINEDU OKAFOR", 2500.0, "expense"),
    ]
    assert [s["reason"] for s in skipped] == ["no date in the alert"]


@pytest.mark.parametrize("alert,text,amount,kind", [
    ("Debit Alert!\nAcct: 01**23\nAmt: N1,200.00\nDesc: Airtime Purchase MTN\nTime: 14/11/2026 08:12PM\nBal: N34,000.00",
     "Airtime Purchase MTN", 1200.0, "expense"),
    ("Credit\nAmt:NGN20,000.00\nAcc:012******34\nDesc:TRF FROM JOHN DOE\nTime:14/11/2026 10:10\nTotal Bal:NGN54,000.00",
     "TRF FROM JOHN DOE", 20000.0, "income"),
    ("You just spent NGN 4,500.00 at CHICKEN REPUBLIC IKEJA with your card on Nov 14, 2026.",
     "CHICKEN REPUBLIC IKEJA", 4500.0, "expense"),
    ("Hi Ada, NGN15,000.00 has been debited from your account to pay EKEDC PREPAID on 14 Nov 2026 10:22. "
     "Your new balance is NGN40,000.00", "EKEDC PREPAID", 15000.0, "expense"),
    ("Your account has been credited with N7,500.00 from BOLA TINU on 14/11/26", "BOLA TINU", 7500.0, "income"),
    ("Txn: Debit Ac:4XX..90X Amt:NGN 2,010.75 Des:POS/WEB PUR JUMIA Date:14-Nov-26 21:09 Bal:NGN 9,000.10",
     "POS/WEB PUR JUMIA", 2010.75, "expense"),
    ("Transfer Successful N3,000 to Kemi Ade on 14 Nov 2026", "Kemi Ade", 3000.0, "expense"),
])
def test_many_ways_banks_word_an_alert(alert: str, text: str, amount: float, kind: str) -> None:
    rows, skipped = parse_alerts(alert)
    assert seen(rows) == [("2026-11-14", text, amount, kind)] and not skipped


def test_an_alert_without_a_date_takes_the_one_you_choose() -> None:
    rows, skipped = parse_alerts("You have received ₦10,000 from ADA OBI", default_date="2026-11-27")
    assert seen(rows) == [("2026-11-27", "ADA OBI", 10000.0, "income")] and not skipped


def test_alerts_pasted_without_blank_lines_are_split() -> None:
    joined = "\n".join(line for line in ALERTS.splitlines() if line)
    assert len(split_alerts(joined)) == 5, "the code message joins the alert before it"
    rows, _ = parse_alerts(joined)
    assert [r["amount_ngn"] for r in rows] == [5000.0, 3000.0, 450000.0, 2500.0]


def test_hostile_text_does_not_hang() -> None:
    start = time.perf_counter()
    for bad in ("Acct " * 4000, "NGN" + " " * 20000, "Desc:" + "a " * 10000, "to " * 7000, "Bal " * 5000 + "N1 DR"):
        parse_alerts(bad)
    assert time.perf_counter() - start < 2.0
