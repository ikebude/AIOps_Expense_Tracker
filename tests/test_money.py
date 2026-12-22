"""Stage 5: income, budgets and alerts, monthly summary, tags, export."""

from __future__ import annotations

import io
import zipfile

from ml import money
from ml.auth import get_control_plane

PW = "correct horse battery"


def signup(c, email="ada@example.com"):
    j = c.post("/v1/auth/signup", json={"email": email, "password": PW}).json()
    return {"Authorization": f"Bearer {j['token']}", "X-Workspace-Id": j["workspaces"][0]["id"]}


def spend(c, h, amount, category="Feeding & Groceries", date="2026-03-05", **kw):
    body = {"date": date, "narration": "POS SPAR LEKKI", "amount_ngn": amount, "category": category, **kw}
    r = c.post("/v1/expenses", json=body, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def outbox():
    with get_control_plane()._conn() as conn:
        return [dict(r) for r in conn.execute("SELECT to_email, subject, body FROM outbox ORDER BY id")]


def test_income_and_net_in_summary(make_client):
    c = make_client()
    h = signup(c)
    r = c.post("/v1/income", json={"date": "2026-03-01", "source": "ACME LTD", "narration": "March salary",
                                    "amount_ngn": 400000}, headers=h)
    assert r.status_code == 201 and r.json()["id"].startswith("INC-")
    spend(c, h, 150000)
    s = c.get("/v1/summary?month=2026-03", headers=h).json()
    assert (s["income_ngn"], s["total_ngn"], s["net_ngn"]) == (400000.0, 150000.0, 250000.0)
    assert c.get("/v1/income?month=2026-03", headers=h).json()["total"] == 1
    assert c.post("/v1/income", json={"date": "2026-03-01", "narration": "x", "amount_ngn": 1.234},
                  headers=h).status_code == 422
    assert c.post("/v1/income", json={"date": "1999-01-01", "narration": "x", "amount_ngn": 1},
                  headers=h).status_code == 422


def test_income_stays_in_its_workspace(make_client):
    c = make_client()
    ada, bo = signup(c), signup(c, "bo@example.com")
    inc = c.post("/v1/income", json={"date": "2026-03-01", "narration": "Gift", "amount_ngn": 5000}, headers=ada).json()
    assert c.get("/v1/income", headers=bo).json()["total"] == 0
    assert c.delete(f"/v1/income/{inc['id']}", headers=bo).status_code == 404
    assert c.delete(f"/v1/income/{inc['id']}", headers=ada).status_code == 204


def test_budget_status_and_one_alert_per_level(make_client):
    c = make_client()
    h = signup(c)
    assert c.put("/v1/budgets/Feeding & Groceries", json={"monthly_ngn": 100000}, headers=h).status_code == 200
    assert c.put("/v1/budgets/Not A Category", json={"monthly_ngn": 1}, headers=h).status_code == 404
    assert spend(c, h, 50000)["budget_alert"] is None
    first = spend(c, h, 35000)["budget_alert"]
    assert first["level"] == 80
    assert spend(c, h, 1000)["budget_alert"]["level"] == 80  # still shown, not emailed again
    assert spend(c, h, 20000)["budget_alert"]["level"] == 100
    subjects = [e["subject"] for e in outbox() if "budget" in e["subject"]]
    assert len(subjects) == 2 and "80%" in subjects[0] and "over" in subjects[1]
    b = c.get("/v1/budgets?month=2026-03", headers=h).json()["budgets"][0]
    assert (b["spent_ngn"], b["status"], b["left_ngn"]) == (106000.0, "over", -6000.0)
    # A new month starts fresh.
    assert spend(c, h, 85000, date="2026-04-02")["budget_alert"]["level"] == 80


def test_summary_emails_can_be_turned_off(make_client):
    c = make_client()
    h = signup(c)
    auth = {"Authorization": h["Authorization"]}
    assert c.get("/v1/me", headers=auth).json()["user"]["summary_emails"] is True
    c.post("/v1/me/summary-emails", json={"on": False}, headers=auth)
    c.put("/v1/budgets/Healthcare", json={"monthly_ngn": 100}, headers=h)
    spend(c, h, 500, category="Healthcare")
    assert not [e for e in outbox() if "budget" in e["subject"]]


def test_monthly_summary_and_email(make_client):
    c = make_client()
    h = signup(c)
    c.post("/v1/income", json={"date": "2026-03-01", "narration": "Salary", "amount_ngn": 300000}, headers=h)
    spend(c, h, 120000, tag="Lekki office")
    spend(c, h, 30000, category="Transport & Fuel")
    s = c.get("/v1/summary/monthly?month=2026-03", headers=h).json()
    assert (s["spent_ngn"], s["income_ngn"], s["net_ngn"]) == (150000.0, 300000.0, 150000.0)
    assert s["tags"] == [{"tag": "Lekki office", "total_ngn": 120000.0, "count": 1}]
    assert "Left over: ₦150,000.00" in s["email_text"]
    assert money.send_monthly("2026-03") == 1
    mail = [e for e in outbox() if "money summary" in e["subject"]]
    assert mail and "Spent: ₦150,000.00" in mail[0]["body"] and mail[0]["to_email"] == "ada@example.com"


def test_tags_filter_the_list(make_client):
    c = make_client()
    h = signup(c)
    spend(c, h, 100, tag="  Lekki   office ")
    spend(c, h, 200)
    tagged = c.get("/v1/expenses?tag=Lekki office", headers=h).json()
    assert tagged["total"] == 1 and tagged["items"][0]["tag"] == "Lekki office"


def test_delete_expense(make_client):
    c = make_client()
    ada, bo = signup(c), signup(c, "bo@example.com")
    e = spend(c, ada, 100)
    assert c.delete(f"/v1/expenses/{e['id']}", headers=bo).status_code == 404
    assert c.delete(f"/v1/expenses/{e['id']}", headers=ada).status_code == 204
    assert c.get("/v1/expenses", headers=ada).json()["total"] == 0


def test_export_csv_and_excel_are_formula_safe(make_client):
    c = make_client()
    h = signup(c)
    spend(c, h, 100, narration='=HYPERLINK("http://evil.example","x")')
    csv_text = c.get("/v1/export?format=csv&month=2026-03", headers=h).text
    assert "'=HYPERLINK" in csv_text and "\n=HYPERLINK" not in csv_text
    r = c.get("/v1/export?format=xlsx", headers=h)
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        sheet = z.read("xl/worksheets/sheet1.xml").decode()
    assert 't="inlineStr"' in sheet and "<f>" not in sheet and "HYPERLINK" in sheet
    assert c.get("/v1/export?format=pdf", headers=h).status_code == 422
    assert c.get("/v1/export").status_code == 401


def test_import_saves_income_too(make_client):
    from pathlib import Path

    c = make_client()
    h = signup(c)
    text = (Path(__file__).parent / "fixtures" / "banks" / "uba.csv").read_text(encoding="utf-8")
    j = c.post("/v1/csv/import", json={"csv_text": text, "save": True}, headers=h).json()
    assert (j["saved_count"], j["income_saved_count"]) == (1, 1)
    j = c.post("/v1/csv/import", json={"csv_text": text, "save": True}, headers=h).json()
    assert (j["income_saved_count"], j["income_duplicate_count"]) == (0, 1)
    assert c.get("/v1/income", headers=h).json()["total"] == 1


def test_closing_removes_income_and_budgets(make_client):
    from ml import store

    c = make_client()
    h = signup(c)
    auth = {"Authorization": h["Authorization"]}
    ws = c.post("/v1/workspaces", json={"name": "Shop", "kind": "business"}, headers=auth).json()["id"]
    hw = {**auth, "X-Workspace-Id": ws}
    c.post("/v1/income", json={"date": "2026-03-01", "narration": "Sale", "amount_ngn": 900}, headers=hw)
    c.put("/v1/budgets/Healthcare", json={"monthly_ngn": 100}, headers=hw)
    c.post(f"/v1/workspaces/{ws}/close", json={"confirm_name": "Shop"}, headers=auth)
    assert store.list_income(ws, None, 10, 0)[1] == 0 and store.budgets(ws) == {}


def test_browsers_may_send_every_method_the_web_app_uses(make_client):
    # The budgets screen uses PUT; a missing method in the CORS list blocks it only in browsers.
    c = make_client()
    for method in ("PUT", "PATCH", "DELETE"):
        r = c.options("/v1/budgets/Healthcare", headers={
            "Origin": "http://localhost:5173", "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": "authorization,content-type,x-workspace-id"})
        assert r.status_code == 200, method
