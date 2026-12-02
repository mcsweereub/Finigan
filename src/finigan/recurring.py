"""Find payments that repeat on a schedule (bills, subscriptions, salary) and predict the next ones.

A merchant is recurring when its payments come at a steady interval (weekly, fortnightly, monthly,
quarterly or yearly; at least 70% of the gaps within tolerance) for a steady-ish amount (most
within 25% of the median, so energy bills that move a little still count). You can confirm or
ignore a detected series; confirmed ones are kept even when the pattern is loose.
"""

from __future__ import annotations

from datetime import date, timedelta
from statistics import median
from typing import Any

from .store import Store

CADENCES: list[tuple[str, int, int, int]] = [
    # name, typical days, min gap, max gap
    ("weekly", 7, 5, 9),
    ("fortnightly", 14, 12, 16),
    ("four-weekly", 28, 26, 29),
    ("monthly", 30, 26, 35),
    ("quarterly", 91, 82, 100),
    ("yearly", 365, 340, 390),
]
PER_YEAR = {"weekly": 52, "fortnightly": 26, "four-weekly": 13, "monthly": 12, "quarterly": 4, "yearly": 1}


def add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    days = [31, 29 if y % 4 == 0 and (y % 100 or y % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]
    return date(y, m, min(d.day, days))


def next_after(last: date, cadence: str, days: int) -> date:
    if cadence == "monthly":
        return add_months(last, 1)
    if cadence == "quarterly":
        return add_months(last, 3)
    if cadence == "yearly":
        return add_months(last, 12)
    return last + timedelta(days=days)


def _classify(gaps: list[int]) -> tuple[str, int] | None:
    if not gaps:
        return None
    med = median(gaps)
    for name, typical, lo, hi in CADENCES:
        if lo <= med <= hi:
            ok = sum(1 for g in gaps if lo <= g <= hi)
            if ok / len(gaps) >= 0.7:
                return name, typical
    return None


def detect(store: Store, *, as_of: date | None = None, accounts: list[int] | None = None) -> list[dict[str, Any]]:
    flags = store.recurring_flags()
    where = "t.excluded = 0 AND (c.kind IS NULL OR c.kind != 'transfer')"
    args: list[Any] = []
    if accounts:
        where += f" AND t.account_id IN ({','.join('?' * len(accounts))})"
        args += accounts
    txs = store.tx_with_category(where, args, order="t.date, t.id")
    if not txs:
        return []
    as_of = as_of or date.fromisoformat(max(t["date"] for t in txs))
    groups: dict[tuple[str, bool], list[dict[str, Any]]] = {}
    for t in txs:
        groups.setdefault((t["merchant_key"], t["amount_p"] > 0), []).append(t)
    out = []
    for (key, is_in), items in groups.items():
        state = flags.get(key)
        if state == "ignored" or len(items) < 2:
            continue
        # One payment per day per merchant: several on a day (e.g. TfL) collapse into one.
        by_day: dict[str, int] = {}
        for t in items:
            by_day[t["date"]] = by_day.get(t["date"], 0) + t["amount_p"]
        days = sorted(by_day)
        dates = [date.fromisoformat(d) for d in days]
        amounts = [abs(by_day[d]) for d in days]
        gaps = [(b - a).days for a, b in zip(dates, dates[1:], strict=False)]
        cls = _classify(gaps[-12:])
        if not cls:
            continue
        cadence, typical = cls
        if cadence == "weekly" and len(dates) < 4 or cadence != "yearly" and len(dates) < 3 and state != "confirmed":
            continue
        recent = amounts[-6:]
        med_amt = median(recent)
        steady = sum(1 for a in recent if abs(a - med_amt) <= 0.25 * med_amt) / len(recent)
        if steady < 0.6 and state != "confirmed":
            continue
        last = dates[-1]
        nxt = next_after(last, cadence, typical)
        active = (as_of - last).days <= typical * 1.6 + 5
        last_tx = items[-1]
        kind = "income" if is_in else ("subscription" if last_tx["category"] == "Subscriptions" else "bill")
        out.append({
            "merchant_key": key,
            "merchant": last_tx["merchant"],
            "category": last_tx["category"],
            "category_id": last_tx["category_id"],
            "grp": last_tx["grp"],
            "direction": "in" if is_in else "out",
            "kind": kind,
            "cadence": cadence,
            "interval_days": typical,
            "amount_p": int(round(med_amt)),
            "last_amount_p": amounts[-1],
            "count": len(dates),
            "first_date": days[0],
            "last_date": days[-1],
            "next_date": nxt.isoformat(),
            "annual_p": int(round(med_amt * PER_YEAR[cadence])),
            "active": active,
            "state": state or "detected",
            "steadiness": round(steady, 2),
        })
    out.sort(key=lambda r: (not r["active"], r["direction"] == "in", -r["annual_p"]))
    return out


def occurrences(item: dict[str, Any], start: date, end: date) -> list[date]:
    """Predicted dates of a recurring item in [start, end]."""
    out = []
    d = date.fromisoformat(item["next_date"])
    last = date.fromisoformat(item["last_date"])
    # a payment that's overdue (statement not yet imported) still counts from its expected date
    while d < start:
        last, d = d, next_after(d, item["cadence"], item["interval_days"])
    guard = 0
    while d <= end and guard < 400:
        out.append(d)
        last, d = d, next_after(d, item["cadence"], item["interval_days"])
        guard += 1
    del last
    return out
