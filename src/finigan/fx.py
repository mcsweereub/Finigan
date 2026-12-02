"""Exchange rates: every total is in the home currency, so a NZD or EUR account's rows are converted
at that day's rate when stored (the original amount is kept too).

Rates are the European Central Bank's reference rates through Frankfurter (frankfurter.dev: free,
no key; only the currency codes and dates are sent). They're cached in SQLite, so each day/pair is
fetched once; weekends and holidays use the last working day's rate.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

import httpx

from .store import Store

API = "https://api.frankfurter.dev/v1"
USER_AGENT = "Finigan (personal finance app; exchange rates)"
# Currencies the ECB publishes (Frankfurter's list). Others can't be converted automatically.
CURRENCIES = (
    "GBP", "EUR", "USD", "NZD", "AUD", "CAD", "CHF", "JPY", "SEK", "NOK", "DKK", "PLN", "CZK", "HUF",
    "RON", "BGN", "TRY", "ISK", "ILS", "INR", "CNY", "HKD", "SGD", "KRW", "MYR", "THB", "IDR", "PHP",
    "MXN", "BRL", "ZAR",
)

Fetch = Callable[[str, str, date, date], dict[str, float]]


class FxError(RuntimeError):
    """No rate could be found (message is safe to show)."""


def frankfurter(base: str, quote: str, start: date, end: date) -> dict[str, float]:
    """Daily rates (quote per 1 base) for working days in [start, end]."""
    url = f"{API}/{start.isoformat()}..{end.isoformat()}"
    try:
        r = httpx.get(url, params={"base": base, "symbols": quote}, timeout=20, headers={"User-Agent": USER_AGENT})
        r.raise_for_status()
        data = r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise FxError(f"couldn't fetch {base}->{quote} exchange rates ({type(e).__name__}); are you online?") from e
    return {d: float(v[quote]) for d, v in (data.get("rates") or {}).items() if quote in v}


def _cached(store: Store, base: str, quote: str, start: date, end: date) -> dict[str, float]:
    rows = store.q("SELECT date, rate FROM fx_rates WHERE base = ? AND quote = ? AND date BETWEEN ? AND ?",
                   (base, quote, start.isoformat(), end.isoformat()))
    return {r["date"]: r["rate"] for r in rows}


def rates(store: Store, base: str, quote: str, start: date, end: date, fetch: Fetch | None = None) -> dict[str, float]:
    """A rate for every calendar day in [start, end] (quote per 1 base)."""
    if base == quote:
        return {(start + timedelta(days=i)).isoformat(): 1.0 for i in range((end - start).days + 1)}
    # Start a week early so a weekend at the start still has a previous working day.
    lo = start - timedelta(days=7)
    have = _cached(store, base, quote, lo, end)
    today = date.today()

    def gaps(a: date, b: date) -> list[date]:
        return [a + timedelta(days=i) for i in range((b - a).days + 1)
                if (a + timedelta(days=i)).weekday() < 5 and (a + timedelta(days=i)).isoformat() not in have
                and a + timedelta(days=i) <= today]

    missing = gaps(start, end)
    if not any(d <= start.isoformat() for d in have):  # nothing to carry into the first days yet
        missing = gaps(lo, start - timedelta(days=1)) + missing
    if missing:
        a, b = min(missing), min(max(missing), today)
        got = (fetch or frankfurter)(base, quote, a, b)
        if got:
            # Bank holidays have no rate: store the previous working day's, so they aren't asked for again.
            known = {**have, **got}
            before = [d for d in known if d < a.isoformat()]
            prev = known[max(before)] if before else None
            for i in range((b - a).days + 1):
                d = (a + timedelta(days=i)).isoformat()
                if d in got:
                    prev = got[d]
                elif prev is not None and (a + timedelta(days=i)).weekday() < 5 and d not in have:
                    got[d] = prev
            with store.lock:
                store.db.executemany("INSERT OR REPLACE INTO fx_rates(date, base, quote, rate) VALUES (?,?,?,?)",
                                     [(d, base, quote, v) for d, v in got.items()])
                store.db.commit()
            have.update(got)
    out: dict[str, float] = {}
    last: float | None = None
    for i in range((end - lo).days + 1):
        d = (lo + timedelta(days=i)).isoformat()
        last = have.get(d, last)
        if d >= start.isoformat():
            if last is None:
                raise FxError(f"no {base}->{quote} exchange rate for {d}")
            out[d] = last
    return out


def convert_latest(store: Store, amount: int, currency: str, fetch: Fetch | None = None) -> int:
    home = store.settings()["home_currency"]
    if currency == home or not amount:
        return amount
    r = store.one("SELECT rate FROM fx_rates WHERE base = ? AND quote = ? ORDER BY date DESC LIMIT 1", (currency, home))
    if not r:
        t = date.today()
        try:
            return round(amount * rates(store, currency, home, t, t, fetch)[t.isoformat()])
        except FxError:
            return amount
    return round(amount * r["rate"])


def convert_rows(store: Store, currency: str, rows: list[Any], fetch: Fetch | None = None) -> float | None:
    """Convert importer Rows (amounts in `currency`) to the home currency in place, keeping the
    originals on `orig_amount` / `orig_balance`. Returns the latest rate used (None if same currency)."""
    home = store.settings()["home_currency"]
    for r in rows:
        r.currency = currency
        r.orig_amount = r.amount_p
        r.orig_balance = r.balance_p
        r.fx_rate = 1.0
    if currency == home or not rows:
        return None
    table = rates(store, currency, home, min(r.date for r in rows), max(r.date for r in rows), fetch)
    for r in rows:
        rate = table[r.date.isoformat()]
        r.fx_rate = rate
        r.amount_p = round(r.orig_amount * rate)
        r.balance_p = None if r.orig_balance is None else round(r.orig_balance * rate)
    return table[max(r.date for r in rows).isoformat()]


def reconvert(store: Store, fetch: Fetch | None = None) -> int:
    """After the home currency changes: recompute every row's home amount from its original."""
    home = store.settings()["home_currency"]
    n = 0
    for a in store.accounts(include_archived=True):
        cur = a["currency"]
        span = store.one("SELECT MIN(date) AS lo, MAX(date) AS hi FROM transactions WHERE account_id = ?", (a["id"],))
        if not span or not span["lo"]:
            continue
        table = rates(store, cur, home, date.fromisoformat(span["lo"]), date.fromisoformat(span["hi"]), fetch)
        rows = store.q("SELECT id, date, amount_p, orig_amount, balance_p, orig_balance FROM transactions "
                       "WHERE account_id = ?", (a["id"],))
        with store.lock:
            for t in rows:
                rate = table[t["date"]]
                o = t["orig_amount"] if t["orig_amount"] is not None else t["amount_p"]
                ob = t["orig_balance"] if t["orig_balance"] is not None else t["balance_p"]
                store.db.execute(
                    "UPDATE transactions SET amount_p = ?, balance_p = ?, orig_amount = ?, orig_balance = ?, "
                    "fx_rate = ?, currency = ? WHERE id = ?",
                    (round(o * rate), None if ob is None else round(ob * rate), o, ob, rate, cur, t["id"]),
                )
                n += 1
            store.db.commit()
    return n
