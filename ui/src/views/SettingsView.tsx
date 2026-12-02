import { useEffect, useState } from "react";
import type { Shell } from "../App";
import { useApi, useLoad } from "../api";
import { gbp, parsePounds } from "../format";
import type { Settings } from "../types";
import { CURRENCIES } from "./ImportView";
import { ErrorNote, PageHead } from "../ui";

export function SettingsView({ shell }: { shell: Shell }) {
  const api = useApi();
  const s = useLoad(() => api.settings(), []);
  const [refresh, setRefresh] = useState(0);
  const llm = useLoad(() => api.llmStatus(refresh > 0), [refresh]);
  const [draft, setDraft] = useState<Settings | null>(null);
  const [warn, setWarn] = useState("");
  const [msg, setMsg] = useState<string | null>(null);

  useEffect(() => {
    if (s.data) {
      setDraft(s.data.settings);
      setWarn(String(s.data.settings.low_balance_warning / 100));
    }
  }, [s.data]);
  if (!draft) return <ErrorNote error={s.error} />;
  const set = <K extends keyof Settings>(k: K, v: Settings[K]) => setDraft({ ...draft, [k]: v });
  const save = () => {
    const w = parsePounds(warn);
    if (w == null || w < 0) return setMsg("The low-balance line isn't an amount.");
    api.saveSettings({ ...draft, low_balance_warning: w }).then(() => (setMsg("Saved."), shell.changed()), (e) => setMsg(String(e.message)));
  };
  const ol = llm.data?.ollama;

  return (
    <div>
      <PageHead title="Settings">
        <button className="fin-primary" onClick={save}>
          Save
        </button>
      </PageHead>
      {msg && <div className="fin-banner fin-banner-info">{msg}</div>}

      <section className="fin-card fin-form">
        <h2>Categorising with AI</h2>
        <p className="fin-muted">
          Rules, your own choices and a list of common UK merchants categorise most transactions. A language model handles what's left: it sees
          only merchant names, an example description, in or out, and a rough amount.
        </p>
        <div className="fin-form-grid">
          <label>
            Model for categorising
            <select value={draft.llm_backend} onChange={(e) => set("llm_backend", e.target.value as Settings["llm_backend"])}>
              <option value="ollama">Ollama (this computer, free)</option>
              <option value="anthropic">Claude API (needs ANTHROPIC_API_KEY)</option>
              <option value="off">Off</option>
            </select>
          </label>
          {draft.llm_backend === "ollama" && (
            <label>
              Ollama model
              <select value={draft.ollama_model} onChange={(e) => set("ollama_model", e.target.value)}>
                {!ol?.models.includes(draft.ollama_model) && <option value={draft.ollama_model}>{draft.ollama_model} (not installed)</option>}
                {ol?.models.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>
              <span className="fin-small fin-muted">
                {ol ? (ol.running ? `Ollama is running at ${ol.host}.` : "Ollama isn't running: start the Ollama app.") : "Checking…"}{" "}
                <button className="fin-link" onClick={() => setRefresh((r) => r + 1)}>
                  Check again
                </button>
              </span>
            </label>
          )}
          {draft.llm_backend === "anthropic" && (
            <label>
              Claude model
              <select value={draft.anthropic_model} onChange={(e) => set("anthropic_model", e.target.value)}>
                <option value="claude-haiku-5-5">Haiku 5.5 (cheapest, plenty for this)</option>
                <option value="claude-sonnet-5-5">Sonnet 5.5</option>
              </select>
              <span className="fin-small fin-muted">{llm.data?.anthropic_key ? "API key found." : "No ANTHROPIC_API_KEY in .env."}</span>
            </label>
          )}
          <label className="fin-check">
            <input type="checkbox" checked={draft.auto_categorise_llm} onChange={(e) => set("auto_categorise_llm", e.target.checked)} />
            Ask the model straight after each import
          </label>
          <label>
            Check AI guesses below this confidence
            <select value={draft.llm_min_confidence} onChange={(e) => set("llm_min_confidence", Number(e.target.value))}>
              {[0.5, 0.6, 0.7, 0.8, 0.9, 1].map((v) => (
                <option key={v} value={v}>
                  {v === 1 ? "Check every AI guess" : `${Math.round(v * 100)}%`}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="fin-row">
          <button onClick={() => api.runRules().then((r) => (setMsg(`Recategorised: ${Object.entries(r.counts).map(([k, v]) => `${v} ${k}`).join(", ")}.`), shell.changed()))}>
            Re-run rules on everything
          </button>
          <span className="fin-muted fin-small">Never changes categories you chose yourself.</span>
        </div>
      </section>

      <section className="fin-card fin-form">
        <h2>Forecast</h2>
        <div className="fin-form-grid">
          <label>
            Default months ahead
            <input type="number" min={3} max={24} value={draft.forecast_months} onChange={(e) => set("forecast_months", Number(e.target.value))} className="fin-num" />
          </label>
          <label>
            Months a "typical month" is built from
            <input type="number" min={2} max={24} value={draft.history_months} onChange={(e) => set("history_months", Number(e.target.value))} className="fin-num" />
          </label>
          <label>
            Warn when the balance could drop below ({draft.home_currency})
            <input value={warn} onChange={(e) => setWarn(e.target.value)} className="fin-num" inputMode="decimal" />
            <span className="fin-small fin-muted">now {gbp(draft.low_balance_warning)}</span>
          </label>
          <label>
            Days apart a transfer between your accounts can be
            <input type="number" min={0} max={10} value={draft.transfer_window_days} onChange={(e) => set("transfer_window_days", Number(e.target.value))} className="fin-num" />
          </label>
        </div>
      </section>

      <section className="fin-card">
        <h2>Currency and syncing</h2>
        <div className="fin-form-grid">
          <label>
            Home currency
            <select value={draft.home_currency} onChange={(e) => set("home_currency", e.target.value)}>
              {CURRENCIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
            <span className="fin-small fin-muted">
              Every total is in this. Accounts in other currencies (Kiwibank in NZD, a Wise EUR balance) are converted at each day's European Central
              Bank rate; their own amounts are kept and shown too. Changing it converts everything again.
            </span>
          </label>
          <label>
            Sync bank connections every
            <select value={draft.sync_hours} onChange={(e) => set("sync_hours", Number(e.target.value))}>
              <option value={0}>only when I press Sync</option>
              <option value={6}>6 hours</option>
              <option value={12}>12 hours</option>
              <option value={24}>day</option>
            </select>
            <span className="fin-small fin-muted">while Finigan is open</span>
          </label>
        </div>
      </section>

      <section className="fin-card">
        <h2>Where things are</h2>
        <ul className="fin-plain-list">
          <li>
            Your data lives in <code>.finigan_data/finigan.sqlite3</code> in the Finigan folder (or <code>FINIGAN_DATA_DIR</code>). Nothing is uploaded.
          </li>
          <li>
            Keys go in <code>.env</code> (see <code>.env.example</code>): <code>ANTHROPIC_API_KEY</code> (optional), <code>OLLAMA_HOST</code>, <code>CLAUDE_CLI</code>.
          </li>
          <li>Claude Code: {llm.data ? (llm.data.claude_cli ? `found${llm.data.claude_cli_source === "vscode" ? " (VS Code extension)" : ""}` : "not found") : "…"}.</li>
        </ul>
      </section>
    </div>
  );
}
