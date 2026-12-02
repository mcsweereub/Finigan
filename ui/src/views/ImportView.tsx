import { useState, type DragEvent } from "react";
import type { Shell } from "../App";
import { useApi, useLoad } from "../api";
import { ChartCard, DataTable, LineChart, slot } from "../charts";
import { dayYear, gbp, gbpx, money, monthLabel, monthShort, parsePounds } from "../format";
import type { Account, ImportResult, PdfJob, Preview } from "../types";
import { ErrorNote, PageHead, readFile } from "../ui";
import { BankConnections } from "./BankConnections";

/** Currencies the exchange-rate source covers (mirrors fx.CURRENCIES). */
export const CURRENCIES = [
  "GBP", "EUR", "USD", "NZD", "AUD", "CAD", "CHF", "JPY", "SEK", "NOK", "DKK", "PLN", "CZK", "HUF", "RON", "BGN", "TRY", "ISK",
  "ILS", "INR", "CNY", "HKD", "SGD", "KRW", "MYR", "THB", "IDR", "PHP", "MXN", "BRL", "ZAR",
];

interface Pending {
  id: number;
  file: File;
  /** What the server sees as the file name (a PDF read by Claude becomes "<name>.csv"). */
  name: string;
  content: string;
  pdf?: PdfJob;
  account: number | null;
  sign: "auto" | "normal" | "inverted";
  preview?: Preview;
  error?: string;
  result?: ImportResult;
  busy?: boolean;
}

const KIND_LABEL: Record<Account["kind"], string> = { current: "Current account", savings: "Savings", credit: "Credit card", cash: "Cash" };
const fmt = (v: number) => gbp(Math.round(v * 100));
let seq = 0;

export function ImportView({ shell }: { shell: Shell }) {
  const api = useApi();
  const { data, error, reload } = useLoad(() => api.accounts(), [shell.version]);
  const bal = useLoad(() => api.balances({ months: 12 }), [shell.version]);
  const [pending, setPending] = useState<Pending[]>([]);
  const [editing, setEditing] = useState<Account | "new" | null>(null);
  const [drag, setDrag] = useState(false);
  const accounts = data?.accounts ?? [];

  const update = (id: number, patch: Partial<Pending>) => setPending((ps) => ps.map((p) => (p.id === id ? { ...p, ...patch } : p)));
  const runPreview = (p: Pending) =>
    api.preview(p.name, p.content, p.account, p.sign).then(
      (pv) => update(p.id, { preview: pv, error: undefined, account: p.account ?? pv.suggested_account_id ?? (accounts.length === 1 ? accounts[0].id : null) }),
      (e) => update(p.id, { error: String(e.message), preview: undefined }),
    );
  const addFiles = async (files: FileList | File[]) => {
    for (const file of Array.from(files)) {
      const isPdf = file.type === "application/pdf" || /\.pdf$/i.test(file.name);
      const base = { id: ++seq, file, name: file.name, content: "", account: accounts.length === 1 ? accounts[0].id : null, sign: "auto" as const };
      if (file.size > (isPdf ? 15_000_000 : 8_000_000)) {
        setPending((ps) => [...ps, { ...base, error: `File is over ${isPdf ? 15 : 8} MB.` }]);
        continue;
      }
      if (isPdf) {
        await readPdf(base);
        continue;
      }
      const p: Pending = { ...base, content: await readFile(file) };
      setPending((ps) => [...ps, p]);
      runPreview(p);
    }
  };
  /** Claude Code reads the PDF (one at a time), then its rows go through the normal preview. */
  const readPdf = async (base: Pending) => {
    setPending((ps) => [...ps, { ...base, pdf: { status: "running" } }]);
    const data = await new Promise<string>((resolve) => {
      const r = new FileReader();
      r.onload = () => resolve(String(r.result).split(",")[1] ?? "");
      r.readAsDataURL(base.file);
    });
    try {
      await api.readPdf(base.file.name, data);
    } catch (e) {
      update(base.id, { pdf: undefined, error: String((e as Error).message) });
      return;
    }
    for (;;) {
      await new Promise((r) => window.setTimeout(r, 2000));
      const { job } = await api.pdfJob().catch(() => ({ job: { status: "running" } as PdfJob }));
      if (job.status === "running") continue;
      api.clearPdf().catch(() => undefined);
      if (job.status === "failed" || !job.csv) {
        update(base.id, { pdf: job, error: job.error ?? "Claude couldn't read that PDF." });
        return;
      }
      const p: Pending = { ...base, name: `${base.file.name}.csv`, content: job.csv, pdf: job };
      update(base.id, p);
      runPreview(p);
      return;
    }
  };
  const doImport = (p: Pending) => {
    if (!p.account) return update(p.id, { error: "Choose the account this statement belongs to." });
    update(p.id, { busy: true });
    api.importFile(p.name, p.content, p.account, p.sign).then(
      (r) => (update(p.id, { result: r, busy: false, error: undefined }), shell.changed()),
      (e) => update(p.id, { error: String(e.message), busy: false }),
    );
  };
  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDrag(false);
    if (e.dataTransfer.files.length) addFiles(e.dataTransfer.files);
  };

  const balAccounts = bal.data?.accounts ?? [];
  const multi = balAccounts.length <= 3;

  return (
    <div>
      <PageHead title="Accounts & import" sub="Add each account once, then import its statements whenever you download new ones.">
        <button onClick={() => setEditing("new")}>Add account</button>
      </PageHead>
      <ErrorNote error={error} />

      {editing && <AccountForm account={editing === "new" ? null : editing} onDone={() => (setEditing(null), reload(), shell.changed())} />}

      <section className="fin-card">
        <h2>Accounts</h2>
        {accounts.length ? (
          <DataTable
            rows={accounts}
            columns={[
              { label: "Account", value: (a) => <strong>{a.name}</strong> },
              { label: "Type", value: (a) => KIND_LABEL[a.kind] + (a.institution ? ` · ${a.institution}` : "") + (a.native_balance != null ? ` · ${a.currency}` : "") },
              { label: "Transactions", value: (a) => a.tx_count.toLocaleString("en-GB"), num: true },
              { label: "Covers", value: (a) => (a.first_date ? `${dayYear(a.first_date)} – ${dayYear(a.last_date!)}` : "nothing yet") },
              {
                label: "Balance",
                value: (a) => (
                  <>
                    <span className={a.balance_p < 0 ? "neg" : ""}>{gbpx(a.balance_p)}</span>
                    {a.native_balance != null && <div className="fin-muted fin-small">{money(a.native_balance, a.currency)}</div>}
                  </>
                ),
                num: true,
              },
              {
                label: "",
                value: (a) => (
                  <button className="fin-quiet fin-small" onClick={() => setEditing(a)}>
                    Edit
                  </button>
                ),
              },
            ]}
          />
        ) : (
          <p className="fin-muted">No accounts yet. Add one for each bank account, card or savings account you'll import statements for.</p>
        )}
      </section>

      <BankConnections shell={shell} accounts={accounts} onChanged={() => (reload(), shell.changed())} />

      <section
        className={`fin-card fin-drop ${drag ? "on" : ""}`}
        onDragOver={(e) => (e.preventDefault(), setDrag(true))}
        onDragLeave={() => setDrag(false)}
        onDrop={onDrop}
      >
        <h2>Import statements</h2>
        <p>
          Drop CSV, OFX or PDF files here, or{" "}
          <label className="fin-link fin-file">
            choose files
            <input type="file" accept=".csv,.ofx,.qfx,.txt,.pdf,text/csv,application/pdf" multiple onChange={(e) => e.target.files && addFiles(e.target.files)} />
          </label>
          .
        </p>
        <p className="fin-muted fin-small">
          In your banking app or website look for "Download statement" or "Export transactions" and pick CSV (or OFX / Money / Quicken). Overlapping
          statements are fine: transactions already imported are skipped. PDF statements are read by Claude through your Claude Code login (the PDF
          is sent to Claude, nowhere else); you check what it read before importing.
        </p>
        {!accounts.length && <div className="fin-banner">Add an account first, so each statement has somewhere to go.</div>}
      </section>

      {pending.map((p) => (
        <section key={p.id} className="fin-card fin-pending">
          <header className="fin-row">
            <h3>{p.file.name}</h3>
            <button className="fin-quiet fin-small fin-push" onClick={() => setPending((ps) => ps.filter((x) => x.id !== p.id))}>
              {p.result ? "Done" : "Remove"}
            </button>
          </header>
          {p.error && <div className="fin-banner fin-banner-error">{p.error}</div>}
          {p.pdf?.status === "running" && <p className="fin-muted">Claude is reading this PDF (a long statement takes a minute or two)…</p>}
          {p.pdf?.status === "done" && !p.result && (
            <p className="fin-small">
              Read by Claude: {p.pdf.rows} rows{p.pdf.account ? ` from ${p.pdf.account}` : ""}
              {p.pdf.opening_balance != null && p.pdf.closing_balance != null && (
                <span className="fin-muted">
                  {" "}
                  · statement balance {p.pdf.opening_balance.toFixed(2)} → {p.pdf.closing_balance.toFixed(2)} {p.pdf.currency ?? ""}
                </span>
              )}
              {p.pdf.warnings && p.pdf.warnings.length === 0 && <span className="pos"> · the rows match the statement's balances ✓</span>}
            </p>
          )}
          {p.pdf?.warnings?.map((w) => (
            <div key={w} className="fin-banner">
              {w}
            </div>
          ))}
          {p.preview && !p.result && (
            <>
              <p>
                <strong>{p.preview.rows}</strong> transactions, {dayYear(p.preview.date_from)} – {dayYear(p.preview.date_to)} · money in{" "}
                <strong className="pos">{money(p.preview.money_in_p, p.preview.currency)}</strong>, out{" "}
                <strong>{money(p.preview.money_out_p, p.preview.currency)}</strong>
                {p.preview.has_balance && <span className="fin-muted"> · has a balance column</span>}
                {p.preview.inverted && <span className="fin-badge">signs flipped (credit card)</span>}
              </p>
              <p className="fin-muted fin-small">
                {p.preview.format.toUpperCase()} · columns used:{" "}
                {Object.entries(p.preview.columns)
                  .map(([k, v]) => `${k} = "${v}"`)
                  .join(", ")}
              </p>
              {p.preview.warnings.map((w) => (
                <p key={w} className="fin-muted fin-small">
                  {w}
                </p>
              ))}
              <DataTable
                rows={p.preview.sample.slice(0, 6)}
                columns={[
                  { label: "Date", value: (r) => dayYear(r.date) },
                  { label: "Description", value: (r) => r.description },
                  { label: "Merchant", value: (r) => r.merchant },
                  { label: "Amount", value: (r) => <span className={r.amount_p > 0 ? "pos" : ""}>{money(r.amount_p, p.preview!.currency)}</span>, num: true },
                ]}
              />
              <div className="fin-row fin-mt">
                <label>
                  Account
                  <select value={p.account ?? ""} onChange={(e) => update(p.id, { account: e.target.value ? Number(e.target.value) : null })}>
                    <option value="">Choose…</option>
                    {accounts.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label title="Credit card exports often show purchases as positive numbers">
                  Amounts
                  <select
                    value={p.sign}
                    onChange={(e) => {
                      const np = { ...p, sign: e.target.value as Pending["sign"] };
                      update(p.id, { sign: np.sign });
                      runPreview(np);
                    }}
                  >
                    <option value="auto">Detect</option>
                    <option value="normal">Minus = money out</option>
                    <option value="inverted">Plus = money out (card)</option>
                  </select>
                </label>
                <button className="fin-primary" onClick={() => doImport(p)} disabled={p.busy || !p.account}>
                  {p.busy ? "Importing…" : "Import"}
                </button>
              </div>
            </>
          )}
          {p.result && (
            <p>
              {p.result.already_imported ? (
                "This exact file was imported before: nothing to do."
              ) : (
                <>
                  ✓ <strong>{p.result.added}</strong> added, {p.result.duplicates} already there
                  {p.result.transfers_matched ? `, ${p.result.transfers_matched} transfers between your accounts matched` : ""}.{" "}
                  {p.result.uncategorised ? (
                    <>
                      {p.result.uncategorised} couldn't be categorised
                      {p.result.llm_job ? " (asking the AI now)" : ""}.{" "}
                      <button className="fin-link" onClick={() => shell.go("transactions", { review: true })}>
                        Review
                      </button>
                    </>
                  ) : (
                    "Everything was categorised."
                  )}
                </>
              )}
            </p>
          )}
        </section>
      ))}

      {bal.data && bal.data.months.length > 1 && (
        <ChartCard
          title="Balances"
          caption={multi ? "Month-end balance of each account (credit cards show what you owe as a negative)." : "Month-end balance across all accounts."}
          legend={multi ? balAccounts.map((a, i) => ({ label: a.name, color: slot(i), shape: "line" as const })) : undefined}
          table={
            <DataTable
              rows={bal.data.months}
              columns={[
                { label: "Month", value: (m) => monthLabel(m.month) },
                ...balAccounts.map((a) => ({ label: a.name, value: (m: (typeof bal.data.months)[number]) => gbp(m.values[String(a.id)] ?? null), num: true })),
                { label: "Total", value: (m) => gbp(m.total), num: true },
              ]}
            />
          }
        >
          <LineChart
            labels={bal.data.months.map((m) => monthShort(m.month))}
            details={bal.data.months.map((m) => monthLabel(m.month))}
            series={
              multi
                ? balAccounts.map((a, i) => ({ id: String(a.id), label: a.name, color: slot(i), values: bal.data!.months.map((m) => (m.values[String(a.id)] ?? null) as number | null).map((v) => (v == null ? null : v / 100)) }))
                : [{ id: "total", label: "All accounts", color: "var(--fin-accent)", values: bal.data.months.map((m) => m.total / 100) }]
            }
            format={fmt}
            label="Account balances by month"
          />
        </ChartCard>
      )}

      {data && data.imports.length > 0 && (
        <section className="fin-card">
          <h2>Imported files</h2>
          <DataTable
            rows={data.imports}
            columns={[
              { label: "File", value: (i) => i.filename },
              { label: "Account", value: (i) => accounts.find((a) => a.id === i.account_id)?.name ?? "–" },
              { label: "Covers", value: (i) => `${dayYear(i.date_from)} – ${dayYear(i.date_to)}` },
              { label: "Added", value: (i) => `${i.added} of ${i.rows}`, num: true },
              { label: "When", value: (i) => dayYear(i.imported_at.slice(0, 10)) },
              {
                label: "",
                value: (i) => (
                  <button
                    className="fin-link"
                    onClick={() => confirm(`Remove the ${i.added} transactions this file added?`) && api.undoImport(i.id).then(() => (reload(), shell.changed()))}
                  >
                    undo
                  </button>
                ),
              },
            ]}
          />
        </section>
      )}

      <section className="fin-card">
        <h2>Demo data</h2>
        <p className="fin-muted">Fourteen months of made-up transactions across three accounts, with budgets and goals, to try the views out.</p>
        {shell.status?.demo ? (
          <button onClick={() => api.clearDemo().then(() => shell.changed())}>Remove demo data</button>
        ) : (
          <button onClick={() => api.loadDemo().then(() => shell.changed())}>Load demo data</button>
        )}
      </section>
    </div>
  );
}

function AccountForm({ account, onDone }: { account: Account | null; onDone: () => void }) {
  const api = useApi();
  const [a, setA] = useState({
    name: account?.name ?? "",
    institution: account?.institution ?? "",
    kind: account?.kind ?? ("current" as Account["kind"]),
    opening: account ? String(account.opening_balance_p / 100) : "0",
    identifier: account?.identifier ?? "",
    currency: account?.currency ?? "GBP",
  });
  const [err, setErr] = useState<string | null>(null);
  const save = () => {
    const opening = parsePounds(a.opening || "0");
    if (!a.name.trim()) return setErr("Give the account a name");
    if (opening == null) return setErr("The opening balance isn't an amount");
    const body = { name: a.name.trim(), institution: a.institution, kind: a.kind, opening_balance_p: opening, identifier: a.identifier, currency: a.currency };
    if (account && account.currency !== a.currency && account.tx_count && !confirm(`Treat this account's ${account.tx_count} transactions as ${a.currency} amounts and convert them again?`)) return;
    (account ? api.updateAccount(account.id, body) : api.createAccount(body)).then(onDone, (e) => setErr(String(e.message)));
  };
  return (
    <section className="fin-card fin-form">
      <h3>{account ? `Edit ${account.name}` : "New account"}</h3>
      <div className="fin-form-grid">
        <label>
          Name
          <input value={a.name} onChange={(e) => setA({ ...a, name: e.target.value })} placeholder="Monzo current" maxLength={80} />
        </label>
        <label>
          Bank
          <input value={a.institution} onChange={(e) => setA({ ...a, institution: e.target.value })} placeholder="Monzo" maxLength={80} />
        </label>
        <label>
          Type
          <select value={a.kind} onChange={(e) => setA({ ...a, kind: e.target.value as Account["kind"] })}>
            {Object.entries(KIND_LABEL).map(([k, l]) => (
              <option key={k} value={k}>
                {l}
              </option>
            ))}
          </select>
        </label>
        <label title="The account's own currency. Amounts are converted to your home currency at each day's exchange rate (European Central Bank rates); the original amounts are kept.">
          Currency
          <select value={a.currency} onChange={(e) => setA({ ...a, currency: e.target.value })}>
            {CURRENCIES.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </label>
        <label title="Only needed when statements have no balance column: the balance just before the first imported transaction">
          Opening balance ({a.currency})
          <input value={a.opening} onChange={(e) => setA({ ...a, opening: e.target.value })} inputMode="decimal" />
        </label>
        <label title="Last 4 digits of the account number: OFX files are matched to the account automatically">
          Last 4 digits (optional)
          <input value={a.identifier} onChange={(e) => setA({ ...a, identifier: e.target.value.replace(/\D/g, "").slice(-4) })} inputMode="numeric" />
        </label>
      </div>
      {err && <div className="fin-error-text">{err}</div>}
      <div className="fin-row">
        <button className="fin-primary" onClick={save}>
          {account ? "Save" : "Add account"}
        </button>
        <button onClick={onDone}>Cancel</button>
        {account && (
          <button
            className="fin-quiet fin-danger-text fin-push"
            onClick={() => confirm(`Delete ${account.name} and all ${account.tx_count} of its transactions?`) && api.deleteAccount(account.id).then(onDone)}
          >
            Delete account
          </button>
        )}
      </div>
    </section>
  );
}
