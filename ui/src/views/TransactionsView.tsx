import { useEffect, useState } from "react";
import type { Shell, TxQuery } from "../App";
import { useApi, useLoad } from "../api";
import { groupColor } from "../charts";
import { dayYear, gbpx, money, parsePounds } from "../format";
import type { Category, SplitPart, Transaction } from "../types";
import { ErrorNote, PageHead, SourceBadge } from "../ui";

const PAGE = 200;

export function TransactionsView({ shell }: { shell: Shell }) {
  const api = useApi();
  const [q, setQ] = useState<TxQuery & { source?: string; direction?: string }>(shell.txQuery);
  const [search, setSearch] = useState(shell.txQuery.q ?? "");
  const [limit, setLimit] = useState(PAGE);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [applyAll, setApplyAll] = useState(true);
  const [note, setNote] = useState<string | null>(null);
  const [ruleFor, setRuleFor] = useState<Transaction | null>(null);
  const [splitFor, setSplitFor] = useState<Transaction | null>(null);
  const home = shell.status?.home_currency ?? "GBP";

  useEffect(() => setQ(shell.txQuery), [shell.txQuery]);
  useEffect(() => {
    const t = window.setTimeout(() => setQ((x) => ({ ...x, q: search || undefined })), 300);
    return () => window.clearTimeout(t);
  }, [search]);

  const key = JSON.stringify(q);
  const { data, error, loading, reload } = useLoad(() => api.transactions({ ...q, limit }), [key, limit, shell.version]);
  const cats = shell.categories;
  const job = shell.status?.job;
  const llmRunning = job?.status === "running";

  const setCat = (t: Transaction, cid: number) =>
    api.patchTx(t.id, { category_id: cid, apply_to_merchant: applyAll }).then((r) => {
      setNote(r.changed > 1 ? `${t.merchant}: ${r.changed} transactions now ${cats.find((c) => c.id === cid)?.name}. Future ones will be too.` : null);
      reload();
      shell.changed();
    }, (e) => setNote(String(e.message)));
  const toggle = (id: number) => {
    const s = new Set(selected);
    if (s.has(id)) s.delete(id);
    else s.add(id);
    setSelected(s);
  };
  const rows = data?.transactions ?? [];
  const allOn = rows.length > 0 && rows.every((r) => selected.has(r.id));

  return (
    <div className={loading ? "is-loading" : ""}>
      <PageHead title="Transactions" sub={data ? `${data.total.toLocaleString("en-GB")} transactions · net ${gbpx(data.sum_p)}` : undefined} />

      {(shell.status?.review ?? 0) > 0 && (
        <div className="fin-banner fin-review">
          <span>
            <strong>{shell.status!.review}</strong> transaction{shell.status!.review === 1 ? "" : "s"} need a category, or an AI guess checked.
          </span>
          <button className={q.review ? "on" : ""} onClick={() => setQ({ ...q, review: !q.review })} aria-pressed={!!q.review}>
            {q.review ? "Show all" : "Review them"}
          </button>
          <button
            disabled={llmRunning}
            onClick={() =>
              api.runLlm().then(
                (r) => (setNote(r.pending ? `Asking the model about ${r.pending} merchants…` : "Nothing for the model to do."), shell.changed()),
                (e) => setNote(String(e.message)),
              )
            }
            title="Uses the categorising model chosen in Settings (Ollama by default, on this computer)"
          >
            {llmRunning ? `Categorising ${job?.done ?? 0}/${job?.total ?? "?"}…` : "Suggest with AI"}
          </button>
        </div>
      )}
      {job?.status === "done" && job.errors && job.errors.length > 0 && <div className="fin-banner fin-banner-error">Last AI run: {job.errors[0]}</div>}
      {note && (
        <div className="fin-banner fin-banner-info">
          {note}{" "}
          <button className="fin-link" onClick={() => setNote(null)}>
            Dismiss
          </button>
        </div>
      )}

      <div className="fin-filters" role="group" aria-label="Filters">
        <input type="search" placeholder="Search description, merchant, notes" value={search} onChange={(e) => setSearch(e.target.value)} className="fin-search" />
        <select value={q.account_id ?? ""} onChange={(e) => setQ({ ...q, account_id: e.target.value ? Number(e.target.value) : undefined })} aria-label="Account">
          <option value="">All accounts</option>
          {shell.accounts.map((a) => (
            <option key={a.id} value={a.id}>
              {a.name}
            </option>
          ))}
        </select>
        <CategorySelect
          categories={cats}
          value={q.category_id ?? null}
          group={q.group}
          onChange={(cid, grp) => setQ({ ...q, category_id: cid ?? undefined, group: grp })}
          allowAll
        />
        <select value={q.source ?? ""} onChange={(e) => setQ({ ...q, source: e.target.value || undefined })} aria-label="Categorised by">
          <option value="">Any source</option>
          <option value="manual">You</option>
          <option value="memory">Remembered</option>
          <option value="rule">Rule</option>
          <option value="builtin">Auto</option>
          <option value="bank">Bank</option>
          <option value="llm">AI</option>
          <option value="transfer">Transfer</option>
          <option value="none">Not categorised</option>
        </select>
        <select value={q.direction ?? ""} onChange={(e) => setQ({ ...q, direction: e.target.value || undefined })} aria-label="Direction">
          <option value="">In and out</option>
          <option value="out">Money out</option>
          <option value="in">Money in</option>
        </select>
        <label className="fin-inline">
          <input type="date" value={q.from ?? ""} onChange={(e) => setQ({ ...q, from: e.target.value || undefined })} aria-label="From" />
          <span className="fin-muted">to</span>
          <input type="date" value={q.to ?? ""} onChange={(e) => setQ({ ...q, to: e.target.value || undefined })} aria-label="To" />
        </label>
        {(Object.values(q).some((v) => v !== undefined && v !== false) || search) && (
          <button className="fin-link" onClick={() => (setQ({}), setSearch(""))}>
            Clear filters
          </button>
        )}
        <label className="fin-check fin-push" title="When you change a category, also change this merchant's other transactions and remember it">
          <input type="checkbox" checked={applyAll} onChange={(e) => setApplyAll(e.target.checked)} />
          Apply to the whole merchant
        </label>
      </div>

      {selected.size > 0 && (
        <div className="fin-bulk">
          <strong>{selected.size} selected</strong>
          <CategorySelect
            categories={cats}
            value={null}
            onChange={(cid) => cid && api.bulk([...selected], { category_id: cid }).then(() => (setSelected(new Set()), reload(), shell.changed()))}
            placeholder="Set category…"
          />
          <button onClick={() => api.bulk([...selected], { reviewed: true }).then(() => (setSelected(new Set()), reload(), shell.changed()))}>Mark as checked</button>
          <button className="fin-quiet" onClick={() => setSelected(new Set())}>
            Clear
          </button>
        </div>
      )}

      {splitFor && (
        <SplitForm
          key={splitFor.id}
          tx={splitFor}
          categories={cats}
          home={home}
          onDone={(msg) => (setSplitFor(null), msg && setNote(msg), reload(), shell.changed())}
        />
      )}
      {ruleFor && <RuleForm tx={ruleFor} categories={cats} onDone={(msg) => (setRuleFor(null), msg && setNote(msg), reload(), shell.changed())} />}

      <ErrorNote error={error} />
      <div className="fin-table-wrap">
        <table className="fin-table fin-tx">
          <thead>
            <tr>
              <th>
                <input type="checkbox" checked={allOn} onChange={() => setSelected(allOn ? new Set() : new Set(rows.map((r) => r.id)))} aria-label="Select all shown" />
              </th>
              <th>Date</th>
              <th>Merchant</th>
              <th>Category</th>
              <th className="num">Amount</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {rows.map((t) => (
              <tr key={t.id} className={`${t.excluded ? "fin-faded" : ""} ${t.kind === "transfer" ? "fin-transfer" : ""}`}>
                <td>
                  <input type="checkbox" checked={selected.has(t.id)} onChange={() => toggle(t.id)} aria-label={`Select ${t.merchant}`} />
                </td>
                <td className="fin-nowrap">{dayYear(t.date)}</td>
                <td>
                  <div className="fin-tx-merchant">{t.merchant}</div>
                  <div className="fin-muted fin-small fin-tx-desc" title={t.description}>
                    {t.description} · {t.account}
                    {t.notes && <> · “{t.notes}”</>}
                  </div>
                </td>
                <td>
                  <div className="fin-tx-cat">
                    <span className="fin-dot" style={{ background: groupColor(t.grp) }} />
                    {t.split_count > 0 ? (
                      <button className="fin-link fin-split-link" onClick={() => setSplitFor(t)} title="Split across categories: click to change">
                        Split, {t.split_count} categories
                      </button>
                    ) : (
                      <CategorySelect categories={cats} value={t.category_id} onChange={(cid) => cid && cid !== t.category_id && setCat(t, cid)} compact />
                    )}
                    {t.split_count === 0 && <SourceBadge t={t} />}
                  </div>
                </td>
                <td className={`num ${t.amount_p > 0 ? "pos" : ""}`}>
                  {t.amount_p > 0 ? "+" : ""}
                  {gbpx(t.amount_p)}
                  {t.currency && t.currency !== home && t.orig_amount != null && (
                    <div className="fin-muted fin-small" title={t.fx_rate ? `at ${t.fx_rate.toFixed(4)} ${home} per ${t.currency}` : undefined}>
                      {money(t.orig_amount, t.currency)}
                    </div>
                  )}
                </td>
                <td className="fin-row-actions">
                  {!t.reviewed && t.cat_source === "llm" && (
                    <button className="fin-quiet fin-small" title="The AI guess is right" onClick={() => api.patchTx(t.id, { reviewed: true }).then(() => (reload(), shell.changed()))}>
                      ✓
                    </button>
                  )}
                  <details className="fin-menu">
                    <summary className="fin-quiet fin-small" aria-label="More">
                      ⋯
                    </summary>
                    <div className="fin-menu-body">
                      <button onClick={() => setSplitFor(t)}>{t.split_count ? "Change the split…" : "Split across categories…"}</button>
                      <button onClick={() => setRuleFor(t)}>Make a rule…</button>
                      <button onClick={() => api.patchTx(t.id, { excluded: !t.excluded }).then(() => (reload(), shell.changed()))}>
                        {t.excluded ? "Include in totals" : "Leave out of totals"}
                      </button>
                      <button
                        onClick={() => {
                          const n = prompt("Note", t.notes);
                          if (n != null) api.patchTx(t.id, { notes: n }).then(reload);
                        }}
                      >
                        Add a note
                      </button>
                      <button onClick={() => setQ({ merchant_key: t.merchant_key })}>All from {t.merchant}</button>
                    </div>
                  </details>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!rows.length && !loading && <p className="fin-muted fin-pad">No transactions match.</p>}
      </div>
      {data && data.total > rows.length && (
        <button className="fin-mt" onClick={() => setLimit((l) => l + PAGE)}>
          Show more ({data.total - rows.length} left)
        </button>
      )}
    </div>
  );
}

export function CategorySelect({
  categories,
  value,
  group,
  onChange,
  allowAll,
  compact,
  placeholder,
}: {
  categories: Category[];
  value: number | null;
  group?: string;
  onChange: (id: number | null, group?: string) => void;
  allowAll?: boolean;
  compact?: boolean;
  placeholder?: string;
}) {
  const groups = [...new Set(categories.map((c) => c.grp))];
  const v = value != null ? String(value) : group ? `g:${group}` : "";
  return (
    <select
      className={compact ? "fin-select-compact" : undefined}
      value={v}
      aria-label="Category"
      onChange={(e) => {
        const x = e.target.value;
        if (!x) onChange(null);
        else if (x.startsWith("g:")) onChange(null, x.slice(2));
        else onChange(Number(x));
      }}
    >
      {(allowAll || placeholder || value == null) && <option value="">{placeholder ?? (allowAll ? "All categories" : "Choose…")}</option>}
      {groups.map((g) => (
        <optgroup key={g} label={g}>
          {allowAll && <option value={`g:${g}`}>All {g}</option>}
          {categories
            .filter((c) => c.grp === g)
            .map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
        </optgroup>
      ))}
    </select>
  );
}

function RuleForm({ tx, categories, onDone }: { tx: Transaction; categories: Category[]; onDone: (msg?: string) => void }) {
  const api = useApi();
  const [pattern, setPattern] = useState(tx.merchant);
  const [cid, setCid] = useState<number | null>(tx.category_id);
  const [direction, setDirection] = useState(tx.amount_p < 0 ? "out" : "in");
  const [err, setErr] = useState<string | null>(null);
  return (
    <section className="fin-card fin-form">
      <h3>New rule</h3>
      <p className="fin-muted">
        Every transaction whose description contains the text gets this category (start with <code>re:</code> for a regular expression). Rules beat
        everything except choices you made by hand.
      </p>
      <div className="fin-row">
        <label>
          Contains
          <input value={pattern} onChange={(e) => setPattern(e.target.value)} maxLength={200} />
        </label>
        <label>
          Category
          <CategorySelect categories={categories} value={cid} onChange={(c) => setCid(c)} />
        </label>
        <label>
          For
          <select value={direction} onChange={(e) => setDirection(e.target.value)}>
            <option value="any">In and out</option>
            <option value="out">Money out</option>
            <option value="in">Money in</option>
          </select>
        </label>
      </div>
      {err && <div className="fin-error-text">{err}</div>}
      <div className="fin-row">
        <button
          className="fin-primary"
          onClick={() =>
            cid &&
            api.createRule({ pattern, category_id: cid, direction }).then((r) => onDone(`Rule added: it matched ${r.matched} transactions.`), (e) => setErr(String(e.message)))
          }
          disabled={!cid || pattern.trim().length < 2}
        >
          Add rule
        </button>
        <button onClick={() => onDone()}>Cancel</button>
      </div>
    </section>
  );
}

/** Split one transaction across categories. Amounts are in the account's own currency and must add
 *  up to the transaction exactly; "the rest" fills a row with whatever is left. */
function SplitForm({ tx, categories, home, onDone }: { tx: Transaction; categories: Category[]; home: string; onDone: (msg?: string) => void }) {
  const api = useApi();
  const cur = tx.currency ?? home;
  const total = Math.abs(tx.orig_amount ?? tx.amount_p);
  const fmt = (p: number) => money(p, cur);
  const blank = (cid: number | null, amount: number): Row => ({ category_id: cid, text: amount ? (amount / 100).toFixed(2) : "", note: "" });
  type Row = { category_id: number | null; text: string; note: string };
  const [rows, setRows] = useState<Row[]>([blank(tx.category_id, total), blank(null, 0)]);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (!tx.split_count) return;
    api.splits(tx.id).then((r) => setRows(r.parts.map((p) => ({ category_id: p.category_id, text: (Math.abs(p.amount) / 100).toFixed(2), note: p.note }))));
  }, [api, tx.id, tx.split_count]);
  const amounts = rows.map((r) => parsePounds(r.text));
  const used = amounts.reduce<number>((t, a) => t + Math.abs(a ?? 0), 0);
  const left = total - used;
  const ready = rows.length >= 2 && rows.every((r, i) => r.category_id && amounts[i]) && left === 0;
  const set = (i: number, patch: Partial<Row>) => setRows(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  const save = (parts: SplitPart[]) =>
    api.saveSplits(tx.id, parts).then(
      () => onDone(parts.length ? `${tx.merchant} is split across ${parts.length} categories.` : `${tx.merchant} is one category again.`),
      (e) => setErr(String(e.message)),
    );
  return (
    <section className="fin-card fin-form">
      <h3>
        Split {tx.merchant}, {fmt(total)}
      </h3>
      <p className="fin-muted">
        Share this {tx.amount_p < 0 ? "payment" : "money in"} between categories, e.g. a supermarket shop that was partly household things. The parts must add up to{" "}
        {fmt(total)}; every chart counts each part in its own category.
      </p>
      <table className="fin-table fin-split">
        <thead>
          <tr>
            <th>Category</th>
            <th className="num">Amount ({cur})</th>
            <th>Note</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              <td>
                <CategorySelect categories={categories} value={r.category_id} onChange={(c) => set(i, { category_id: c })} />
              </td>
              <td className="num">
                <input
                  className="fin-num"
                  inputMode="decimal"
                  value={r.text}
                  onChange={(e) => set(i, { text: e.target.value })}
                  aria-label={`Amount ${i + 1}`}
                  aria-invalid={r.text !== "" && amounts[i] == null}
                />
                {left > 0 && (
                  <button className="fin-link fin-small" onClick={() => set(i, { text: ((Math.abs(amounts[i] ?? 0) + left) / 100).toFixed(2) })}>
                    + the rest
                  </button>
                )}
              </td>
              <td>
                <input value={r.note} onChange={(e) => set(i, { note: e.target.value })} maxLength={200} placeholder="optional" aria-label={`Note ${i + 1}`} />
              </td>
              <td>
                {rows.length > 2 && (
                  <button className="fin-quiet fin-small" onClick={() => setRows(rows.filter((_, j) => j !== i))} aria-label="Remove this part">
                    ✕
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className={left === 0 ? "fin-muted" : "fin-error-text"} role="status">
        {left === 0 ? "Adds up." : left > 0 ? `${fmt(left)} still to share out.` : `${fmt(-left)} too much.`}
      </p>
      {err && <div className="fin-error-text">{err}</div>}
      <div className="fin-row">
        <button className="fin-primary" disabled={!ready} onClick={() => save(rows.map((r, i) => ({ category_id: r.category_id!, amount: Math.abs(amounts[i]!), note: r.note })))}>
          Save split
        </button>
        {rows.length < 20 && <button onClick={() => setRows([...rows, blank(null, left > 0 ? left : 0)])}>Add a part</button>}
        {tx.split_count > 0 && (
          <button className="fin-quiet" onClick={() => save([])}>
            Remove the split
          </button>
        )}
        <button className="fin-quiet" onClick={() => onDone()}>
          Cancel
        </button>
      </div>
    </section>
  );
}
