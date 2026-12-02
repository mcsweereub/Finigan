from __future__ import annotations

from .conftest import AUTH, TOKEN


def test_health_open_everything_else_needs_token(client):
    assert client.get("/health").json()["app"] == "finigan"
    assert client.get("/api/status").status_code == 401
    assert client.get("/api/status", headers={"X-Hub-Token": "wrong-token-xxxxxxxx"}).status_code == 401
    assert client.get(f"/api/status?token={TOKEN}").status_code == 401  # never in the URL
    assert client.get("/api/status", headers=AUTH).status_code == 200


def test_non_loopback_host_refused(client):
    assert client.get("/api/status", headers={**AUTH, "Host": "evil.example"}).status_code == 421


def test_security_headers(client):
    r = client.get("/api/status", headers=AUTH)
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["cache-control"] == "no-store"


def test_import_flow_and_views(client):
    acct = client.post("/api/accounts", json={"name": "Current", "kind": "current"}, headers=AUTH).json()["account"]
    csv = "Date,Description,Amount,Balance\n01/11/2026,TESCO,-20,980\n02/11/2026,SALARY ACME,2000,2980\n03/11/2026,ZQX,-5,2975\n"
    p = client.post("/api/import/preview", json={"filename": "a.csv", "content": csv}, headers=AUTH).json()
    assert p["rows"] == 3 and p["has_balance"]
    r = client.post("/api/import", json={"filename": "a.csv", "content": csv, "account_id": acct["id"]}, headers=AUTH).json()
    assert r["added"] == 3 and r["uncategorised"] == 1
    st = client.get("/api/status", headers=AUTH).json()
    assert st["review"] == 1
    review = client.get("/api/transactions?review=true", headers=AUTH).json()["transactions"]
    cats = {c["name"]: c["id"] for c in client.get("/api/categories", headers=AUTH).json()["categories"]}
    client.patch(f"/api/transactions/{review[0]['id']}", json={"category_id": cats["Gifts & charity"]}, headers=AUTH)
    assert client.get("/api/status", headers=AUTH).json()["review"] == 0
    accts = client.get("/api/accounts", headers=AUTH).json()["accounts"]
    assert accts[0]["balance_p"] == 297500
    for path in ("/api/overview", "/api/spending", "/api/cashflow", "/api/forecast", "/api/recurring", "/api/goals"):
        assert client.get(path, headers=AUTH).status_code == 200, path


def test_validation(client):
    bad = client.post("/api/goals", json={"name": "x", "target_p": -5}, headers=AUTH)
    assert bad.status_code == 422
    assert client.post("/api/rules", json={"pattern": "re:(", "category_id": 1}, headers=AUTH).status_code == 422
    assert client.post("/api/import/preview", json={"filename": "a.csv", "content": "nope"}, headers=AUTH).status_code == 422
    assert client.put("/api/settings", json={"advice_model": "bad model; rm"}, headers=AUTH).status_code == 422
    assert client.put("/api/settings", json={"surprise": 1}, headers=AUTH).status_code == 422


def test_demo_round_trip(client):
    assert client.post("/api/demo", headers=AUTH).json()["added"] > 100
    assert client.get("/api/status", headers=AUTH).json()["demo"]
    o = client.get("/api/overview", headers=AUTH).json()
    assert not o["empty"] and o["kpis"]["balance"]
    client.delete("/api/demo", headers=AUTH)
    assert not client.get("/api/status", headers=AUTH).json()["demo"]
    assert client.get("/api/goals", headers=AUTH).json()["goals"] == []
