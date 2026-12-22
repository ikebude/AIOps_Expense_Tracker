"""Stage 3: more bank layouts, unfamiliar layouts by column mapping, saving with no duplicates."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest

from ml.ingestion import fingerprint_rows, parse_bank_csv_report

FIX = Path(__file__).parent / "fixtures" / "banks"
PW = "correct horse battery"

# file, bank detected, expense rows, income rows, (first row date, amount)
CASES = [
    ("gtbank.csv", "GTBank", 2, 1, ("2025-10-14", 24500.0)),
    ("access.csv", "Access Bank", 2, 0, ("2025-11-04", 38000.0)),
    ("opay.csv", "OPay", 1, 1, ("2025-11-19", 15000.0)),
    ("kuda.csv", "Kuda", 2, 0, ("2025-12-02", 55000.0)),
    ("zenith.csv", "Zenith Bank", 2, 0, ("2026-01-05", 18750.0)),
    ("uba.csv", "UBA", 1, 1, ("2026-01-07", 20000.0)),
    ("firstbank.csv", "First Bank", 1, 0, ("2026-01-09", 250000.0)),
    ("moniepoint.csv", "Moniepoint", 1, 1, ("2026-01-10", 3500.0)),
    ("palmpay.csv", "PalmPay", 1, 1, ("2026-01-12", 5000.0)),
    ("alat.csv", "Wema/ALAT", 1, 1, ("2026-01-14", 2150.0)),
]


@pytest.mark.parametrize("name,bank,n_exp,n_inc,first", CASES)
def test_bank_layouts(name, bank, n_exp, n_inc, first):
    rows, skipped = parse_bank_csv_report((FIX / name).read_text(encoding="utf-8"))
    assert skipped == []
    assert {r["bank"] for r in rows} == {bank}
    assert sum(r["tx_type"] == "expense" for r in rows) == n_exp
    assert sum(r["tx_type"] == "income" for r in rows) == n_inc
    assert (rows[0]["date"], rows[0]["amount_ngn"]) == first
    assert all(r["narration"] and r["amount_ngn"] > 0 for r in rows)


def test_preamble_lines_shift_skipped_line_numbers():
    text = "My Bank\nAccount,1\nDate,Description,Debit\n,POS SPAR,900\n"
    _, skipped = parse_bank_csv_report(text)
    assert skipped == [{"line": 4, "reason": "no date"}]


def test_unknown_bank_is_not_labelled_as_another_bank():
    rows, _ = parse_bank_csv_report("Date,Description,Debit\n2026-01-02,POS SPAR,900\n")
    assert rows[0]["bank"] == "Unknown"


def test_column_mapping_for_an_unfamiliar_layout():
    text = "Txn Dt,Memo,Out,In\n03/02/2026,BOLT RIDE IKEJA,1200,\n04/02/2026,REFUND,,300\n"
    rows, _ = parse_bank_csv_report(text)
    assert rows == []  # nothing recognisable without a mapping
    rows, _ = parse_bank_csv_report(text, mapping={"date": "Txn Dt", "narration": "Memo", "debit": "Out",
                                                   "credit": "In"})
    assert [(r["date"], r["amount_ngn"], r["tx_type"]) for r in rows] == [
        ("2026-02-03", 1200.0, "expense"), ("2026-02-04", 300.0, "income"),
    ]


def test_fingerprints_keep_real_repeats_and_are_stable():
    row = {"date": "2026-01-10", "amount_ngn": 500.0, "narration": "POS MAMA PUT", "tx_type": "expense"}
    fps = fingerprint_rows([row, dict(row), {**row, "narration": "pos  mama put"}])
    assert len(set(fps)) == 3  # the same buy twice in one file is two buys; spacing/case don't matter
    assert fingerprint_rows([row, dict(row)]) == fps[:2]


# ---- through the API --------------------------------------------------------------------------

def _signup(c):
    j = c.post("/v1/auth/signup", json={"email": "ada@example.com", "password": PW}).json()
    return {"Authorization": f"Bearer {j['token']}", "X-Workspace-Id": j["workspaces"][0]["id"]}


def test_import_and_save_twice_saves_once(make_client):
    c = make_client()
    h = _signup(c)
    body = {"csv_text": (FIX / "gtbank.csv").read_text(encoding="utf-8"), "save": True}
    first = c.post("/v1/csv/import", json=body, headers=h).json()
    assert (first["saved_count"], first["duplicate_count"], first["income_rows_not_saved"]) == (2, 0, 1)
    again = c.post("/v1/csv/import", json=body, headers=h).json()
    assert (again["saved_count"], again["duplicate_count"]) == (0, 2)
    listed = c.get("/v1/expenses", headers=h).json()
    assert listed["total"] == 2 and "fingerprint" not in listed["items"][0]
    # Preview without save stores nothing.
    preview = c.post("/v1/csv/import", json={"csv_text": (FIX / "zenith.csv").read_text()}, headers=h).json()
    assert "saved_count" not in preview and c.get("/v1/expenses", headers=h).json()["total"] == 2


def test_same_statement_in_another_workspace_is_saved_there(make_client):
    c = make_client()
    h = _signup(c)
    auth = {"Authorization": h["Authorization"]}
    other = c.post("/v1/workspaces", json={"name": "Shop", "kind": "business"}, headers=auth).json()["id"]
    body = {"csv_text": (FIX / "kuda.csv").read_text(encoding="utf-8"), "save": True}
    assert c.post("/v1/csv/import", json=body, headers=h).json()["saved_count"] == 2
    assert c.post("/v1/csv/import", json=body, headers={**auth, "X-Workspace-Id": other}).json()["saved_count"] == 2


def test_mapping_is_validated(make_client):
    c = make_client()
    h = _signup(c)
    r = c.post("/v1/csv/import", json={"csv_text": "a,b\n1,2", "mapping": {"password": "x"}}, headers=h)
    assert r.status_code == 422


# ---- receipt photos ---------------------------------------------------------------------------

PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64).decode()


def test_receipt_photo_is_off_by_default(make_client):
    c = make_client()
    h = _signup(c)
    assert c.post("/v1/receipt/photo", json={"image_base64": PNG}, headers=h).status_code == 503


def test_receipt_photo_needs_sign_in(make_client):
    c = make_client(RECEIPT_OCR="1")
    assert c.post("/v1/receipt/photo", json={"image_base64": PNG}).status_code == 401


def test_receipt_photo_checks_the_file(make_client):
    c = make_client(RECEIPT_OCR="1")
    h = _signup(c)
    gif = base64.b64encode(b"GIF89a" + b"\x00" * 64).decode()
    assert c.post("/v1/receipt/photo", json={"image_base64": gif}, headers=h).status_code == 415
    assert c.post("/v1/receipt/photo", json={"image_base64": "not base64 at all!!"}, headers=h).status_code == 422


def test_receipt_photo_reads_text(make_client, monkeypatch):
    monkeypatch.setattr("ml.ocr._ocr", lambda raw: "MERCHANT: NNPC FILLING STATION\nDATE: 2026-02-10\nTOTAL: NGN 12,000.00")
    c = make_client(RECEIPT_OCR="1")
    h = _signup(c)
    r = c.post("/v1/receipt/photo", json={"image_base64": "data:image/png;base64," + PNG}, headers=h)
    assert r.status_code == 200
    j = r.json()
    assert j["total_ngn"] == 12000.0 and j["date"] == "2026-02-10" and "suggested_category" in j
