from __future__ import annotations

from finigan.categorise import categorise_pending, match_transfers, set_category
from finigan.ingest import import_statement
from finigan.merchant import normalise
from finigan.store import now


def cat_of(store, desc):
    return store.one("SELECT c.name AS n, t.cat_source AS s FROM transactions t JOIN categories c ON c.id = t.category_id "
                     "WHERE t.description = ?", (desc,))


def test_normalise():
    assert normalise("CARD PAYMENT TO TESCO STORES 3297 ON 01 DEC LONDON GB") == ("Tesco Stores", "tesco stores")
    assert normalise("AMZNMKTPLACE*AB12CD34")[1] == "amazon"
    assert normalise("UBER *EATS PENDING")[0] == "Uber Eats"
    assert normalise("BP 0123 KINGS CROSS")[0].startswith("BP")


def test_builtin_rules_and_sign(store, account):
    csv = ("Date,Description,Amount\n01/11/2026,UBER *EATS,-20\n01/11/2026,UBER TRIP,-9\n"
           "02/11/2026,ACME LTD SALARY,2000\n03/11/2026,TESCO REFUND,5\n04/11/2026,MYSTERY 42,-7\n")
    import_statement(store, account, "a.csv", csv)
    assert cat_of(store, "UBER *EATS")["n"] == "Takeaway"
    assert cat_of(store, "UBER TRIP")["n"] == "Transport"
    assert cat_of(store, "ACME LTD SALARY")["n"] == "Salary"
    assert cat_of(store, "TESCO REFUND")["n"] == "Groceries"  # a refund reduces grocery spending
    assert cat_of(store, "MYSTERY 42") == {"n": "Uncategorised", "s": "none"}


def test_manual_choice_is_remembered_and_wins(store, account):
    import_statement(store, account, "a.csv", "Date,Description,Amount\n01/11/2026,ACME GYM,-30\n01/12/2026,ACME GYM,-30\n")
    first = store.one("SELECT id FROM transactions ORDER BY date LIMIT 1")["id"]
    gym = store.category_id("Fitness & hobbies")
    assert set_category(store, first, gym) == 2
    import_statement(store, account, "b.csv", "Date,Description,Amount\n01/01/2027,ACME GYM,-30\n")
    assert store.one("SELECT COUNT(*) AS n FROM transactions WHERE category_id = ?", (gym,))["n"] == 3
    categorise_pending(store)  # re-running never undoes a manual choice
    assert store.one("SELECT cat_source FROM transactions WHERE id = ?", (first,))["cat_source"] == "manual"


def test_rules_beat_builtins(store, account):
    import_statement(store, account, "a.csv", "Date,Description,Amount\n01/11/2026,AMAZON PRIME,-8.99\n")
    assert cat_of(store, "AMAZON PRIME")["n"] == "Subscriptions"
    store.x("INSERT INTO rules(pattern, category_id, created_at) VALUES ('amazon', ?, ?)",
            (store.category_id("Entertainment"), now()))
    categorise_pending(store)
    assert cat_of(store, "AMAZON PRIME") == {"n": "Entertainment", "s": "rule"}


def test_transfers_pair_across_accounts(store, account):
    sav = store.x("INSERT INTO accounts(name, kind, created_at) VALUES ('Saver', 'savings', ?)", (now(),))
    import_statement(store, account, "a.csv", "Date,Description,Amount\n01/11/2026,TO SAVER,-100\n05/11/2026,COFFEE,-100\n")
    import_statement(store, sav, "b.csv", "Date,Description,Amount\n02/11/2026,FROM CURRENT,100\n")
    assert match_transfers(store) == 0  # already paired at import
    rows = {r["description"]: r for r in store.q("SELECT * FROM transactions")}
    assert rows["TO SAVER"]["cat_source"] == rows["FROM CURRENT"]["cat_source"] == "transfer"
    assert rows["COFFEE"]["cat_source"] != "transfer"
    assert rows["TO SAVER"]["transfer_id"] == rows["FROM CURRENT"]["id"]
