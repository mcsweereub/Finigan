import { useState } from "react";
import type { Shell } from "../App";
import { useApi, useLoad } from "../api";
import { ACCENT, ChartCard, DataTable, groupColor, LineChart, MeterList, MUTED, SegmentedBar, SPEND_GROUPS, StatTile } from "../charts";
import { change, day, gbp, gbpSigned, monthLong, monthShort, pct } from "../format";
import { ErrorNote, PageHead } from "../ui";

const fmt = (v: number) => gbp(Math.round(v * 100));

export function OverviewView({ shell }: { shell: Shell }) {
  const api = useApi();
  const [month, setMonth] = useState<string | null>(null);
  const { data: o, error, loading } = useLoad(() => api.overview({ month: month ?? undefined }), [month, shell.version]);
  if (!o) return <ErrorNote error={error} />;
  if (o.empty) return <p>No transactions yet.</p>;

  const idx = o.months_available.indexOf(o.month);
  const prevM = idx > 0 ? o.months_available[idx - 1] : null;
  const nextM = idx >= 0 && idx < o.months_available.length - 1 ? o.months_available[idx + 1] : null;
  const k = o.kpis;
  const reference = o.budget_total ?? o.pace[o.pace.length - 1]?.typical ?? null;
  const over = o.left_to_spend != null && o.left_to_spend < 0;
  const last12 = o.series.slice(-12);

  const pace = o.pace;
  const paceSeries = [
    { id: "actual", label: monthShort(o.month), color: ACCENT, values: pace.map((p) => (p.actual == null ? null : p.actual / 100)), emphasis: "main" as const },
    { id: "typical", label: "Typical month", color: MUTED, values: pace.map((p) => (p.typical == null ? null : p.typical / 100)), emphasis: "context" as const },
    ...(o.budget_total
      ? [{ id: "budget", label: "Budget pace", color: "var(--fin-fg-soft)", values: pace.map((p) => (p.budget == null ? null : p.budget / 100)), emphasis: "context" as const }]
      : []),
  ];
  const groups = SPEND_GROUPS.map((g) => ({ key: g, label: g, value: Math.max(0, o.groups[g] ?? 0), color: groupColor(g) }));

  return (
    <div className={loading ? "is-loading" : ""}>
      <PageHead
        title={monthLong(o.month)}
        sub={o.is_current ? `Up to ${day(o.last_date)}, day ${o.day} of ${o.days_in_month}` : "Complete month"}
      >
        <button onClick={() => prevM && setMonth(prevM)} disabled={!prevM} aria-label="Previous month">
          ◀
        </button>
        <button onClick={() => nextM && setMonth(nextM)} disabled={!nextM} aria-label="Next month">
          ▶
        </button>
      </PageHead>
      {o.month !== o.latest_month && o.month === o.months_available[o.months_available.length - 2] && (
        <div className="fin-banner fin-banner-info">
          {monthLong(o.latest_month)} has only just started, so this is the last full month.{" "}
          <button className="fin-link" onClick={() => setMonth(o.latest_month)}>
            Show {monthLong(o.latest_month)} so far
          </button>
        </div>
      )}
      {o.days_old > 35 && (
        <div className="fin-banner">
          Your newest transaction is from {day(o.last_date)}. Import a newer statement to see where you are now.{" "}
          <button className="fin-link" onClick={() => shell.go("import")}>
            Import
          </button>
        </div>
      )}

      <section className="fin-hero-row">
        <div className="fin-card fin-hero">
          {o.left_to_spend == null ? (
            <>
              <div className="fin-hero-label">Spent so far</div>
              <div className="fin-hero-figure">{gbp(k.spend)}</div>
              <p className="fin-muted">Set budgets (Budgets & rules) to see what's left to spend.</p>
            </>
          ) : (
            <>
              <div className="fin-hero-label">
                {over ? "Over" : o.is_current ? "Left in" : "Under"} {o.reference === "budget" ? "your budgets" : "a typical month"}
              </div>
              <div className={`fin-hero-figure ${over ? "neg" : ""}`}>{gbp(Math.abs(o.left_to_spend))}</div>
              <p>
                {o.is_current && !over && o.per_day != null && o.days_left > 0 && (
                  <>
                    About <strong>{gbp(o.per_day)} a day</strong> for the {o.days_left} days left.{" "}
                  </>
                )}
                <span className="fin-muted">
                  {o.reference === "budget"
                    ? `Spent ${gbp(o.spent_ref)} of ${gbp(reference)} across ${o.budgeted_count} budgeted categories.`
                    : `Spent ${gbp(k.spend)} of a typical ${gbp(reference)}.`}
                  {o.is_current && o.bills_left > 0 && <> Bills still due this month: {gbp(o.bills_left)}.</>}
                </span>
              </p>
            </>
          )}
        </div>
        <div className="fin-kpis">
          <StatTile
            label="Spent"
            value={gbp(k.spend)}
            delta={change(k.spend, o.is_current ? k.spend_prev_same_day : k.spend_prev)}
            deltaLabel={o.is_current ? "vs same day last month" : "vs last month"}
            good={false}
            trend={last12.map((s) => s.spend)}
          />
          <StatTile label="Income" value={gbp(k.income)} delta={o.is_current ? null : change(k.income, k.income_prev)} deltaLabel="vs last month" good trend={last12.map((s) => s.income)} />
          <StatTile
            label="Left over"
            value={gbpSigned(k.left)}
            note={k.savings_rate != null ? `${pct(k.savings_rate)} of income kept` : o.is_current ? "income not in yet" : undefined}
            trend={last12.map((s) => s.left)}
          />
          <StatTile label="Total balance" value={gbp(k.balance)} note={`${o.accounts.length} account${o.accounts.length === 1 ? "" : "s"}`} />
        </div>
      </section>

      <div className="fin-grid-2">
        <ChartCard
          title={o.scope === "budgeted" ? "Spending pace, budgeted categories" : "Spending pace"}
          caption={`Running total through the month against a typical month (the median of recent months)${o.budget_total ? " and a steady pace to your budget" : ""}. Above the grey line = spending faster than usual.`}
          legend={paceSeries.map((s) => ({ label: s.label, color: s.color, shape: "line" as const }))}
          table={
            <DataTable
              rows={pace.filter((p) => p.day % 5 === 0 || p.day === o.day || p.day === o.days_in_month)}
              columns={[
                { label: "Day", value: (p) => p.day },
                { label: monthShort(o.month), value: (p) => gbp(p.actual), num: true },
                { label: "Typical", value: (p) => gbp(p.typical), num: true },
                ...(o.budget_total ? [{ label: "Budget pace", value: (p: (typeof pace)[number]) => gbp(p.budget), num: true }] : []),
              ]}
            />
          }
        >
          <LineChart
            labels={pace.map((p) => String(p.day))}
            details={pace.map((p) => `Day ${p.day}`)}
            series={paceSeries}
            format={fmt}
            label={`Cumulative spending in ${monthLong(o.month)}`}
            height={280}
          />
        </ChartCard>

        <ChartCard
          title="Budgets"
          caption="Categories with a budget or spending this month, most used first."
          actions={
            <button className="fin-quiet fin-small" onClick={() => shell.go("budgets")}>
              Edit
            </button>
          }
        >
          <MeterList
            rows={o.budgets.slice(0, 9).map((b) => ({
              key: String(b.category_id),
              label: b.category,
              value: b.spent_p,
              limit: b.budget_p,
              hint: b.typical_p ? `typical ${gbp(b.typical_p)}` : undefined,
              dot: groupColor(b.grp),
            }))}
            format={gbp}
            onSelect={(id) => shell.go("transactions", { category_id: Number(id), from: `${o.month}-01`, to: o.last_date })}
          />
          {o.budgets.length > 9 && <p className="fin-caption">+ {o.budgets.length - 9} more under Budgets & rules</p>}
        </ChartCard>
      </div>

      <div className="fin-grid-2">
        <ChartCard
          title="Where it went"
          caption="This month's spending split by group."
          table={<DataTable rows={groups.filter((g) => g.value)} columns={[{ label: "Group", value: (g) => g.label }, { label: "Spent", value: (g) => gbp(g.value), num: true }]} />}
        >
          <SegmentedBar parts={groups} format={gbp} label={`Spending by group in ${monthLong(o.month)}`} />
          <button className="fin-link fin-mt" onClick={() => shell.go("spending")}>
            Explore spending →
          </button>
        </ChartCard>

        <ChartCard title="Coming up" caption={`Recurring payments and goal dates expected in the 30 days after ${day(o.last_date)}.`}>
          {o.upcoming.length ? (
            <ul className="fin-upcoming">
              {o.upcoming.slice(0, 10).map((u, i) => (
                <li key={i}>
                  <span className="fin-upcoming-date">{day(u.date)}</span>
                  <span className="fin-dot" style={{ background: u.direction === "in" ? groupColor("Income") : groupColor(u.grp) }} />
                  <span className="fin-upcoming-name">
                    {u.merchant}
                    <span className="fin-muted"> · {u.kind === "goal" ? "goal date" : u.kind}</span>
                  </span>
                  <span className={`num ${u.direction === "in" ? "pos" : ""}`}>{u.direction === "in" ? "+" : ""}{gbp(u.amount_p)}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="fin-muted">Nothing recurring detected yet: import a few months of statements.</p>
          )}
          <button className="fin-link fin-mt" onClick={() => shell.go("forecast")}>
            See the forecast →
          </button>
        </ChartCard>
      </div>

      <ChartCard title="Accounts" caption="Balances from the latest statement of each account.">
        <DataTable
          rows={o.accounts}
          columns={[
            { label: "Account", value: (a) => a.name },
            { label: "Type", value: (a) => a.kind },
            { label: "Latest data", value: (a) => (a.last_date ? day(a.last_date) : "–") },
            { label: "Balance", value: (a) => <span className={a.balance_p < 0 ? "neg" : ""}>{gbp(a.balance_p)}</span>, num: true },
          ]}
        />
      </ChartCard>
    </div>
  );
}
