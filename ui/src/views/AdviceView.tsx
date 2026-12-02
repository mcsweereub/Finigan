import { useEffect, useState, type ReactNode } from "react";
import type { Shell } from "../App";
import { useApi, useLoad } from "../api";
import type { AdviceBackend } from "../types";
import { ErrorNote, PageHead } from "../ui";

const QUESTIONS = [
  "Where could I realistically cut £200 a month?",
  "Can I afford all my planned trips? What should I put aside each month?",
  "Which subscriptions and bills look worth reviewing or switching?",
  "Is my emergency fund big enough for my spending?",
  "Set me realistic monthly budgets based on my spending.",
  "What stands out as unusual in my recent spending?",
];

const CLI_MODELS = [
  ["sonnet", "Sonnet (balanced)"],
  ["opus", "Opus (most thorough)"],
  ["haiku", "Haiku (fastest)"],
];
const API_MODELS = [
  ["claude-sonnet-5-5", "Sonnet 5.5"],
  ["claude-opus-5-5", "Opus 5.5"],
  ["claude-haiku-5-5", "Haiku 5.5"],
];

export function AdviceView({ shell }: { shell: Shell }) {
  const api = useApi();
  const llm = useLoad(() => api.llmStatus(), []);
  const settings = useLoad(() => api.settings(), []);
  const history = useLoad(() => api.adviceHistory(), [shell.version]);
  const [backend, setBackend] = useState<AdviceBackend>("claude_cli");
  const [model, setModel] = useState("sonnet");
  const [question, setQuestion] = useState("");
  const [merchants, setMerchants] = useState(true);
  const [preview, setPreview] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [answer, setAnswer] = useState<{ text?: string | null; error?: string | null; prompt?: string } | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    const s = settings.data?.settings;
    if (!s) return;
    setBackend(s.advice_backend);
    setModel(s.advice_model);
    setMerchants(s.advice_include_merchants);
  }, [settings.data]);

  const st = llm.data;
  const options: { id: AdviceBackend; title: string; note: ReactNode; ok: boolean }[] = [
    {
      id: "claude_cli",
      title: "Claude (your subscription)",
      ok: !!st?.claude_cli,
      note: st?.claude_cli
        ? `Through Claude Code${st.claude_cli_source === "vscode" ? " (the VS Code extension)" : ""}, signed in with your Claude account. No API key or API billing.`
        : "Claude Code wasn't found. Install it, or set CLAUDE_CLI in .env to the path of claude.exe.",
    },
    { id: "anthropic", title: "Claude API", ok: !!st?.anthropic_key, note: st?.anthropic_key ? "Uses ANTHROPIC_API_KEY (billed per use)." : "Add ANTHROPIC_API_KEY to .env to use this." },
    {
      id: "ollama",
      title: "Ollama (this computer)",
      ok: !!st?.ollama.running,
      note: st?.ollama.running ? `Private and free; slower and less sharp. ${st.ollama.models.length} models installed.` : "Ollama isn't running.",
    },
    { id: "copy", title: "Copy to claude.ai", ok: true, note: "Copies the question and summary; you paste it into a chat yourself." },
  ];
  const models =
    backend === "claude_cli" ? CLI_MODELS : backend === "anthropic" ? API_MODELS : backend === "ollama" ? (st?.ollama.models ?? []).map((m) => [m, m]) : [];

  const choose = (b: AdviceBackend) => {
    setBackend(b);
    setModel(b === "claude_cli" ? "sonnet" : b === "anthropic" ? "claude-sonnet-5-5" : b === "ollama" ? st?.ollama.models[0] ?? "" : "");
    setAnswer(null);
  };
  const ask = () => {
    setBusy(true);
    setAnswer(null);
    setCopied(false);
    api.ask(question, backend, model, merchants).then(
      (r) => {
        setBusy(false);
        setAnswer({ text: r.answer, error: r.error, prompt: r.prompt });
        api.saveSettings({ advice_backend: backend, advice_model: model || undefined, advice_include_merchants: merchants });
        history.reload();
      },
      (e) => (setBusy(false), setAnswer({ error: String(e.message) })),
    );
  };
  const copy = (text: string) => navigator.clipboard.writeText(text).then(() => setCopied(true));

  return (
    <div>
      <PageHead title="Ask Claude" sub="Get a second opinion on your spending, budgets and goals." />
      <ErrorNote error={llm.error} />

      <section className="fin-card">
        <h3>Who to ask</h3>
        <div className="fin-options" role="radiogroup" aria-label="Who to ask">
          {options.map((o) => (
            <button key={o.id} role="radio" aria-checked={backend === o.id} className={`fin-option ${backend === o.id ? "on" : ""} ${o.ok ? "" : "off"}`} onClick={() => choose(o.id)}>
              <strong>
                {o.ok ? "● " : "○ "}
                {o.title}
              </strong>
              <span className="fin-muted fin-small">{o.note}</span>
            </button>
          ))}
        </div>
        {models.length > 0 && (
          <label className="fin-inline fin-mt">
            Model
            <select value={model} onChange={(e) => setModel(e.target.value)}>
              {models.map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </select>
          </label>
        )}
      </section>

      <section className="fin-card">
        <h3>Your question</h3>
        <div className="fin-chips">
          {QUESTIONS.map((q) => (
            <button key={q} className="fin-chip" onClick={() => setQuestion(q)}>
              {q}
            </button>
          ))}
        </div>
        <textarea rows={3} value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="Ask anything about your finances, or leave empty for a general review." maxLength={2000} />
        <div className="fin-row fin-mt">
          <button className="fin-primary" onClick={ask} disabled={busy || !options.find((o) => o.id === backend)?.ok}>
            {busy ? "Thinking…" : backend === "copy" ? "Build the prompt" : "Ask"}
          </button>
          <label className="fin-check" title="Merchant names appear only in the list of recurring payments">
            <input type="checkbox" checked={merchants} onChange={(e) => setMerchants(e.target.checked)} />
            Include merchant names
          </label>
          <button className="fin-quiet fin-push" onClick={() => (preview ? setPreview(null) : api.advicePreview(question, merchants).then((p) => setPreview(p.prompt)))}>
            {preview ? "Hide" : "See exactly what's sent"}
          </button>
        </div>
        <p className="fin-muted fin-small">
          Only a summary is sent: monthly totals, category averages, budgets, recurring payments, goals and the forecast. Never account names or
          numbers, statement descriptions or individual transactions.
        </p>
        {preview && <pre className="fin-pre">{preview}</pre>}
        {busy && backend !== "copy" && <p className="fin-muted">{backend === "ollama" ? "Local models can take a few minutes." : "This usually takes under a minute."}</p>}
      </section>

      {answer && (
        <section className="fin-card fin-answer">
          {answer.error && <div className="fin-banner fin-banner-error">{answer.error}</div>}
          {answer.prompt && (
            <>
              <p>Copy this and paste it into a new chat at claude.ai:</p>
              <div className="fin-row">
                <button className="fin-primary" onClick={() => copy(answer.prompt!)}>
                  {copied ? "Copied ✓" : "Copy to clipboard"}
                </button>
                <a className="fin-btn" href="https://claude.ai/new" target="_blank" rel="noreferrer noopener">
                  Open claude.ai
                </a>
              </div>
              <pre className="fin-pre">{answer.prompt}</pre>
            </>
          )}
          {answer.text && <RichText text={answer.text} />}
        </section>
      )}

      {history.data && history.data.history.length > 0 && (
        <section className="fin-card">
          <h3>Earlier answers</h3>
          {history.data.history.map((h) => (
            <details key={h.id} className="fin-history">
              <summary>
                <span>{h.question || "General review"}</span>
                <span className="fin-muted fin-small">
                  {" "}
                  · {h.backend}
                  {h.model ? ` ${h.model}` : ""} · {new Date(h.created_at).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}
                </span>
              </summary>
              {h.error ? <p className="fin-error-text">{h.error}</p> : <RichText text={h.answer ?? ""} />}
              <button className="fin-link fin-small" onClick={() => api.deleteAdvice(h.id).then(history.reload)}>
                delete
              </button>
            </details>
          ))}
        </section>
      )}
    </div>
  );
}

/** Model output as React nodes (never HTML): headings, bullet lists and **bold**. */
export function RichText({ text }: { text: string }) {
  const blocks: ReactNode[] = [];
  let list: ReactNode[] = [];
  const flush = () => {
    if (list.length) blocks.push(<ul key={`l${blocks.length}`}>{list}</ul>);
    list = [];
  };
  const inline = (s: string) =>
    s.split(/(\*\*[^*]+\*\*)/g).map((part, i) => (part.startsWith("**") && part.endsWith("**") ? <strong key={i}>{part.slice(2, -2)}</strong> : part));
  text.split(/\r?\n/).forEach((raw, i) => {
    const line = raw.trimEnd();
    const h = line.match(/^#{1,4}\s+(.*)/);
    const li = line.match(/^\s*(?:[-*•]|\d+[.)])\s+(.*)/);
    if (h) {
      flush();
      blocks.push(<h4 key={i}>{inline(h[1])}</h4>);
    } else if (li) {
      list.push(<li key={i}>{inline(li[1])}</li>);
    } else if (!line.trim()) {
      flush();
    } else {
      flush();
      blocks.push(<p key={i}>{inline(line)}</p>);
    }
  });
  flush();
  return <div className="fin-rich">{blocks}</div>;
}
