import { useEffect, useState } from "react";
import type { Shell } from "../App";
import { useApi, useLoad } from "../api";
import { day, money, relDays } from "../format";
import { safeUrl } from "../safe-url";
import type { Account, Connection, RemoteAccount } from "../types";
import { ErrorNote } from "../ui";

const STATUS: Record<Connection["status"], string> = {
  new: "Not connected yet",
  login: "Logging in…",
  waiting: "Waiting for approval in the Monzo app",
  ok: "Connected",
  error: "Problem",
};

const PROVIDER = {
  monzo: { label: "Monzo", fields: [["client_id", "Client ID"], ["client_secret", "Client secret"]] as const },
  akahu: { label: "Akahu (Kiwibank, Wise, NZ banks)", fields: [["app_token", "App ID token"], ["user_token", "User access token"]] as const },
};

const daysAgo = (iso: string) => Math.round((Date.now() - new Date(iso).getTime()) / 86_400_000);

/** Bank connections: sync straight from Monzo, or from Kiwibank / Wise / other NZ banks through
 *  Akahu, instead of downloading statements. Each bank account is linked to a Finigan account. */
export function BankConnections({ shell, accounts, onChanged }: { shell: Shell; accounts: Account[]; onChanged: () => void }) {
  const api = useApi();
  const [tick, setTick] = useState(0);
  const { data, error } = useLoad(() => api.connections(), [tick, shell.version]);
  const [adding, setAdding] = useState<Connection["provider"] | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const conns = data?.connections ?? [];

  // Poll while something is in progress; reload everything when it finishes.
  const busy = conns.some((c) => c.job.status === "running" || c.status === "login" || c.status === "waiting");
  useEffect(() => {
    if (!busy) return;
    const t = window.setInterval(() => setTick((x) => x + 1), 3000);
    return () => {
      window.clearInterval(t);
      onChanged();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [busy]);

  const reload = () => setTick((x) => x + 1);
  const fail = (e: Error) => setNote(e.message);

  return (
    <section className="fin-card">
      <header className="fin-row">
        <h2>Bank connections</h2>
        <span className="fin-push" />
        <button onClick={() => setAdding("monzo")}>Connect Monzo</button>
        <button onClick={() => setAdding("akahu")}>Connect Kiwibank / Wise (Akahu)</button>
      </header>
      <p className="fin-muted fin-small">
        Sync transactions straight from the bank instead of downloading statements: Monzo directly, Kiwibank, Wise and other New Zealand banks through
        Akahu. Read-only; keys and tokens are stored encrypted on this computer, for your Windows login only.
      </p>
      <ErrorNote error={error} />
      {note && (
        <div className="fin-banner fin-banner-info">
          {note}{" "}
          <button className="fin-link" onClick={() => setNote(null)}>
            Dismiss
          </button>
        </div>
      )}
      {adding && data && (
        <ConnectionForm
          provider={adding}
          redirect={data.monzo_redirect_uri}
          onDone={(msg) => (setAdding(null), msg && setNote(msg), reload())}
        />
      )}
      {conns.map((c) => (
        <ConnectionCard key={c.id} c={c} accounts={accounts} redirect={data!.monzo_redirect_uri} onChanged={() => (reload(), onChanged())} onError={fail} onNote={setNote} />
      ))}
      {!conns.length && !adding && <p className="fin-muted">No connections yet.</p>}
    </section>
  );
}

function ConnectionCard({
  c,
  accounts,
  redirect,
  onChanged,
  onError,
  onNote,
}: {
  c: Connection;
  accounts: Account[];
  redirect: string;
  onChanged: () => void;
  onError: (e: Error) => void;
  onNote: (s: string) => void;
}) {
  const api = useApi();
  const [editing, setEditing] = useState(false);
  const [loginUrl, setLoginUrl] = useState<string | null>(null);
  const running = c.job.status === "running";
  const login = () =>
    api.monzoLogin(c.id).then((r) => {
      const url = safeUrl(r.url);
      if (!url) return;
      setLoginUrl(url);
      window.open(url, "_blank", "noopener");
      onChanged();
    }, onError);
  const visible = c.accounts.filter((a) => !a.hidden);
  const hidden = c.accounts.filter((a) => a.hidden);
  return (
    <div className="fin-conn">
      <div className="fin-row">
        <h3>{c.name}</h3>
        <span className={`fin-badge fin-conn-${c.needs_reconnect ? "error" : c.status}`}>{c.needs_reconnect ? "Reconnect needed" : STATUS[c.status]}</span>
        {c.last_sync && <span className="fin-muted fin-small">synced {relDays(daysAgo(c.last_sync))}</span>}
        <span className="fin-push" />
        {c.provider === "monzo" && !c.needs_reconnect && (
          <button onClick={login} disabled={running} className={c.logged_in ? "" : "fin-primary"}>
            {c.logged_in ? "Log in again" : "Log in to Monzo"}
          </button>
        )}
        {!c.needs_reconnect && (c.provider === "akahu" || c.logged_in) && (
          <button onClick={() => api.syncConnection(c.id).then(onChanged, onError)} disabled={running} className={c.accounts.length ? "" : "fin-primary"}>
            {running ? (c.job.step === "syncing" ? "Syncing…" : "Waiting…") : "Sync now"}
          </button>
        )}
        <button className={c.needs_reconnect ? "fin-primary" : "fin-quiet"} onClick={() => setEditing(!editing)}>
          Settings
        </button>
      </div>
      {c.needs_reconnect && (
        <div className="fin-banner fin-banner-error">
          This computer can't read the saved login (a different PC or Windows login, or a damaged file). Open Settings and enter both keys again
          {c.provider === "monzo" ? ", then log in to Monzo" : ""}. Your imported transactions are safe.
        </div>
      )}
      {c.status === "login" && loginUrl && (
        <p className="fin-small">
          Monzo's login opened in your browser (or{" "}
          <a href={loginUrl} target="_blank" rel="noopener noreferrer">
            open it here
          </a>
          ). Monzo emails you a link: open it on this computer.
        </p>
      )}
      {(c.status === "waiting" || (running && c.job.step?.startsWith("waiting"))) && (
        <div className="fin-banner">Open the Monzo app and approve Finigan's access. Your full history is fetched the moment you do.</div>
      )}
      {!c.needs_reconnect && c.last_error && c.status !== "waiting" && <div className="fin-banner fin-banner-error">{c.last_error}</div>}
      {!c.needs_reconnect && c.job.status === "failed" && c.job.error !== c.last_error && <div className="fin-banner fin-banner-error">{c.job.error}</div>}
      {c.job.status === "done" && (
        <p className="fin-small fin-muted">
          Last sync: {c.job.fetched ?? 0} fetched, {c.job.added ?? 0} new.
        </p>
      )}
      {editing && (
        <ConnectionForm
          provider={c.provider}
          redirect={redirect}
          existing={c}
          onDone={(msg) => (setEditing(false), msg && onNote(msg), onChanged())}
        />
      )}
      {visible.length > 0 && (
        <div className="fin-table-wrap">
          <table className="fin-table">
            <thead>
              <tr>
                <th>Bank account</th>
                <th className="num">Balance</th>
                <th>Fetched</th>
                <th>Imports into</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {visible.map((r) => (
                <RemoteRow key={r.remote_id} c={c} r={r} accounts={accounts} onChanged={onChanged} onError={onError} onNote={onNote} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {c.accounts.length > 0 && !c.accounts.some((a) => a.account_id) && (
        <p className="fin-small">Choose where each bank account's transactions go: a new account, or one you've already imported statements into.</p>
      )}
      {hidden.length > 0 && (
        <details className="fin-small">
          <summary className="fin-muted">{hidden.length} not synced</summary>
          {hidden.map((r) => (
            <div key={r.remote_id} className="fin-row">
              {r.name}
              <button className="fin-link" onClick={() => api.linkAccount(c.id, { remote_id: r.remote_id, account_id: null, hidden: false }).then(onChanged, onError)}>
                Sync again
              </button>
            </div>
          ))}
        </details>
      )}
    </div>
  );
}

function RemoteRow({
  c,
  r,
  accounts,
  onChanged,
  onError,
  onNote,
}: {
  c: Connection;
  r: RemoteAccount;
  accounts: Account[];
  onChanged: () => void;
  onError: (e: Error) => void;
  onNote: (s: string) => void;
}) {
  const api = useApi();
  const same = accounts.filter((a) => a.currency === r.currency);
  const link = (value: string) => {
    const body = value === "new" ? { remote_id: r.remote_id, create: true } : { remote_id: r.remote_id, account_id: value ? Number(value) : null };
    api.linkAccount(c.id, body).then((res) => {
      if (res.account_id) onNote(`${r.name}: ${res.added} transactions imported.${res.warnings.length ? " " + res.warnings.join(" ") : ""}`);
      onChanged();
    }, onError);
  };
  return (
    <tr>
      <td>
        {r.name}
        <div className="fin-muted fin-small">
          {r.currency} · {r.kind}
        </div>
      </td>
      <td className="num">{money(r.balance, r.currency)}</td>
      <td className="fin-small">
        {r.cached ? `${r.cached.toLocaleString("en-GB")} since ${day(r.cached_from!)}` : "–"}
      </td>
      <td>
        <select value={r.account_id ?? ""} onChange={(e) => link(e.target.value)} aria-label={`Where ${r.name} imports into`}>
          <option value="">Not imported</option>
          <option value="new">+ New account "{r.name}"</option>
          {same.map((a) => (
            <option key={a.id} value={a.id}>
              {a.name}
            </option>
          ))}
        </select>
        {r.account_id && r.import_from && <div className="fin-muted fin-small">from {day(r.import_from)} (earlier ones came from statements)</div>}
      </td>
      <td>
        {!r.account_id && (
          <button className="fin-quiet fin-small" title="Don't fetch or show this account" onClick={() => api.linkAccount(c.id, { remote_id: r.remote_id, hidden: true }).then(onChanged, onError)}>
            Hide
          </button>
        )}
      </td>
    </tr>
  );
}

function ConnectionForm({
  provider,
  redirect,
  existing,
  onDone,
}: {
  provider: Connection["provider"];
  redirect: string;
  existing?: Connection;
  onDone: (msg?: string) => void;
}) {
  const api = useApi();
  const spec = PROVIDER[provider];
  const [name, setName] = useState(existing?.name ?? (provider === "monzo" ? "Monzo" : "Akahu"));
  const [values, setValues] = useState<Record<string, string>>({});
  const [err, setErr] = useState<string | null>(null);
  const save = () => {
    const vals = Object.fromEntries(Object.entries(values).filter(([, v]) => v.trim()));
    const fresh = !existing || existing.needs_reconnect;
    if (fresh && spec.fields.some(([k]) => !vals[k])) return setErr("Fill in both fields.");
    (existing ? api.editConnection(existing.id, { name, values: vals }) : api.addConnection(provider, name, vals)).then(
      () => onDone(!fresh ? "Saved." : provider === "monzo" ? "Saved. Now press Log in to Monzo." : "Saved. Now press Sync now."),
      (e) => setErr(String(e.message)),
    );
  };
  return (
    <div className="fin-card fin-form fin-inset">
      <h3>{existing ? `${existing.name} settings` : `Connect ${spec.label}`}</h3>
      {provider === "monzo" ? (
        <ol className="fin-steps">
          <li>
            Sign in at{" "}
            <a href="https://developers.monzo.com/" target="_blank" rel="noopener noreferrer">
              developers.monzo.com
            </a>{" "}
            with your Monzo email (approve the login in the Monzo app).
          </li>
          <li>
            Clients → <em>New OAuth Client</em>: any name, logo blank, <strong>Redirect URLs</strong> <code>{redirect}</code>, <strong>Confidentiality</strong>{" "}
            Confidential (so Finigan stays logged in).
          </li>
          <li>Copy its Client ID and Client secret here.</li>
          <li>
            Then <em>Log in to Monzo</em>: Monzo emails you a link (open it on this computer), then asks you to approve Finigan in the app. Finigan
            fetches your whole history straight away (Monzo only allows that in the first 5 minutes; after that it keeps the last 90 days in sync).
          </li>
        </ol>
      ) : (
        <ol className="fin-steps">
          <li>
            Sign up at{" "}
            <a href="https://my.akahu.nz/" target="_blank" rel="noopener noreferrer">
              my.akahu.nz
            </a>{" "}
            and connect Kiwibank, Wise and any other accounts there.
          </li>
          <li>
            Under <em>Developers</em>, create a <strong>personal app</strong> (free, read-only, only your own accounts).
          </li>
          <li>Copy its App ID token and User access token here, then press Sync now. Akahu keeps about a year of history.</li>
        </ol>
      )}
      <div className="fin-form-grid">
        <label>
          Name
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={60} />
        </label>
        {spec.fields.map(([k, label]) => (
          <label key={k}>
            {label}
            <input
              type="password"
              autoComplete="off"
              value={values[k] ?? ""}
              onChange={(e) => setValues({ ...values, [k]: e.target.value })}
              placeholder={existing?.configured[k] ? "saved (leave empty to keep)" : ""}
            />
          </label>
        ))}
      </div>
      {err && <div className="fin-error-text">{err}</div>}
      <div className="fin-row">
        <button className="fin-primary" onClick={save}>
          Save
        </button>
        <button onClick={() => onDone()}>Cancel</button>
        {existing && (
          <button
            className="fin-quiet fin-danger-text fin-push"
            onClick={() =>
              confirm(`Remove ${existing.name}? Its saved tokens are deleted; transactions already imported stay.`) &&
              api.deleteConnection(existing.id).then(() => onDone("Connection removed."))
            }
          >
            Remove connection
          </button>
        )}
      </div>
    </div>
  );
}
