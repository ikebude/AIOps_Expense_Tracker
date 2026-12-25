"""Stage 7: hostile requests, security headers, account deletion, data download and speed."""

from __future__ import annotations

import time

from ml import api, ingestion
from ml.auth import get_control_plane

PW = "correct horse battery"
EXP = {"date": "2026-03-05", "narration": "POS PURCHASE SHOPRITE IKEJA", "amount_ngn": 2500}


def signup(c, email):
    r = c.post("/v1/auth/signup", json={"email": email, "password": PW})
    assert r.status_code == 201, r.text
    j = r.json()
    return {"Authorization": f"Bearer {j['token']}", "X-Workspace-Id": j["workspaces"][0]["id"]}, j


# ---- hostile requests --------------------------------------------------------------------------

def test_oversized_bodies_are_refused_before_parsing(make_client):
    c = make_client()
    h, _ = signup(c, "ada@example.com")
    big = {"narration": "x" * 70_000, "date": "2026-03-05", "amount_ngn": 1}
    assert c.post("/v1/expenses", json=big, headers=h).status_code == 413
    # A statement can be much larger than ordinary JSON, but not without limit.
    assert c.post("/v1/csv/import", json={"csv_text": "a,b\n" * 600_000}, headers=h).status_code == 413
    ok = c.post("/v1/csv/import", json={"csv_text": "Date,Narration,Debit\n" + "01/02/2026,POS X,100\n" * 2000},
                headers=h)
    assert ok.status_code == 200


def test_malformed_json_is_a_clean_422(make_client):
    c = make_client()
    h, _ = signup(c, "ada@example.com")
    r = c.post("/v1/expenses", content=b"{not json", headers={**h, "Content-Type": "application/json"})
    assert r.status_code == 422
    assert "Traceback" not in r.text


def test_security_headers_on_every_answer(make_client):
    c = make_client()
    for path in ("/health", "/v1/categories", "/v1/nothing-here"):
        r = c.get(path)
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["x-frame-options"] == "DENY"
        assert r.headers["referrer-policy"] == "no-referrer"
        assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert c.get("/v1/categories").headers["cache-control"] == "no-store"


def test_unexpected_errors_leak_nothing(make_client, monkeypatch):
    c = make_client()
    h, _ = signup(c, "ada@example.com")

    def boom(*a, **k):
        raise RuntimeError("secret path /srv/data/t.db and SELECT * FROM expenses")

    monkeypatch.setattr(api.store, "list_expenses", boom)
    from fastapi.testclient import TestClient

    r = TestClient(api.app, raise_server_exceptions=False).get("/v1/expenses", headers=h)
    assert r.status_code == 500
    assert "secret" not in r.text and "SELECT" not in r.text


def test_statement_parsing_stays_fast_on_nasty_input():
    # Long runs of separators and quotes are where regular expressions blow up.
    nasty = "Date,Narration,Debit\n" + ("01/02/2026," + '"' * 2000 + ",1\n") * 50 + "," * 50_000
    started = time.perf_counter()
    ingestion.parse_bank_csv_report(nasty)
    assert time.perf_counter() - started < 2.0


def test_workspace_header_cannot_reach_someone_elses_money(make_client):
    c = make_client()
    ada, _ = signup(c, "ada@example.com")
    bo, _ = signup(c, "bo@example.com")
    assert c.post("/v1/expenses", json=EXP, headers=ada).status_code == 201
    stolen = {"Authorization": bo["Authorization"], "X-Workspace-Id": ada["X-Workspace-Id"]}
    assert c.get("/v1/expenses", headers=stolen).status_code == 404
    ws = ada["X-Workspace-Id"]
    assert c.get(f"/v1/workspaces/{ws}/data", headers={"Authorization": bo["Authorization"]}).status_code == 404


# ---- your data: download and delete ------------------------------------------------------------

def test_owner_downloads_everything_in_one_file(make_client):
    c = make_client()
    h, _ = signup(c, "ada@example.com")
    assert c.post("/v1/expenses", json=EXP, headers=h).status_code == 201
    c.post("/v1/income", json={"date": "2026-03-01", "source": "Salary", "narration": "SALARY", "amount_ngn": 300000},
           headers=h)
    c.put("/v1/budgets/Groceries", json={"monthly_ngn": 50000}, headers=h)
    ws = h["X-Workspace-Id"]
    r = c.get(f"/v1/workspaces/{ws}/data", headers={"Authorization": h["Authorization"]})
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    j = r.json()
    assert len(j["expenses"]) == 1 and len(j["income"]) == 1
    assert j["members"] == [{"email": "ada@example.com", "role": "owner"}]


def test_delete_account_needs_password_and_removes_everything(make_client):
    c = make_client()
    h, _ = signup(c, "ada@example.com")
    auth = {"Authorization": h["Authorization"]}
    assert c.post("/v1/expenses", json=EXP, headers=h).status_code == 201
    assert c.post("/v1/me/delete", json={"password": "wrong-password", "confirm": "DELETE"},
                  headers=auth).status_code == 403
    assert c.post("/v1/me/delete", json={"password": PW, "confirm": "yes"}, headers=auth).status_code == 422
    r = c.post("/v1/me/delete", json={"password": PW, "confirm": "DELETE"}, headers=auth)
    assert r.status_code == 200 and r.json()["expenses_deleted"] == 1
    assert c.get("/v1/me", headers=auth).status_code == 401
    assert c.post("/v1/auth/login", json={"email": "ada@example.com", "password": PW}).status_code == 401
    assert api.store.list_expenses(h["X-Workspace-Id"], None, 10, 0)[1] == 0
    # The email address can sign up again from scratch.
    signup(c, "ada@example.com")


def test_sole_owner_of_a_shared_workspace_must_hand_it_over_first(make_client):
    c = make_client()
    ada, _ = signup(c, "ada@example.com")
    signup(c, "bo@example.com")
    auth = {"Authorization": ada["Authorization"]}
    ws = c.post("/v1/workspaces", json={"name": "Ada's Shop", "kind": "business"}, headers=auth).json()["id"]
    c.post(f"/v1/workspaces/{ws}/members", json={"email": "bo@example.com", "role": "member"}, headers=auth)
    r = c.post("/v1/me/delete", json={"password": PW, "confirm": "DELETE"}, headers=auth)
    assert r.status_code == 409 and "Ada's Shop" in r.json()["detail"]
    assert c.get("/v1/me", headers=auth).status_code == 200


def test_member_leaving_keeps_the_shared_workspace(make_client):
    c = make_client()
    ada, _ = signup(c, "ada@example.com")
    bo, _ = signup(c, "bo@example.com")
    auth = {"Authorization": ada["Authorization"]}
    ws = c.post("/v1/workspaces", json={"name": "Ada's Shop", "kind": "business"}, headers=auth).json()["id"]
    c.post(f"/v1/workspaces/{ws}/members", json={"email": "bo@example.com", "role": "member"}, headers=auth)
    shared = {"Authorization": bo["Authorization"], "X-Workspace-Id": ws}
    assert c.post("/v1/expenses", json=EXP, headers=shared).status_code == 201
    r = c.post("/v1/me/delete", json={"password": PW, "confirm": "DELETE"},
               headers={"Authorization": bo["Authorization"]})
    assert r.status_code == 200
    members = [m["email"] for m in get_control_plane().members(ws)]
    assert members == ["ada@example.com"]
    assert c.get("/v1/expenses", headers={**auth, "X-Workspace-Id": ws}).json()["total"] == 1


# ---- speed -----------------------------------------------------------------------------------

def _statement(n):
    lines = ["Date,Narration,Debit,Credit"]
    for i in range(n):
        day = 1 + i % 28
        lines.append(f"{day:02d}/03/2026,POS PURCHASE SHOP {i % 300} IKEJA REF{i},{100 + i % 9000}.00,")
    return "\n".join(lines)


def test_five_thousand_row_statement_imports_quickly(make_client):
    c = make_client()
    h, _ = signup(c, "ada@example.com")
    started = time.perf_counter()
    r = c.post("/v1/csv/import", json={"csv_text": _statement(5000), "save": True}, headers=h)
    took = time.perf_counter() - started
    assert r.status_code == 200 and r.json()["saved_count"] == 5000
    assert took < 20, f"import took {took:.1f}s"


def test_spending_statistics_are_cached_until_spending_changes(make_client, monkeypatch):
    c = make_client()
    h, _ = signup(c, "ada@example.com")
    for _ in range(3):
        assert c.post("/v1/expenses", json=EXP, headers=h).status_code == 201
    calls = []
    real = api._store_df
    monkeypatch.setattr(api, "_store_df", lambda ws: calls.append(ws) or real(ws))
    c.get("/v1/expenses", headers=h)
    c.get("/v1/expenses", headers=h)
    assert len(calls) <= 1, "a second read with no new spending reuses the numbers"
    before = len(calls)
    c.post("/v1/expenses", json={**EXP, "amount_ngn": 9999}, headers=h)
    assert len(calls) == before + 1, "new spending is counted again"
    c.get("/v1/expenses", headers=h)
    assert len(calls) == before + 1, "and then reused"
    exp = c.get("/v1/expenses", headers=h).json()["items"]
    assert all("anomaly" in e for e in exp)


def test_fresh_database_survives_many_first_requests_at_once(monkeypatch, tmp_path):
    # The browser test caught this: the first requests to a new database all tried to add
    # the same columns at once, and one failed with "duplicate column name".
    import threading

    from ml import store

    errors = []
    for attempt in range(20):
        monkeypatch.setenv("EXPENSES_DB_PATH", str(tmp_path / f"race{attempt}.db"))
        store._PREPARED.clear()
        start = threading.Barrier(8)

        def first_request():
            try:
                start.wait()
                store.available_months("ws_x")
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=first_request) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    assert errors == [], [repr(e) for e in errors]
