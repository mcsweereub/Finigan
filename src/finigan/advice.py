"""Advice from a model about your finances.

The model gets a summary, never your statements: monthly totals, spending by category, budgets,
recurring bills, goals and the forecast. No account names or numbers, no balances per account,
no transaction descriptions. Merchant names appear only in the recurring list, and only when
`advice_include_merchants` is on. `preview()` returns exactly the text that would be sent.
"""

from __future__ import annotations

from contextvars import ContextVar
from typing import Any

from . import analytics, forecast, llm, settings
from .recurring import detect
from .store import Store, now

SYSTEM = (
    "You are a careful, practical personal finance coach for someone in the UK. You are given a summary "
    "of their finances built from their bank statements (amounts in GBP). Answer their question using "
    "the numbers given; say which numbers you relied on. Be specific: name categories and amounts, "
    "suggest concrete monthly figures. Point out anything in the data that looks risky or unusual. "
    "Don't invent figures that aren't in the summary, and say when the data is too thin to judge. "
    "You are not a regulated financial adviser: for pensions, investments, debt solutions or tax, "
    "give general guidance and say when they should get regulated advice (or use MoneyHelper, which "
    "is free). Keep it under 400 words unless asked for more. Plain text with short headings and "
    "bullet points."
)


SYMBOLS = {"GBP": "£", "EUR": "€", "USD": "US$", "NZD": "NZ$", "AUD": "A$", "CAD": "C$", "JPY": "¥"}
_symbol: ContextVar[str] = ContextVar("symbol", default="£")


def gbp(p: int | float | None) -> str:
    """Money in the home currency (named for history: it uses the home currency's symbol)."""
    if p is None:
        return "n/a"
    v = p / 100
    sym = _symbol.get()
    return f"-{sym}{abs(v):,.0f}" if v < 0 else f"{sym}{v:,.0f}"


def summary(store: Store, *, include_merchants: bool | None = None) -> str:
    s = store.settings()
    _symbol.set(SYMBOLS.get(s["home_currency"], s["home_currency"] + " "))
    include_merchants = s["advice_include_merchants"] if include_merchants is None else include_merchants
    last = analytics.last_data_date(store)
    if not last:
        return "No transactions have been imported yet."
    keys = analytics.month_keys(analytics.mkey(analytics.add_months(last, -6)), analytics.mkey(last))
    mon = analytics.monthly(store, keys)
    lines = [f"Data up to {last.isoformat()} (the latest month is {'partial' if last.day < 28 else 'complete'}). "
             f"All amounts in {s['home_currency']}; accounts in other currencies are converted at the day's rate."]
    lines.append("\nMonthly totals (income / spending / saved+invested / left over):")
    for k in keys:
        m = mon[k]
        lines.append(f"- {k}: {gbp(m['income'])} / {gbp(m['spend'])} / {gbp(m['saving'])} / {gbp(m['left'])}")
    full = keys[:-1] or keys
    cat_avg: dict[str, int] = {}
    for k in full:
        for c, v in mon[k]["categories"].items():
            cat_avg[c] = cat_avg.get(c, 0) + v
    lines.append(f"\nAverage monthly spending by category (over {len(full)} complete months), with budget if set:")
    budgets = {c["name"]: c for c in store.categories()}
    for c, v in sorted(cat_avg.items(), key=lambda x: -x[1]):
        avg = v / len(full)
        if avg < 500:
            continue
        b = budgets.get(c, {}).get("budget_p")
        lines.append(f"- {c} ({budgets.get(c, {}).get('grp', 'Other')}): {gbp(avg)}" + (f" (budget {gbp(b)})" if b else ""))
    cur = mon[keys[-1]]
    if any(b.get("budget_p") for b in budgets.values()):
        lines.append(f"\nThis month so far ({keys[-1]}, up to day {last.day}): spent {gbp(cur['spend'])}.")
    rec = [r for r in detect(store, as_of=last) if r["active"]]
    if rec:
        lines.append("\nRecurring payments detected:")
        for r in rec[:30]:
            who = r["merchant"] if include_merchants else r["category"] or "Payment"
            lines.append(f"- {who} ({r['category']}): {gbp(r['amount_p'])} {r['cadence']}, {r['direction']}, "
                         f"about {gbp(r['annual_p'])} a year")
    f = forecast.forecast(store, months=12)
    if not f.get("empty"):
        t = f["typical"]
        lines.append(
            f"\nTypical month: income {gbp(t['income'])}, bills {gbp(t['bills'])}, subscriptions {gbp(t['subscriptions'])}, "
            f"regular saving {gbp(t['saving'])}, day-to-day spending {gbp(t['variable'])} -> surplus {gbp(t['surplus'])}."
        )
        lines.append(f"Total across accounts now: {gbp(f['start_balance'])}. Forecast lowest point: "
                     f"{gbp(f['lowest']['balance'])} in {f['lowest']['month']} (pessimistic case {gbp(f['lowest_low']['low'])}).")
        plan = f["goals_plan"]
        if plan["goals"]:
            lines.append("\nGoals and planned trips:")
            for g in plan["goals"]:
                when = f"by {g['target_date']}" if g["target_date"] else "no date"
                lines.append(f"- {g['name']} ({g['kind']}): {gbp(g['saved_p'])} of {gbp(g['target_p'])} {when}; "
                             f"needs {gbp(g['monthly_p'])}/month; status {g['status']}")
            lines.append(f"Dated goals need {gbp(plan['needed_p'])}/month against a typical surplus of {gbp(plan['surplus_p'])}.")
    return "\n".join(lines)


def build_prompt(store: Store, question: str, *, include_merchants: bool | None = None) -> str:
    q = question.strip() or "Review my finances: where could I save, and am I on track for my goals?"
    return f"My financial summary:\n\n{summary(store, include_merchants=include_merchants)}\n\nMy question: {q}"


def ask(store: Store, question: str, *, backend: str | None = None, model: str | None = None,
        include_merchants: bool | None = None) -> dict[str, Any]:
    s = store.settings()
    backend = backend or s["advice_backend"]
    model = model or s["advice_model"]
    if (hub := settings.hub_claude_model()) and backend in ("claude_cli", "anthropic"):
        model = hub  # the model MyHub gave Finigan
    prompt = build_prompt(store, question, include_merchants=include_merchants)
    if backend == "copy":
        return {"backend": "copy", "prompt": f"{SYSTEM}\n\n{prompt}", "answer": None}
    answer, error = None, None
    try:
        if backend == "claude_cli":
            answer = llm.claude_cli_message(SYSTEM, prompt, model=model or "sonnet")
        elif backend == "anthropic":
            answer = llm.anthropic_message(model if model.startswith("claude-") else "claude-sonnet-5-5", SYSTEM, prompt)
        elif backend == "ollama":
            answer = llm.ollama_chat(model if ":" in model else s["ollama_model"], SYSTEM, prompt)
        else:
            raise llm.LLMError(f"Unknown advice backend '{backend}'.")
    except llm.LLMError as e:
        error = str(e)
    rid = store.x("INSERT INTO advice(created_at, backend, model, question, answer, error) VALUES (?,?,?,?,?,?)",
                  (now(), backend, model, question[:2000], answer, error))
    return {"id": rid, "backend": backend, "model": model, "answer": answer, "error": error}
