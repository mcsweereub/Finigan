import type { Shell } from "../App";
import { useApi, useLoad } from "../api";
import { ACCENT, ChartCard, ColumnChart, DataTable, groupColor, LineChart, Sankey, SPEND_GROUPS, StatTile } from "../charts";
import { gbp, gbpSigned, monthLabel, monthShort, pct } from "../format";
import { accountsParam, ErrorNote, FilterBar, PageHead } from "../ui";

const fmt = (v: number) => gbp(Math.round(v * 100));

export function CashflowView({ shell }: { shell: Shell }) {
  const api = useApi();
  const { filter } = shell;
  const { data: c, error, loading } = useLoad(
    () => api.cashflow({ from: filter.from || undefined, to: filter.to || undefined, accounts: accountsParam(filter.accounts) }),
    [filter.from, filter.to, filter.accounts.join(","), shell.version],
  );
  const bar = <FilterBar filter={filter} setFilter={shell.setFilter} accounts={shell.accounts} last={shell.status?.date_to ?? null} first={shell.status?.date_from ?? null} />;
  if (!c)
    return (
      <>
        <PageHead title="Cash flow" />
        {bar}
        <ErrorNote error={error} />
      </>
    );

  const months = c.months;
  const groups = SPEND_GROUPS.filter((g) => months.some((m) => (m.groups[g] ?? 0) > 0));
  const series = [
    { id: "income", label: "Money in", color: groupColor("Income"), values: months.map((m) => Math.max(0, m.income) / 100) },
    ...groups.map((g) => ({ id: g, label: g, color: groupColor(g), values: months.map((m) => Math.max(0, m.groups[g] ?? 0) / 100), below: true })),
    ...(months.some((m) => m.saving > 0)
      ? [{ id: "saving", label: "Saved & invested", color: groupColor("Savings"), values: months.map((m) => Math.max(0, m.saving) / 100), below: true }]
      : []),
  ];
  const t = c.totals;
  const rate = t.income > 0 ? ((t.income - t.spend) / t.income) * 100 : null;
  const lastDay = new Date(+c.to.slice(0, 4), +c.to.slice(5, 7), 0).getDate();
  const partial = +c.to.slice(8, 10) < lastDay ? [months.length - 1] : [];
  const nodes = c.sankey.nodes.map((n) => ({ ...n, color: n.id === "pool" ? "var(--fin-fg-soft)" : groupColor(n.grp) }));

  return (
    <div className={loading ? "is-loading" : ""}>
      <PageHead title="Cash flow" sub={`${monthLabel(c.from)} – ${monthLabel(c.to)}`} />
      {bar}
      <div className="fin-kpis fin-kpis-4">
        <StatTile label="Money in" value={gbp(t.income)} note="income, refunds of income, interest" />
        <StatTile label="Spent" value={gbp(t.spend)} note={`${gbp(Math.round(t.spend / Math.max(1, months.length)))} a month`} />
        <StatTile
          label="Saved"
          value={gbpSigned(t.saving + t.to_savings)}
          note={
            t.saving && t.to_savings
              ? `${gbpSigned(t.to_savings)} into your savings accounts, ${gbp(t.saving)} to savings elsewhere`
              : t.saving
                ? "paid to savings and investments outside these accounts"
                : t.to_savings
                  ? "moved into your savings accounts (net of withdrawals)"
                  : "no money moved to savings in this period"
          }
        />
        <StatTile label="Left over" value={gbpSigned(t.left)} note={rate != null ? `${pct(rate)} of income not spent` : undefined} />
      </div>

      <ChartCard
        title="Money in and out"
        caption="Above the line: money in. Below: money out, by group. The tick is what was left (in minus out)."
        legend={[...series.map((s) => ({ label: s.label, color: s.color })), { label: "Left over", color: "var(--fin-fg)", shape: "line" as const }]}
        table={
          <DataTable
            rows={months}
            columns={[
              { label: "Month", value: (m) => monthLabel(m.month) },
              { label: "In", value: (m) => gbp(m.income), num: true },
              { label: "Spent", value: (m) => gbp(m.spend), num: true },
              { label: "Saved", value: (m) => gbp(m.saving), num: true },
              { label: "Left over", value: (m) => gbpSigned(m.left), num: true },
              { label: "Savings rate", value: (m) => pct(m.savings_rate), num: true },
            ]}
          />
        }
      >
        <ColumnChart
          labels={months.map((m) => monthShort(m.month))}
          details={months.map((m, i) => monthLabel(m.month) + (partial.includes(i) ? " (so far)" : ""))}
          series={series}
          net={months.map((m) => m.left / 100)}
          netLabel="left over"
          dim={partial}
          format={fmt}
          height={320}
          label="Money in and out by month"
        />
      </ChartCard>

      <div className="fin-grid-2">
        <ChartCard
          title="Savings rate"
          caption="Share of each month's income that wasn't spent. Months with no income are left out."
          table={<DataTable rows={months} columns={[{ label: "Month", value: (m) => monthLabel(m.month) }, { label: "Savings rate", value: (m) => pct(m.savings_rate), num: true }]} />}
        >
          <LineChart
            labels={months.map((m) => monthShort(m.month))}
            details={months.map((m) => monthLabel(m.month))}
            series={[{ id: "rate", label: "Savings rate", color: ACCENT, values: months.map((m) => (partial.includes(months.indexOf(m)) ? null : m.savings_rate)) }]}
            refs={[{ value: 20, label: "20%", color: "var(--fin-line-strong)" }]}
            unit="percent"
            format={(v) => pct(v)}
            label="Savings rate by month"
            height={240}
          />
        </ChartCard>
        <ChartCard
          title="Average month"
          caption="Where a typical pound of income went over this period."
          table={
            <DataTable
              rows={[
                ...groups.map((g) => ({ label: g, value: months.reduce((s, m) => s + (m.groups[g] ?? 0), 0) })),
                { label: "Saved & invested", value: t.saving },
                { label: "Left over", value: t.left },
              ]}
              columns={[
                { label: "", value: (r) => r.label },
                { label: "Per month", value: (r) => gbp(Math.round(r.value / Math.max(1, months.length))), num: true },
                { label: "Of income", value: (r) => (t.income > 0 ? pct((r.value / t.income) * 100) : "–"), num: true },
              ]}
            />
          }
        >
          <ul className="fin-pound">
            {[...groups.map((g) => ({ label: g, value: months.reduce((s, m) => s + (m.groups[g] ?? 0), 0), color: groupColor(g) })),
              { label: "Saved & invested", value: t.saving, color: groupColor("Savings") },
              { label: "Left over", value: Math.max(0, t.left), color: "var(--fin-neutral)" }]
              .filter((r) => r.value > 0)
              .map((r) => (
                <li key={r.label}>
                  <span className="fin-dot" style={{ background: r.color }} />
                  <span>{r.label}</span>
                  <strong className="num">{t.income > 0 ? `${Math.round((r.value / t.income) * 100)}p` : "–"}</strong>
                  <span className="fin-muted num">{gbp(Math.round(r.value / Math.max(1, months.length)))}/mo</span>
                </li>
              ))}
          </ul>
          <p className="fin-caption">Pence of every £1 that came in.</p>
        </ChartCard>
      </div>

      <ChartCard
        title="Where the money went"
        caption="Income on the left flows through to groups and their biggest categories. Band width is the amount; hover for figures."
        table={
          <DataTable
            rows={c.sankey.links.map((l) => ({ ...l, from: c.sankey.nodes.find((n) => n.id === l.source)?.label, to: c.sankey.nodes.find((n) => n.id === l.target)?.label }))}
            columns={[
              { label: "From", value: (l) => l.from },
              { label: "To", value: (l) => l.to },
              { label: "Amount", value: (l) => gbp(l.value), num: true },
            ]}
          />
        }
      >
        {nodes.length > 2 ? <Sankey nodes={nodes} links={c.sankey.links} format={gbp} label="Flow of money from income to spending categories" /> : <p className="fin-muted">Not enough data in this period.</p>}
      </ChartCard>
    </div>
  );
}
