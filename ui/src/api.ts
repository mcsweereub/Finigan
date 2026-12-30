import { createContext, useContext, useEffect, useRef, useState } from "react";
import type {
  Account, AdviceBackend, AdviceEntry, Balances, Cashflow, Category, Forecast, Goal, GoalInput, GoalPlan, Group,
  Connection, ImportRecord, ImportResult, Job, LlmStatus, Overview, PdfJob, Preview, Recurring, Rule, Settings, Spending,
  SplitPart, Status, Transaction,
} from "./types";

type Query = Record<string, string | number | boolean | null | undefined>;

function qs(q?: Query): string {
  if (!q) return "";
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(q)) if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
}

export function createApi(base: string, token?: string) {
  const headers: Record<string, string> = token ? { "X-Hub-Token": token } : {};

  async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
    const r = await fetch(base + path, {
      method,
      headers: body === undefined ? headers : { ...headers, "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (!r.ok) {
      let msg = (await r.text()).slice(0, 400);
      try {
        const j = JSON.parse(msg);
        const d = j.detail;
        msg = typeof d === "string" ? d : Array.isArray(d) ? d.map((e: { msg: string }) => e.msg).join("; ") : msg;
      } catch {
        /* not JSON */
      }
      throw new Error(msg || `${r.status}`);
    }
    return r.json() as Promise<T>;
  }
  const get = <T,>(path: string, q?: Query) => call<T>("GET", path + qs(q));

  return {
    status: () => get<Status>("/api/status"),
    settings: () => get<{ settings: Settings; defaults: Settings }>("/api/settings"),
    saveSettings: (s: Partial<Settings>) => call<{ settings: Settings }>("PUT", "/api/settings", s),
    llmStatus: (refresh = false) => get<LlmStatus>("/api/llm/status", { refresh }),

    accounts: () => get<{ accounts: Account[]; imports: ImportRecord[] }>("/api/accounts"),
    createAccount: (a: Partial<Account>) => call<{ account: Account }>("POST", "/api/accounts", a),
    updateAccount: (id: number, a: Partial<Account>) => call<{ account: Account }>("PUT", `/api/accounts/${id}`, a),
    deleteAccount: (id: number) => call<{ ok: boolean }>("DELETE", `/api/accounts/${id}`),
    undoImport: (id: number) => call<{ removed: number }>("DELETE", `/api/imports/${id}`),
    balances: (q: Query) => get<Balances>("/api/balances", q),

    preview: (filename: string, content: string, account_id: number | null, sign: string) =>
      call<Preview>("POST", "/api/import/preview", { filename, content, account_id, sign }),
    importFile: (filename: string, content: string, account_id: number, sign: string) =>
      call<ImportResult>("POST", "/api/import", { filename, content, account_id, sign }),

    runRules: () => call<{ transfers_matched: number; counts: Record<string, number> }>("POST", "/api/categorise/run"),
    runLlm: () => call<{ job: Job; pending: number }>("POST", "/api/categorise/llm"),
    job: () => get<{ job: Job }>("/api/categorise/job"),

    transactions: (q: Query) => get<{ transactions: Transaction[]; total: number; sum_p: number }>("/api/transactions", q),
    patchTx: (id: number, body: { category_id?: number; apply_to_merchant?: boolean; notes?: string; excluded?: boolean; reviewed?: boolean }) =>
      call<{ transaction: Transaction; changed: number }>("PATCH", `/api/transactions/${id}`, body),
    bulk: (ids: number[], body: { category_id?: number; reviewed?: boolean }) => call<{ updated: number }>("POST", "/api/transactions/bulk", { ids, ...body }),

    splits: (id: number) => get<{ parts: SplitPart[] }>(`/api/transactions/${id}/splits`),
    saveSplits: (id: number, parts: SplitPart[]) =>
      call<{ parts: SplitPart[]; transaction: Transaction }>("PUT", `/api/transactions/${id}/splits`, {
        parts: parts.map((p) => ({ category_id: p.category_id, amount: p.amount, note: p.note })),
      }),

    readPdf: (filename: string, data_b64: string) => call<{ job: PdfJob }>("POST", "/api/pdf", { filename, data_b64 }),
    pdfJob: () => get<{ job: PdfJob }>("/api/pdf/job"),
    clearPdf: () => call<{ job: PdfJob }>("DELETE", "/api/pdf/job"),

    connections: () => get<{ connections: Connection[]; monzo_redirect_uri: string; currencies: string[] }>("/api/connections"),
    addConnection: (provider: Connection["provider"], name: string, values: Record<string, string>) =>
      call<{ id: number }>("POST", "/api/connections", { provider, name, values }),
    editConnection: (id: number, body: { name?: string; values?: Record<string, string> }) =>
      call<{ ok: boolean }>("PUT", `/api/connections/${id}`, body),
    deleteConnection: (id: number) => call<{ ok: boolean }>("DELETE", `/api/connections/${id}`),
    dismissOldBackupsNotice: () => call<{ ok: boolean }>("DELETE", "/api/notices/old-backups"),
    monzoLogin: (id: number) => call<{ url: string }>("POST", `/api/connections/${id}/login`),
    syncConnection: (id: number, full = false) => call<{ job: Connection["job"] }>("POST", `/api/connections/${id}/sync`, { full }),
    linkAccount: (id: number, body: { remote_id: string; account_id?: number | null; create?: boolean; import_from?: string | null; hidden?: boolean }) =>
      call<{ account_id: number | null; added: number; warnings: string[] }>("POST", `/api/connections/${id}/link`, body),

    categories: () => get<{ categories: Category[]; groups: Group[] }>("/api/categories"),
    createCategory: (c: Partial<Category>) => call<{ category: Category }>("POST", "/api/categories", c),
    updateCategory: (id: number, c: Partial<Category>) => call<{ category: Category }>("PUT", `/api/categories/${id}`, c),
    deleteCategory: (id: number) => call<{ ok: boolean }>("DELETE", `/api/categories/${id}`),
    saveBudgets: (budgets: Record<number, number | null>) => call<{ categories: Category[] }>("PUT", "/api/budgets", { budgets }),
    suggestBudgets: (months = 3) => get<{ suggestions: Record<string, number>; months: string[] }>("/api/budgets/suggest", { months }),
    rules: () => get<{ rules: Rule[] }>("/api/rules"),
    createRule: (r: { pattern: string; category_id: number; direction?: string; apply_now?: boolean }) =>
      call<{ rule_id: number; matched: number }>("POST", "/api/rules", r),
    deleteRule: (id: number) => call<{ ok: boolean }>("DELETE", `/api/rules/${id}`),
    memory: () => get<{ memory: { merchant_key: string; category: string; source: string; confidence: number | null; model: string | null }[] }>("/api/merchants/memory"),
    forget: (key: string) => call<{ ok: boolean }>("DELETE", `/api/merchants/memory/${encodeURIComponent(key)}`),

    overview: (q: Query) => get<Overview>("/api/overview", q),
    spending: (q: Query) => get<Spending>("/api/spending", q),
    cashflow: (q: Query) => get<Cashflow>("/api/cashflow", q),
    forecast: (q: Query) => get<Forecast>("/api/forecast", q),
    recurring: (q: Query) => get<{ recurring: Recurring[]; ignored: { merchant_key: string }[] }>("/api/recurring", q),
    flagRecurring: (merchant_key: string, state: Recurring["state"]) => call<{ ok: boolean }>("POST", "/api/recurring/flag", { merchant_key, state }),

    goals: () => get<{ goals: Goal[]; plan: GoalPlan }>("/api/goals"),
    createGoal: (g: GoalInput) => call<{ goal: Goal }>("POST", "/api/goals", g),
    updateGoal: (id: number, g: GoalInput & { archived?: boolean }) => call<{ goal: Goal }>("PUT", `/api/goals/${id}`, g),
    deleteGoal: (id: number) => call<{ ok: boolean }>("DELETE", `/api/goals/${id}`),
    contribute: (id: number, amount_p: number, note = "") => call<{ id: number }>("POST", `/api/goals/${id}/contributions`, { amount_p, note }),
    uncontribute: (id: number, cid: number) => call<{ ok: boolean }>("DELETE", `/api/goals/${id}/contributions/${cid}`),

    advicePreview: (question: string, include_merchants?: boolean) =>
      call<{ system: string; prompt: string }>("POST", "/api/advice/preview", { question, include_merchants }),
    ask: (question: string, backend?: AdviceBackend, model?: string, include_merchants?: boolean) =>
      call<{ id?: number; answer: string | null; error?: string | null; prompt?: string; backend: string }>("POST", "/api/advice", {
        question, backend, model: model || undefined, include_merchants,
      }),
    adviceHistory: () => get<{ history: AdviceEntry[] }>("/api/advice"),
    deleteAdvice: (id: number) => call<{ ok: boolean }>("DELETE", `/api/advice/${id}`),

    loadDemo: () => call<{ added: number }>("POST", "/api/demo"),
    clearDemo: () => call<{ accounts_removed: number }>("DELETE", "/api/demo"),
  };
}

export type Api = ReturnType<typeof createApi>;
export const ApiContext = createContext<Api | null>(null);

export function useApi(): Api {
  const api = useContext(ApiContext);
  if (!api) throw new Error("useApi outside FiniganModule");
  return api;
}

/** Tiny fetch hook: { data, error, loading, reload }. On reload the previous data stays on screen
 *  (charts dim while loading instead of flashing a skeleton). */
export function useLoad<T>(load: () => Promise<T>, deps: unknown[]) {
  const [state, setState] = useState<{ data?: T; error?: string; loading: boolean }>({ loading: true });
  const [tick, setTick] = useState(0);
  const seq = useRef(0);
  useEffect(() => {
    const mine = ++seq.current;
    setState((s) => ({ ...s, loading: true }));
    load().then(
      (data) => mine === seq.current && setState({ data, loading: false }),
      (e) => mine === seq.current && setState((s) => ({ ...s, error: String(e?.message ?? e), loading: false })),
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);
  return { ...state, reload: () => setTick((t) => t + 1) };
}
