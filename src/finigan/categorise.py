"""Categorising transactions without an LLM. Order (first answer wins):

  1. transfers  money out of one of your accounts matched with the same amount into another
  2. rules      your own rules ("contains PRET -> Coffee & snacks")
  3. memory     the category you (or an accepted LLM guess) gave this merchant before
  4. builtin    keyword rules for common UK merchants (categories.py)
  5. bank       the bank's own category column (Monzo, Starling, Revolut exports)

Whatever is left is uncategorised and goes to the LLM step (llm.py) if one is set up. A
transaction you categorised by hand (`cat_source = 'manual'`) is never changed by any of this.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from .categories import UNCATEGORISED, bank_hint, builtin_category
from .store import Store, now


def _rules(store: Store) -> list[dict[str, Any]]:
    out = []
    for r in store.q("SELECT * FROM rules ORDER BY priority, id"):
        pat = r["pattern"]
        try:
            rx = re.compile(pat[3:], re.I) if pat.startswith("re:") else re.compile(re.escape(pat), re.I)
        except re.error:
            continue
        out.append({**r, "rx": rx})
    return out


def _sign_ok(kind: str, name: str, amount_p: int) -> bool:
    """Income categories only for money in. Spend categories take both (a refund reduces spend),
    except that a salary-like name never applies to money going out."""
    if kind == "income":
        return amount_p > 0
    return True


def categorise_pending(store: Store, ids: list[int] | None = None) -> dict[str, int]:
    """(Re)categorise every transaction that isn't manual. Returns counts per source."""
    cats = {c["id"]: c for c in store.categories()}
    by_name = {c["name"].lower(): c for c in cats.values()}
    unc = by_name[UNCATEGORISED.lower()]
    rules = _rules(store)
    memory = {m["merchant_key"]: m for m in store.q("SELECT * FROM merchant_memory")}
    where = "cat_source NOT IN ('manual', 'transfer')"
    args: list[Any] = []
    if ids:
        where += f" AND id IN ({','.join('?' * len(ids))})"
        args = list(ids)
    txs = store.q(f"SELECT * FROM transactions WHERE {where}", args)
    counts: dict[str, int] = {}
    updates: list[tuple[Any, ...]] = []
    for t in txs:
        text = f"{t['merchant']} {t['description']}"
        cat_id, source, conf = None, "none", None
        for r in rules:
            if r["account_id"] and r["account_id"] != t["account_id"]:
                continue
            if r["direction"] == "out" and t["amount_p"] >= 0 or r["direction"] == "in" and t["amount_p"] <= 0:
                continue
            if r["rx"].search(text):
                cat_id, source = r["category_id"], "rule"
                break
        if cat_id is None and (m := memory.get(t["merchant_key"])):
            c = cats.get(m["category_id"])
            if c and _sign_ok(c["kind"], c["name"], t["amount_p"]):
                cat_id, source, conf = m["category_id"], "memory" if m["source"] == "manual" else "llm", m["confidence"]
        if cat_id is None and (name := builtin_category(text)):
            c = by_name.get(name.lower())
            if c and _sign_ok(c["kind"], c["name"], t["amount_p"]):
                cat_id, source = c["id"], "builtin"
        if cat_id is None and (name := bank_hint(t["bank_category"])):
            c = by_name.get(name.lower())
            if c and _sign_ok(c["kind"], c["name"], t["amount_p"]):
                cat_id, source = c["id"], "bank"
        if cat_id is None:
            cat_id, source = unc["id"], "none"
        # Your own rules and choices count as reviewed. The review queue (api) shows what's left
        # uncategorised and LLM guesses below `llm_min_confidence`.
        reviewed = 1 if source in ("rule", "memory") else 0
        if (t["category_id"], t["cat_source"]) != (cat_id, source):
            updates.append((cat_id, source, conf, reviewed, t["id"]))
        counts[source] = counts.get(source, 0) + 1
    with store.lock:
        store.db.executemany(
            "UPDATE transactions SET category_id = ?, cat_source = ?, confidence = ?, reviewed = MAX(reviewed, ?) "
            "WHERE id = ?",
            updates,
        )
        store.db.commit()
    return counts


def match_transfers(store: Store) -> int:
    """Pair money leaving one account with the same amount arriving in another within a few days.
    Both sides become 'Transfer' (or 'Credit card payment' when the receiving account is a card)."""
    window = int(store.settings()["transfer_window_days"])
    transfer_id = store.category_id("Transfer")
    card_id = store.category_id("Credit card payment")
    accts = store.q("SELECT id, kind, currency FROM accounts")
    kinds = {a["id"]: a["kind"] for a in accts}
    currency = {a["id"]: a["currency"] for a in accts}
    if len(kinds) < 2:
        return 0
    outs = store.q(
        "SELECT * FROM transactions WHERE amount_p < 0 AND transfer_id IS NULL AND cat_source != 'manual' ORDER BY date"
    )
    ins = store.q(
        "SELECT * FROM transactions WHERE amount_p > 0 AND transfer_id IS NULL AND cat_source != 'manual' ORDER BY date"
    )
    pool: dict[int, list[dict[str, Any]]] = {}
    for t in ins:
        pool.setdefault(t["amount_p"], []).append(t)
    used: set[int] = set()
    pairs = 0
    with store.lock:
        for o in outs:
            od = date.fromisoformat(o["date"])
            best = None
            for c in pool.get(-o["amount_p"], []):
                if c["id"] in used or c["account_id"] == o["account_id"]:
                    continue
                gap = abs((date.fromisoformat(c["date"]) - od).days)
                if gap <= window and (best is None or gap < best[0]):
                    best = (gap, c)
            if not best and currency.get(o["account_id"]) and len(set(currency.values())) > 1:
                # Across currencies the two sides only agree after conversion: allow 3% for the
                # exchange spread and fees (Kiwibank NZD -> Wise GBP).
                tol = max(100, abs(o["amount_p"]) * 0.03)
                for c in ins:
                    if (c["id"] in used or c["account_id"] == o["account_id"]
                            or currency.get(c["account_id"]) == currency.get(o["account_id"])
                            or abs(c["amount_p"] + o["amount_p"]) > tol):
                        continue
                    gap = abs((date.fromisoformat(c["date"]) - od).days)
                    if gap <= window and (best is None or gap < best[0]):
                        best = (gap, c)
            if not best:
                continue
            c = best[1]
            used.add(c["id"])
            cat = card_id if kinds.get(c["account_id"]) == "credit" else transfer_id
            store.db.execute(
                "UPDATE transactions SET transfer_id = ?, category_id = ?, cat_source = 'transfer', reviewed = 1 WHERE id = ?",
                (c["id"], cat, o["id"]),
            )
            store.db.execute(
                "UPDATE transactions SET transfer_id = ?, category_id = ?, cat_source = 'transfer', reviewed = 1 WHERE id = ?",
                (o["id"], cat, c["id"]),
            )
            pairs += 1
        store.db.commit()
    return pairs


def set_category(store: Store, tx_id: int, category_id: int, *, apply_to_merchant: bool = True) -> int:
    """A manual choice. Remembers it for the merchant and (optionally) applies it to that
    merchant's other non-manual transactions. Returns how many transactions changed."""
    t = store.one("SELECT * FROM transactions WHERE id = ?", (tx_id,))
    if not t:
        raise KeyError(tx_id)
    store.x("DELETE FROM splits WHERE tx_id = ?", (tx_id,))  # one category replaces a split
    changed = store.x(
        "UPDATE transactions SET category_id = ?, cat_source = 'manual', reviewed = 1, transfer_id = NULL WHERE id = ?",
        (category_id, tx_id),
    )
    if t["transfer_id"]:  # un-pair the other side; it gets recategorised on its own
        store.x("UPDATE transactions SET transfer_id = NULL, cat_source = 'none' WHERE id = ?", (t["transfer_id"],))
    if apply_to_merchant:
        store.x(
            "INSERT INTO merchant_memory(merchant_key, category_id, source, confidence, updated_at) "
            "VALUES (?, ?, 'manual', 1.0, ?) ON CONFLICT(merchant_key) DO UPDATE SET "
            "category_id = excluded.category_id, source = 'manual', confidence = 1.0, model = NULL, "
            "updated_at = excluded.updated_at",
            (t["merchant_key"], category_id, now()),
        )
        changed += store.x(
            "UPDATE transactions SET category_id = ?, cat_source = 'memory', reviewed = 1 "
            "WHERE merchant_key = ? AND id != ? AND cat_source NOT IN ('manual', 'transfer') "
            "AND (amount_p < 0) = (? < 0)",
            (category_id, t["merchant_key"], tx_id, t["amount_p"]),
        )
    if t["transfer_id"]:
        categorise_pending(store, [t["transfer_id"]])
    return changed
