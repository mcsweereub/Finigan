import { useEffect, useState } from "react";
import type { Shell } from "../App";
import { useApi, useLoad } from "../api";
import { groupColor } from "../charts";
import { gbp, monthLabel, parsePounds } from "../format";
import type { Category } from "../types";
import { ErrorNote, PageHead } from "../ui";

const GROUPS = ["Bills", "Everyday", "Lifestyle", "Travel", "Finance", "Income", "Savings", "Transfers", "Other"];

export function BudgetsView({ shell }: { shell: Shell }) {
  const api = useApi();
  const cats = useLoad(() => api.categories(), [shell.version]);
  const sug = useLoad(() => api.suggestBudgets(3), [shell.version]);
  const rules = useLoad(() => api.rules(), [shell.version]);
  const memory = useLoad(() => api.memory(), [shell.version]);
  const [draft, setDraft] = useState<Record<number, string>>({});
  const [msg, setMsg] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);

  useEffect(() => {
    if (cats.data) setDraft(Object.fromEntries(cats.data.categories.map((c) => [c.id, c.budget_p ? String(c.budget_p / 100) : ""])));
  }, [cats.data]);

  if (!cats.data) return <ErrorNote error={cats.error} />;
  const spend = cats.data.categories.filter((c) => c.kind === "spend");
  const suggestions = sug.data?.suggestions ?? {};
  const dirty = spend.some((c) => (draft[c.id] ?? "") !== (c.budget_p ? String(c.budget_p / 100) : ""));
  const total = spend.reduce((t, c) => t + (parsePounds(draft[c.id] ?? "") ?? 0), 0);
  const typicalTotal = spend.reduce((t, c) => t + (suggestions[c.id] ?? 0), 0);

  const save = () => {
    const out: Record<number, number | null> = {};
    for (const c of spend) {
      const v = (draft[c.id] ?? "").trim();
      const p = v ? parsePounds(v) : null;
      if (v && p == null) return setMsg(`"${v}" isn't an amount (${c.name})`);
      out[c.id] = p;
    }
    api.saveBudgets(out).then(() => (setMsg("Budgets saved."), cats.reload(), shell.changed()), (e) => setMsg(String(e.message)));
  };
  const fillSuggested = (onlyEmpty: boolean) =>
    setDraft((d) => {
      const n = { ...d };
      for (const c of spend) if (suggestions[c.id] && (!onlyEmpty || !n[c.id])) n[c.id] = String(suggestions[c.id] / 100);
      return n;
    });

  return (
    <div>
      <PageHead title="Budgets & rules" sub="Monthly budgets per category, the rules that sort transactions, and what Finigan has learned.">
        <button onClick={() => fillSuggested(true)} disabled={!Object.keys(suggestions).length} title="Fill empty budgets with your typical spending">
          Fill empty from history
        </button>
        <button className="fin-primary" onClick={save} disabled={!dirty}>
          Save budgets
        </button>
      </PageHead>
      {msg && <div className="fin-banner fin-banner-info">{msg}</div>}

      <section className="fin-card">
        <div className="fin-budget-sum">
          <div>
            <div className="fin-hero-label">Monthly budget</div>
            <div className="fin-stat-value">{gbp(total)}</div>
          </div>
          <div>
            <div className="fin-hero-label">Typical spending</div>
            <div className="fin-stat-value fin-muted">{gbp(typicalTotal)}</div>
            <div className="fin-small fin-muted">median of {sug.data?.months?.length ? `${monthLabel(sug.data.months[0])} – ${monthLabel(sug.data.months[sug.data.months.length - 1])}` : "recent months"}</div>
          </div>
          <p className="fin-muted fin-small">
            A budget is a monthly target per category. Leave one empty for no budget. "Typical" is what you usually spend there, rounded up to £5: a
            realistic starting point you can then trim.
          </p>
        </div>
        {GROUPS.filter((g) => spend.some((c) => c.grp === g)).map((g) => {
          const list = spend.filter((c) => c.grp === g);
          const gTotal = list.reduce((t, c) => t + (parsePounds(draft[c.id] ?? "") ?? 0), 0);
          return (
            <div key={g} className="fin-budget-group">
              <h3>
                <span className="fin-dot" style={{ background: groupColor(g) }} />
                {g}
                <span className="fin-muted fin-push num">{gbp(gTotal)}</span>
              </h3>
              <table className="fin-table fin-budget-table">
                <tbody>
                  {list.map((c) => (
                    <tr key={c.id}>
                      <td>
                        {c.name}
                        <div className="fin-muted fin-small">{c.description}</div>
                      </td>
                      <td className="num fin-muted" title="Typical month">
                        {suggestions[c.id] ? (
                          <button className="fin-link" onClick={() => setDraft({ ...draft, [c.id]: String(suggestions[c.id] / 100) })} title="Use this">
                            typical {gbp(suggestions[c.id])}
                          </button>
                        ) : (
                          "–"
                        )}
                      </td>
                      <td className="num">
                        <span className="fin-pound-input">
                          £
                          <input
                            value={draft[c.id] ?? ""}
                            onChange={(e) => setDraft({ ...draft, [c.id]: e.target.value })}
                            className="fin-num"
                            inputMode="decimal"
                            aria-label={`Budget for ${c.name}`}
                            placeholder="–"
                          />
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        })}
      </section>

      <section className="fin-card">
        <h2>Categories</h2>
        <p className="fin-muted">Add your own categories; transactions in a deleted category become uncategorised.</p>
        {adding ? <CategoryForm onDone={() => (setAdding(false), cats.reload(), shell.changed())} /> : <button onClick={() => setAdding(true)}>New category</button>}
        <ul className="fin-cat-list">
          {cats.data.categories
            .filter((c) => !c.builtin)
            .map((c) => (
              <li key={c.id}>
                <span className="fin-dot" style={{ background: groupColor(c.grp) }} />
                {c.name} <span className="fin-muted">({c.grp}, {c.kind})</span>
                <button className="fin-link" onClick={() => confirm(`Delete ${c.name}?`) && api.deleteCategory(c.id).then(() => (cats.reload(), shell.changed()))}>
                  delete
                </button>
              </li>
            ))}
        </ul>
      </section>

      <section className="fin-card">
        <h2>Rules</h2>
        <p className="fin-muted">
          Make rules from the Transactions page (⋯ → Make a rule). They run before everything except your own choices.
        </p>
        {rules.data?.rules.length ? (
          <table className="fin-table">
            <thead>
              <tr>
                <th>Description contains</th>
                <th>Category</th>
                <th>For</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {rules.data.rules.map((r) => (
                <tr key={r.id}>
                  <td>
                    <code>{r.pattern}</code>
                  </td>
                  <td>{r.category}</td>
                  <td>{r.direction === "any" ? "in and out" : r.direction === "out" ? "money out" : "money in"}</td>
                  <td>
                    <button className="fin-link" onClick={() => api.deleteRule(r.id).then(() => (rules.reload(), shell.changed()))}>
                      delete
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="fin-muted">No rules yet.</p>
        )}
      </section>

      <section className="fin-card">
        <details>
          <summary>
            <h2 className="fin-inline-h">Remembered merchants ({memory.data?.memory.length ?? 0})</h2>
          </summary>
          <p className="fin-muted">Categories you chose for a merchant, and AI suggestions. Forget one to have it categorised afresh.</p>
          <table className="fin-table">
            <tbody>
              {memory.data?.memory.map((m) => (
                <tr key={m.merchant_key}>
                  <td>{m.merchant_key}</td>
                  <td>{m.category}</td>
                  <td className="fin-muted">{m.source === "manual" ? "you" : `AI ${m.confidence != null ? Math.round(m.confidence * 100) + "%" : ""} ${m.model ?? ""}`}</td>
                  <td>
                    <button className="fin-link" onClick={() => api.forget(m.merchant_key).then(() => (memory.reload(), shell.changed()))}>
                      forget
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      </section>
    </div>
  );
}

function CategoryForm({ onDone }: { onDone: () => void }) {
  const api = useApi();
  const [c, setC] = useState<Partial<Category>>({ name: "", grp: "Lifestyle", kind: "spend", description: "" });
  const [err, setErr] = useState<string | null>(null);
  return (
    <div className="fin-row fin-form-inline">
      <input placeholder="Name" value={c.name} onChange={(e) => setC({ ...c, name: e.target.value })} maxLength={60} />
      <select value={c.grp} onChange={(e) => setC({ ...c, grp: e.target.value })} aria-label="Group">
        {GROUPS.map((g) => (
          <option key={g}>{g}</option>
        ))}
      </select>
      <select value={c.kind} onChange={(e) => setC({ ...c, kind: e.target.value as Category["kind"] })} aria-label="Counts as">
        <option value="spend">spending</option>
        <option value="income">income</option>
        <option value="saving">saving</option>
        <option value="transfer">transfer (ignored)</option>
      </select>
      <input placeholder="What goes here (helps the AI)" value={c.description} onChange={(e) => setC({ ...c, description: e.target.value })} maxLength={200} />
      <button className="fin-primary" onClick={() => api.createCategory(c).then(onDone, (e) => setErr(String(e.message)))}>
        Add
      </button>
      <button onClick={onDone}>Cancel</button>
      {err && <span className="fin-error-text">{err}</span>}
    </div>
  );
}
