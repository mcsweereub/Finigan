from __future__ import annotations

from datetime import date

from finigan import analytics, forecast
from finigan.recurring import detect, occurrences

from .conftest import DEMO_END


def test_demo_loads_three_formats(demo_store):
    accts = {a["name"]: a for a in demo_store.accounts()}
    assert set(accts) == {"Demo current account", "Demo credit card", "Demo easy-access saver"}
    assert all(a["tx_count"] > 10 for a in accts.values())
    assert accts["Demo credit card"]["total_p"] <= 0  # purchases were flipped to money out


def test_recurring_detects_bills_and_salary(demo_store):
    rec = {r["merchant"]: r for r in detect(demo_store)}
    assert rec["Netflix"]["cadence"] == "monthly" and rec["Netflix"]["kind"] == "subscription"
    assert rec["J Smith Lettings Rent"]["amount_p"] == 125000
    salary = next(r for r in rec.values() if r["category"] == "Salary")
    assert salary["direction"] == "in"
    assert not any(r["merchant"].startswith("TfL") for r in rec.values() if r["cadence"] == "monthly")


def test_occurrences_follow_cadence():
    item = {"next_date": "2026-12-09", "last_date": "2026-11-09", "cadence": "monthly", "interval_days": 30}
    assert occurrences(item, date(2026, 12, 1), date(2027, 2, 28)) == [date(2026, 12, 9), date(2027, 1, 9), date(2027, 2, 9)]


def test_totals_agree_across_views(demo_store):
    start, end = date(2026, 6, 1), date(2026, 8, 31)
    sp = analytics.spending(demo_store, start, end)
    cf = analytics.cashflow(demo_store, start, end)
    assert sp["total_p"] == cf["totals"]["spend"] == sum(m["spend"] for m in cf["months"])
    links = cf["sankey"]["links"]
    into_pool = sum(link["value"] for link in links if link["target"] == "pool")
    out_of_pool = sum(link["value"] for link in links if link["source"] == "pool")
    assert into_pool == out_of_pool


def test_overview_and_pace(demo_store):
    o = analytics.overview(demo_store)
    assert o["month"] == DEMO_END.isoformat()[:7] and len(o["pace"]) == 30
    assert o["scope"] == "budgeted" and o["pace"][-1]["actual"] == o["spent_ref"] <= o["kpis"]["spend"]
    assert o["left_to_spend"] == o["budget_total"] - o["spent_ref"]
    assert o["reference"] == "budget" and o["budget_total"] > 0
    assert all(b["budget_p"] or b["spent_p"] for b in o["budgets"])


def test_forecast_and_goals(demo_store):
    f = forecast.forecast(demo_store, months=12)
    assert len(f["months"]) == 13 and f["months"][0]["partial"]
    assert all(m["low"] <= m["balance"] <= m["high"] for m in f["months"])
    assert f["typical"]["income"] > f["typical"]["bills"]
    plan = f["goals_plan"]
    lisbon = next(g for g in plan["goals"] if g["name"].startswith("Lisbon"))
    assert lisbon["monthly_p"] * lisbon["months_left"] >= lisbon["remaining_p"]
    emergency = next(g for g in plan["goals"] if g["kind"] == "emergency")
    assert emergency["target_date"] is None
    # planned trips land in their month
    trip_month = lisbon["target_date"][:7]
    assert next(m for m in f["months"] if m["month"] == trip_month)["planned"] >= lisbon["target_p"]


def test_first_days_of_a_month_open_the_last_full_month(store, account):
    from finigan.ingest import import_statement

    import_statement(store, account, "a.csv", "Date,Description,Amount\n15/10/2026,TESCO,-20\n02/11/2026,TESCO,-5\n")
    o = analytics.overview(store)
    assert o["month"] == "2026-10" and o["latest_month"] == "2026-11"
    assert analytics.overview(store, "2026-11")["is_current"]


def test_no_comparison_without_earlier_data(demo_store):
    s = analytics.spending(demo_store, date(2026, 1, 1), date(2026, 11, 30))
    assert s["change_pct"] is None and s["by_category"][0]["prev_p"] is None
    s2 = analytics.spending(demo_store, date(2026, 9, 1), date(2026, 11, 30))
    assert s2["change_pct"] is not None
