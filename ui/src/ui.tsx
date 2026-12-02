import type { ReactNode } from "react";
import { addMonths, monthEnd } from "./format";
import type { Account, Transaction } from "./types";

export type Preset = "month" | "lastmonth" | "3m" | "6m" | "12m" | "ytd" | "all" | "custom";

export interface Filter {
  preset: Preset;
  from: string;
  to: string;
  accounts: number[];
}

export const PRESETS: [Preset, string][] = [
  ["month", "This month"],
  ["lastmonth", "Last month"],
  ["3m", "3 months"],
  ["6m", "6 months"],
  ["12m", "12 months"],
  ["ytd", "This year"],
  ["all", "All"],
];

/** A preset period, counted back from the last day with data (statements lag behind today). */
export function presetRange(p: Preset, last: string, first = "2000-01-01"): { from: string; to: string } {
  const m = last.slice(0, 7);
  switch (p) {
    case "month":
      return { from: `${m}-01`, to: last };
    case "lastmonth":
      return { from: `${addMonths(m, -1)}-01`, to: monthEnd(addMonths(m, -1)) };
    case "3m":
      return { from: `${addMonths(m, -2)}-01`, to: last };
    case "6m":
      return { from: `${addMonths(m, -5)}-01`, to: last };
    case "ytd":
      return { from: `${m.slice(0, 4)}-01-01`, to: last };
    case "all":
      return { from: first, to: last };
    default:
      return { from: `${addMonths(m, -11)}-01`, to: last };
  }
}

/** One filter row above everything it scopes: period first, then accounts. */
export function FilterBar({
  filter,
  setFilter,
  accounts,
  last,
  first,
  extra,
}: {
  filter: Filter;
  setFilter: (f: Filter) => void;
  accounts: Account[];
  last: string | null;
  first: string | null;
  extra?: ReactNode;
}) {
  const choose = (p: Preset) => last && setFilter({ ...filter, preset: p, ...presetRange(p, last, first ?? undefined) });
  const toggle = (id: number) => {
    const has = filter.accounts.includes(id);
    setFilter({ ...filter, accounts: has ? filter.accounts.filter((a) => a !== id) : [...filter.accounts, id] });
  };
  return (
    <div className="fin-filters" role="group" aria-label="Filters">
      <div className="fin-seg" role="radiogroup" aria-label="Period">
        {PRESETS.map(([p, label]) => (
          <button key={p} role="radio" aria-checked={filter.preset === p} className={filter.preset === p ? "on" : ""} onClick={() => choose(p)}>
            {label}
          </button>
        ))}
      </div>
      <label className="fin-inline">
        <input type="date" value={filter.from} max={filter.to} onChange={(e) => setFilter({ ...filter, preset: "custom", from: e.target.value })} aria-label="From" />
        <span className="fin-muted">to</span>
        <input type="date" value={filter.to} min={filter.from} onChange={(e) => setFilter({ ...filter, preset: "custom", to: e.target.value })} aria-label="To" />
      </label>
      {accounts.length > 1 && (
        <details className="fin-dropdown">
          <summary>{filter.accounts.length ? `${filter.accounts.length} of ${accounts.length} accounts` : "All accounts"}</summary>
          <div className="fin-dropdown-body">
            {accounts.map((a) => (
              <label key={a.id} className="fin-check">
                <input type="checkbox" checked={!filter.accounts.length || filter.accounts.includes(a.id)} onChange={() => toggle(a.id)} />
                {a.name}
              </label>
            ))}
            {filter.accounts.length > 0 && (
              <button className="fin-link" onClick={() => setFilter({ ...filter, accounts: [] })}>
                All accounts
              </button>
            )}
          </div>
        </details>
      )}
      {extra}
    </div>
  );
}

export const accountsParam = (ids: number[]) => (ids.length ? ids.join(",") : undefined);

const SOURCE: Record<Transaction["cat_source"], [string, string]> = {
  manual: ["You", "You chose this category"],
  rule: ["Rule", "Matched one of your rules"],
  memory: ["Remembered", "You categorised this merchant before"],
  builtin: ["Auto", "Recognised merchant"],
  bank: ["Bank", "From the bank's own category"],
  llm: ["AI", "Suggested by a language model"],
  transfer: ["Transfer", "Matched with the same amount in another of your accounts"],
  none: ["?", "Not categorised yet"],
};

export function SourceBadge({ t }: { t: Pick<Transaction, "cat_source" | "confidence"> }) {
  const [label, title] = SOURCE[t.cat_source] ?? ["?", ""];
  const conf = t.cat_source === "llm" && t.confidence != null ? ` ${Math.round(t.confidence * 100)}%` : "";
  return (
    <span className={`fin-badge src-${t.cat_source}`} title={title + conf}>
      {label}
      {conf}
    </span>
  );
}

export function PageHead({ title, sub, children }: { title: string; sub?: ReactNode; children?: ReactNode }) {
  return (
    <header className="fin-page-head">
      <div>
        <h1>{title}</h1>
        {sub && <p className="fin-muted">{sub}</p>}
      </div>
      {children && <div className="fin-row">{children}</div>}
    </header>
  );
}

export function ErrorNote({ error }: { error?: string }) {
  return error ? <div className="fin-banner fin-banner-error">{error}</div> : null;
}

export function readFile(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result ?? ""));
    r.onerror = () => reject(r.error ?? new Error("couldn't read the file"));
    r.readAsText(file);
  });
}
