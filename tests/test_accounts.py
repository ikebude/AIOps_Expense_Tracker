"""Stage 2: accounts, workspaces, roles, API keys, and one person's money kept from another."""

from __future__ import annotations

import pytest

from ml.auth import get_control_plane

PW = "correct horse battery"
EXP = {"date": "2026-03-05", "narration": "POS PURCHASE SHOPRITE IKEJA", "amount_ngn": 2500}


def signup(c, email):
    r = c.post("/v1/auth/signup", json={"email": email, "password": PW})
    assert r.status_code == 201, r.text
    j = r.json()
    return {"Authorization": f"Bearer {j['token']}", "X-Workspace-Id": j["workspaces"][0]["id"]}, j


def outbox_links(kind):
    with get_control_plane()._conn() as conn:
        bodies = [r["body"] for r in conn.execute("SELECT body FROM outbox ORDER BY id")]
    marker = f"#{kind}="
    return [b.split(marker, 1)[1].split()[0] for b in bodies if marker in b]


# ---- sign-up, sign-in, sessions -----------------------------------------------------------

def test_signup_gives_a_personal_workspace_and_session(make_client):
    c = make_client()
    h, j = signup(c, "ada@example.com")
    assert j["workspaces"][0]["kind"] == "personal" and j["workspaces"][0]["role"] == "owner"
    me = c.get("/v1/me", headers={"Authorization": h["Authorization"]}).json()
    assert me["user"]["email"] == "ada@example.com" and len(me["workspaces"]) == 1
    assert outbox_links("verify"), "a confirm-your-email link is queued"


def test_login_logout_and_wrong_password(make_client):
    c = make_client()
    signup(c, "ada@example.com")
    assert c.post("/v1/auth/login", json={"email": "ada@example.com", "password": "nope-nope-nope"}).status_code == 401
    assert c.post("/v1/auth/login", json={"email": "nobody@example.com", "password": PW}).status_code == 401
    tok = c.post("/v1/auth/login", json={"email": "ADA@example.com ", "password": PW}).json()["token"]
    auth = {"Authorization": f"Bearer {tok}"}
    assert c.get("/v1/me", headers=auth).status_code == 200
    assert c.post("/v1/auth/logout", headers=auth).status_code == 204
    assert c.get("/v1/me", headers=auth).status_code == 401


def test_duplicate_and_weak_signups(make_client):
    c = make_client()
    signup(c, "ada@example.com")
    assert c.post("/v1/auth/signup", json={"email": "ada@example.com", "password": PW}).status_code == 409
    assert c.post("/v1/auth/signup", json={"email": "bo@example.com", "password": "short"}).status_code == 422
    assert c.post("/v1/auth/signup", json={"email": "not-an-email", "password": PW}).status_code == 422


def test_signup_can_be_closed(make_client):
    c = make_client(ALLOW_SIGNUP="0")
    assert c.post("/v1/auth/signup", json={"email": "ada@example.com", "password": PW}).status_code == 403


def test_password_reset_flow(make_client):
    c = make_client()
    signup(c, "ada@example.com")
    same = c.post("/v1/auth/password-reset", json={"email": "ghost@example.com"}).json()
    assert c.post("/v1/auth/password-reset", json={"email": "ada@example.com"}).json() == same
    token = outbox_links("reset")[-1]
    new_pw = "a brand new password"
    assert c.post("/v1/auth/password-reset/confirm", json={"token": token, "password": new_pw}).status_code == 200
    assert c.post("/v1/auth/password-reset/confirm", json={"token": token, "password": new_pw}).status_code == 400
    assert c.post("/v1/auth/login", json={"email": "ada@example.com", "password": new_pw}).status_code == 200


def test_login_throttle(make_client):
    c = make_client(AUTH_RATE_LIMIT_PER_MINUTE=100)
    signup(c, "ada@example.com")
    for _ in range(5):
        c.post("/v1/auth/login", json={"email": "ada@example.com", "password": "wrong-wrong-wrong"})
    r = c.post("/v1/auth/login", json={"email": "ada@example.com", "password": PW})
    assert r.status_code == 429


def test_auth_endpoints_are_rate_limited(make_client):
    c = make_client(AUTH_RATE_LIMIT_PER_MINUTE=3)
    codes = [c.post("/v1/auth/password-reset", json={"email": "x@example.com"}).status_code for _ in range(4)]
    assert codes[-1] == 429


# ---- every person's money is their own ------------------------------------------------------

def test_reads_need_sign_in(make_client):
    c = make_client()
    for path in ("/v1/expenses", "/v1/summary", "/v1/forecast"):
        assert c.get(path).status_code == 401


def test_one_person_cannot_see_or_touch_another_persons_expenses(make_client):
    c = make_client()
    ada, _ = signup(c, "ada@example.com")
    bo, _ = signup(c, "bo@example.com")
    assert c.post("/v1/expenses", json=EXP, headers=ada).status_code == 201
    assert c.get("/v1/expenses", headers=ada).json()["total"] == 1
    assert c.get("/v1/expenses", headers=bo).json()["total"] == 0
    assert c.get("/v1/summary", headers=bo).json()["count"] == 0
    # Bo names Ada's workspace: same answer as a workspace that doesn't exist.
    sneaky = {**bo, "X-Workspace-Id": ada["X-Workspace-Id"]}
    for method, path in (("get", "/v1/expenses"), ("get", "/v1/summary"), ("post", "/v1/expenses")):
        r = getattr(c, method)(path, headers=sneaky, **({"json": EXP} if method == "post" else {}))
        assert r.status_code == 404
    fake = {**bo, "X-Workspace-Id": "ws_ffffffffffffffff"}
    assert c.get("/v1/expenses", headers=fake).status_code == 404
    assert c.get("/v1/expenses", headers=ada).json()["total"] == 1


def test_workspace_header_is_required_for_sessions(make_client):
    c = make_client()
    ada, _ = signup(c, "ada@example.com")
    assert c.get("/v1/expenses", headers={"Authorization": ada["Authorization"]}).status_code == 422


def test_corrections_stay_in_their_workspace(make_client):
    c = make_client()
    ada, _ = signup(c, "ada@example.com")
    fb = {"narration": "POS PURCHASE ACME", "true_category": "Miscellaneous"}
    assert c.post("/v1/categorise/feedback", json=fb, headers=ada).status_code == 202
    # A customer cannot retrain the shared model for everyone.
    assert c.post("/v1/categorise/retrain", headers=ada).status_code == 403


# ---- business workspaces, roles, invitations ---------------------------------------------------

def test_personal_workspace_takes_no_members(make_client):
    c = make_client()
    ada, _ = signup(c, "ada@example.com")
    signup(c, "bo@example.com")
    r = c.post(f"/v1/workspaces/{ada['X-Workspace-Id']}/members", json={"email": "bo@example.com", "role": "member"},
               headers={"Authorization": ada["Authorization"]})
    assert r.status_code == 409


@pytest.fixture
def business(make_client):
    c = make_client()
    ada, _ = signup(c, "ada@example.com")
    auth = {"Authorization": ada["Authorization"]}
    ws = c.post("/v1/workspaces", json={"name": "Ada's Shop", "kind": "business"}, headers=auth).json()
    return c, auth, ws["id"]


def test_roles_decide_who_can_do_what(business):
    c, ada, ws = business
    bo, _ = signup(c, "bo@example.com")
    cy, _ = signup(c, "cy@example.com")
    add = lambda email, role: c.post(f"/v1/workspaces/{ws}/members", json={"email": email, "role": role}, headers=ada)  # noqa: E731
    assert add("bo@example.com", "member").json()["status"] == "added"
    assert add("cy@example.com", "viewer").json()["status"] == "added"
    bo_ws = {"Authorization": bo["Authorization"], "X-Workspace-Id": ws}
    cy_ws = {"Authorization": cy["Authorization"], "X-Workspace-Id": ws}
    assert c.post("/v1/expenses", json=EXP, headers=bo_ws).status_code == 201      # member adds
    assert c.get("/v1/expenses", headers=cy_ws).json()["total"] == 1              # viewer reads
    assert c.post("/v1/expenses", json=EXP, headers=cy_ws).status_code == 403      # viewer can't add
    assert c.post(f"/v1/workspaces/{ws}/api-keys", json={"name": "k"},
                  headers={"Authorization": bo["Authorization"]}).status_code == 403  # only owners make keys
    # The last owner can't be removed.
    me = c.get("/v1/me", headers=ada).json()["user"]["id"]
    assert c.delete(f"/v1/workspaces/{ws}/members/{me}", headers=ada).status_code == 409


def test_invitation_for_someone_without_an_account(business):
    c, ada, ws = business
    r = c.post(f"/v1/workspaces/{ws}/members", json={"email": "new@example.com", "role": "member"}, headers=ada)
    assert r.json()["status"] == "invited"
    token = outbox_links("invite")[-1]
    j = c.post("/v1/invites/accept", json={"token": token, "password": PW}).json()
    assert j["new_account"] is True
    h = {"Authorization": f"Bearer {j['token']}", "X-Workspace-Id": ws}
    assert c.post("/v1/expenses", json=EXP, headers=h).status_code == 201
    assert c.post("/v1/invites/accept", json={"token": token, "password": PW}).status_code == 400


def test_api_key_acts_on_its_own_workspace_only(business):
    c, ada, ws = business
    key = c.post(f"/v1/workspaces/{ws}/api-keys", json={"name": "bookkeeping"}, headers=ada).json()
    assert key["key"].startswith("etk_")
    kh = {"X-API-Key": key["key"]}
    assert c.post("/v1/expenses", json=EXP, headers=kh).status_code == 201
    assert c.get("/v1/expenses", headers={"Authorization": f"Bearer {key['key']}"}).json()["total"] == 1
    # A key ignores any workspace header and can't manage people or keys.
    assert c.get("/v1/expenses", headers={**kh, "X-Workspace-Id": "ws_0000000000000000"}).json()["total"] == 1
    assert c.get(f"/v1/workspaces/{ws}/api-keys", headers={"Authorization": f"Bearer {key['key']}"}).status_code == 401
    listed = c.get(f"/v1/workspaces/{ws}/api-keys", headers=ada).json()["api_keys"]
    assert "key" not in listed[0] and listed[0]["prefix"] == key["key"][:10]
    assert c.delete(f"/v1/workspaces/{ws}/api-keys/{key['id']}", headers=ada).status_code == 204
    assert c.get("/v1/expenses", headers=kh).status_code == 401


def test_close_workspace_deletes_its_expenses(business):
    c, ada, ws = business
    h = {**ada, "X-Workspace-Id": ws}
    c.post("/v1/expenses", json=EXP, headers=h)
    assert c.post(f"/v1/workspaces/{ws}/close", json={"confirm_name": "wrong"}, headers=ada).status_code == 422
    r = c.post(f"/v1/workspaces/{ws}/close", json={"confirm_name": "Ada's Shop"}, headers=ada)
    assert r.status_code == 200 and r.json()["expenses_deleted"] == 1
    assert c.get("/v1/expenses", headers=h).status_code == 404


def test_suspended_workspace_is_locked(make_client):
    c = make_client(EXPENSE_ADMIN_EMAILS="root@example.com")
    ada, _ = signup(c, "ada@example.com")
    root, _ = signup(c, "root@example.com")
    admin = {"Authorization": root["Authorization"]}
    assert c.get("/v1/admin/workspaces", headers={"Authorization": ada["Authorization"]}).status_code == 403
    ws_list = c.get("/v1/admin/workspaces", headers=admin).json()["workspaces"]
    assert all("expenses" in w for w in ws_list)
    c.post(f"/v1/admin/workspaces/{ada['X-Workspace-Id']}/suspend", json={"suspended": True}, headers=admin)
    assert c.get("/v1/expenses", headers=ada).status_code == 403
    emails = c.get("/v1/admin/emails", headers=admin).json()["emails"]
    assert emails and all("body" not in e for e in emails)


# ---- the pre-accounts workspace ---------------------------------------------------------------

def test_old_single_user_data_can_be_claimed(make_client):
    c = make_client(EXPENSE_API_KEY="s3cret")
    old = {"X-API-Key": "s3cret"}
    assert c.post("/v1/expenses", json=EXP, headers=old).status_code == 201
    ada, _ = signup(c, "ada@example.com")
    assert c.get("/v1/expenses", headers=ada).json()["total"] == 0
    get_control_plane().claim_legacy_workspace("ada@example.com")
    legacy = {"Authorization": ada["Authorization"], "X-Workspace-Id": "ws_0000000000000000"}
    assert c.get("/v1/expenses", headers=legacy).json()["total"] == 1


def test_public_health_shows_no_counts(make_client):
    c = make_client()
    h = c.get("/health").json()
    assert set(h) == {"status", "service", "model_fitted", "signup_open"}


def test_old_database_is_migrated_into_the_legacy_workspace(monkeypatch, tmp_path):
    import sqlite3

    from ml import store

    db = tmp_path / "old.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        "CREATE TABLE expenses (id TEXT PRIMARY KEY, date TEXT NOT NULL, merchant TEXT NOT NULL DEFAULT '',"
        " narration TEXT NOT NULL, channel TEXT NOT NULL DEFAULT 'POS', bank TEXT NOT NULL DEFAULT '',"
        " amount_kobo INTEGER NOT NULL CHECK (amount_kobo > 0), category TEXT NOT NULL,"
        " category_source TEXT NOT NULL, category_confidence REAL, created_at TEXT NOT NULL);"
        "INSERT INTO expenses VALUES ('EXP-old', '2026-01-02', 'SPAR', 'POS SPAR', 'POS', 'GTBank', 150000,"
        " 'Feeding & Groceries', 'user', NULL, '2026-01-02T00:00:00');"
    )
    conn.commit()
    conn.close()
    monkeypatch.setenv("EXPENSES_DB_PATH", str(db))
    assert store.count_expenses("ws_0000000000000000") == 1
    assert store.count_expenses("ws_aaaaaaaaaaaaaaaa") == 0
