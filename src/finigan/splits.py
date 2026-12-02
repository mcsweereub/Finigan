"""Splitting one transaction across categories (a supermarket shop that's part groceries, part
household; a restaurant bill you paid for friends).

Parts are stored in the account's own currency and must add up to the transaction exactly. Their
home-currency share is worked out pro rata when read, so the parts always sum to the converted
amount. A split transaction counts as a manual choice: rules, memory and the AI leave it alone.
`analytics.ledger()` expands a split transaction into one row per part, so every view agrees.
"""

from __future__ import annotations

from typing import Any

from .store import Store


class SplitError(ValueError):
    """The parts don't fit the transaction (message is safe to show)."""


def get(store: Store, tx_id: int) -> list[dict[str, Any]]:
    return store.q(
        "SELECT s.id, s.category_id, s.amount, s.note, c.name AS category, c.grp AS grp, c.kind AS kind "
        "FROM splits s LEFT JOIN categories c ON c.id = s.category_id WHERE s.tx_id = ? ORDER BY s.id",
        (tx_id,),
    )


def set_splits(store: Store, tx_id: int, parts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Replace a transaction's split. `parts` = [{category_id, amount, note?}] with amounts in the
    account's currency, as positive numbers or with the transaction's sign. Fewer than two parts
    removes the split (one part = just that category)."""
    t = store.one("SELECT * FROM transactions WHERE id = ?", (tx_id,))
    if not t:
        raise KeyError(tx_id)
    total = t["orig_amount"] if t["orig_amount"] is not None else t["amount_p"]
    sign = -1 if total < 0 else 1
    amounts = [abs(int(p["amount"])) * sign for p in parts]
    if any(a == 0 for a in amounts):
        raise SplitError("every part needs an amount")
    known = {c["id"] for c in store.categories()}
    for p in parts:
        if p["category_id"] not in known:
            raise SplitError("no such category")
    if len(parts) >= 2 and sum(amounts) != total:
        raise SplitError(f"the parts add up to {abs(sum(amounts)) / 100:.2f}, not {abs(total) / 100:.2f}")
    with store.lock:
        store.db.execute("DELETE FROM splits WHERE tx_id = ?", (tx_id,))
        if len(parts) >= 2:
            store.db.executemany(
                "INSERT INTO splits(tx_id, category_id, amount, note) VALUES (?,?,?,?)",
                [(tx_id, p["category_id"], a, (p.get("note") or "")[:200]) for p, a in zip(parts, amounts, strict=True)],
            )
            # The transaction itself shows its biggest part; it's a manual choice from now on.
            main = max(zip(parts, amounts, strict=True), key=lambda x: abs(x[1]))[0]["category_id"]
            store.db.execute(
                "UPDATE transactions SET category_id = ?, cat_source = 'manual', reviewed = 1, transfer_id = NULL "
                "WHERE id = ?", (main, tx_id))
        elif parts:
            store.db.execute(
                "UPDATE transactions SET category_id = ?, cat_source = 'manual', reviewed = 1 WHERE id = ?",
                (parts[0]["category_id"], tx_id))
        store.db.commit()
    if t["transfer_id"] and len(parts) >= 2:
        store.x("UPDATE transactions SET transfer_id = NULL, cat_source = 'none' WHERE id = ?", (t["transfer_id"],))
    return get(store, tx_id)


def clear(store: Store, tx_id: int) -> None:
    store.x("DELETE FROM splits WHERE tx_id = ?", (tx_id,))


def expand(store: Store, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Replace each split transaction in `rows` by one row per part (home amounts pro rata, the
    last part taking the rounding). Other rows pass through untouched."""
    ids = [t["id"] for t in rows if t.get("split_count")]
    if not ids:
        return rows
    parts: dict[int, list[dict[str, Any]]] = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        for p in store.q(
            "SELECT s.tx_id, s.id, s.category_id, s.amount, s.note, c.name AS category, c.grp AS grp, c.kind AS kind "
            f"FROM splits s LEFT JOIN categories c ON c.id = s.category_id WHERE s.tx_id IN ({','.join('?' * len(chunk))}) "
            "ORDER BY s.id", chunk,
        ):
            parts.setdefault(p["tx_id"], []).append(p)
    out: list[dict[str, Any]] = []
    for t in rows:
        ps = parts.get(t["id"])
        if not ps:
            out.append(t)
            continue
        orig = t["orig_amount"] if t.get("orig_amount") is not None else t["amount_p"]
        done = 0
        for n, p in enumerate(ps):
            home = t["amount_p"] - done if n == len(ps) - 1 else round(t["amount_p"] * p["amount"] / orig) if orig else 0
            done += home
            out.append({**t, "amount_p": home, "category_id": p["category_id"], "category": p["category"],
                        "grp": p["grp"], "kind": p["kind"], "split_id": p["id"], "split_note": p["note"]})
    return out
