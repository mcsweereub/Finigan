import json
import time

import httpx
import pytest

from finigan.banks import BankError, NeedsApproval, sync
from finigan.banks import monzo as monzo_mod
from finigan.store import now
from tests.conftest import AUTH


def akahu_transport(calls):
    page2 = {"success": True, "items": [
        {"_id": "t1", "_account": "acc_k", "date": "2026-11-01T11:30:00.000Z", "description": "COUNTDOWN AUCKLAND",
         "amount": -50.25, "balance": 949.75, "category": {"name": "Supermarkets and grocery stores"}},
    ], "cursor": {"next": None}}
    page1 = {"success": True, "items": [
        {"_id": "t3", "_account": "acc_k", "date": "2026-11-03T02:00:00.000Z", "description": "SALARY",
         "amount": 3000, "balance": 3909.75},
        {"_id": "t2", "_account": "acc_k", "date": "2026-11-02T02:00:00.000Z", "description": "Z ENERGY",
         "amount": -40, "balance": 909.75, "merchant": {"name": "Z Energy"}},
    ], "cursor": {"next": "abc"}}

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        assert req.headers["X-Akahu-Id"] == "app_token_123" and req.headers["Authorization"] == "Bearer user_token_456"
        if req.url.path == "/v1/refresh":
            return httpx.Response(200, json={"success": True})
        if req.url.path == "/v1/accounts":
            return httpx.Response(200, json={"success": True, "items": [
                {"_id": "acc_k", "name": "Everyday", "connection": {"name": "Kiwibank"}, "type": "CHECKING",
                 "status": "ACTIVE", "balance": {"current": 3909.75, "currency": "NZD"}},
                {"_id": "acc_w", "name": "Wise GBP", "connection": {"name": "Wise"}, "type": "FOREIGN",
                 "status": "ACTIVE", "balance": {"current": 12.0, "currency": "GBP"}}]})
        if req.url.path == "/v1/accounts/acc_k/transactions":
            return httpx.Response(200, json=page2 if req.url.params.get("cursor") == "abc" else page1)
        if req.url.path == "/v1/accounts/acc_w/transactions":
            return httpx.Response(200, json={"success": True, "items": [], "cursor": {"next": None}})
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def test_akahu_fetch_link_import(store):
    calls = []
    http = httpx.Client(transport=akahu_transport(calls))
    cid = sync.create(store, "akahu", "Akahu", {"app_token": "app_token_123", "user_token": "user_token_456"})
    got = sync.sync(store, cid, http=http)
    assert got["accounts"] == 2 and got["fetched"] == 3 and got["added"] == 0  # nothing linked yet
    pub = sync.public(store)[0]
    assert "secrets" not in pub and pub["configured"] == {"app_token": True, "user_token": True}
    k = next(a for a in pub["accounts"] if a["remote_id"] == "acc_k")
    assert k["name"] == "Kiwibank Everyday" and k["currency"] == "NZD" and k["cached"] == 3
    res = sync.link(store, cid, "acc_k", None, create_account=True)
    out = sync.import_linked(store, cid)
    assert out["added"] == 3
    rows = store.q("SELECT date, orig_amount, amount_p, orig_balance FROM transactions WHERE account_id = ? ORDER BY date",
                   (res["account_id"],))
    assert rows[0]["date"] == "2026-11-02"  # 11:30Z on 1 Nov is the 2nd in Auckland
    assert rows[0]["orig_amount"] == -5025 and rows[0]["amount_p"] == -2512  # NZD -> GBP at 0.5 (rounded)
    acct = next(a for a in store.accounts() if a["id"] == res["account_id"])
    assert acct["currency"] == "NZD" and acct["native_balance"] == 390975
    assert sync.import_linked(store, cid)["added"] == 0  # re-import adds nothing
    assert store.one("SELECT COUNT(*) AS n FROM imports")["n"] == 1  # and leaves no empty history entry


def test_link_to_existing_account_only_imports_newer(store):
    from finigan.ingest import import_statement

    nz = store.x("INSERT INTO accounts(name, kind, currency, created_at) VALUES ('Kiwibank', 'current', 'NZD', ?)", (now(),))
    import_statement(store, nz, "k.csv", "Date,Description,Amount\n2026-11-02,Z ENERGY,-40.00\n")
    cid = sync.create(store, "akahu", "Akahu", {"app_token": "app_token_123", "user_token": "user_token_456"})
    sync.fetch(store, cid, http=httpx.Client(transport=akahu_transport([])))
    assert sync.link(store, cid, "acc_k", nz)["import_from"] == "2026-11-03"
    assert sync.import_linked(store, cid)["added"] == 1
    with pytest.raises(BankError):  # currencies must match
        uk = store.x("INSERT INTO accounts(name, kind, currency, created_at) VALUES ('UK', 'current', 'GBP', ?)", (now(),))
        sync.link(store, cid, "acc_k", uk)


def test_akahu_bad_tokens(store):
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(401, json={"success": False})))
    cid = sync.create(store, "akahu", "Akahu", {"app_token": "a", "user_token": "b"})
    with pytest.raises(BankError) as e:
        sync.sync(store, cid, http=http)
    assert "my.akahu.nz" in str(e.value) and "b" not in str(e.value).split("(")[0][-3:]
    assert store.one("SELECT status FROM connections")["status"] == "error"


def monzo_transport(state):
    def handler(req: httpx.Request) -> httpx.Response:
        p = req.url.path
        if p == "/oauth2/token":
            form = dict(x.split("=") for x in req.content.decode().split("&"))
            state.setdefault("token_calls", []).append(form["grant_type"])
            return httpx.Response(200, json={"access_token": f"at{len(state['token_calls'])}", "refresh_token": "rt",
                                             "expires_in": 21600, "user_id": "u1"})
        if not state.get("approved"):
            return httpx.Response(403, json={"code": "forbidden.insufficient_permissions"})
        if p == "/accounts":
            return httpx.Response(200, json={"accounts": [{"id": "acc_1", "description": "user_000", "type": "uk_retail",
                                                           "currency": "GBP", "closed": False}]})
        if p == "/balance":
            return httpx.Response(200, json={"balance": 50000, "total_balance": 70000, "currency": "GBP"})
        if p == "/pots":
            return httpx.Response(200, json={"pots": [{"id": "pot_1", "name": "Holiday", "balance": 20000,
                                                       "currency": "GBP", "deleted": False}]})
        if p == "/transactions":
            state.setdefault("since", []).append(req.url.params.get("since"))
            return httpx.Response(200, json={"transactions": [
                {"id": "tx_1", "created": "2026-11-01T23:30:00Z", "amount": -1250, "currency": "GBP",
                 "description": "PRET", "merchant": {"name": "Pret A Manger"}, "category": "eating_out"},
                {"id": "tx_2", "created": "2026-11-02T10:00:00Z", "amount": -999, "currency": "GBP",
                 "description": "DECLINED", "decline_reason": "INSUFFICIENT_FUNDS"},
                {"id": "tx_3", "created": "2026-11-03T10:00:00Z", "amount": -20000, "currency": "GBP",
                 "description": "pot_1", "metadata": {"pot_id": "pot_1"}},
            ]})
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def test_monzo_approval_full_history_and_pots(store):
    state: dict = {}
    http = httpx.Client(transport=monzo_transport(state))
    cid = sync.create(store, "monzo", "Monzo", {"client_id": "oauth2client_1", "client_secret": "mnzconf.secret"})
    cl = sync.client(store, cid, http)
    cl.exchange("code123")
    sync._save_secrets(store, cid, cl.s)
    with pytest.raises(NeedsApproval):
        sync.sync(store, cid, full=True, http=http)
    assert store.one("SELECT status FROM connections")["status"] == "waiting"
    state["approved"] = True
    got = sync.sync(store, cid, full=True, http=http)
    assert got["accounts"] == 2 and state["since"][0].startswith("2015")  # full history right after approval
    pub = sync.public(store)[0]
    names = {a["remote_id"]: a["name"] for a in pub["accounts"]}
    assert names == {"acc_1": "Monzo Current account", "pots:acc_1": "Monzo pots"}
    main = sync.link(store, cid, "acc_1", None, create_account=True)["account_id"]
    pots = sync.link(store, cid, "pots:acc_1", None, create_account=True)["account_id"]
    sync.import_linked(store, cid)
    rows = store.q("SELECT account_id, date, amount_p, cat_source FROM transactions ORDER BY id")
    assert len(rows) == 3  # declined payment left out; pot move on both sides
    assert rows[0]["date"] == "2026-11-01"  # 23:30Z on 1 Nov is still the 1st in London (GMT)
    assert {r["cat_source"] for r in rows if r["amount_p"] in (-20000, 20000)} == {"transfer"}
    bal = {a["id"]: a["balance_p"] for a in store.accounts()}
    assert bal[main] == 50000 and bal[pots] == 20000
    # a later sync asks for recent rows only, and refreshes an expired token
    s = json.loads(store.one("SELECT secrets FROM connections")["secrets"])
    s["expires_at"] = int(time.time()) - 1
    sync._save_secrets(store, cid, s)
    sync.sync(store, cid, http=http)
    assert not state["since"][-1].startswith("2015") and state["token_calls"][-1] == "refresh_token"
    dumped = json.dumps(sync.public(store))
    assert "mnzconf.secret" not in dumped and "\"rt\"" not in dumped and "at2" not in dumped


def test_monzo_login_needs_client(store):
    cid = sync.create(store, "monzo", "Monzo", {})
    login = sync.MonzoLogin(store, lambda c: None)
    with pytest.raises(BankError):
        login.start(cid)
    url = monzo_mod.authorize_url("oauth2client_1", "st4te")
    assert "redirect_uri=http%3A%2F%2F127.0.0.1%3A47618%2Fmonzo%2Fcallback" in url and "state=st4te" in url


def test_connections_api(client):
    r = client.post("/api/connections", headers=AUTH, json={"provider": "akahu", "name": "Akahu",
                                                           "values": {"app_token": "app_x", "user_token": "user_y"}})
    assert r.status_code == 200
    cid = r.json()["id"]
    lst = client.get("/api/connections", headers=AUTH).json()
    assert "app_x" not in json.dumps(lst) and lst["connections"][0]["configured"]["app_token"]
    assert client.post("/api/connections", headers=AUTH,
                       json={"provider": "akahu", "name": "x", "values": {"app_token": "has space"}}).status_code == 422
    assert client.put(f"/api/connections/{cid}", headers=AUTH, json={"values": {"user_token": "new"}}).status_code == 200
    assert client.post(f"/api/connections/{cid}/login", headers=AUTH).status_code == 409  # not Monzo
    assert client.delete(f"/api/connections/{cid}", headers=AUTH).status_code == 200
    assert client.get("/api/connections").status_code == 401
