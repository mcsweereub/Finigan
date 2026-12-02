import { useState } from "react";
import type { Shell } from "../App";
import { useApi, useLoad } from "../api";
import { ChartCard, ColumnChart, DataTable, slot } from "../charts";
import { dayYear, gbp, monthLabel, monthShort, parsePounds } from "../format";
import type { Goal, GoalInput, GoalKind, GoalPlanRow } from "../types";
import { ErrorNote, PageHead } from "../ui";

const fmt = (v: number) => gbp(Math.round(v * 100));
const KINDS: [GoalKind, string, string][] = [
  ["trip", "Trip", "A holiday or trip with a date"],
  ["sinking", "Yearly cost", "A big bill that comes round (insurance, car tax, Christmas)"],
  ["purchase", "Purchase", "Something to buy (laptop, sofa)"],
  ["emergency", "Safety net", "An emergency fund with no end date"],
];
const STATUS: Record<GoalPlanRow["status"], [string, string]> = {
  done: ["✓", "Reached"],
  ahead: ["▲", "Ahead"],
  "on track": ["●", "On track"],
  behind: ["▼", "Behind"],
  overdue: ["!", "Date passed"],
  open: ["○", "Open-ended"],
};

export function GoalsView({ shell }: { shell: Shell }) {
  const api = useApi();
  const { data, error, loading, reload } = useLoad(() => api.goals(), [shell.version]);
  const [editing, setEditing] = useState<Goal | "new" | null>(null);
  if (!data) return <ErrorNote error={error} />;
  const { goals, plan } = data;
  const rows = new Map(plan.goals.map((g) => [g.id, g]));
  // Colour follows the goal (its position by id), never its rank in a list.
  const byId = [...goals].sort((a, b) => a.id - b.id);
  const colorOf = (id: number) => {
    const i = byId.findIndex((g) => g.id === id);
    return i < 7 ? slot(i) : "var(--fin-neutral)";
  };
  const done = () => (setEditing(null), reload(), shell.changed());
  const sched = plan.schedule.filter((s) => s.total_p > 0);
  const schedGoals = byId.filter((g) => sched.some((s) => s.parts[String(g.id)]));

  return (
    <div className={loading ? "is-loading" : ""}>
      <PageHead title="Goals & trips" sub="Money to set aside for trips, big yearly bills and a safety net.">
        <button className="fin-primary" onClick={() => setEditing("new")}>
          New goal
        </button>
      </PageHead>

      {editing && <GoalForm goal={editing === "new" ? null : editing} shell={shell} onDone={done} onCancel={() => setEditing(null)} />}

      <section className="fin-card fin-plan">
        <div>
          <div className="fin-hero-label">Can you afford it?</div>
          <p className="fin-plan-line">
            Your dated goals need <strong>{gbp(plan.needed_p)} a month</strong>. A typical month leaves <strong>{gbp(plan.surplus_p)}</strong>
            {plan.affordable ? (
              <>
                , so <strong className="pos">{gbp(plan.free_p)}</strong> is spare after them.
              </>
            ) : (
              <>
                , so you're <strong className="neg">{gbp(-plan.free_p)} a month short</strong>. Push a date back, lower a target, or cut spending.
              </>
            )}
          </p>
        </div>
        <div className="fin-meter-track fin-plan-meter" role="meter" aria-label="Goals' monthly need against your typical surplus" aria-valuenow={plan.needed_p} aria-valuemax={Math.max(plan.surplus_p, 1)}>
          <div className={`fin-meter-fill ${plan.affordable ? "" : "over"}`} style={{ width: `${Math.min(100, (plan.needed_p / Math.max(1, plan.surplus_p)) * 100)}%` }} />
        </div>
        <div className="fin-muted fin-small">{plan.surplus_p > 0 ? `${Math.round((plan.needed_p / plan.surplus_p) * 100)}% of your typical surplus` : "No surplus in a typical month"}</div>
      </section>

      <div className="fin-goals">
        {goals.map((g) => {
          const r = rows.get(g.id);
          return <GoalCard key={g.id} goal={g} row={r} color={colorOf(g.id)} onEdit={() => setEditing(g)} onChanged={done} />;
        })}
        {!goals.length && (
          <div className="fin-card fin-empty">
            <h3>No goals yet</h3>
            <p className="fin-muted">Add a trip you're planning, a yearly bill you'd rather not be surprised by, or a safety net. Finigan works out what to put aside each month.</p>
            <button onClick={() => setEditing("new")}>Add your first goal</button>
          </div>
        )}
      </div>

      {sched.length > 0 && (
        <ChartCard
          title="Putting money aside"
          caption="How much to move into each goal per month to reach every target on time. Open-ended goals get what's spare."
          legend={schedGoals.map((g) => ({ label: g.name, color: colorOf(g.id) }))}
          table={
            <DataTable
              rows={plan.schedule}
              columns={[
                { label: "Month", value: (s) => monthLabel(s.month) },
                ...schedGoals.map((g) => ({ label: g.name, value: (s: (typeof plan.schedule)[number]) => gbp(s.parts[String(g.id)] ?? 0), num: true })),
                { label: "Total", value: (s) => gbp(s.total_p), num: true },
              ]}
            />
          }
        >
          <ColumnChart
            labels={plan.schedule.map((s) => monthShort(s.month))}
            details={plan.schedule.map((s) => monthLabel(s.month))}
            series={schedGoals.map((g) => ({ id: String(g.id), label: g.name, color: colorOf(g.id), values: plan.schedule.map((s) => (s.parts[String(g.id)] ?? 0) / 100) }))}
            format={fmt}
            label="Monthly amounts to put aside per goal"
          />
        </ChartCard>
      )}
    </div>
  );
}

function GoalCard({ goal: g, row: r, color, onEdit, onChanged }: { goal: Goal; row?: GoalPlanRow; color: string; onEdit: () => void; onChanged: () => void }) {
  const api = useApi();
  const [amount, setAmount] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const pct = Math.min(100, (g.saved_p / g.target_p) * 100);
  const expectedPct = r?.expected_p != null ? Math.min(100, (r.expected_p / g.target_p) * 100) : null;
  const [icon, label] = STATUS[r?.status ?? "open"];
  const add = (sign: 1 | -1) => {
    const p = parsePounds(amount);
    if (!p) return setErr("Enter an amount in pounds");
    api.contribute(g.id, sign * p).then(() => (setAmount(""), setErr(null), onChanged()), (e) => setErr(String(e.message)));
  };
  return (
    <article className="fin-card fin-goal">
      <header>
        <span className="fin-dot" style={{ background: color }} />
        <h3>{g.name}</h3>
        <span className="fin-badge">{KINDS.find((k) => k[0] === g.kind)?.[1]}</span>
        {g.demo ? <span className="fin-badge src-demo">demo</span> : null}
        <button className="fin-quiet fin-small fin-push" onClick={onEdit}>
          Edit
        </button>
      </header>
      <div className="fin-goal-figs">
        <strong>{gbp(g.saved_p)}</strong>
        <span className="fin-muted"> of {gbp(g.target_p)}</span>
        <span className={`fin-status st-${(r?.status ?? "open").replace(" ", "-")}`}>
          <span aria-hidden>{icon}</span> {label}
        </span>
      </div>
      <div className="fin-goal-track" role="meter" aria-label={`${g.name} saved`} aria-valuenow={g.saved_p} aria-valuemax={g.target_p}>
        <div className="fin-goal-fill" style={{ width: `${pct}%`, background: color }} />
        {expectedPct != null && expectedPct > 0 && <div className="fin-goal-expected" style={{ left: `${expectedPct}%` }} title={`Where you'd be on a straight line: ${gbp(r!.expected_p!)}`} />}
      </div>
      <dl className="fin-goal-meta">
        <div>
          <dt>{g.target_date ? "By" : "Target"}</dt>
          <dd>{g.target_date ? dayYear(g.target_date) : "no date"}</dd>
        </div>
        <div>
          <dt>Per month</dt>
          <dd>{r && r.monthly_p ? gbp(r.monthly_p) : r?.status === "done" ? "–" : "nothing spare"}</dd>
        </div>
        <div>
          <dt>{g.target_date ? "Months left" : "Reached in"}</dt>
          <dd>{r?.months_left != null ? (g.target_date ? r.months_left : `${r.months_left} month${r.months_left === 1 ? "" : "s"}`) : "–"}</dd>
        </div>
      </dl>
      {g.notes && <p className="fin-muted fin-small">{g.notes}</p>}
      <div className="fin-row fin-goal-add">
        <input value={amount} onChange={(e) => setAmount(e.target.value)} placeholder="£" className="fin-num" aria-label={`Amount for ${g.name}`} inputMode="decimal" />
        <button onClick={() => add(1)}>Add</button>
        <button className="fin-quiet" onClick={() => add(-1)} title="Take money out (spent or moved)">
          Take out
        </button>
      </div>
      {err && <div className="fin-error-text">{err}</div>}
      {g.contributions.length > 0 && (
        <details>
          <summary className="fin-muted fin-small">{g.contributions.length} {g.contributions.length === 1 ? "entry" : "entries"}</summary>
          <ul className="fin-plain-list">
            {g.contributions
              .slice()
              .reverse()
              .map((c) => (
                <li key={c.id}>
                  {dayYear(c.date)} <span className="num">{gbp(c.amount_p)}</span> {c.note && <span className="fin-muted">{c.note}</span>}
                  <button className="fin-link fin-small" onClick={() => api.uncontribute(g.id, c.id).then(onChanged)}>
                    remove
                  </button>
                </li>
              ))}
          </ul>
        </details>
      )}
    </article>
  );
}

function GoalForm({ goal, shell, onDone, onCancel }: { goal: Goal | null; shell: Shell; onDone: () => void; onCancel: () => void }) {
  const api = useApi();
  const [f, setF] = useState({
    name: goal?.name ?? "",
    kind: goal?.kind ?? ("trip" as GoalKind),
    target: goal ? String(goal.target_p / 100) : "",
    date: goal?.target_date ?? "",
    start: goal?.start_date ?? "",
    priority: goal?.priority ?? 3,
    category_id: goal?.category_id ?? null,
    notes: goal?.notes ?? "",
  });
  const [err, setErr] = useState<string | null>(null);
  const save = () => {
    const target = parsePounds(f.target);
    if (!f.name.trim()) return setErr("Give it a name");
    if (!target || target <= 0) return setErr("Enter a target amount");
    if (f.kind !== "emergency" && !f.date) return setErr("Pick a date (only a safety net can be open-ended)");
    const body: GoalInput = {
      name: f.name.trim(),
      kind: f.kind,
      target_p: target,
      target_date: f.date || null,
      start_date: f.start || null,
      priority: f.priority,
      category_id: f.category_id,
      notes: f.notes,
    };
    (goal ? api.updateGoal(goal.id, body) : api.createGoal(body)).then(onDone, (e) => setErr(String(e.message)));
  };
  return (
    <section className="fin-card fin-form">
      <h3>{goal ? `Edit ${goal.name}` : "New goal"}</h3>
      <div className="fin-form-grid">
        <label>
          Name
          <input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="Lisbon in May" maxLength={80} />
        </label>
        <label>
          Kind
          <select value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value as GoalKind })}>
            {KINDS.map(([k, l, d]) => (
              <option key={k} value={k} title={d}>
                {l}
              </option>
            ))}
          </select>
        </label>
        <label>
          Target (£)
          <input value={f.target} onChange={(e) => setF({ ...f, target: e.target.value })} inputMode="decimal" placeholder="900" />
        </label>
        <label>
          {f.kind === "emergency" ? "By (optional)" : "By"}
          <input type="date" value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} />
        </label>
        <label>
          Saving since
          <input type="date" value={f.start} onChange={(e) => setF({ ...f, start: e.target.value })} title="Used to judge whether you're on track" />
        </label>
        <label>
          Priority
          <select value={f.priority} onChange={(e) => setF({ ...f, priority: Number(e.target.value) })}>
            {[1, 2, 3, 4, 5].map((p) => (
              <option key={p} value={p}>
                {p === 1 ? "1 (highest)" : p === 5 ? "5 (lowest)" : p}
              </option>
            ))}
          </select>
        </label>
        <label>
          Spending category (for the trip itself)
          <select value={f.category_id ?? ""} onChange={(e) => setF({ ...f, category_id: e.target.value ? Number(e.target.value) : null })}>
            <option value="">None</option>
            {shell.categories
              .filter((c) => c.kind === "spend")
              .map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
          </select>
        </label>
        <label className="fin-span-2">
          Notes
          <input value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} maxLength={500} placeholder="Flights ~£200, 4 nights" />
        </label>
      </div>
      {err && <div className="fin-error-text">{err}</div>}
      <div className="fin-row">
        <button className="fin-primary" onClick={save}>
          {goal ? "Save" : "Add goal"}
        </button>
        <button onClick={onCancel}>Cancel</button>
        {goal && (
          <>
            <button className="fin-quiet fin-push" onClick={() => api
                  .updateGoal(goal.id, {
                    name: goal.name,
                    kind: goal.kind,
                    target_p: goal.target_p,
                    target_date: goal.target_date,
                    start_date: goal.start_date,
                    priority: goal.priority,
                    category_id: goal.category_id,
                    notes: goal.notes,
                    archived: true,
                  })
                  .then(onDone)}>
              Archive
            </button>
            <button className="fin-quiet fin-danger-text" onClick={() => confirm(`Delete ${goal.name}?`) && api.deleteGoal(goal.id).then(onDone)}>
              Delete
            </button>
          </>
        )}
      </div>
    </section>
  );
}
