from datetime import date

import pytest

from finigan import analytics, fx, splits
from finigan.categorise import match_transfers, set_category
from finigan.ingest import import_statement
from finigan.store import now
from tests.conftest import AUTH

CSV = "Date,Description,Amount,Balance\n2026-11-02,TESCO STORES 1234,-60.00,940.00\n2026-11-03,SALARY ACME,2000.00,2940.00\n"


def _acct(store, name="Current", currency="GBP", kind="current"):
    return store.x("INSERT INTO accounts(name, kind, currency, created_at) VALUES (?,?,?,?)", (name, kind, currency, now()))


def test_split_expands_in_ledger_and_keeps_totals(store, account):
    import_statement(store, account, "s.csv", CSV)
    tx = store.one("SELECT id FROM transactions WHERE amount_p = -6000")["id"]
    groc, house = store.category_id("Groceries"), store.category_id("Household")
    parts = splits.set_splits(store, tx, [{"category_id": groc, "amount": 4000}, {"category_id": house, "amount": 2000}])
    assert [p["amount"] for p in parts] == [-4000, -2000]  # the transaction's sign
    rows = [t for t in analytics.ledger(store) if t["id"] == tx]
    assert {t["category"]: t["amount_p"] for t in rows} == {"Groceries": -4000, "Household": -2000}
    sp = analytics.spending(store, date(2026, 11, 1), date(2026, 11, 30))
    assert sp["total_p"] == 6000
    assert {c["category"] for c in sp["by_category"]} == {"Groceries", "Household"}
    t = store.one("SELECT * FROM transactions WHERE id = ?", (tx,))
    assert t["cat_source"] == "manual" and t["category_id"] == groc  # biggest part


def test_split_must_add_up_and_one_category_replaces_it(store, account):
    import_statement(store, account, "s.csv", CSV)
    tx = store.one("SELECT id FROM transactions WHERE amount_p = -6000")["id"]
    groc, house = store.category_id("Groceries"), store.category_id("Household")
    with pytest.raises(splits.SplitError):
        splits.set_splits(store, tx, [{"category_id": groc, "amount": 4000}, {"category_id": house, "amount": 1000}])
    splits.set_splits(store, tx, [{"category_id": groc, "amount": 4000}, {"category_id": house, "amount": 2000}])
    set_category(store, tx, house, apply_to_merchant=False)
    assert splits.get(store, tx) == []


def test_splits_api_and_filter(client, store, account):
    import_statement(store, account, "s.csv", CSV)
    tx = store.one("SELECT id FROM transactions WHERE amount_p = -6000")["id"]
    groc, house = store.category_id("Groceries"), store.category_id("Household")
    r = client.put(f"/api/transactions/{tx}/splits", headers=AUTH,
                   json={"parts": [{"category_id": groc, "amount": 5000}, {"category_id": house, "amount": 999}]})
    assert r.status_code == 422 and "add up" in r.json()["detail"]
    r = client.put(f"/api/transactions/{tx}/splits", headers=AUTH,
                   json={"parts": [{"category_id": groc, "amount": 5000}, {"category_id": house, "amount": 1000, "note": "bin bags"}]})
    assert r.status_code == 200 and r.json()["transaction"]["split_count"] == 2
    found = client.get("/api/transactions", headers=AUTH, params={"category_id": house}).json()
    assert [t["id"] for t in found["transactions"]] == [tx]


def test_foreign_account_converts_and_keeps_originals(store):
    nz = _acct(store, "Kiwibank", "NZD")
    import_statement(store, nz, "k.csv", CSV)
    t = store.one("SELECT * FROM transactions WHERE orig_amount = -6000")
    assert t["amount_p"] == -3000 and t["currency"] == "NZD" and t["fx_rate"] == 0.5
    a = next(a for a in store.accounts() if a["id"] == nz)
    assert a["native_balance"] == 294000 and a["balance_p"] == 147000


def test_split_on_foreign_account_is_pro_rata(store):
    nz = _acct(store, "Kiwibank", "NZD")
    import_statement(store, nz, "k.csv", CSV)
    tx = store.one("SELECT id FROM transactions WHERE orig_amount = -6000")["id"]
    splits.set_splits(store, tx, [{"category_id": store.category_id("Groceries"), "amount": 4500},
                                  {"category_id": store.category_id("Household"), "amount": 1500}])
    rows = [t for t in analytics.ledger(store) if t["id"] == tx]
    assert sorted(t["amount_p"] for t in rows) == [-2250, -750]


def test_home_currency_change_reconverts(client, store):
    nz = _acct(store, "Kiwibank", "NZD")
    import_statement(store, nz, "k.csv", CSV)
    r = client.put("/api/settings", headers=AUTH, json={"home_currency": "NZD"})
    assert r.status_code == 200 and r.json()["reconverted"] == 2
    assert store.one("SELECT amount_p FROM transactions WHERE orig_amount = -6000")["amount_p"] == -6000
    assert client.put("/api/settings", headers=AUTH, json={"home_currency": "XXX"}).status_code == 422


def test_rates_fill_weekends_and_cache(store):
    calls = []

    def fetch(b, q, s, e):
        calls.append((s, e))
        return {"2026-11-20": 0.41, "2026-11-27": 0.4}  # Fridays; the days between are "holidays"

    r = fx.rates(store, "NZD", "GBP", date(2026, 11, 28), date(2026, 11, 29), fetch)
    assert r == {"2026-11-28": 0.4, "2026-11-29": 0.4}
    assert fx.rates(store, "NZD", "GBP", date(2026, 11, 24), date(2026, 11, 29), fetch)["2026-11-24"] == 0.41
    assert len(calls) == 1  # everything after the first fetch came from the cache


def test_transfer_across_currencies(store):
    nz = _acct(store, "Kiwibank", "NZD")
    uk = _acct(store, "Wise GBP", "GBP")
    import_statement(store, nz, "k.csv", "Date,Description,Amount\n2026-11-02,WISE TRANSFER,-1000.00\n")
    import_statement(store, uk, "w.csv", "Date,Description,Amount\n2026-11-03,FROM KIWIBANK,489.50\n")
    match_transfers(store)
    assert store.one("SELECT COUNT(*) AS n FROM transactions WHERE cat_source = 'transfer'")["n"] == 2
