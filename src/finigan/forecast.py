"""Forecast the next months and plan money for goals and trips.

Each future month =
  income      recurring income (salary...) on its schedule + the median of other income
  bills       recurring payments out on their schedule (rent, energy, subscriptions...)
  saving      recurring transfers to savings / investments outside the tracked accounts
  day-to-day  the median month of everything else you spent (last `history_months` months)
  planned     goals and trips you've dated (their full cost lands in their month)

The balance band is p10-p90: the spread of past day-to-day months, widening with sqrt(months).
Goals: what each needs per month to reach its target by its date, whether the typical surplus
covers all of them, and how far behind or ahead each one is.
"""

from __future__ import annotations

import calendar
import math
from datetime import date
from statistics import median, pstdev
from typing import Any

from .analytics import _value, last_data_date, ledger, mkey, month_end, month_keys, month_start
from .recurring import add_months, detect, occurrences
from .store import Store

Z90 = 1.2816  # p10 / p90 of a normal distribution


def forecast(store: Store, months: int | None = None, accounts: list[int] | None = None) -> dict[str, Any]:
    last = last_data_date(store, accounts)
    if not last:
        return {"empty": True}
    s = store.settings()
    horizon = int(months or s["forecast_months"])
    hist_n = int(s["history_months"])
    cur_key = mkey(last)
    hist_keys = month_keys(mkey(add_months(last, -hist_n)), mkey(add_months(last, -1)))

    rec = [r for r in detect(store, as_of=last, accounts=accounts) if r["active"]]
    rec_out_keys = {r["merchant_key"] for r in rec if r["direction"] == "out"}
    rec_in_keys = {r["merchant_key"] for r in rec if r["direction"] == "in"}

    # Day-to-day and other income per past month, without the recurring merchants.
    var_by_month = {k: 0 for k in hist_keys}
    var_groups: dict[str, dict[str, int]] = {k: {} for k in hist_keys}
    other_in = {k: 0 for k in hist_keys}
    cur_var = 0
    for t in ledger(store, month_start(hist_keys[0]) if hist_keys else month_start(cur_key), last, accounts):
        k = mkey(t["date"])
        if t["kind"] == "spend" and t["merchant_key"] not in rec_out_keys:
            if k in var_by_month:
                var_by_month[k] += _value(t)
                var_groups[k][t["grp"]] = var_groups[k].get(t["grp"], 0) + _value(t)
            elif k == cur_key:
                cur_var += _value(t)
        elif t["kind"] == "income" and t["merchant_key"] not in rec_in_keys and k in other_in:
            other_in[k] += _value(t)
    var_vals = [v for v in var_by_month.values()] or [0]
    variable = int(median(var_vals))
    sigma = pstdev(var_vals) if len(var_vals) > 1 else variable * 0.15
    groups_all = {g for m in var_groups.values() for g in m}
    var_by_group = {g: int(median([var_groups[k].get(g, 0) for k in hist_keys])) for g in groups_all} if hist_keys else {}
    other_income = int(median(other_in.values())) if other_in else 0

    accts = [a for a in store.accounts() if not accounts or a["id"] in accounts]
    start_balance = sum(a["balance_p"] for a in accts)
    goals = store.goals()
    saving_cats = {c["name"] for c in store.categories() if c["kind"] == "saving"}

    rec_month = {"income": 0, "bills": 0, "subscriptions": 0, "saving": 0}
    for r in rec:
        per_month = r["annual_p"] / 12
        if r["direction"] == "in":
            rec_month["income"] += per_month
        elif r["category"] in saving_cats:
            rec_month["saving"] += per_month
        elif r["kind"] == "subscription":
            rec_month["subscriptions"] += per_month
        else:
            rec_month["bills"] += per_month
    typical = {k: int(v) for k, v in rec_month.items()}
    typical["income"] += other_income
    typical["variable"] = variable
    typical["surplus"] = typical["income"] - typical["bills"] - typical["subscriptions"] - typical["saving"] - variable

    out_months = []
    bal = start_balance
    var_acc = 0.0
    earmarked = sum(g["saved_p"] for g in goals)
    plan = plan_goals(store, last=last, goals=goals, surplus=typical["surplus"])
    contrib = {row["month"]: row for row in plan["schedule"]}
    for i in range(horizon + 1):
        k = mkey(add_months(month_start(cur_key), i))
        end = month_end(k)
        # i == 0 is the rest of the current month (after the last statement date)
        first_day = date.fromordinal(last.toordinal() + 1) if i == 0 else month_start(k)
        inc = bills = subs = saving = 0
        items = []
        for r in rec:
            for d in occurrences(r, first_day, end):
                if r["direction"] == "in":
                    inc += r["amount_p"]
                elif r["category"] in saving_cats:
                    saving += r["amount_p"]
                elif r["kind"] == "subscription":
                    subs += r["amount_p"]
                else:
                    bills += r["amount_p"]
                if r["direction"] == "out" and (r["cadence"] in ("quarterly", "yearly") or r["amount_p"] >= 50000):
                    items.append({"date": d.isoformat(), "label": r["merchant"], "amount_p": r["amount_p"], "kind": r["kind"]})
        if i == 0:
            dim = calendar.monthrange(last.year, last.month)[1]
            remaining = (dim - last.day) / dim
            var = max(0, int(variable - cur_var)) if variable > cur_var else int(variable * remaining * 0.25)
            inc += int(other_income * remaining)
        else:
            var = variable
            inc += other_income
        planned = 0
        for g in goals:
            if g["target_date"] and g["kind"] != "emergency" and mkey(g["target_date"]) == k and g["target_date"] > last.isoformat():
                planned += g["target_p"]
                items.append({"date": g["target_date"], "label": g["name"], "amount_p": g["target_p"], "kind": "goal"})
        net = inc - bills - subs - saving - var - planned
        bal += net
        var_acc += (sigma ** 2) * (1 if i else 0.5)
        spread = Z90 * math.sqrt(var_acc)
        c = contrib.get(k)
        earmarked += (c["total_p"] if c else 0) - planned
        earmarked = max(0, earmarked)
        out_months.append({
            "month": k, "partial": i == 0, "income": inc, "bills": bills, "subscriptions": subs, "saving": saving,
            "variable": var, "planned": planned, "net": net, "balance": bal,
            "low": int(bal - spread), "high": int(bal + spread), "earmarked": earmarked,
            "items": sorted(items, key=lambda x: x["date"]),
        })

    hist_bal = []
    for k in month_keys(mkey(add_months(last, -12)), cur_key):
        on = min(month_end(k), last).isoformat()
        hist_bal.append({"month": k, "balance": sum(store.account_balance(a["id"], a, on=on) for a in accts
                                                       if a["first_date"] and a["first_date"] <= on)})
    lowest = min(out_months, key=lambda m: m["balance"])
    lowest_low = min(out_months, key=lambda m: m["low"])
    warn = int(s["low_balance_warning"])
    return {
        "empty": False,
        "as_of": last.isoformat(),
        "start_balance": start_balance,
        "months": out_months,
        "history": hist_bal,
        "typical": typical,
        "variable_by_group": var_by_group,
        "sigma": int(sigma),
        "lowest": {"month": lowest["month"], "balance": lowest["balance"]},
        "lowest_low": {"month": lowest_low["month"], "low": lowest_low["low"]},
        "below_warning": [m["month"] for m in out_months if m["low"] < warn],
        "warning_level": warn,
        "recurring_count": len(rec),
        "goals_plan": plan,
    }


def plan_goals(store: Store, *, last: date | None = None, goals: list[dict[str, Any]] | None = None,
               surplus: int | None = None, months: int = 12) -> dict[str, Any]:
    last = last or last_data_date(store) or date.today()
    goals = goals if goals is not None else store.goals()
    if surplus is None:
        surplus = _typical_surplus(store, last)
    rows = []
    for g in goals:
        saved = g["saved_p"]
        remaining = max(0, g["target_p"] - saved)
        row: dict[str, Any] = {"id": g["id"], "name": g["name"], "kind": g["kind"], "target_p": g["target_p"],
                               "saved_p": saved, "remaining_p": remaining, "target_date": g["target_date"],
                               "priority": g["priority"], "pct": round(saved / g["target_p"] * 100, 1) if g["target_p"] else 100}
        if g["target_date"]:
            td = date.fromisoformat(g["target_date"])
            n = max(1, (td.year - last.year) * 12 + td.month - last.month)
            row["months_left"] = n if td > last else 0
            row["monthly_p"] = math.ceil(remaining / n) if td > last and remaining else 0
            start = date.fromisoformat(g["start_date"])
            total_days = max(1, (td - start).days)
            expected = g["target_p"] * min(1, max(0, (last - start).days / total_days))
            row["expected_p"] = int(expected)
            row["status"] = ("done" if remaining == 0 else "overdue" if td <= last
                             else "ahead" if saved >= expected * 1.05 else "on track" if saved >= expected * 0.9 else "behind")
        else:
            row.update(months_left=None, monthly_p=0, expected_p=None, status="done" if remaining == 0 else "open")
        rows.append(row)
    dated_need = sum(r["monthly_p"] for r in rows)
    free = surplus - dated_need
    # Open-ended goals (emergency fund...) share what's left by priority, at most what they still need.
    pool = max(0, free)
    for r in sorted((r for r in rows if not r["target_date"] and r["remaining_p"]), key=lambda r: r["priority"]):
        give = min(pool, r["remaining_p"])
        r["monthly_p"] = give
        r["months_left"] = math.ceil(r["remaining_p"] / give) if give else None
        pool -= give
    schedule = []
    left = {r["id"]: r["remaining_p"] for r in rows}
    # From the current month up to (not including) each goal's target month, matching months_left.
    for i in range(months):
        k = mkey(add_months(month_start(mkey(last)), i))
        parts = {}
        for r in rows:
            if not r["monthly_p"] or left[r["id"]] <= 0:
                continue
            if r["target_date"] and k >= mkey(r["target_date"]):
                continue
            amt = min(r["monthly_p"], left[r["id"]])
            left[r["id"]] -= amt
            parts[str(r["id"])] = amt
        schedule.append({"month": k, "parts": parts, "total_p": sum(parts.values())})
    return {"surplus_p": surplus, "needed_p": dated_need, "free_p": free, "affordable": free >= 0,
            "goals": rows, "schedule": schedule}


def _typical_surplus(store: Store, last: date) -> int:
    n = int(store.settings()["history_months"])
    keys = month_keys(mkey(add_months(last, -n)), mkey(add_months(last, -1)))
    if not keys:
        return 0
    totals = {k: 0 for k in keys}
    for t in ledger(store, month_start(keys[0]), month_end(keys[-1])):
        k = mkey(t["date"])
        if k in totals:
            totals[k] += t["amount_p"] if t["kind"] != "saving" else 0
    return int(median(totals.values()))
