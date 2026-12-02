import { useState } from "react";
import type { Shell } from "../App";
import { useApi, useLoad } from "../api";
import { CalendarHeatmap, ChartCard, ColumnChart, DataTable, groupColor, RankedBars, SPEND_GROUPS, StatTile } from "../charts";
import { change, gbp, gbpSigned, monthLabel, monthShort, pct } from "../format";
import { accountsParam, ErrorNote, FilterBar, PageHead } from "../ui";

const fmt = (v: number) => gbp(Math.round(v * 100));

export function SpendingView({ shell }: { shell: Shell }) {
  const api = useApi();
  const { filter } = shell;
  const [group, setGroup] = useState<string | null>(null);
  const [category, setCategory] = useState<string | null>(null);
  const [heat, setHeat] = useState<"day_to_day" | "all">("day_to_day");
  const { data: s, error, loading } = useLoad(
    () =>
      api.spending({
        from: filter.from || undefined,
        to: filter.to || undefined,
        accounts: accountsParam(filter.accounts),
        group: group ?? undefined,
        category: category ?? undefined,
      }),
    [filter.from, filter.to, filter.accounts.join(","), group, category, shell.version],
  );

  const bar = (
    <FilterBar filter={filter} setFilter={shell.setFilter} accounts={shell.accounts} last={shell.status?.date_to ?? null} first={shell.status?.date_from ?? null} />
  );
  if (!s) return (
    <>
      <PageHead title="Spending" />
      {bar}
      <ErrorNote error={error} />
    </>
  );

  const months = s.by_month;
  const series = !group
    ? SPEND_GROUPS.filter((g) => months.some((m) => (m.values[g] ?? 0) > 0)).map((g) => ({
        id: g,
        label: g,
        color: groupColor(g),
        values: months.map((m) => Math.max(0, m.values[g] ?? 0) / 100),
      }))
    : [
        {
          id: category ?? group,
          label: category ?? group,
          color: groupColor(group),
          values: months.map((m) => Math.max(0, Object.values(m.values).reduce((a, b) => a + b, 0)) / 100),
        },
      ];
  // The last month is drawn lighter when the period stops before its end (a month in progress).
  const lastDay = new Date(+s.to.slice(0, 4), +s.to.slice(5, 7), 0).getDate();
  const partial = +s.to.slice(8, 10) < lastDay ? [months.length - 1] : [];
  const nMonths = Math.max(1, months.length);
  const top = s.by_category[0];
  const txCount = s.by_category.reduce((t, c) => t + c.count, 0);
  const crumbs = (
    <nav className="fin-crumbs" aria-label="Drill-down">
      <button className="fin-link" onClick={() => (setGroup(null), setCategory(null))} disabled={!group}>
        All spending
      </button>
      {group && (
        <>
          <span aria-hidden>›</span>
          <button className="fin-link" onClick={() => setCategory(null)} disabled={!category}>
            <span className="fin-dot" style={{ background: groupColor(group) }} />
            {group}
          </button>
        </>
      )}
      {category && (
        <>
          <span aria-hidden>›</span>
          <span>{category}</span>
        </>
      )}
    </nav>
  );

  return (
    <div className={loading ? "is-loading" : ""}>
      <PageHead title="Spending" sub={`${monthLabel(s.from)} – ${monthLabel(s.to)}`}>
        {(group || category) && (
          <button
            onClick={() =>
              shell.go("transactions", {
                from: s.from,
                to: s.to,
                group: category ? undefined : group ?? undefined,
                category_id: category ? shell.categories.find((c) => c.name === category)?.id : undefined,
              })
            }
          >
            Show transactions
          </button>
        )}
      </PageHead>
      {bar}
      {crumbs}

      <div className="fin-kpis fin-kpis-4">
        <StatTile
          label={category ?? group ?? "Total spending"}
          value={gbp(s.total_p)}
          delta={s.prev_total_p != null ? change(s.total_p, s.prev_total_p) : null}
          deltaLabel="vs the period before"
          good={false}
          note={s.prev_total_p == null ? "no data for the period before" : undefined}
        />
        <StatTile label="Per month" value={gbp(s.monthly_avg_p)} note={`over ${nMonths} month${nMonths === 1 ? "" : "s"}`} />
        {!category && top ? (
          <StatTile label="Biggest category" value={top.category} note={`${gbp(top.total_p)} · ${pct((top.total_p / Math.max(1, s.total_p)) * 100)} of the total`} />
        ) : (
          <StatTile label="Change" value={s.prev_total_p != null ? gbpSigned(s.total_p - s.prev_total_p) : "–"} note="against the same length of time before" />
        )}
        <StatTile label="Transactions" value={txCount.toLocaleString("en-GB")} note={txCount ? `average ${gbp(Math.round(s.total_p / txCount))}` : undefined} />
      </div>

      <ChartCard
        title={group ? `${category ?? group} by month` : "Spending by month"}
        caption={group ? "Click a bar in the categories below to go one level deeper." : "Each column is a month, split by group. Pick a group under By category to drill in; the faint column is a month still in progress."}
        legend={series.map((x) => ({ label: x.label, color: x.color }))}
        table={
          <DataTable
            rows={months}
            columns={[
              { label: "Month", value: (m) => monthLabel(m.month) },
              ...series.map((x) => ({ label: x.label, value: (m: (typeof months)[number]) => gbp(Math.round((x.values[months.indexOf(m)] ?? 0) * 100)), num: true })),
              { label: "Total", value: (m) => gbp(Object.values(m.values).reduce((a, b) => a + b, 0)), num: true },
            ]}
          />
        }
      >
        <ColumnChart
          labels={months.map((m) => monthShort(m.month))}
          details={months.map((m, i) => monthLabel(m.month) + (partial.includes(i) ? " (so far)" : ""))}
          series={series}
          dim={partial}
          format={fmt}
          label="Spending by month"
        />
      </ChartCard>

      <div className="fin-grid-2">
        <ChartCard
          title={group ? `Categories in ${group}` : "By category"}
          caption={`Largest first. The tick is your budget for this period${!category ? "; click a bar to drill in" : ""}.`}
          table={
            <DataTable
              rows={s.by_category}
              columns={[
                { label: "Category", value: (c) => c.category },
                { label: "Group", value: (c) => c.grp },
                { label: "Total", value: (c) => gbp(c.total_p), num: true },
                { label: "Per month", value: (c) => gbp(c.monthly_p), num: true },
                { label: "Budget (period)", value: (c) => (c.budget_p ? gbp(c.budget_p * nMonths) : "–"), num: true },
                { label: "Period before", value: (c) => (c.prev_p == null ? "–" : gbp(c.prev_p)), num: true },
                { label: "Count", value: (c) => c.count, num: true },
              ]}
            />
          }
        >
          <RankedBars
            rows={s.by_category.map((c) => {
              const ch = c.prev_p == null ? null : change(c.total_p, c.prev_p);
              return {
                key: c.category,
                label: c.category,
                value: c.total_p / 100,
                color: groupColor(c.grp),
                mark: c.budget_p ? (c.budget_p * nMonths) / 100 : null,
                markLabel: "Budget for the period",
                note: ch == null ? undefined : `${ch > 0 ? "▲" : "▼"} ${Math.abs(ch).toFixed(0)}%`,
              };
            })}
            format={fmt}
            label="Spending by category"
            selected={category}
            onSelect={(key) => {
              const c = s.by_category.find((x) => x.category === key);
              if (!c) return;
              if (!group) setGroup(c.grp);
              setCategory(key === category ? null : key);
            }}
          />
          {!group && (
            <div className="fin-chips">
              {SPEND_GROUPS.filter((g) => series.some((x) => x.id === g)).map((g) => (
                <button key={g} className="fin-chip" onClick={() => setGroup(g)}>
                  <span className="fin-dot" style={{ background: groupColor(g) }} />
                  {g}
                </button>
              ))}
            </div>
          )}
        </ChartCard>

        <ChartCard
          title="Top merchants"
          caption="Where the money went, by merchant. Click one to see its transactions."
          table={
            <DataTable
              rows={s.by_merchant}
              columns={[
                { label: "Merchant", value: (m) => m.merchant },
                { label: "Category", value: (m) => m.category },
                { label: "Total", value: (m) => gbp(m.total_p), num: true },
                { label: "Count", value: (m) => m.count, num: true },
              ]}
            />
          }
        >
          <RankedBars
            rows={s.by_merchant.map((m) => ({
              key: m.merchant_key,
              label: m.merchant,
              value: m.total_p / 100,
              color: groupColor(m.grp),
              note: `${m.count}×`,
            }))}
            format={fmt}
            label="Top merchants"
            onSelect={(key) => shell.go("transactions", { merchant_key: key, from: s.from, to: s.to })}
          />
        </ChartCard>
      </div>

      <ChartCard
        title="When you spend"
        caption={
          heat === "day_to_day"
            ? "Day-to-day spending per day (bills and fees left out, so rent day doesn't drown everything else). Rows are weekdays."
            : "All spending per day, bills included. Rows are weekdays."
        }
        actions={
          <div className="fin-seg fin-seg-small" role="radiogroup" aria-label="Which spending">
            <button role="radio" aria-checked={heat === "day_to_day"} className={heat === "day_to_day" ? "on" : ""} onClick={() => setHeat("day_to_day")}>
              Day-to-day
            </button>
            <button role="radio" aria-checked={heat === "all"} className={heat === "all" ? "on" : ""} onClick={() => setHeat("all")}>
              Everything
            </button>
          </div>
        }
        table={
          <DataTable
            rows={[...s.daily].sort((a, b) => b[heat] - a[heat]).slice(0, 31)}
            caption="Biggest days"
            columns={[
              { label: "Date", value: (d) => new Date(d.date + "T00:00:00").toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric" }) },
              { label: "Spent", value: (d) => gbp(d[heat]), num: true },
            ]}
          />
        }
      >
        <CalendarHeatmap from={s.from} to={s.to} values={Object.fromEntries(s.daily.map((d) => [d.date, d[heat]]))} format={gbp} label="Spending per day" />
      </ChartCard>
    </div>
  );
}
