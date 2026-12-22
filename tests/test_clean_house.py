"""Stage 1 (clean house): the open items from the 2026-11-01 audit."""

from __future__ import annotations

import datetime as dt

from ml.config import check_settings, get_settings
from ml.exporting import rows_to_csv, safe_cell
from ml.ingestion import normalize_date_str, parse_bank_csv, parse_bank_csv_report, valid_iso_date
from ml.security import SlidingWindowRateLimiter

KEY = {"X-API-Key": "s3cret"}
HEAD = "Trans. Date,Value Date,Remarks,Debit,Credit,Balance\n"


# --- A CSV row with no date is skipped and reported, never given today's date -------------

def test_empty_date_is_not_today():
    assert normalize_date_str("") == ""
    assert normalize_date_str("   ") == ""


def test_dateless_and_bad_dates_are_skipped_with_line_numbers():
    csv_text = HEAD + (
        "02-Jan-2026,02-Jan-2026,POS SHOPRITE,5000,,1\n"   # line 2: fine
        ",,POS SPAR,2500,,1\n"                             # line 3: no date at all
        "31-Feb-2026,,POS JUMIA,900,,1\n"                  # line 4: not a real date
        "01-Jan-1980,,POS OLD,900,,1\n"                    # line 5: before 2000
    )
    rows, skipped = parse_bank_csv_report(csv_text)
    assert [r["date"] for r in rows] == ["2026-01-02"]
    assert skipped == [
        {"line": 3, "reason": "no date"},
        {"line": 4, "reason": "date not readable or out of range"},
        {"line": 5, "reason": "date not readable or out of range"},
    ]
    # Skipped entries never carry the row's narration or amount.
    assert all(set(s) == {"line", "reason"} for s in skipped)
    # The old function still returns only the good rows.
    assert parse_bank_csv(csv_text) == rows


def test_import_endpoint_reports_skipped_rows(make_client):
    c = make_client(EXPENSE_API_KEY="s3cret")
    r = c.post("/v1/csv/import", json={"csv_text": HEAD + ",,POS SPAR,2500,,1\n"}, headers=KEY)
    assert r.status_code == 200
    body = r.json()
    assert body["imported_count"] == 0
    assert body["skipped_count"] == 1
    assert body["skipped"] == [{"line": 2, "reason": "no date"}]


def test_dotless_gtbank_date_header_is_read():
    # "Trans Date" (no dot) was not a known date column, so every row silently got today's date.
    rows = parse_bank_csv("Trans Date,Value Date,Description,Debit\n01-Feb-2026,03-Feb-2026,POS SPAR,900\n")
    assert rows[0]["date"] == "2026-02-01"


def test_valid_iso_date_bounds():
    today = dt.date(2026, 12, 22)
    assert valid_iso_date("2000-01-01", today)
    assert valid_iso_date("2026-12-23", today)       # tomorrow is allowed (time zones)
    assert not valid_iso_date("2026-12-24", today)
    assert not valid_iso_date("1999-12-31", today)
    assert not valid_iso_date("0001-01-01", today)
    assert not valid_iso_date("not a date", today)


# --- Expense dates have a lower bound ----------------------------------------------------

def test_expense_date_lower_bound(make_client):
    c = make_client(EXPENSE_API_KEY="s3cret")
    old = {"date": "0001-01-01", "narration": "POS SHOPRITE", "amount_ngn": 1000}
    assert c.post("/v1/expenses", json=old, headers=KEY).status_code == 422
    ok = {**old, "date": "2026-01-05"}
    assert c.post("/v1/expenses", json=ok, headers=KEY).status_code == 201


# --- The rate limiter forgets idle visitors ------------------------------------------------

def test_rate_limiter_forgets_idle_keys(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr("ml.security.time.monotonic", lambda: clock[0])
    lim = SlidingWindowRateLimiter(max_keys=100_000, sweep_every=10)
    for i in range(500):
        lim.hit(f"default:10.0.{i // 256}.{i % 256}", limit=60)
    assert len(lim) == 500
    clock[0] += 61  # everyone has been quiet for longer than the window
    for _ in range(10):
        lim.hit("default:192.168.1.1", limit=60)
    assert len(lim) == 1


def test_rate_limiter_caps_live_keys(monkeypatch):
    clock = [0.0]

    def tick():
        clock[0] += 0.001
        return clock[0]

    monkeypatch.setattr("ml.security.time.monotonic", tick)
    lim = SlidingWindowRateLimiter(max_keys=200, sweep_every=50)
    for i in range(5_000):  # a flood of new addresses inside one window
        lim.hit(f"default:ip{i}", limit=60)
    assert len(lim) <= 200


def test_rate_limiter_still_limits(monkeypatch):
    monkeypatch.setattr("ml.security.time.monotonic", lambda: 5.0)
    lim = SlidingWindowRateLimiter()
    assert all(lim.hit("k", limit=3) is None for _ in range(3))
    assert lim.hit("k", limit=3) is not None


# --- Exports cannot carry spreadsheet formulas ---------------------------------------------

def test_safe_cell_neutralises_formulas():
    for bad in ('=HYPERLINK("http://evil","x")', "+1+1", "-2+3", "@SUM(A1)", "\tcmd", "\rcmd"):
        assert safe_cell(bad).startswith("'")
    assert safe_cell("POS SHOPRITE") == "POS SHOPRITE"
    assert safe_cell(-1500.0) == -1500.0  # numbers stay numbers
    assert safe_cell("") == ""


def test_rows_to_csv_is_formula_safe():
    out = rows_to_csv([{"narration": "=cmd|' /C calc'!A0", "amount_ngn": 500}], ["narration", "amount_ngn"])
    assert out.splitlines()[1].startswith("'=cmd")


# --- Settings are checked at startup -------------------------------------------------------

def test_check_settings_warnings(monkeypatch):
    monkeypatch.setenv("EXPENSE_API_KEY", "short")
    monkeypatch.setenv("ALLOWED_ORIGINS", "*")
    monkeypatch.setenv("DEMO_DATA", "1")
    text = " ".join(check_settings(get_settings()))
    assert "shorter than" in text and "'*'" in text and "DEMO_DATA" in text
    monkeypatch.setenv("EXPENSE_API_KEY", "x" * 40)
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://app.example.com")
    monkeypatch.delenv("DEMO_DATA")
    # A long shared key is still flagged: it opens the pre-accounts workspace.
    assert [w for w in check_settings(get_settings()) if "pre-accounts" not in w] == []
    monkeypatch.delenv("EXPENSE_API_KEY")
    assert check_settings(get_settings()) == []
