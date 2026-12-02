"""Importing a statement file into an account: parse, de-duplicate, store, categorise."""

from __future__ import annotations

import hashlib
from collections import Counter
from typing import Any, Literal

from . import fx
from .categorise import categorise_pending, match_transfers
from .importers import ImportError_, Statement, invert, parse
from .merchant import normalise
from .store import Store, now

Sign = Literal["auto", "normal", "inverted"]


def should_invert(stmt: Statement, account_kind: str, sign: Sign) -> bool:
    """Credit card exports (Amex, Barclaycard...) often list purchases as positive amounts.
    'auto' flips a credit card statement when most of its rows are positive."""
    if sign != "auto":
        return sign == "inverted"
    if account_kind != "credit" or not stmt.rows:
        return False
    positive = sum(1 for r in stmt.rows if r.amount_p > 0)
    return positive / len(stmt.rows) >= 0.7


def preview(store: Store, filename: str, content: str, account_id: int | None = None, sign: Sign = "auto") -> dict[str, Any]:
    stmt = parse(filename, content)
    acct = store.one("SELECT * FROM accounts WHERE id = ?", (account_id,)) if account_id else None
    guess = None
    if not acct and stmt.account_hint:
        guess = store.one("SELECT * FROM accounts WHERE identifier != '' AND ? LIKE '%' || identifier", (stmt.account_hint,))
    flip = should_invert(stmt, (acct or guess or {}).get("kind", "current"), sign)
    if flip:
        invert(stmt)
    dates = [r.date for r in stmt.rows]
    return {
        "format": stmt.format,
        "columns": stmt.columns,
        "rows": len(stmt.rows),
        "date_from": min(dates).isoformat(),
        "date_to": max(dates).isoformat(),
        "money_in_p": sum(r.amount_p for r in stmt.rows if r.amount_p > 0),
        "money_out_p": -sum(r.amount_p for r in stmt.rows if r.amount_p < 0),
        "has_balance": any(r.balance_p is not None for r in stmt.rows),
        "inverted": flip,
        "account_hint": stmt.account_hint,
        "currency": (acct or guess or {}).get("currency") or store.settings()["home_currency"],
        "suggested_account_id": (guess or {}).get("id"),
        "warnings": stmt.warnings,
        "sample": [
            {"date": r.date.isoformat(), "amount_p": r.amount_p, "description": r.description,
             "merchant": normalise(r.description)[0], "balance_p": r.balance_p}
            for r in stmt.rows[:12]
        ],
    }


def import_statement(store: Store, account_id: int, filename: str, content: str, sign: Sign = "auto",
                     *, demo: bool = False, fetch: fx.Fetch | None = None) -> dict[str, Any]:
    acct = store.one("SELECT * FROM accounts WHERE id = ?", (account_id,))
    if not acct:
        raise KeyError(account_id)
    digest = hashlib.sha256(content.encode("utf-8", "replace")).hexdigest()
    if store.one("SELECT id FROM imports WHERE account_id = ? AND sha256 = ?", (account_id, digest)):
        return {"ok": True, "already_imported": True, "added": 0, "duplicates": 0, "rows": 0, "warnings": []}
    stmt = parse(filename, content)
    flipped = should_invert(stmt, acct["kind"], sign)
    if flipped:
        invert(stmt)
    if stmt.account_hint and not acct["identifier"]:
        store.x("UPDATE accounts SET identifier = ? WHERE id = ?", (stmt.account_hint, account_id))
    res = store_statement(store, acct, stmt, filename=filename, digest=digest, demo=demo, fetch=fetch)
    res["inverted"] = flipped
    return res


def store_statement(store: Store, acct: dict[str, Any], stmt: Statement, *, filename: str, digest: str,
                    demo: bool = False, keep_empty: bool = True, fetch: fx.Fetch | None = None) -> dict[str, Any]:
    """Store parsed rows in an account: convert to the home currency, de-duplicate, then match
    transfers and categorise. Files, PDFs read by Claude and bank syncs all come through here.
    With keep_empty False, an import that adds nothing leaves no entry in the import history."""
    account_id = acct["id"]
    if not stmt.rows:
        return {"ok": True, "import_id": None, "rows": 0, "added": 0, "duplicates": 0, "transfers_matched": 0,
                "inverted": False, "categorised": {}, "uncategorised": 0, "warnings": stmt.warnings, "new_ids": []}
    try:
        fx.convert_rows(store, acct.get("currency") or store.settings()["home_currency"], stmt.rows, fetch)
    except fx.FxError as e:
        raise ImportError_(str(e)) from e
    dates = [r.date for r in stmt.rows]
    created = now()
    with store.lock:
        cur = store.db.execute(
            "INSERT INTO imports(account_id, filename, sha256, format, rows, added, duplicates, date_from, date_to, imported_at) "
            "VALUES (?,?,?,?,?,0,0,?,?,?)",
            (account_id, filename[:200], digest, stmt.format, len(stmt.rows), min(dates).isoformat(),
             max(dates).isoformat(), created),
        )
        import_id = cur.lastrowid
        # Two identical coffees on one day are both real: the key carries the occurrence number
        # within this file, so re-importing an overlapping statement matches them one-to-one.
        seen: Counter[tuple[str, int, str]] = Counter()
        added, dupes, new_ids = 0, 0, []
        for r in stmt.rows:
            name, key = normalise(r.description)
            base = (r.date.isoformat(), r.orig_amount if r.orig_amount is not None else r.amount_p, " ".join(r.description.lower().split()))
            seen[base] += 1
            dedupe = f"fitid:{r.fitid}" if r.fitid else f"{base[0]}|{base[1]}|{base[2]}|{seen[base]}"
            c = store.db.execute(
                "INSERT OR IGNORE INTO transactions(account_id, import_id, date, amount_p, orig_amount, currency, "
                "fx_rate, description, merchant, merchant_key, bank_category, balance_p, orig_balance, dedupe_key, "
                "demo, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (account_id, import_id, base[0], r.amount_p, r.orig_amount, r.currency, r.fx_rate, r.description,
                 name, key, r.bank_category, r.balance_p, r.orig_balance, dedupe, int(demo), created),
            )
            if c.rowcount:
                added += 1
                new_ids.append(c.lastrowid)
            else:
                dupes += 1
        if added or keep_empty:
            store.db.execute("UPDATE imports SET added = ?, duplicates = ? WHERE id = ?", (added, dupes, import_id))
        else:
            store.db.execute("DELETE FROM imports WHERE id = ?", (import_id,))
            import_id = None
        store.db.commit()
    pairs = match_transfers(store)
    counts = categorise_pending(store, new_ids) if new_ids else {}
    return {
        "ok": True,
        "import_id": import_id,
        "rows": len(stmt.rows),
        "added": added,
        "duplicates": dupes,
        "transfers_matched": pairs,
        "inverted": False,
        "categorised": counts,
        "uncategorised": counts.get("none", 0),
        "warnings": stmt.warnings,
        "new_ids": new_ids,
    }
