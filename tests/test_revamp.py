"""Dec 2026 revamp: money in read as money in, moves between own accounts and reversals left out
of totals, 15k and 1.5m, more date forms, new categories, pasted alerts, Excel statements,
repeating charges, bank charges, budget pace, the tax year, and the account basics."""

from __future__ import annotations

import base64
import datetime as dt
import pytest

from ml import money, statements, tax
from ml.categoriser import known_merchant
from ml.ingestion import normalize_date_str, parse_bank_csv_report, parse_ngn_amount

PW = "correct horse battery"


def _signup(c, email="ada@example.com"):
    j = c.post("/v1/auth/signup", json={"email": email, "password": PW}).json()
    return {"Authorization": f"Bearer {j['token']}", "X-Workspace-Id": j["workspaces"][0]["id"]}


# ---- reading statements ---------------------------------------------------------------------

def test_one_signed_amount_column_reads_credits_as_money_in():
    text = ("Date,Description,Amount,Balance\n"
            "03/12/2026,POS PURCHASE SHOPRITE,-15000.00,85000.00\n"
            "04/12/2026,TRF FROM JOHN,50000.00,135000.00\n")
    rows, skipped = parse_bank_csv_report(text)
    assert skipped == []
    assert [(r["tx_type"], r["amount_ngn"]) for r in rows] == [("expense", 15000.0), ("income", 50000.0)]


def test_the_running_balance_corrects_a_row_the_type_column_got_wrong():
    text = ("Date,Narration,Amount,Type,Balance\n"
            "01/12/2026,OPENING TRANSFER IN,100000,CR,100000\n"
            "02/12/2026,POS SHOPRITE,5000,CR,95000\n"  # says CR, but the balance went down
            "03/12/2026,AIRTIME MTN,1000,DR,94000\n"
            "04/12/2026,SALARY,200000,CR,294000\n")
    rows, _ = parse_bank_csv_report(text)
    shop = next(r for r in rows if "SHOPRITE" in r["narration"])
    assert shop["tx_type"] == "expense" and shop["corrected_by_balance"]


@pytest.mark.parametrize("raw,want", [("15k", 15000.0), ("1.5m", 1500000.0), ("₦2,500.00", 2500.0),
                                      ("2,500.00 DR", -2500.0), ("(1,200)", -1200.0), ("N150k", 150000.0)])
def test_naira_amounts(raw, want):
    assert parse_ngn_amount(raw) == want


@pytest.mark.parametrize("raw,want", [("03-DEC-26", "2026-12-03"), ("Dec 3, 2026", "2026-12-03"),
                                      ("3rd Dec 2026", "2026-12-03"), ("03 Dec 2026, 14:22", "2026-12-03"),
                                      ("03/12/2026", "2026-12-03"), ("46359", "2026-12-03")])
def test_date_forms(raw, want):
    assert normalize_date_str(raw) == want


def test_known_merchants_beat_the_keyword_clash():
    assert known_merchant("cowrywise investment") == "Savings & Investments"
    assert known_merchant("cowry card brt bus terminal") is None  # still the Lagos bus card
    assert known_merchant("sportybet deposit") == "Betting & Gaming"
    assert known_merchant("ajo weekly") == "Contributions (Ajo, Esusu)"
    assert known_merchant("netflix.com lagos") == "Subscriptions"
    assert known_merchant("chowdeck order") == "Feeding & Groceries"
    assert known_merchant("landlord service contribution") is None


def test_categorising_a_savings_app_through_the_api(make_client):
    c = make_client()
    h = _signup(c)
    r = c.post("/v1/categorise", json={"merchant": "COWRYWISE", "narration": "NIP/COWRYWISE INVESTMENT", "channel": "NIP"},
               headers=h).json()
    assert r["category"] == "Savings & Investments"
    assert len(c.get("/v1/categories").json()["categories"]) == 14


# ---- pasted alerts --------------------------------------------------------------------------

ALERTS = """GTBank Acct: 0123****89
Amt: NGN5,400.00 DR
Desc: POS PUR SHOPRITE LEKKI
Avail Bal: NGN120,000.00
Date: 11-Dec-2026 16:48

Debit
Amt: NGN2,000.00
Acc: 123****789
Desc: NIP TRF TO JOHN OKAFOR
Time: 13/12/2026 16:09
Avail Bal: NGN118,000.00

Acct: 227**955
DT: 14/12/2026 09:10
NIP TRF FROM ADA
CR Amt: 50,000.00
Bal: 168,000.00
REF: 12345

Txn: Credit
Amt: NGN 1.5m
Des: SALARY DEC
Date: 16-Dec-2026 08:00
Bal: NGN 1,668,000.00

Your OTP is 1234. Do not share it.
"""


def test_alerts_from_four_banks_and_one_that_isnt_an_alert():
    rows, left_out = statements.parse_alerts(ALERTS)
    assert len(left_out) == 1
    assert [(r["date"], r["tx_type"], r["amount_ngn"]) for r in rows] == [
        ("2026-12-11", "expense", 5400.0), ("2026-12-13", "expense", 2000.0),
        ("2026-12-14", "income", 50000.0), ("2026-12-16", "income", 1500000.0)]
    assert rows[0]["bank"] == "GTBank" and rows[0]["narration"] == "POS PUR SHOPRITE LEKKI"
    assert rows[2]["narration"] == "NIP TRF FROM ADA"


def test_pasting_the_same_alerts_twice_saves_once(make_client):
    c = make_client()
    h = _signup(c)
    first = c.post("/v1/alerts/import", json={"text": ALERTS, "save": True}, headers=h).json()
    again = c.post("/v1/alerts/import", json={"text": ALERTS, "save": True}, headers=h).json()
    assert (first["saved_count"], first["income_saved_count"]) == (2, 2)
    assert (again["saved_count"], again["income_saved_count"]) == (0, 0)


# ---- moves and reversals --------------------------------------------------------------------

STATEMENT_GT = ("Trans. Date,Remarks,Debit,Credit,Balance\n"
                "05/12/2026,NIP TRF TO OPAY ADA OKAFOR,50000.00,,150000.00\n"
                "06/12/2026,POS PUR SHOPRITE,10000.00,,140000.00\n"
                "08/12/2026,NIP TRF TO JOHN,20000.00,,120000.00\n"
                "09/12/2026,REVERSAL NIP TRF TO JOHN,,20000.00,140000.00\n")
STATEMENT_OPAY = ("Trans. Time,Description,Debit,Credit,Balance\n"
                  "05/12/2026 10:00,TRANSFER FROM ADA OKAFOR GTBANK,,50000.00,60000.00\n")


def test_moves_between_own_accounts_and_reversals_leave_the_totals(make_client):
    c = make_client()
    h = _signup(c)
    c.post("/v1/csv/import", json={"csv_text": STATEMENT_GT, "bank_hint": "GTBank", "save": True}, headers=h)
    r = c.post("/v1/csv/import", json={"csv_text": STATEMENT_OPAY, "bank_hint": "OPay", "save": True}, headers=h).json()
    assert r["moved_pairs"] == 1
    s = c.get("/v1/summary?month=2026-12", headers=h).json()
    assert s["total_ngn"] == 10000.0 and s["income_ngn"] == 0.0  # only Shoprite counts
    assert s["left_out"] == {"moved_ngn": 50000.0, "moved_count": 1, "reversed_ngn": 20000.0, "reversed_count": 1}
    moved = next(e for e in c.get("/v1/expenses", headers=h).json()["items"] if "OPAY" in e["narration"])
    assert moved["link"] == "moved"
    assert c.post(f"/v1/links/{moved['id']}/keep", headers=h).status_code == 200
    s = c.get("/v1/summary?month=2026-12", headers=h).json()
    assert s["total_ngn"] == 60000.0 and s["income_ngn"] == 50000.0
    # Kept rows aren't paired again by the next import.
    c.post("/v1/csv/import", json={"csv_text": STATEMENT_OPAY, "bank_hint": "OPay", "save": True}, headers=h)
    assert c.get("/v1/summary?month=2026-12", headers=h).json()["total_ngn"] == 60000.0


def test_an_excel_statement_imports_like_a_csv(make_client):
    from ml.xlsx import workbook

    c = make_client()
    h = _signup(c)
    cols = ["Date", "Description", "Debit", "Credit"]
    data = workbook([dict(zip(cols, ["03/12/2026", "POS PUR SHOPRITE", "15000", ""])),
                     dict(zip(cols, ["04/12/2026", "TRF FROM JOHN", "", "50000"]))], cols)
    r = c.post("/v1/csv/import", json={"xlsx_base64": base64.b64encode(data).decode(), "save": True}, headers=h).json()
    assert (r["saved_count"], r["income_saved_count"]) == (1, 1)
    bad = c.post("/v1/csv/import", json={"xlsx_base64": base64.b64encode(b"not excel").decode()}, headers=h)
    assert bad.status_code == 422


# ---- what the money shows -------------------------------------------------------------------

def test_repeating_charges_and_a_price_rise(make_client):
    c = make_client()
    h = _signup(c)
    for m, amount in (("09", 15000), ("10", 15000), ("11", 15000), ("12", 19000)):
        c.post("/v1/expenses", json={"date": f"2026-{m}-05", "merchant": "DSTV", "narration": "DSTV PREMIUM",
                                     "channel": "WEB", "bank": "GTBank", "amount_ngn": amount}, headers=h)
    out = c.get("/v1/recurring", headers=h).json()["recurring"]
    assert out[0]["merchant"] == "DSTV" and out[0]["usual_ngn"] == 15000.0 and out[0]["price_rise_pct"] == 26.7
    assert out[0]["yearly_ngn"] == 19000 * 12  # the new price is what it costs from here on


def test_only_monthly_charges_count_as_repeating(make_client):
    c = make_client()
    h = _signup(c)

    def spend(merchant, *rows, channel="WEB"):
        for day, amount in rows:
            r = c.post("/v1/expenses", json={"date": day, "merchant": merchant, "narration": merchant, "channel": channel,
                                             "bank": "GTBank", "amount_ngn": amount}, headers=h)
            assert r.status_code < 300, r.text

    spend("NETFLIX", ("2026-08-31", 7000), ("2026-10-01", 7000), ("2026-10-30", 7000), ("2026-12-01", 7000))
    spend("GYM WITH A MISSED MONTH", ("2026-08-10", 20000), ("2026-09-10", 20000), ("2026-11-10", 20000), ("2026-12-10", 20000))
    # Same price every time, but several times a month or whenever it is needed: that is shopping.
    spend("NNPC FUEL", *[(f"2026-{m}-{d}", 20000) for m in ("10", "11", "12") for d in ("03", "12", "21")])
    spend("UBER TRIP", ("2026-07-14", 5000), ("2026-08-18", 5000), ("2026-12-20", 5000))
    # Stopped in October, so it costs nothing from here on.
    spend("OLD MAGAZINE", ("2026-08-05", 3000), ("2026-09-05", 3000), ("2026-10-05", 3000))
    spend("SMS ALERT", ("2026-10-05", 100), ("2026-11-05", 100), ("2026-12-05", 100), channel="BANK_FEE")
    data = c.get("/v1/recurring", headers=h).json()
    assert {r["merchant"] for r in data["recurring"]} == {"NETFLIX", "GYM WITH A MISSED MONTH"}
    assert data["yearly_total_ngn"] == 12 * 27000


def test_bank_charges_by_kind(make_client):
    c = make_client()
    h = _signup(c)
    for narration, amount in (("STAMP DUTY CHARGE", 50), ("STAMP DUTY CHARGE", 50), ("SMS ALERT CHARGES NOV", 104)):
        c.post("/v1/expenses", json={"date": "2026-12-01", "merchant": "BANK", "narration": narration,
                                     "channel": "BANK_FEE", "bank": "GTBank", "amount_ngn": amount}, headers=h)
    charges = c.get("/v1/summary?month=2026-12", headers=h).json()["bank_charges"]
    assert charges["total_ngn"] == 204.0
    assert charges["by_kind"]["stamp_duty"] == {"total_ngn": 100.0, "count": 2}


def test_budget_pace():
    assert money.month_passed_pct("2026-12", dt.date(2026, 12, 12)) == 38.7
    assert money.month_passed_pct("2026-11", dt.date(2026, 12, 12)) == 100.0


def test_tax_bands_and_rent_relief():
    assert tax.tax_on(800_000) == 0
    assert tax.tax_on(3_000_000) == 330_000
    assert tax.tax_on(22_600_000) == 4_176_000
    e = tax.estimate(5_000_000, rent_paid=3_000_000)
    assert e["rent_relief_ngn"] == 500_000 and e["chargeable_ngn"] == 4_500_000 and e["tax_ngn"] == 600_000


def test_tax_year_summary(make_client):
    c = make_client()
    h = _signup(c)
    c.post("/v1/income", json={"date": "2026-03-01", "source": "Salary", "narration": "SALARY MAR",
                               "bank": "GTBank", "amount_ngn": 5_000_000}, headers=h)
    c.post("/v1/expenses", json={"date": "2026-02-01", "merchant": "LANDLORD", "narration": "RENT 2026",
                                 "channel": "NIP", "bank": "GTBank", "amount_ngn": 3_000_000,
                                 "category": "Rent & Housing"}, headers=h)
    y = c.get("/v1/tax-year?year=2026", headers=h).json()
    assert y["income_ngn"] == 5_000_000 and y["rent_paid_ngn"] == 3_000_000
    assert y["estimate"]["tax_ngn"] == 600_000 and y["return_due"] == "2027-03-31"
    assert y["income_by_source"][0]["source"] == "Salary"


# ---- account basics -------------------------------------------------------------------------

def test_sessions_audit_csv_legal_pages_and_request_ids(make_client):
    c = make_client(EXPENSE_LEGAL_NAME="Example Ventures")
    h = _signup(c)
    r = c.get("/health")
    assert len(r.headers["X-Request-Id"]) == 16
    assert len(c.get("/v1/me/sessions", headers=h).json()["sessions"]) == 1
    csv_text = c.get(f"/v1/workspaces/{h['X-Workspace-Id']}/audit.csv", headers=h).text
    assert csv_text.startswith("time_utc,") and "workspace.create" in csv_text and "testclient" in csv_text
    assert "Example Ventures" in c.get("/legal/privacy").text
    assert c.get("/.well-known/security.txt").text.startswith("Contact: mailto:")
    weak = c.post("/v1/auth/signup", json={"email": "bola@example.com", "password": "password123"})
    assert weak.status_code == 422


def test_the_jobs_loop_runs_each_daily_job_once(make_client, tmp_path, monkeypatch):
    from datetime import datetime

    from ml import jobs

    make_client(EXPENSE_BACKUP_DIR=str(tmp_path / "backups"))
    assert jobs.due(datetime(2027, 1, 1, 1, 0, tzinfo=jobs.LAGOS), {}) == []
    assert jobs.due(datetime(2027, 1, 1, 7, 30, tzinfo=jobs.LAGOS), {}) == ["backup", "monthly"]
    ran = jobs.run_once(datetime(2027, 1, 5, 3, 0, tzinfo=jobs.LAGOS))
    assert "backup" in ran and list((tmp_path / "backups").glob("*.tar.gz"))
    assert "backup" not in jobs.run_once(datetime(2027, 1, 5, 4, 0, tzinfo=jobs.LAGOS))

