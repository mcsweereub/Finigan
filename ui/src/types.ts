// Shapes the API returns (pence everywhere). Fields the UI doesn't need are left out.

export interface Group {
  name: string;
  slot: number | null;
}

export interface Status {
  old_backups_notice: boolean;
  home_currency: string;
  accounts: number;
  transactions: number;
  date_from: string | null;
  date_to: string | null;
  days_old: number | null;
  review: number;
  demo: boolean;
  job: Job;
  groups: Group[];
}

export interface Job {
  status: "idle" | "running" | "done" | "failed";
  done?: number;
  total?: number;
  categorised?: number;
  transactions?: number;
  model?: string;
  errors?: string[];
}

export interface Account {
  id: number;
  name: string;
  institution: string;
  kind: "current" | "savings" | "credit" | "cash";
  opening_balance_p: number;
  identifier: string;
  currency: string;
  archived: number;
  tx_count: number;
  first_date: string | null;
  last_date: string | null;
  balance_p: number;
  /** In the account's own currency, when that isn't the home currency. */
  native_balance: number | null;
}

export interface ImportRecord {
  id: number;
  account_id: number;
  filename: string;
  format: string;
  rows: number;
  added: number;
  duplicates: number;
  date_from: string;
  date_to: string;
  imported_at: string;
}

export interface Category {
  id: number;
  name: string;
  grp: string;
  kind: "income" | "spend" | "saving" | "transfer";
  description: string;
  budget_p: number | null;
  builtin: number;
}

export interface Transaction {
  id: number;
  account_id: number;
  account: string;
  date: string;
  amount_p: number;
  description: string;
  merchant: string;
  merchant_key: string;
  category_id: number | null;
  category: string | null;
  grp: string | null;
  kind: string | null;
  cat_source: "manual" | "rule" | "memory" | "builtin" | "bank" | "llm" | "transfer" | "none";
  confidence: number | null;
  reviewed: number;
  excluded: number;
  notes: string;
  balance_p: number | null;
  demo: number;
  orig_amount: number | null;
  currency: string | null;
  fx_rate: number | null;
  split_count: number;
}

export interface SplitPart {
  id?: number;
  category_id: number;
  amount: number;
  note: string;
  category?: string;
  grp?: string;
}

export interface PdfJob {
  status: "idle" | "running" | "done" | "failed";
  filename?: string;
  csv?: string;
  rows?: number;
  currency?: string | null;
  account?: string | null;
  opening_balance?: number | null;
  closing_balance?: number | null;
  warnings?: string[];
  error?: string;
}

export interface RemoteAccount {
  remote_id: string;
  name: string;
  institution: string;
  kind: Account["kind"];
  currency: string;
  balance: number | null;
  balance_at: string | null;
  account_id: number | null;
  account_name: string | null;
  import_from: string | null;
  hidden: number;
  cached: number;
  cached_from: string | null;
}

export interface Connection {
  id: number;
  provider: "monzo" | "akahu";
  name: string;
  status: "new" | "login" | "waiting" | "ok" | "error";
  last_sync: string | null;
  last_error: string | null;
  configured: Record<string, boolean>;
  logged_in: boolean;
  needs_reconnect: boolean;
  accounts: RemoteAccount[];
  job: { status: "idle" | "running" | "done" | "failed"; step?: string; added?: number; fetched?: number; error?: string };
}

export interface Rule {
  id: number;
  pattern: string;
  category_id: number;
  category: string;
  direction: "any" | "out" | "in";
  priority: number;
}

export interface Preview {
  format: string;
  columns: Record<string, string>;
  rows: number;
  date_from: string;
  date_to: string;
  money_in_p: number;
  money_out_p: number;
  has_balance: boolean;
  inverted: boolean;
  account_hint: string | null;
  suggested_account_id: number | null;
  currency: string;
  warnings: string[];
  sample: { date: string; amount_p: number; description: string; merchant: string; balance_p: number | null }[];
}

export interface ImportResult {
  already_imported?: boolean;
  rows: number;
  added: number;
  duplicates: number;
  transfers_matched?: number;
  inverted?: boolean;
  uncategorised?: number;
  categorised?: Record<string, number>;
  warnings: string[];
  llm_job?: Job;
}

export interface Upcoming {
  date: string;
  merchant: string;
  amount_p: number;
  direction: "in" | "out";
  kind: string;
  category: string | null;
  grp: string | null;
}

export interface Overview {
  empty: boolean;
  month: string;
  latest_month: string;
  scope: "budgeted" | "all";
  spent_ref: number;
  budgeted_count: number;
  months_available: string[];
  last_date: string;
  days_old: number;
  is_current: boolean;
  day: number;
  days_in_month: number;
  kpis: {
    spend: number;
    spend_prev: number;
    spend_prev_same_day: number;
    income: number;
    income_prev: number;
    left: number;
    left_prev: number;
    saving: number;
    savings_rate: number | null;
    balance: number;
  };
  series: { month: string; spend: number; income: number; left: number }[];
  pace: { day: number; actual: number | null; typical: number | null; budget: number | null }[];
  budget_total: number | null;
  reference: "budget" | "typical";
  left_to_spend: number | null;
  per_day: number | null;
  days_left: number;
  bills_left: number;
  budgets: { category: string; category_id: number; grp: string; spent_p: number; budget_p: number | null; typical_p: number; pct: number | null }[];
  upcoming: Upcoming[];
  groups: Record<string, number>;
  accounts: { id: number; name: string; kind: string; balance_p: number; last_date: string | null }[];
}

export interface Spending {
  from: string;
  to: string;
  level: "grp" | "category";
  group: string | null;
  category: string | null;
  total_p: number;
  prev_total_p: number | null;
  change_pct: number | null;
  monthly_avg_p: number;
  by_month: { month: string; values: Record<string, number> }[];
  by_category: { category: string; grp: string; total_p: number; prev_p: number | null; monthly_p: number; budget_p: number | null; count: number }[];
  by_merchant: { merchant_key: string; merchant: string; category: string; grp: string; total_p: number; count: number }[];
  daily: { date: string; all: number; day_to_day: number }[];
}

export interface CashflowMonth {
  month: string;
  income: number;
  spend: number;
  saving: number;
  left: number;
  groups: Record<string, number>;
  savings_rate: number | null;
}

export interface Cashflow {
  from: string;
  to: string;
  months: CashflowMonth[];
  totals: { income: number; spend: number; saving: number; left: number; to_savings: number };
  sankey: { nodes: { id: string; label: string; column: number; grp: string }[]; links: { source: string; target: string; value: number }[] };
}

export interface Recurring {
  merchant_key: string;
  merchant: string;
  category: string | null;
  grp: string | null;
  direction: "in" | "out";
  kind: "income" | "bill" | "subscription";
  cadence: string;
  amount_p: number;
  last_amount_p: number;
  count: number;
  last_date: string;
  next_date: string;
  annual_p: number;
  active: boolean;
  state: "detected" | "confirmed" | "ignored";
}

export interface GoalPlanRow {
  id: number;
  name: string;
  kind: GoalKind;
  target_p: number;
  saved_p: number;
  remaining_p: number;
  target_date: string | null;
  priority: number;
  pct: number;
  months_left: number | null;
  monthly_p: number;
  expected_p: number | null;
  status: "done" | "overdue" | "ahead" | "on track" | "behind" | "open";
}

export interface GoalPlan {
  surplus_p: number;
  needed_p: number;
  free_p: number;
  affordable: boolean;
  goals: GoalPlanRow[];
  schedule: { month: string; parts: Record<string, number>; total_p: number }[];
}

export type GoalKind = "trip" | "sinking" | "emergency" | "purchase";

export interface Goal {
  id: number;
  name: string;
  kind: GoalKind;
  target_p: number;
  target_date: string | null;
  start_date: string;
  priority: number;
  category_id: number | null;
  notes: string;
  archived: number;
  demo: number;
  saved_p: number;
  contributions: { id: number; date: string; amount_p: number; note: string }[];
}

export interface GoalInput {
  name: string;
  kind: GoalKind;
  target_p: number;
  target_date: string | null;
  start_date?: string | null;
  priority: number;
  category_id: number | null;
  notes: string;
}

export interface ForecastMonth {
  month: string;
  partial: boolean;
  income: number;
  bills: number;
  subscriptions: number;
  saving: number;
  variable: number;
  planned: number;
  net: number;
  balance: number;
  low: number;
  high: number;
  earmarked: number;
  items: { date: string; label: string; amount_p: number; kind: string }[];
}

export interface Forecast {
  empty: boolean;
  as_of: string;
  start_balance: number;
  months: ForecastMonth[];
  history: { month: string; balance: number }[];
  typical: { income: number; bills: number; subscriptions: number; saving: number; variable: number; surplus: number };
  variable_by_group: Record<string, number>;
  lowest: { month: string; balance: number };
  lowest_low: { month: string; low: number };
  below_warning: string[];
  warning_level: number;
  recurring_count: number;
  goals_plan: GoalPlan;
}

export interface Settings {
  llm_backend: "ollama" | "anthropic" | "off";
  ollama_model: string;
  anthropic_model: string;
  advice_backend: AdviceBackend;
  advice_model: string;
  advice_include_merchants: boolean;
  auto_categorise_llm: boolean;
  llm_min_confidence: number;
  transfer_window_days: number;
  forecast_months: number;
  history_months: number;
  low_balance_warning: number;
  home_currency: string;
  sync_hours: number;
}

export type AdviceBackend = "claude_cli" | "anthropic" | "ollama" | "copy";

export interface LlmStatus {
  ollama: { running: boolean; models: string[]; host: string };
  anthropic_key: boolean;
  claude_cli: boolean;
  claude_cli_source: "vscode" | "path" | null;
}

export interface AdviceEntry {
  id: number;
  created_at: string;
  backend: string;
  model: string | null;
  question: string;
  answer: string | null;
  error: string | null;
}

export interface Balances {
  months: { month: string; values: Record<string, number>; total: number }[];
  accounts: { id: number; name: string; kind: string }[];
}
