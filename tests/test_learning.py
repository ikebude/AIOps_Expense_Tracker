"""Stage 4: each workspace's rules, corrections and model; nothing leaks to another workspace."""

from __future__ import annotations

from ml import learning, store

PW = "correct horse battery"


def signup(c, email):
    j = c.post("/v1/auth/signup", json={"email": email, "password": PW}).json()
    return {"Authorization": f"Bearer {j['token']}", "X-Workspace-Id": j["workspaces"][0]["id"]}


def cat(c, h, narration, merchant=""):
    return c.post("/v1/categorise", json={"narration": narration, "merchant": merchant}, headers=h).json()


def test_rule_wins_and_stays_in_its_workspace(make_client):
    c = make_client()
    ada, bo = signup(c, "ada@example.com"), signup(c, "bo@example.com")
    r = c.post("/v1/rules", json={"pattern": "  zuma  grill ", "category": "Equipment & Repairs"}, headers=ada)
    assert r.status_code == 201 and r.json()["pattern"] == "ZUMA GRILL"
    p = cat(c, ada, "POS PURCHASE ZUMA GRILL ABUJA")
    assert (p["category"], p["source"]) == ("Equipment & Repairs", "your_rule")
    assert cat(c, bo, "POS PURCHASE ZUMA GRILL ABUJA")["source"] != "your_rule"
    assert c.post("/v1/categorise", json={"narration": "POS PURCHASE ZUMA GRILL ABUJA"}).json()["source"] != "your_rule"
    rules = c.get("/v1/rules", headers=bo).json()["rules"]
    assert rules == []
    rid = c.get("/v1/rules", headers=ada).json()["rules"][0]["id"]
    assert c.delete(f"/v1/rules/{rid}", headers=bo).status_code == 404  # not Bo's rule
    assert c.delete(f"/v1/rules/{rid}", headers=ada).status_code == 204


def test_changing_a_category_is_remembered_for_that_merchant(make_client):
    c = make_client()
    ada, bo = signup(c, "ada@example.com"), signup(c, "bo@example.com")
    exp = c.post("/v1/expenses", json={"date": "2026-03-01", "merchant": "ACME HUB", "narration": "POS ACME HUB 0042",
                                        "amount_ngn": 900}, headers=ada).json()
    r = c.patch(f"/v1/expenses/{exp['id']}", json={"category": "Business SaaS & Cloud"}, headers=ada)
    assert r.status_code == 200 and r.json()["category_source"] == "user"
    p = cat(c, ada, "POS ACME HUB 0077", merchant="ACME HUB")
    assert (p["category"], p["source"]) == ("Business SaaS & Cloud", "your_correction")
    assert cat(c, bo, "POS ACME HUB 0077", merchant="ACME HUB")["source"] != "your_correction"
    # Another workspace can't change Ada's expense, and gets the same 404 as a missing one.
    assert c.patch(f"/v1/expenses/{exp['id']}", json={"category": "Healthcare"}, headers=bo).status_code == 404
    assert c.patch("/v1/expenses/EXP-nope", json={"category": "Healthcare"}, headers=ada).status_code == 404
    new = c.post("/v1/expenses", json={"date": "2026-03-02", "merchant": "ACME HUB", "narration": "POS ACME HUB 9",
                                        "amount_ngn": 100}, headers=ada).json()
    assert new["category"] == "Business SaaS & Cloud"


def test_viewers_read_rules_but_cannot_write_them(make_client):
    c = make_client()
    ada = signup(c, "ada@example.com")
    auth = {"Authorization": ada["Authorization"]}
    ws = c.post("/v1/workspaces", json={"name": "Shop", "kind": "business"}, headers=auth).json()["id"]
    cy = signup(c, "cy@example.com")
    c.post(f"/v1/workspaces/{ws}/members", json={"email": "cy@example.com", "role": "viewer"}, headers=auth)
    cyw = {"Authorization": cy["Authorization"], "X-Workspace-Id": ws}
    assert c.get("/v1/rules", headers=cyw).status_code == 200
    assert c.post("/v1/rules", json={"pattern": "BOLT", "category": "Transport & Fuel"}, headers=cyw).status_code == 403


def test_rule_limit(make_client, monkeypatch):
    monkeypatch.setattr(store, "MAX_RULES", 2)
    c = make_client()
    ada = signup(c, "ada@example.com")
    for p in ("AA", "BB"):
        assert c.post("/v1/rules", json={"pattern": p, "category": "Healthcare"}, headers=ada).status_code == 201
    assert c.post("/v1/rules", json={"pattern": "CC", "category": "Healthcare"}, headers=ada).status_code == 409
    # Replacing an existing pattern is allowed at the limit.
    assert c.post("/v1/rules", json={"pattern": "AA", "category": "Miscellaneous"}, headers=ada).status_code == 201


def _teach(c, h, n):
    for i in range(n):
        r = c.post("/v1/categorise/feedback",
                   json={"merchant": f"GLOWHAUS {i % 4}", "narration": f"POS GLOWHAUS SALON {i}",
                         "true_category": "Equipment & Repairs"}, headers=h)
        assert r.status_code == 202


def test_workspace_model_and_honest_accuracy(make_client):
    c = make_client(FEEDBACK_BATCH_SIZE=1000, FEEDBACK_RATE_LIMIT_PER_MINUTE=100)
    ada, bo = signup(c, "ada@example.com"), signup(c, "bo@example.com")
    status = c.get("/v1/learning", headers=ada).json()
    assert status["accuracy"]["available"] is False and status["own_model"] is False
    _teach(c, ada, 12)
    assert c.post("/v1/learning/retrain", headers=ada).status_code == 422  # under 20 corrections
    acc = c.get("/v1/learning", headers=ada).json()["accuracy"]
    assert acc["available"] and acc["held_out"] == 3
    assert acc["with_your_learning"] >= acc["shared_model_only"]
    _teach(c, ada, 10)
    r = c.post("/v1/learning/retrain", headers=ada)
    assert r.status_code == 200 and r.json()["status"] == "trained"
    assert c.get("/v1/learning", headers=ada).json()["own_model"] is True
    p = cat(c, ada, "CARD PUR GLOWHAUS SALON LEKKI")
    assert p["category"] == "Equipment & Repairs"
    assert c.get("/v1/learning", headers=bo).json()["own_model"] is False


def test_background_training_after_a_batch(make_client):
    c = make_client(FEEDBACK_BATCH_SIZE=20, FEEDBACK_RATE_LIMIT_PER_MINUTE=100)
    ada = signup(c, "ada@example.com")
    _teach(c, ada, 20)
    assert c.get("/v1/learning", headers=ada).json()["own_model"] is True


def test_closing_a_workspace_removes_its_model_and_rules(make_client):
    c = make_client(FEEDBACK_BATCH_SIZE=1000, FEEDBACK_RATE_LIMIT_PER_MINUTE=100)
    ada = signup(c, "ada@example.com")
    auth = {"Authorization": ada["Authorization"]}
    ws = c.post("/v1/workspaces", json={"name": "Shop", "kind": "business"}, headers=auth).json()["id"]
    h = {**auth, "X-Workspace-Id": ws}
    _teach(c, h, 20)
    c.post("/v1/rules", json={"pattern": "BOLT", "category": "Transport & Fuel"}, headers=h)
    assert c.post("/v1/learning/retrain", headers=h).status_code == 200
    path = learning._model_path(ws)
    assert path.exists()
    assert c.post(f"/v1/workspaces/{ws}/close", json={"confirm_name": "Shop"}, headers=auth).status_code == 200
    assert not path.exists() and store.list_rules(ws) == [] and store.all_corrections(ws) == []


def test_only_owners_retrain(make_client):
    c = make_client()
    ada = signup(c, "ada@example.com")
    auth = {"Authorization": ada["Authorization"]}
    ws = c.post("/v1/workspaces", json={"name": "Shop", "kind": "business"}, headers=auth).json()["id"]
    bo = signup(c, "bo@example.com")
    c.post(f"/v1/workspaces/{ws}/members", json={"email": "bo@example.com", "role": "member"}, headers=auth)
    assert c.post("/v1/learning/retrain", headers={"Authorization": bo["Authorization"], "X-Workspace-Id": ws}).status_code == 403
