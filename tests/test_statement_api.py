"""The statement, alert and feedback endpoints, and what the forecast now learns from."""

from __future__ import annotations

import base64
import datetime as dt
import re
import time
from pathlib import Path

from ml import api
from tests import make_statements as make

PW = "correct horse battery"


def signup(c, email="ada@example.com"):
    j = c.post("/v1/auth/signup", json={"email": email, "password": PW}).json()
    return {"Authorization": f"Bearer {j['token']}", "X-Workspace-Id": j["workspaces"][0]["id"]}


def send(c, h, content: bytes, **kw):
    return c.post("/v1/statement/import", headers=h, json={"file_base64": base64.b64encode(content).decode(), **kw})


def test_pdf_statement_previews_then_saves_once(make_client):
    c = make_client()
    h = signup(c)
    preview = send(c, h, make.ruled()).json()
    assert preview["imported_count"] == 9 and "saved_count" not in preview
    assert preview["balance_check"] == {"checked": 8, "agree": 8, "off": []}
    assert c.get("/v1/expenses", headers=h).json()["total"] == 0, "a preview saves nothing"
    saved = send(c, h, make.ruled(), save=True).json()
    assert (saved["saved_count"], saved["income_saved_count"]) == (7, 2), "two equal trips on one day are both real"
    again = send(c, h, make.ruled(), save=True).json()
    assert (again["saved_count"], again["duplicate_count"], again["similar_count"]) == (0, 7, 0)


def test_locked_pdf_and_bad_files_explain_themselves(make_client):
    c = make_client()
    h = signup(c)
    locked = make.ruled(password="1234")
    assert send(c, h, locked).status_code == 423
    assert send(c, h, locked, password="1234").json()["imported_count"] == 9
    scan = send(c, h, make.scan())
    assert scan.status_code == 422 and "scan or a photo" in scan.json()["detail"]
    assert send(c, h, b"x", mapping={"nope": "a"}).status_code == 422


def test_viewers_and_strangers_cannot_import(make_client):
    c = make_client()
    signup(c)
    assert send(c, {}, make.ruled()).status_code in (401, 403)
    assert c.post("/v1/alerts/import", json={"text": "Amt: N500 DR"}).status_code in (401, 403)


def test_an_alert_then_its_statement_count_once(make_client):
    c = make_client()
    h = signup(c)
    alerts = {"text": "Acct: **1\nAmt: NGN3,200.00 DR\nDesc: BOLT\nDate: 03-Nov-2026\nBal: N9,000.00", "save": True}
    first = c.post("/v1/alerts/import", json=alerts, headers=h).json()
    assert (first["saved_count"], first["similar_count"]) == (1, 0)
    # The statement has two equal BOLT trips that day. One is the alert; the other is a second real trip.
    j = send(c, h, make.excel(), save=True, skip_similar=True).json()
    assert (j["similar_count"], j["saved_count"]) == (1, 6)
    day = [e for e in c.get("/v1/expenses", headers=h).json()["items"] if e["date"] == "2026-11-03"]
    assert len(day) == 2


def test_alert_without_a_date_is_reported_not_guessed(make_client):
    c = make_client()
    h = signup(c)
    body = {"text": "You have sent N2,500.00 to CHINEDU OKAFOR"}
    j = c.post("/v1/alerts/import", json=body, headers=h).json()
    assert j["imported_count"] == 0 and j["skipped"] == [{"line": 1, "reason": "no date in the alert"}]
    j = c.post("/v1/alerts/import", json={**body, "default_date": "2026-11-20"}, headers=h).json()
    assert j["transactions"][0]["date"] == "2026-11-20"
    assert c.post("/v1/alerts/import", json={**body, "default_date": "2026-13-40"}, headers=h).status_code == 422


def test_forecast_leaves_out_the_unfinished_month_and_shows_real_totals(make_client):
    c = make_client()
    h = signup(c)
    first = dt.date.today().replace(day=1)
    months = [first]
    for _ in range(4):
        months.append((months[-1] - dt.timedelta(days=1)).replace(day=1))
    for i, m in enumerate(reversed(months)):
        for amount in (10000, 12000, 11000, 90000 if i == 2 else 10500):
            body = {"date": m.isoformat(), "narration": "POS SPAR", "amount_ngn": amount, "category": "Feeding & Groceries"}
            assert c.post("/v1/expenses", json=body, headers=h).status_code == 201
    j = c.get("/v1/forecast", headers=h).json()
    now = first.strftime("%Y-%m")
    assert now not in j["actual_monthly_total_ngn"] and j["this_month"] == now
    assert next(iter(j["forecast_monthly_total_ngn"])) == now
    assert j["this_month_so_far_ngn"] == 43500
    spike = sorted(j["actual_monthly_total_ngn"])[2]
    shown = c.get("/v1/summary", params={"month": spike}, headers=h).json()["total_ngn"]
    assert j["actual_monthly_total_ngn"][spike] == shown == 123000, "the chart and the summary agree"


def test_feedback_reaches_the_admin_and_goes_with_the_account(make_client):
    c = make_client(EXPENSE_ADMIN_EMAILS="boss@example.com")
    boss, ada = signup(c, "boss@example.com"), signup(c)
    note = {"kind": "broken", "message": "  My UBA PDF failed ", "page": "import"}
    assert c.post("/v1/feedback", json=note, headers=ada).status_code == 201
    assert c.post("/v1/feedback", json={**note, "message": "  "}, headers=ada).status_code == 422
    assert c.post("/v1/feedback", json=note).status_code == 401
    assert c.get("/v1/admin/feedback", headers=ada).status_code == 403
    items = c.get("/v1/admin/feedback", headers=boss).json()["feedback"]
    assert [(i["email"], i["message"], i["page"]) for i in items] == [("ada@example.com", "My UBA PDF failed", "import")]
    fid = items[0]["id"]
    assert c.post(f"/v1/admin/feedback/{fid}", json={"done": True}, headers=boss).status_code == 200
    assert c.get("/v1/admin/feedback", headers=boss).json()["feedback"][0]["done_at"]
    assert c.post("/v1/admin/feedback/999", json={"done": True}, headers=boss).status_code == 404
    assert c.post("/v1/me/delete", json={"password": PW, "confirm": "DELETE"}, headers=ada).status_code == 200
    assert c.get("/v1/admin/feedback", headers=boss).json()["feedback"] == []


def test_the_web_server_lets_through_everything_the_api_accepts():
    """A file grows by a third on its way up, so a 6 MB statement is an 8 MB request."""
    caddy = (Path(__file__).resolve().parent.parent / "deploy" / "Caddyfile").read_text(encoding="utf-8")
    allowed = int(re.search(r"max_size (\d+)MB", caddy).group(1)) * 1_000_000
    biggest = max(m.kwargs["limits"][p] for m in api.app.user_middleware if "limits" in m.kwargs for p in m.kwargs["limits"])
    assert allowed > biggest


def test_big_uploads_are_refused_before_they_are_read(make_client):
    c = make_client()
    h = signup(c)
    assert send(c, h, b"0" * 6_100_000).status_code in (413, 422)


def test_leaving_removes_the_address_everywhere_and_old_activity_goes(make_client) -> None:
    from ml.auth import get_control_plane

    c = make_client()
    signed = c.post("/v1/auth/signup", json={"email": "leaving@example.com", "password": "correct horse battery"}).json()
    h = {"Authorization": f"Bearer {signed['token']}"}
    control = get_control_plane()
    with control._conn() as conn:
        conn.execute("INSERT INTO audit_log (at, action, detail) VALUES (?, 'member.invite', 'leaving@example.com as viewer')",
                     (time.time(),))
        conn.execute("INSERT INTO audit_log (at, action) VALUES (1, 'user.login')")
    assert control.forget_old_activity() == 1
    gone = c.post("/v1/me/delete", json={"password": "correct horse battery", "confirm": "DELETE"}, headers=h)
    assert gone.status_code == 200
    with control._conn() as conn:
        kept = [r["detail"] for r in conn.execute("SELECT detail FROM audit_log WHERE action = 'member.invite'")]
        assert kept == ["a deleted account as viewer"]
        assert conn.execute("SELECT COUNT(*) FROM outbox WHERE to_email = 'leaving@example.com'").fetchone()[0] == 0
