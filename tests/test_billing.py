"""Stage 8: plans, expenses counted each month, limits and Paystack payments (Paystack itself is faked)."""

from __future__ import annotations

import hashlib
import hmac
import json
import time

import pytest

from ml import billing
from ml.auth import get_control_plane

PW = "correct horse battery"
SECRET = "sk_test_" + "a" * 40
EXP = {"date": "2026-03-05", "narration": "POS PURCHASE SHOPRITE IKEJA", "amount_ngn": 2500}


@pytest.fixture
def client(make_client, monkeypatch):
    for name in ("EXPENSE_PAYSTACK_SECRET_KEY", "EXPENSE_BILLING_ENFORCE"):
        monkeypatch.delenv(name, raising=False)
    return make_client(EXPENSE_ADMIN_EMAILS="admin@example.com", RATE_LIMIT_PER_MINUTE=1000)


@pytest.fixture
def small_plans(monkeypatch):
    monkeypatch.setenv("EXPENSE_BILLING_ENFORCE", "1")
    tiny = {
        "free": billing.Plan("free", "Free", 0, 2, 2, "any"),
        "plus": billing.Plan("plus", "Personal Plus", 1500, 5, 2, "personal"),
        "business": billing.Plan("business", "Business", 7500, 50, 15, "business"),
    }
    monkeypatch.setattr(billing, "plans", lambda: tiny)


def signup(c, email, verified=True):
    r = c.post("/v1/auth/signup", json={"email": email, "password": PW})
    assert r.status_code == 201, r.text
    if verified:
        with get_control_plane()._conn() as conn:
            conn.execute("UPDATE users SET email_verified = 1 WHERE email = ?", (email,))
    j = r.json()
    return {"Authorization": f"Bearer {j['token']}"}, j["workspaces"][0]["id"]


def signed(event):
    raw = json.dumps(event).encode()
    sig = hmac.new(SECRET.encode(), raw, hashlib.sha512).hexdigest()
    return raw, {"x-paystack-signature": sig, "Content-Type": "application/json"}


def charge(reference, amount, status="success", currency="NGN"):
    return {"event": "charge.success",
            "data": {"reference": reference, "amount": amount, "currency": currency, "status": status}}


def start_checkout(c, monkeypatch, auth, ws, plan="plus"):
    monkeypatch.setenv("EXPENSE_PAYSTACK_SECRET_KEY", SECRET)
    calls = []

    def fake(method, path, body=None):
        calls.append((method, path, body))
        return {"authorization_url": "https://checkout.paystack.com/abc123", "reference": body["reference"]}

    monkeypatch.setattr(billing, "_paystack", fake)
    r = c.post(f"/v1/workspaces/{ws}/billing/checkout", json={"plan": plan}, headers=auth)
    assert r.status_code == 200, r.text
    _, _, body = calls[0]
    assert body["currency"] == "NGN" and body["amount"] == billing.plans()[plan].price_ngn * 100
    assert body["callback_url"].endswith("/") and "#" not in body["callback_url"]
    return r.json()["reference"]


# ---- plans and usage --------------------------------------------------------------------------

def test_new_workspaces_start_free_and_expenses_are_counted(client):
    auth, ws = signup(client, "ada@example.com")
    h = {**auth, "X-Workspace-Id": ws}
    for _ in range(3):
        assert client.post("/v1/expenses", json=EXP, headers=h).status_code == 201
    s = client.get(f"/v1/workspaces/{ws}/billing", headers=auth).json()
    assert s["plan"]["code"] == "free" and s["usage"]["expenses"] == 3
    assert s["enforced"] is False and s["payments_enabled"] is False
    assert [p["code"] for p in s["plans"]] == ["free", "plus"]  # a personal workspace sees personal plans


def test_monthly_allowance_is_enforced_only_when_switched_on(client, small_plans):
    auth, ws = signup(client, "ada@example.com")
    h = {**auth, "X-Workspace-Id": ws}
    assert client.post("/v1/expenses", json=EXP, headers=h).status_code == 201
    assert client.post("/v1/expenses", json=EXP, headers=h).status_code == 201
    r = client.post("/v1/expenses", json=EXP, headers=h)
    assert r.status_code == 402 and "Billing page" in r.json()["detail"]


def test_imports_count_only_new_rows(client, small_plans, monkeypatch):
    monkeypatch.setattr(billing, "plans", lambda: {
        "free": billing.Plan("free", "Free", 0, 4, 2, "any"),
        "plus": billing.Plan("plus", "Personal Plus", 1500, 50, 2, "personal"),
        "business": billing.Plan("business", "Business", 7500, 50, 15, "business"),
    })
    auth, ws = signup(client, "ada@example.com")
    h = {**auth, "X-Workspace-Id": ws}
    csv = "Date,Narration,Debit\n01/02/2026,POS A,100\n02/02/2026,POS B,200\n03/02/2026,POS C,300\n"
    first = client.post("/v1/csv/import", json={"csv_text": csv, "save": True}, headers=h)
    assert first.status_code == 200 and first.json()["saved_count"] == 3
    # The same file again adds nothing, so it isn't refused.
    again = client.post("/v1/csv/import", json={"csv_text": csv, "save": True}, headers=h)
    assert again.status_code == 200 and again.json()["saved_count"] == 0
    more = csv + "04/02/2026,POS D,400\n05/02/2026,POS E,500\n"
    r = client.post("/v1/csv/import", json={"csv_text": more, "save": True}, headers=h)
    assert r.status_code == 402 and "1 are left" in r.json()["detail"]
    assert client.get(f"/v1/workspaces/{ws}/billing", headers=auth).json()["usage"]["expenses"] == 3


def test_people_limit_counts_invitations(client, small_plans):
    auth, _ = signup(client, "ada@example.com")
    ws = client.post("/v1/workspaces", json={"name": "Shop", "kind": "business"}, headers=auth).json()["id"]
    r = client.post(f"/v1/workspaces/{ws}/members", json={"email": "new@example.com", "role": "member"}, headers=auth)
    assert r.status_code == 201
    r = client.post(f"/v1/workspaces/{ws}/members", json={"email": "two@example.com", "role": "member"}, headers=auth)
    assert r.status_code == 402


# ---- paying -------------------------------------------------------------------------------------

def test_checkout_needs_payments_set_up_a_confirmed_email_and_a_paid_plan(client, monkeypatch):
    auth, ws = signup(client, "ada@example.com", verified=False)
    url = f"/v1/workspaces/{ws}/billing/checkout"
    assert client.post(url, json={"plan": "plus"}, headers=auth).status_code == 503
    monkeypatch.setenv("EXPENSE_PAYSTACK_SECRET_KEY", SECRET)
    assert client.post(url, json={"plan": "plus"}, headers=auth).status_code == 403
    assert client.post(url, json={"plan": "free"}, headers=auth).status_code == 422
    with get_control_plane()._conn() as conn:
        conn.execute("UPDATE users SET email_verified = 1")
    # The business plan is for business workspaces.
    assert client.post(url, json={"plan": "business"}, headers=auth).status_code == 422


def test_only_owners_pay_or_see_payments(client, monkeypatch):
    owner, _ = signup(client, "ada@example.com")
    member, _ = signup(client, "bo@example.com")
    ws = client.post("/v1/workspaces", json={"name": "Shop", "kind": "business"}, headers=owner).json()["id"]
    client.post(f"/v1/workspaces/{ws}/members", json={"email": "bo@example.com", "role": "member"}, headers=owner)
    monkeypatch.setenv("EXPENSE_PAYSTACK_SECRET_KEY", SECRET)
    assert client.post(f"/v1/workspaces/{ws}/billing/checkout", json={"plan": "business"},
                       headers=member).status_code == 403
    assert "payments" not in client.get(f"/v1/workspaces/{ws}/billing", headers=member).json()
    stranger, _ = signup(client, "cy@example.com")
    assert client.get(f"/v1/workspaces/{ws}/billing", headers=stranger).status_code == 404


def test_checkout_only_sends_people_to_paystack(client, monkeypatch):
    auth, ws = signup(client, "ada@example.com")
    monkeypatch.setenv("EXPENSE_PAYSTACK_SECRET_KEY", SECRET)
    monkeypatch.setattr(billing, "_paystack", lambda *a, **k: {"authorization_url": "https://evil.example.com/pay"})
    r = client.post(f"/v1/workspaces/{ws}/billing/checkout", json={"plan": "plus"}, headers=auth)
    assert r.status_code == 502


def test_signed_webhook_upgrades_once(client, monkeypatch):
    auth, ws = signup(client, "ada@example.com")
    ref = start_checkout(client, monkeypatch, auth, ws)
    amount = billing.plans()["plus"].price_ngn * 100
    raw, headers = signed(charge(ref, amount))
    bad = client.post("/v1/billing/paystack/webhook", content=raw,
                      headers={**headers, "x-paystack-signature": "0" * 128})
    assert bad.status_code == 401
    assert client.post("/v1/billing/paystack/webhook", content=raw, headers=headers).status_code == 200
    s = client.get(f"/v1/workspaces/{ws}/billing", headers=auth).json()
    assert s["plan"]["code"] == "plus" and s["payments"][0]["status"] == "paid"
    end = s["current_period_end"]
    assert 29 * 86400 < end - time.time() <= 30 * 86400
    # Paystack retries webhooks; a repeat must not add another month.
    client.post("/v1/billing/paystack/webhook", content=raw, headers=headers)
    assert client.get(f"/v1/workspaces/{ws}/billing", headers=auth).json()["current_period_end"] == end


def test_wrong_amount_or_currency_does_not_upgrade(client, monkeypatch):
    auth, ws = signup(client, "ada@example.com")
    ref = start_checkout(client, monkeypatch, auth, ws)
    raw, headers = signed(charge(ref, 100))
    client.post("/v1/billing/paystack/webhook", content=raw, headers=headers)
    s = client.get(f"/v1/workspaces/{ws}/billing", headers=auth).json()
    assert s["plan"]["code"] == "free" and s["payments"][0]["status"] == "failed"


def test_verify_asks_paystack_for_this_workspaces_payment_only(client, monkeypatch):
    auth, ws = signup(client, "ada@example.com")
    ref = start_checkout(client, monkeypatch, auth, ws)
    amount = billing.plans()["plus"].price_ngn * 100
    monkeypatch.setattr(billing, "_paystack", lambda m, p, b=None: {"amount": amount, "currency": "NGN",
                                                                       "status": "success"})
    other, other_ws = signup(client, "bo@example.com")
    assert client.post(f"/v1/workspaces/{other_ws}/billing/verify", json={"reference": ref},
                       headers=other).status_code == 404
    r = client.post(f"/v1/workspaces/{ws}/billing/verify", json={"reference": ref}, headers=auth)
    assert r.status_code == 200 and r.json()["plan"]["code"] == "plus"


def test_lapsed_plan_falls_back_to_free(client, monkeypatch):
    auth, ws = signup(client, "ada@example.com")
    ref = start_checkout(client, monkeypatch, auth, ws)
    raw, headers = signed(charge(ref, billing.plans()["plus"].price_ngn * 100))
    client.post("/v1/billing/paystack/webhook", content=raw, headers=headers)
    with get_control_plane()._conn() as conn:
        conn.execute("UPDATE subscriptions SET current_period_end = ?", (time.time() - 4 * 86400,))
    s = client.get(f"/v1/workspaces/{ws}/billing", headers=auth).json()
    assert s["plan"]["code"] == "free" and s["lapsed"] is True


def test_admin_can_give_a_plan_by_hand(client):
    admin, _ = signup(client, "admin@example.com")
    auth, ws = signup(client, "ada@example.com")
    r = client.post(f"/v1/admin/workspaces/{ws}/plan", json={"plan": "plus", "days": 60}, headers=admin)
    assert r.status_code == 200 and r.json()["plan"] == "plus"
    assert client.post(f"/v1/admin/workspaces/{ws}/plan", json={"plan": "plus", "days": 60},
                       headers=auth).status_code == 403
    listed = client.get("/v1/admin/workspaces", headers=admin).json()["workspaces"]
    assert any(w["id"] == ws and w["plan"] == "plus" for w in listed)
