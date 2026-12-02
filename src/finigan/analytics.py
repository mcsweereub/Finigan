"""The numbers behind each view. Every function returns plain JSON-able dicts in pence.

Definitions used everywhere (so the views always agree):
  spend    money out (minus refunds) in categories of kind 'spend'; uncategorised counts as spend
  income   money in, in categories of kind 'income'
  saving   money moved to savings / investments outside the tracked accounts (kind 'saving')
  left     income - spend - saving (what stayed in your accounts)
  transfers between your own accounts and excluded transactions count nowhere
"""

from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date, timedelta
from statistics import median
from typing import Any

from . import splits
from .categories import GROUP_ORDER, GROUP_SLOT
from .recurring import add_months, detect, occurrences
from .store import Store

SPEND_GROUPS = [g for g in GROUP_ORDER if g not in ("Income", "Savings", "Transfers")]


def mkey(d: date | str) -> str:
    return (d if isinstance(d, str) else d.isoformat())[:7]


def month_start(key: str) -> date:
    return date(int(key[:4]), int(key[5:7]), 1)


def month_end(key: str) -> date:
    d = month_start(key)
    return d.replace(day=calendar.monthrange(d.year, d.month)[1])


def month_keys(first: str, last: str) -> list[str]:
    out, d = [], month_start(first)
    while mkey(d) <= last:
        out.append(mkey(d))
        d = add_months(d, 1)
    return out


def last_data_date(store: Store, accounts: list[int] | None = None) -> date | None:
    where, args = _acct_where(accounts)
    r = store.one(f"SELECT MAX(date) AS d FROM transactions t WHERE t.excluded = 0 {where}", args)
    return date.fromisoformat(r["d"]) if r and r["d"] else None


def _acct_where(accounts: list[int] | None) -> tuple[str, list[Any]]:
    if not accounts:
        return "", []
    return f"AND t.account_id IN ({','.join('?' * len(accounts))})", list(accounts)


def ledger(store: Store, start: date | None = None, end: date | None = None,
           accounts: list[int] | None = None) -> list[dict[str, Any]]:
    """Transactions that count (not excluded, not transfers), each with `kind` and `grp` filled."""
    where = "t.excluded = 0"
    args: list[Any] = []
    if start:
        where += " AND t.date >= ?"
        args.append(start.isoformat())
    if end:
        where += " AND t.date <= ?"
        args.append(end.isoformat())
    w, a = _acct_where(accounts)
    rows = splits.expand(store, store.tx_with_category(where + " " + w, args + a, order="t.date, t.id"))
    out = []
    for t in rows:
        if t["kind"] == "transfer":
            continue
        t["kind"] = t["kind"] or "spend"
        t["grp"] = t["grp"] or "Other"
        t["category"] = t["category"] or "Uncategorised"
        if t["category"] == "Uncategorised" and t["amount_p"] > 0:
            t["kind"] = "income"  # unknown money in (a friend paying you back) isn't negative spending
        out.append(t)
    return out


def _value(t: dict[str, Any]) -> int:
    """Positive pence for the transaction's own kind: spend/saving = money out, income = money in."""
    return t["amount_p"] if t["kind"] == "income" else -t["amount_p"]


def monthly(store: Store, keys: list[str], accounts: list[int] | None = None) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {
        k: {"income": 0, "spend": 0, "saving": 0, "groups": defaultdict(int), "categories": defaultdict(int)} for k in keys
    }
    if not keys:
        return out
    for t in ledger(store, month_start(keys[0]), month_end(keys[-1]), accounts):
        m = out.get(mkey(t["date"]))
        if m is None:
            continue
        v = _value(t)
        m[t["kind"]] += v
        if t["kind"] == "spend":
            m["groups"][t["grp"]] += v
            m["categories"][t["category"]] += v
    for m in out.values():
        m["left"] = m["income"] - m["spend"] - m["saving"]
        m["groups"] = dict(m["groups"])
        m["categories"] = dict(m["categories"])
    return out


def _pct(a: float, b: float) -> float | None:
    return None if not b else round((a - b) / abs(b) * 100, 1)


def _categories_meta(store: Store) -> dict[str, dict[str, Any]]:
    return {c["name"]: c for c in store.categories()}


def groups_meta() -> list[dict[str, Any]]:
    return [{"name": g, "slot": s} for g, s in GROUP_SLOT.items()]


# -- overview ----------------------------------------------------------------------------------
def overview(store: Store, month: str | None = None, accounts: list[int] | None = None) -> dict[str, Any]:
    last = last_data_date(store, accounts)
    if not last:
        return {"empty": True}
    s = store.settings()
    latest = mkey(last)
    if month is None:
        month = latest
        # In the first days of a month there's almost nothing to show: open the last full month.
        prev_key = mkey(add_months(month_start(latest), -1))
        if last.day < 5 and store.one("SELECT 1 FROM transactions WHERE date LIKE ? LIMIT 1", (prev_key + "%",)):
            month = prev_key
    first_key = mkey(add_months(month_start(month), -12))
    keys = month_keys(first_key, month)
    mon = monthly(store, keys, accounts)
    cur, prev = mon[month], mon[keys[-2]]
    days_in = calendar.monthrange(month_start(month).year, month_start(month).month)[1]
    is_current = latest == month
    day_now = last.day if is_current else days_in

    # Budgets only mean something against the categories they cover: when any are set, the pace
    # chart, the hero figure and "bills still due" all count budgeted categories only.
    cats = _categories_meta(store)
    budgeted = {n for n, c in cats.items() if c["kind"] == "spend" and c["budget_p"]}
    budget_total = sum(cats[n]["budget_p"] for n in budgeted)
    scoped = (lambda t: t["category"] in budgeted) if budgeted else (lambda t: True)

    # Cumulative spend by day: this month vs the typical month (median of earlier months per day).
    hist_keys = [k for k in keys[:-1] if mon[k]["spend"] or mon[k]["income"]][-int(s["history_months"]):]
    wanted = set(hist_keys) | {month, keys[-2]}
    daily_all: dict[str, list[int]] = {k: [0] * 32 for k in wanted}
    daily: dict[str, list[int]] = {k: [0] * 32 for k in wanted}
    for t in ledger(store, month_start(min(wanted)), month_end(month), accounts):
        k = mkey(t["date"])
        if k in daily and t["kind"] == "spend":
            d, v = int(t["date"][8:10]), _value(t)
            daily_all[k][d] += v
            if scoped(t):
                daily[k][d] += v

    def cumulative(k: str, src: dict[str, list[int]]) -> list[int]:
        out, run = [], 0
        for d in range(1, 32):
            run += src[k][d]
            out.append(run)
        return out

    cur_cum = cumulative(month, daily)
    hist_cum = [cumulative(k, daily) for k in hist_keys]
    typical_cum = [int(median(c[d] for c in hist_cum)) if hist_cum else None for d in range(31)]
    pace = [
        {"day": d + 1, "actual": cur_cum[d] if d < day_now else None, "typical": typical_cum[d],
         "budget": round(budget_total * (d + 1) / days_in) if budget_total else None}
        for d in range(days_in)
    ]
    prev_same_day = cumulative(keys[-2], daily_all)[min(day_now, 31) - 1]
    spent_ref = cur_cum[day_now - 1]

    # Budgets: every category with a budget or spending this month.
    typical_cat: dict[str, int] = {}
    for name in cats:
        vals = [mon[k]["categories"].get(name, 0) for k in hist_keys]
        typical_cat[name] = int(median(vals)) if vals else 0
    budgets = []
    for name, c in cats.items():
        if c["kind"] != "spend":
            continue
        spent = cur["categories"].get(name, 0)
        if not c["budget_p"] and not spent:
            continue
        budgets.append({"category": name, "category_id": c["id"], "grp": c["grp"], "spent_p": spent,
                        "budget_p": c["budget_p"], "typical_p": typical_cat.get(name, 0),
                        "pct": round(spent / c["budget_p"] * 100, 1) if c["budget_p"] else None})
    budgets.sort(key=lambda b: (b["budget_p"] is None, -(b["pct"] or 0), -b["spent_p"]))

    # Upcoming: recurring payments and goal dates in the next 30 days.
    rec = [r for r in detect(store, as_of=last, accounts=accounts) if r["active"]]
    horizon = last + timedelta(days=30)
    upcoming = []
    for r in rec:
        for d in occurrences(r, last + timedelta(days=1), horizon):
            upcoming.append({"date": d.isoformat(), "merchant": r["merchant"], "amount_p": r["amount_p"],
                             "direction": r["direction"], "kind": r["kind"], "category": r["category"], "grp": r["grp"]})
    for g in store.goals():
        if g["target_date"] and last.isoformat() < g["target_date"] <= (last + timedelta(days=60)).isoformat():
            upcoming.append({"date": g["target_date"], "merchant": g["name"], "amount_p": g["target_p"], "direction": "out",
                             "kind": "goal", "category": g["category"], "grp": "Travel" if g["kind"] == "trip" else "Other"})
    upcoming.sort(key=lambda u: u["date"])
    bills_left = sum(u["amount_p"] for u in upcoming if u["direction"] == "out" and u["kind"] != "goal"
                     and u["date"] <= month_end(month).isoformat() and (not budgeted or u["category"] in budgeted)) if is_current else 0

    reference = budget_total or (typical_cum[days_in - 1] if typical_cum and typical_cum[days_in - 1] else 0)
    left_to_spend = reference - spent_ref if reference else None
    days_left = max(0, days_in - day_now)

    accts = store.accounts()
    if accounts:
        accts = [a for a in accts if a["id"] in accounts]
    series = [{"month": k, "spend": mon[k]["spend"], "income": mon[k]["income"], "left": mon[k]["left"]} for k in keys]
    return {
        "empty": False,
        "month": month,
        "latest_month": latest,
        "scope": "budgeted" if budgeted else "all",
        "spent_ref": spent_ref,
        "budgeted_count": len(budgeted),
        "months_available": month_keys(mkey(store.date_range()[0] or month), mkey(last)),
        "last_date": last.isoformat(),
        "days_old": (date.today() - last).days,
        "is_current": is_current,
        "day": day_now,
        "days_in_month": days_in,
        "kpis": {
            "spend": cur["spend"], "spend_prev": prev["spend"], "spend_prev_same_day": prev_same_day,
            "income": cur["income"], "income_prev": prev["income"],
            "left": cur["left"], "left_prev": prev["left"],
            "saving": cur["saving"],
            "savings_rate": round((cur["income"] - cur["spend"]) / cur["income"] * 100, 1) if cur["income"] > 0 else None,
            "balance": sum(a["balance_p"] for a in accts),
        },
        "series": series,
        "pace": pace,
        "budget_total": budget_total or None,
        "reference": "budget" if budget_total else "typical",
        "left_to_spend": left_to_spend,
        "per_day": int(left_to_spend / days_left) if left_to_spend is not None and days_left else None,
        "days_left": days_left,
        "bills_left": bills_left,
        "budgets": budgets,
        "upcoming": upcoming[:25],
        "groups": cur["groups"],
        "accounts": [{"id": a["id"], "name": a["name"], "kind": a["kind"], "balance_p": a["balance_p"],
                      "last_date": a["last_date"]} for a in accts],
    }


# -- spending ----------------------------------------------------------------------------------
def spending(store: Store, start: date, end: date, accounts: list[int] | None = None,
             group: str | None = None, category: str | None = None) -> dict[str, Any]:
    keys = month_keys(mkey(start), mkey(end))
    rows = [t for t in ledger(store, start, end, accounts) if t["kind"] == "spend"]
    span = (end - start).days + 1
    # Compare with the same length of time before, but only when the data covers (most of) it.
    first = store.date_range()[0]
    covered = bool(first) and date.fromisoformat(first) <= start - timedelta(days=int(span * 0.9))
    prev_rows = [t for t in ledger(store, start - timedelta(days=span), start - timedelta(days=1), accounts)
                 if t["kind"] == "spend"] if covered else []

    def keep(t: dict[str, Any]) -> bool:
        return (not group or t["grp"] == group) and (not category or t["category"] == category)

    by_month: dict[str, dict[str, int]] = {k: defaultdict(int) for k in keys}
    level = "category" if group else "grp"
    for t in rows:
        if keep(t):
            by_month[mkey(t["date"])][t[level]] += _value(t)

    def totals(items: list[dict[str, Any]], field: str) -> dict[str, int]:
        out: dict[str, int] = defaultdict(int)
        for t in items:
            if keep(t):
                out[t[field]] += _value(t)
        return out

    cat_now, cat_prev = totals(rows, "category"), totals(prev_rows, "category")
    meta = _categories_meta(store)
    months_n = max(1, len(keys))
    by_category = sorted(
        ({"category": k, "grp": meta.get(k, {}).get("grp", "Other"), "total_p": v,
          "prev_p": cat_prev.get(k, 0) if covered else None,
          "monthly_p": round(v / months_n), "budget_p": meta.get(k, {}).get("budget_p"),
          "count": sum(1 for t in rows if t["category"] == k and keep(t))}
         for k, v in cat_now.items() if v > 0),
        key=lambda r: -r["total_p"],
    )
    merchants: dict[str, dict[str, Any]] = {}
    for t in rows:
        if not keep(t):
            continue
        m = merchants.setdefault(t["merchant_key"], {"merchant_key": t["merchant_key"], "merchant": t["merchant"], "category": t["category"], "grp": t["grp"],
                                                     "total_p": 0, "count": 0})
        m["total_p"] += _value(t)
        m["count"] += 1
    by_merchant = sorted((m for m in merchants.values() if m["total_p"] > 0), key=lambda m: -m["total_p"])[:20]
    daily: dict[str, dict[str, int]] = {}
    for t in rows:
        if keep(t):
            d = daily.setdefault(t["date"], {"all": 0, "day_to_day": 0})
            v = _value(t)
            d["all"] += v
            if t["grp"] not in ("Bills", "Finance"):
                d["day_to_day"] += v
    total = sum(cat_now.values())  # net of refunds, like every other view
    prev_total = sum(cat_prev.values())
    return {
        "from": start.isoformat(), "to": end.isoformat(), "level": level, "group": group, "category": category,
        "total_p": total, "prev_total_p": prev_total if covered else None,
        "change_pct": _pct(total, prev_total) if covered else None,
        "monthly_avg_p": round(total / months_n),
        "by_month": [{"month": k, "values": dict(by_month[k])} for k in keys],
        "by_category": by_category,
        "by_merchant": by_merchant,
        "daily": [{"date": k, **v} for k, v in sorted(daily.items())],
    }


# -- cash flow ---------------------------------------------------------------------------------
def cashflow(store: Store, start: date, end: date, accounts: list[int] | None = None) -> dict[str, Any]:
    keys = month_keys(mkey(start), mkey(end))
    mon = monthly(store, keys, accounts)
    months = []
    for k in keys:
        m = mon[k]
        months.append({"month": k, "income": m["income"], "spend": m["spend"], "saving": m["saving"], "left": m["left"],
                       "groups": m["groups"],
                       "savings_rate": round((m["income"] - m["spend"]) / m["income"] * 100, 1) if m["income"] > 0 else None})
    # Sankey: income sources -> where it went (groups, saved, kept) -> top categories.
    rows = ledger(store, start, end, accounts)
    src: dict[str, int] = defaultdict(int)
    grp: dict[str, int] = defaultdict(int)
    cat: dict[tuple[str, str], int] = defaultdict(int)
    saving = 0
    for t in rows:
        v = _value(t)
        if t["kind"] == "income":
            src[t["category"]] += v
        elif t["kind"] == "saving":
            saving += v
        else:
            grp[t["grp"]] += v
            cat[(t["grp"], t["category"])] += v
    income = sum(v for v in src.values() if v > 0)
    spend = sum(grp.values())
    nodes: list[dict[str, Any]] = []
    links: list[dict[str, Any]] = []
    for name, v in sorted(src.items(), key=lambda x: -x[1]):
        if v > 0:
            nodes.append({"id": f"in:{name}", "label": name, "column": 0, "grp": "Income"})
    shortfall = spend + max(saving, 0) - income
    if shortfall > 0:
        nodes.append({"id": "in:balance", "label": "From your balance", "column": 0, "grp": "Other"})
    nodes.append({"id": "pool", "label": "Money in", "column": 1, "grp": "Income"})
    for name, v in src.items():
        if v > 0:
            links.append({"source": f"in:{name}", "target": "pool", "value": v})
    if shortfall > 0:
        links.append({"source": "in:balance", "target": "pool", "value": shortfall})
    for g in SPEND_GROUPS:
        if grp.get(g, 0) > 0:
            nodes.append({"id": f"g:{g}", "label": g, "column": 2, "grp": g})
            links.append({"source": "pool", "target": f"g:{g}", "value": grp[g]})
            items = sorted(((c, v) for (gg, c), v in cat.items() if gg == g and v > 0), key=lambda x: -x[1])
            top, rest = items[:4], items[4:]
            for c, v in top:
                nodes.append({"id": f"c:{c}", "label": c, "column": 3, "grp": g})
                links.append({"source": f"g:{g}", "target": f"c:{c}", "value": v})
            if rest:
                nodes.append({"id": f"c:other:{g}", "label": f"Other {g.lower()}", "column": 3, "grp": g})
                links.append({"source": f"g:{g}", "target": f"c:other:{g}", "value": sum(v for _, v in rest)})
    if saving > 0:
        nodes.append({"id": "g:Saved", "label": "Saved & invested", "column": 2, "grp": "Savings"})
        links.append({"source": "pool", "target": "g:Saved", "value": saving})
    kept = income - spend - max(saving, 0)
    # Transfers into your own savings accounts aren't spending, but they are saving: net them here.
    sql = ("SELECT COALESCE(SUM(t.amount_p), 0) AS v FROM transactions t JOIN accounts a ON a.id = t.account_id "
           "WHERE a.kind = 'savings' AND t.transfer_id IS NOT NULL AND t.excluded = 0 AND t.date BETWEEN ? AND ?")
    args: list[Any] = [start.isoformat(), end.isoformat()]
    if accounts:
        sql += f" AND t.account_id IN ({','.join('?' * len(accounts))})"
        args += accounts
    to_savings = int((store.one(sql, args) or {"v": 0})["v"])
    if kept > 0:
        nodes.append({"id": "g:Kept", "label": "Kept in accounts", "column": 2, "grp": "Other"})
        links.append({"source": "pool", "target": "g:Kept", "value": kept})
    return {"from": start.isoformat(), "to": end.isoformat(), "months": months,
            "totals": {"income": income, "spend": spend, "saving": saving, "left": income - spend - saving,
                       "to_savings": to_savings},
            "sankey": {"nodes": nodes, "links": links}}


# -- balances ----------------------------------------------------------------------------------
def balances(store: Store, months: int = 12, accounts: list[int] | None = None) -> dict[str, Any]:
    last = last_data_date(store, accounts)
    if not last:
        return {"months": [], "accounts": []}
    keys = month_keys(mkey(add_months(last, -(months - 1))), mkey(last))
    accts = [a for a in store.accounts() if not accounts or a["id"] in accounts]
    out = []
    for k in keys:
        on = min(month_end(k), last).isoformat()
        vals = {}
        for a in accts:
            if a["first_date"] and a["first_date"] <= on:
                vals[str(a["id"])] = store.account_balance(a["id"], a, on=on)
        out.append({"month": k, "values": vals, "total": sum(vals.values())})
    return {"months": out, "accounts": [{"id": a["id"], "name": a["name"], "kind": a["kind"]} for a in accts]}
