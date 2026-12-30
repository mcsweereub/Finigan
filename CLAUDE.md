# Finigan

Personal finance from bank statement exports: categorise, budget, cash flow, forecast, goals, advice.
It is one module of the user's hub (see ../TheInformantGUI/CLAUDE.md for the hub design: pywebview +
React + FastAPI, hub contract v1). It must work both standalone (`finigan-gui`) and as a hub tab
(`manifest.json`, `FiniganModule`). Sibling app with the same structure: ../Dealer.

## Rules
- Don't edit `hubcontract.py` here: it's a copy of `shared/hubcontract.py` in the Orpheus repo (`scripts/sync-contract.ps1` there updates it).
- The session token is never optional (create_app needs one; tests use conftest TOKEN/AUTH) and is
  only accepted as the X-Hub-Token header. CORS/framing only for explicit origins (HUB_ORIGIN, --dev).
- Money is integer hundredths everywhere in Python and the API; negative = money out. `amount_p` /
  `balance_p` are in the home currency; `orig_amount` / `orig_balance` / `currency` / `fx_rate` keep
  the account's own. Convert to whole units only for drawing charts. Transfers between the user's own
  accounts are never spending or income.
- Every import path (files, PDFs, bank syncs) goes through `ingest.store_statement` (conversion,
  dedupe, transfer matching, categorising). Don't insert transactions anywhere else.
- Splits: parts are stored in the account currency and must sum to the transaction; the home share
  is pro rata in `splits.expand`, which `analytics.ledger()` applies. A split row is `manual`.
- Exchange rates only via `fx.rates` (cached). Tests never fetch them (conftest patches
  `fx.frankfurter`).
- Bank connections: secrets are saved only through `vault.py` (encrypted in `secrets.dpapi.json`), never in the database, API responses, errors or logs
  (`sync.public` reports only which are set). Read-only scopes only; never add payments. Tests use
  httpx.MockTransport, never the real Monzo/Akahu APIs. Monzo's callback listener (port 47618) is
  the only thing outside HubGuard: it accepts one request with the random `state`, and only while a
  login is in progress. Don't widen it.
- PDF reading: Claude Code gets only the Read tool, `--safe-mode`, an empty folder holding just the
  PDF (deleted after), and a JSON schema. Rows are always checked (`pdf.check`) and previewed before
  import.
- Totals must agree across views: Overview, Spending, Cash flow and Forecast all build on
  `analytics.ledger()` (and `_value`). Don't compute spending a second way in a new endpoint.
- Never overwrite a category the user chose (`cat_source = 'manual'`) or a transfer pairing
  automatically. Rules/memory/built-ins only fill `none`/`builtin`/`bank`/`llm` rows.
- Financial data leaves the machine only through the chosen AI backend, and only as summaries:
  categorisation sends merchant name + typical amount + count; advice sends `advice.summary()`
  (aggregates, never account names/numbers, descriptions or individual transactions). Keep the
  "See exactly what's sent" preview truthful when changing either.
- The Claude Code CLI backend must stay tool-less and API-key-less: `--tools ""`,
  `--strict-mcp-config`, `--no-session-persistence`, empty sandbox cwd, ANTHROPIC_API_KEY and
  ANTHROPIC_AUTH_TOKEN stripped from its env, prompt on stdin.
- API reports whether keys are set, never their values. Tests never hit Ollama, the Claude API or the
  CLI (fake chat/run functions; FakeProbe in conftest).
- Demo data must always be labelled as demo in the UI, and import through the real importers.
- Charts (ui/src/charts): one colour per group, fixed slot (charts/colors.ts mirrors
  categories.GROUPS); no dual axes; every ChartCard gets a table view; projections dashed; status
  carries a word/symbol, not colour alone. Text uses text tokens, never series colours.
- Colours come from tokens: `--fin-*` map from the hub theme's `--hub-*` (styles.css, src/theme.ts).
  UI styles stay scoped under `.fin`. No global CSS, and no router that touches the URL.
- Not regulated advice: keep the advice system prompt's guidance (UK, general, MoneyHelper) intact.

- Wise's personal API tokens don't give UK accounts their statements (checked Dec 2026): Wise comes
  via Akahu or CSV. Don't build a direct Wise connector without re-checking their docs.

## Checks
- `uv run pytest`, `uv run ruff check src tests`; UI: `cd ui; npm run build` (runs tsc).
  Node is at `C:\Program Files\nodejs` (on the PowerShell PATH, not Git Bash).
- Visual check: `HUB_TOKEN=<16+ chars> FINIGAN_DATA_DIR=<scratch> uv run finigan-api --port 8823
  --db <scratch>.sqlite3`, POST /api/demo, then screenshot `http://127.0.0.1:8823/#token=...&view=X`
  with headless Edge. Never point experiments at the user's .finigan_data.
