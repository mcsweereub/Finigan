import { useState } from "react";
import type { Shell } from "../App";
import { useApi, useLoad } from "../api";
import { ACCENT, ChartCard, ColumnChart, DANGER, DataTable, groupColor, LineChart, MUTED, RankedBars, SegmentedBar, StatTile, type Marker } from "../charts";
import { day, gbp, gbpSigned, monthLabel, monthShort } from "../format";
import type { Recurring } from "../types";
import { accountsParam, ErrorNote, PageHead } from "../ui";

const fmt = (v: number) => gbp(Math.round(v * 100));

export function ForecastView({ shell }: { shell: Shell }) {
  const api = useApi();
  const [months, setMonths] = useState(12);
  const acc = accountsParam(shell.filter.accounts);
  const { data: f, error, loading } = useLoad(() => api.forecast({ months, accounts: acc }), [months, acc, shell.version]);
  const rec = useLoad(() => api.recurring({ accounts: acc }), [acc, shell.version]);
  if (!f) return <ErrorNote error={error} />;
  if (f.empty) return <p>No transactions yet.</p>;

  // History (month-end balances) then the forecast, joined at the current month.
  const hist = f.history.slice(0, -1);
  const labels = [...hist.map((h) => h.month), ...f.months.map((m) => m.month)];
  const nowIdx = hist.length;
  const balance = [...hist.map((h) => h.balance / 100), ...f.months.map((m) => m.balance / 100)];
  const low = [...hist.map(() => null), ...f.months.map((m) => m.low / 100)];
  const high = [...hist.map(() => null), ...f.months.map((m) => m.high / 100)];
  const earmarked = [...hist.map(() => null), ...f.months.map((m) => m.earmarked / 100)];
  const markers: Marker[] = f.months.flatMap((m, i) =>
    m.items.filter((it) => it.kind === "goal" || it.amount_p >= 30000).slice(0, 2).map((it) => ({
      index: nowIdx + i,
      value: m.balance / 100,
      label: it.label,
      detail: `${gbp(it.amount_p)} on ${day(it.date)}`,
    })),
  );
  const t = f.typical;
  const plan = f.goals_plan;
  const items = rec.data?.recurring ?? [];
  const outs = items.filter((r) => r.direction === "out" && r.active);
  const annualOut = outs.reduce((s, r) => s + r.annual_p, 0);

  const flag = (r: Recurring, state: Recurring["state"]) => api.flagRecurring(r.merchant_key, state).then(shell.changed);

  return (
    <div className={loading ? "is-loading" : ""}>
      <PageHead title="Forecast" sub={`From your balance on ${day(f.as_of)}, recurring payments, your typical spending and dated goals.`}>
        <div className="fin-seg" role="radiogroup" aria-label="Months ahead">
          {[6, 12, 18, 24].map((n) => (
            <button key={n} role="radio" aria-checked={months === n} className={months === n ? "on" : ""} onClick={() => setMonths(n)}>
              {n} months
            </button>
          ))}
        </div>
      </PageHead>

      <div className="fin-kpis fin-kpis-4">
        <StatTile
          label="Lowest point"
          value={gbp(f.lowest.balance)}
          note={
            <>
              in {monthLabel(f.lowest.month)} · could be {gbp(f.lowest_low.low)} in a bad case
            </>
          }
        />
        <StatTile label="Typical surplus" value={gbpSigned(t.surplus)} note="a month, after bills, saving and day-to-day" />
        <StatTile label="Goals need" value={gbp(plan.needed_p)} note={plan.affordable ? `a month · ${gbp(plan.free_p)} spare after that` : `a month · short by ${gbp(-plan.free_p)}`} />
        <StatTile label="Recurring out" value={gbp(Math.round(annualOut / 12))} note={`a month · ${gbp(annualOut)} a year over ${outs.length} payments`} />
      </div>
      {f.below_warning.length > 0 && (
        <div className="fin-banner fin-banner-error">
          ▲ In a bad case your balance could drop below {gbp(f.warning_level)} in {f.below_warning.slice(0, 3).map(monthLabel).join(", ")}
          {f.below_warning.length > 3 ? ` and ${f.below_warning.length - 3} more months` : ""}.
        </div>
      )}

      <ChartCard
        title="Balance across your accounts"
        caption="Solid: what happened. Dashed: the forecast, with the shaded range covering 8 in 10 outcomes based on how much your day-to-day spending varies. Dots mark big one-off costs and goal dates."
        legend={[
          { label: "Balance", color: ACCENT, shape: "line" },
          { label: "Likely range", color: ACCENT, shape: "band" },
          { label: "Set aside for goals", color: MUTED, shape: "line" },
          { label: "Big cost / goal date", color: "var(--fin-fg)", shape: "rect" },
        ]}
        table={
          <DataTable
            rows={f.months}
            columns={[
              { label: "Month", value: (m) => monthLabel(m.month) + (m.partial ? " (rest of)" : "") },
              { label: "In", value: (m) => gbp(m.income), num: true },
              { label: "Bills", value: (m) => gbp(m.bills + m.subscriptions), num: true },
              { label: "Day-to-day", value: (m) => gbp(m.variable), num: true },
              { label: "Saving", value: (m) => gbp(m.saving), num: true },
              { label: "Planned", value: (m) => gbp(m.planned), num: true },
              { label: "Net", value: (m) => gbpSigned(m.net), num: true },
              { label: "Balance", value: (m) => gbp(m.balance), num: true },
              { label: "Range", value: (m) => `${gbp(m.low)} – ${gbp(m.high)}`, num: true },
            ]}
          />
        }
      >
        <LineChart
          labels={labels.map(monthShort)}
          details={labels.map((m, i) => monthLabel(m) + (i < nowIdx ? " (actual, month end)" : i === nowIdx ? " (forecast, end of month)" : " (forecast)"))}
          series={[
            { id: "bal", label: "Balance", color: ACCENT, values: balance, projectFrom: nowIdx - 1 >= 0 ? nowIdx - 1 : 0, emphasis: "main" },
            { id: "ear", label: "Set aside", color: MUTED, values: earmarked, emphasis: "context" },
          ]}
          band={{ low, high, color: ACCENT, label: "likely range" }}
          refs={[{ value: f.warning_level / 100, label: `Low-balance line ${gbp(f.warning_level)}`, color: DANGER }]}
          markers={markers}
          format={fmt}
          height={320}
          label="Balance history and forecast"
          zeroBased
        />
      </ChartCard>

      <div className="fin-grid-2">
        <ChartCard
          title="A typical month"
          caption={`Where a typical month's income of ${gbp(t.income)} goes.${t.surplus < 0 ? ` It doesn't cover everything: ${gbp(-t.surplus)} a month comes out of your balance.` : ""}`}
          table={
            <DataTable
              rows={[
                { k: "Income", v: t.income },
                { k: "Bills", v: -t.bills },
                { k: "Subscriptions", v: -t.subscriptions },
                { k: "Regular saving", v: -t.saving },
                { k: "Day-to-day", v: -t.variable },
                { k: "Surplus", v: t.surplus },
              ]}
              columns={[{ label: "", value: (r) => r.k }, { label: "Per month", value: (r) => gbpSigned(r.v), num: true }]}
            />
          }
        >
          <SegmentedBar
            parts={[
              { key: "bills", label: "Bills", value: t.bills, color: groupColor("Bills") },
              { key: "subs", label: "Subscriptions", value: t.subscriptions, color: "color-mix(in srgb, var(--fin-p0) 55%, var(--fin-surface))" },
              { key: "save", label: "Regular saving", value: t.saving, color: groupColor("Savings") },
              { key: "var", label: "Day-to-day", value: t.variable, color: groupColor("Everyday") },
              { key: "spare", label: "Spare", value: Math.max(0, t.surplus), color: "var(--fin-neutral)" },
            ]}
            format={gbp}
            label="A typical month's income split"
          />
          <p className="fin-caption">Day-to-day = the median of your recent months without the recurring payments.</p>
        </ChartCard>

        <ChartCard
          title="Costs coming up"
          caption="Predicted money out per month. Planned = dated goals and trips landing that month."
          legend={[
            { label: "Bills & subscriptions", color: groupColor("Bills") },
            { label: "Day-to-day", color: groupColor("Everyday") },
            { label: "Regular saving", color: groupColor("Savings") },
            { label: "Planned", color: groupColor("Travel") },
          ]}
          table={
            <DataTable
              rows={f.months}
              columns={[
                { label: "Month", value: (m) => monthLabel(m.month) },
                { label: "Bills", value: (m) => gbp(m.bills + m.subscriptions), num: true },
                { label: "Day-to-day", value: (m) => gbp(m.variable), num: true },
                { label: "Saving", value: (m) => gbp(m.saving), num: true },
                { label: "Planned", value: (m) => gbp(m.planned), num: true },
                { label: "What", value: (m) => m.items.map((i) => i.label).join(", ") },
              ]}
            />
          }
        >
          <ColumnChart
            labels={f.months.map((m) => monthShort(m.month))}
            details={f.months.map((m) => monthLabel(m.month) + (m.partial ? " (rest of month)" : "") + (m.items.length ? ` · ${m.items.map((i) => i.label).join(", ")}` : ""))}
            series={[
              { id: "bills", label: "Bills & subscriptions", color: groupColor("Bills"), values: f.months.map((m) => (m.bills + m.subscriptions) / 100) },
              { id: "var", label: "Day-to-day", color: groupColor("Everyday"), values: f.months.map((m) => m.variable / 100) },
              { id: "save", label: "Regular saving", color: groupColor("Savings"), values: f.months.map((m) => m.saving / 100) },
              { id: "plan", label: "Planned", color: groupColor("Travel"), values: f.months.map((m) => m.planned / 100) },
            ]}
            dim={[0]}
            format={fmt}
            label="Predicted costs by month"
          />
        </ChartCard>
      </div>

      <div className="fin-grid-2">
        <ChartCard title="What your recurring payments cost a year" caption="Bills and subscriptions found in your statements, by yearly cost.">
          <RankedBars
            rows={outs
              .slice()
              .sort((a, b) => b.annual_p - a.annual_p)
              .map((r) => ({ key: r.merchant_key, label: r.merchant, value: r.annual_p / 100, color: groupColor(r.grp), note: `${gbp(r.amount_p)} ${r.cadence}` }))}
            format={fmt}
            label="Yearly cost of recurring payments"
            max={14}
            onSelect={(key) => shell.go("transactions", { merchant_key: key })}
          />
        </ChartCard>
        <ChartCard title="Recurring payments" caption="Found automatically from regular amounts at regular intervals. Ignore anything that isn't really recurring; confirm loose ones to keep them in the forecast.">
          <div className="fin-table-wrap fin-scroll">
            <table className="fin-table">
              <thead>
                <tr>
                  <th>Payment</th>
                  <th>How often</th>
                  <th className="num">Amount</th>
                  <th>Next</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {items.map((r) => (
                  <tr key={r.merchant_key + r.direction} className={r.active ? "" : "fin-faded"}>
                    <td>
                      <span className="fin-dot" style={{ background: r.direction === "in" ? groupColor("Income") : groupColor(r.grp) }} />
                      {r.merchant}
                      <div className="fin-muted fin-small">
                        {r.category} · {r.count} payments{r.state === "confirmed" ? " · confirmed" : ""}
                        {!r.active ? " · stopped?" : ""}
                      </div>
                    </td>
                    <td>{r.cadence}</td>
                    <td className={`num ${r.direction === "in" ? "pos" : ""}`}>{r.direction === "in" ? "+" : ""}{gbp(r.amount_p)}</td>
                    <td style={{ whiteSpace: "nowrap" }}>{r.active ? day(r.next_date) : "–"}</td>
                    <td className="fin-row-actions">
                      {r.state !== "confirmed" && (
                        <button className="fin-quiet fin-small" onClick={() => flag(r, "confirmed")} title="Keep in the forecast">
                          ✓
                        </button>
                      )}
                      <button className="fin-quiet fin-small" onClick={() => flag(r, "ignored")} title="Not recurring">
                        ✕
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!items.length && <p className="fin-muted">Nothing found yet: it needs at least three payments at a steady interval.</p>}
          </div>
          {rec.data && rec.data.ignored.length > 0 && (
            <details className="fin-mt">
              <summary className="fin-muted">{rec.data.ignored.length} ignored</summary>
              {rec.data.ignored.map((i) => (
                <div key={i.merchant_key} className="fin-row">
                  <span>{i.merchant_key}</span>
                  <button className="fin-link" onClick={() => api.flagRecurring(i.merchant_key, "detected").then(shell.changed)}>
                    Restore
                  </button>
                </div>
              ))}
            </details>
          )}
        </ChartCard>
      </div>
    </div>
  );
}
