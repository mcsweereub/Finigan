import { useCallback, useEffect, useMemo, useState } from "react";
import { useApi } from "./api";
import { relDays, setCurrency } from "./format";
import type { Account, Category, Status } from "./types";
import { AdviceView } from "./views/AdviceView";
import { BudgetsView } from "./views/BudgetsView";
import { CashflowView } from "./views/CashflowView";
import { ForecastView } from "./views/ForecastView";
import { GoalsView } from "./views/GoalsView";
import { ImportView } from "./views/ImportView";
import { OverviewView } from "./views/OverviewView";
import { SettingsView } from "./views/SettingsView";
import { SpendingView } from "./views/SpendingView";
import { TransactionsView } from "./views/TransactionsView";
import { presetRange, type Filter } from "./ui";

export type View =
  | "overview"
  | "spending"
  | "cashflow"
  | "forecast"
  | "goals"
  | "transactions"
  | "budgets"
  | "import"
  | "advice"
  | "settings";

/** What a drill-down can pre-set on the transactions view. */
export interface TxQuery {
  category_id?: number;
  group?: string;
  merchant_key?: string;
  q?: string;
  from?: string;
  to?: string;
  review?: boolean;
  account_id?: number;
}

/** Shared across views. `version` bumps whenever data changes (import, recategorise, edit), so
 *  every view reloads against the same numbers. */
export interface Shell {
  status: Status | null;
  version: number;
  changed: () => void;
  accounts: Account[];
  categories: Category[];
  filter: Filter;
  setFilter: (f: Filter) => void;
  go: (view: View, tx?: TxQuery) => void;
  txQuery: TxQuery;
}

const NAV: { view: View; label: string; section?: string }[] = [
  { view: "overview", label: "This month", section: "See" },
  { view: "spending", label: "Spending" },
  { view: "cashflow", label: "Cash flow" },
  { view: "forecast", label: "Forecast" },
  { view: "goals", label: "Goals & trips" },
  { view: "advice", label: "Ask Claude" },
  { view: "transactions", label: "Transactions", section: "Manage" },
  { view: "budgets", label: "Budgets & rules" },
  { view: "import", label: "Accounts & import" },
  { view: "settings", label: "Settings" },
];

export function App({ initialView }: { navigate?: (appId: string, path: string) => void; initialView?: string }) {
  const api = useApi();
  const [view, setView] = useState<View>(() => (NAV.some((n) => n.view === initialView) ? (initialView as View) : "overview"));
  const [status, setStatus] = useState<Status | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [categories, setCategories] = useState<Category[]>([]);
  const [filter, setFilter] = useState<Filter>({ preset: "12m", from: "", to: "", accounts: [] });
  const [txQuery, setTxQuery] = useState<TxQuery>({});

  const refresh = useCallback(() => {
    api.status().then(
      (s) => {
        // the home currency drives every money label: a change re-renders all views once
        if (setCurrency(s.home_currency)) setVersion((v) => v + 1);
        setStatus(s);
        setError(null);
      },
      (e) => setError(String(e.message ?? e)),
    );
    api.accounts().then((r) => setAccounts(r.accounts), () => undefined);
    api.categories().then((r) => setCategories(r.categories), () => undefined);
  }, [api]);

  useEffect(refresh, [refresh, version]);

  // While an LLM categorising run is going, poll it; when it finishes, everything reloads.
  const running = status?.job?.status === "running";
  useEffect(() => {
    if (!running) return;
    const t = window.setInterval(() => {
      api.status().then((s) => {
        setStatus(s);
        if (s.job.status !== "running") setVersion((v) => v + 1);
      });
    }, 2500);
    return () => window.clearInterval(t);
  }, [api, running]);

  // Once the data's last date is known, resolve the preset period against it (statements lag).
  useEffect(() => {
    if (status?.date_to && !filter.from) setFilter((f) => ({ ...f, ...presetRange(f.preset, status.date_to!) }));
  }, [status?.date_to, filter.from]);

  const shell: Shell = useMemo(
    () => ({
      status,
      version,
      changed: () => setVersion((v) => v + 1),
      accounts,
      categories,
      filter,
      setFilter,
      go: (v, tx) => {
        setTxQuery(tx ?? {});
        setView(v);
      },
      txQuery,
    }),
    [status, version, accounts, categories, filter, txQuery],
  );

  const empty = status != null && status.transactions === 0;

  return (
    <div className="fin-shell">
      <nav className="fin-nav" aria-label="Finigan">
        <div className="fin-brand">Finigan</div>
        {NAV.map((n) => (
          <div key={n.view} className="fin-nav-group">
            {n.section && <div className="fin-nav-section">{n.section}</div>}
            <button className={view === n.view ? "on" : ""} aria-current={view === n.view ? "page" : undefined} onClick={() => shell.go(n.view)}>
              {n.label}
              {n.view === "transactions" && status?.review ? <span className="fin-count" title="To review">{status.review}</span> : null}
            </button>
          </div>
        ))}
        <div className="fin-nav-foot">
          {status?.job?.status === "running" && (
            <div className="fin-job">
              Categorising… {status.job.done ?? 0}/{status.job.total ?? "?"}
              <div className="fin-progress">
                <div style={{ width: `${((status.job.done ?? 0) / Math.max(1, status.job.total ?? 1)) * 100}%` }} />
              </div>
            </div>
          )}
          {status?.date_to && (
            <div className={`fin-fresh ${status.days_old != null && status.days_old > 35 ? "stale" : ""}`}>
              Data to {new Date(status.date_to + "T00:00:00").toLocaleDateString("en-GB", { day: "numeric", month: "short" })}
              <span className="fin-muted"> · {relDays(status.days_old ?? 0)}</span>
            </div>
          )}
        </div>
      </nav>
      <main className="fin-main">
        {error && <div className="fin-banner fin-banner-error">Can't reach the Finigan backend: {error}</div>}
        {status?.old_backups_notice && (
          <div className="fin-banner">
            <strong>Older backups still hold your old bank logins in plain text.</strong> Finigan now keeps them encrypted, but copies made
            before this can still be read. Replace them: create new Akahu tokens at my.akahu.nz, give your Monzo client a new secret (or make a new
            client) at developers.monzo.com, reconnect here under Accounts &amp; import, then delete the old backups.{" "}
            <button className="fin-link" onClick={() => api.dismissOldBackupsNotice().then(refresh)}>
              I've read this
            </button>
          </div>
        )}
        {status?.demo && (
          <div className="fin-banner fin-banner-demo">
            <strong>Demo data.</strong> These accounts and transactions are made up.{" "}
            <button
              className="fin-link"
              onClick={() =>
                api.clearDemo().then(() => {
                  setFilter((f) => ({ ...f, from: "", to: "" }));
                  shell.changed();
                })
              }
            >
              Remove demo data
            </button>
          </div>
        )}
        {empty && view !== "import" && view !== "settings" ? (
          <Welcome
            onImport={() => shell.go("import")}
            onDemo={() => api.loadDemo().then(() => {
              setFilter((f) => ({ ...f, from: "", to: "" }));
              shell.changed();
            })}
          />
        ) : (
          <>
            {view === "overview" && <OverviewView shell={shell} />}
            {view === "spending" && <SpendingView shell={shell} />}
            {view === "cashflow" && <CashflowView shell={shell} />}
            {view === "forecast" && <ForecastView shell={shell} />}
            {view === "goals" && <GoalsView shell={shell} />}
            {view === "transactions" && <TransactionsView shell={shell} />}
            {view === "budgets" && <BudgetsView shell={shell} />}
            {view === "import" && <ImportView shell={shell} />}
            {view === "advice" && <AdviceView shell={shell} />}
            {view === "settings" && <SettingsView shell={shell} />}
          </>
        )}
      </main>
    </div>
  );
}

function Welcome({ onImport, onDemo }: { onImport: () => void; onDemo: () => void }) {
  return (
    <div className="fin-welcome fin-card">
      <h1>Your money, from your statements</h1>
      <p>
        Finigan reads the CSV or OFX statements you download from your bank, sorts every transaction into categories, and shows where the money
        goes, whether you're on track this month, what's coming up, and what your trips and goals need.
      </p>
      <ol>
        <li>Add your accounts (current account, credit cards, savings).</li>
        <li>Download a statement from each bank as CSV or OFX, a few months' worth, and import it.</li>
        <li>Check the few transactions it couldn't place; it remembers your choices.</li>
      </ol>
      <p className="fin-muted">Everything stays on this computer. Nothing is sent anywhere unless you ask a model for help.</p>
      <div className="fin-row">
        <button className="fin-primary" onClick={onImport}>
          Add an account and import
        </button>
        <button onClick={onDemo}>Look around with demo data</button>
      </div>
    </div>
  );
}
