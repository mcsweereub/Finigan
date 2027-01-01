# Finigan

Personal finance from your bank statements. You import CSV or OFX exports from each of your accounts,
and Finigan:

- **sorts the spending into categories** automatically: transfers between your own accounts, your rules,
  merchants you've corrected before, built-in UK merchant rules and the bank's own category, then a
  local or cloud AI model for whatever is left. Anything it isn't sure of goes in a review queue.
- **compares spending with budgets** per category, with a pace line through the month.
- **finds recurring payments** (salary, rent, bills, subscriptions) and works out what they cost a year.
- **forecasts your balance** month by month, with a likely range, the bills coming up and your planned
  trips landing on their dates.
- **plans money for goals**: trips, yearly bills and a safety net. It says how much to set aside each
  month, and whether a typical month leaves enough.
- **gets advice from Claude**, through your Claude subscription (Claude Code) with no API key, or through
  the API, Ollama, or by copying a summary into claude.ai.
- **syncs from banks directly**: Monzo through its developer API, and Kiwibank, Wise and other New
  Zealand banks through Akahu. **PDF statements** are read by Claude Code.
- **handles several currencies** (a Kiwibank account in NZD next to UK accounts in GBP), and lets you
  **split a transaction** across categories.

It runs as a standalone Windows app and plugs into the hub as a tab, using the same hub contract as
[TheInformantGUI](../TheInformantGUI) and [Dealer](../Dealer).

```
src/finigan/
  importers/      csv_import (finds the header row, date format, money columns, paid in/out pairs),
                  ofx (OFX/QFX, tolerant), parse() picks one
  ingest.py       preview + import: sign handling for credit cards, dedupe per file and per row;
                  store_statement() is the one path files, PDFs and bank syncs all use
  pdf.py          PDF statements read by Claude Code (Read tool only, JSON schema), checked, -> CSV
  banks/          bank connections: monzo.py, akahu.py (fetch + normalise), sync.py (cache,
                  linking, import, Monzo's login listener, the sync timer)
  fx.py           exchange rates (ECB via Frankfurter, cached) and conversion to the home currency
  splits.py       one transaction split across categories; expanded in the ledger
  merchant.py     statement description -> merchant name + a stable key ("CARD PAYMENT TO TESCO 1234")
  categories.py   default categories and groups, built-in UK merchant rules, bank category hints
  categorise.py   transfers, rules, merchant memory, built-ins; set_category learns the merchant
  llm.py          Ollama / Claude API categorisation (batched, JSON schema), Claude Code CLI for advice
  recurring.py    recurring payment detection (weekly ... yearly) and future occurrences
  analytics.py    ledger, monthly totals, overview, spending, cash flow (Sankey), balances
  forecast.py     balance forecast with a p10-p90 band, goal plan and contribution schedule
  advice.py       the summary sent for advice (aggregates only) and the advice backends
  demo.py         14 months of labelled demo data across three accounts, through the real importers
  store.py        SQLite: accounts, imports, transactions, categories, rules, memory, goals, settings
  api/app.py      FastAPI; api/serve.py = `finigan-api --port N` (what the hub starts)
  desktop.py      `finigan-gui`: API on a free port + token, native pywebview window
  cli.py          `finigan-import`: import statement files from the command line
  hubcontract.py  backend contract helper (copy of Orpheus's shared/hubcontract.py)
ui/               React + Vite: dist/ (standalone) and dist-module/ (hub module, React external)
  src/charts/     the chart kit: LineChart, ColumnChart, RankedBars, MeterList, SegmentedBar,
                  CalendarHeatmap, Sankey, StatTile/Sparkline, ChartCard (with a table view)
  src/views/      Overview, Spending, Cashflow, Forecast, Goals, Advice, Transactions, Budgets,
                  Import, Settings
  src/module.tsx  hub export: <FiniganModule apiBase token themePackage navigate/> + manifest
manifest.json     hub contract: how to start the backend and where the module / iframe UI is
```

## Run

You need [uv](https://docs.astral.sh/uv/) 0.11.14+, Node.js 20+ and npm 11.10+ (older npm installs from
the lock file but ignores the cool-off below; check with `npm --version`).

```powershell
uv sync --locked                     # exactly what uv.lock says
cd ui; npm ci; npm run build; cd ..  # exactly what package-lock.json says
copy .env.example .env               # optional: everything in it is optional
uv run finigan-gui                   # the desktop app
```

On first run, pick **Look around with demo data** to try every view with made-up accounts (clearly labelled, and
removable in one click), or add your accounts and import statements.

Development (live reload):
```powershell
uv run finigan-api --dev             # port 8767; prints a link with a fresh session token
cd ui; npm run dev                   # then open that link (http://localhost:5173/#token=...)
```

Import from the command line: `uv run finigan-import --account "Current account" statement.csv`.

Tests: `uv run pytest`. Lint: `uv run ruff check src tests`.

## Dependency cool-off

A new package release isn't picked up until it has been public for 7 days, so that a malicious one has
time to be noticed and pulled (`exclude-newer` in `pyproject.toml`, `min-release-age` in `ui/.npmrc`).
It applies when versions are chosen (adding or upgrading). `uv sync --locked` and `npm ci` install what
the lock files already say.

**Urgent security fix that's less than 7 days old.** First check the advisory names that exact version
and that it comes from the real project. Then skip the wait for that one update and review the lock
file diff before committing.

- **Python** (`NAME` is the package): add this line under `[tool.uv]` in `pyproject.toml`

  ```toml
  exclude-newer-package = { NAME = false }
  ```

  then run `uv lock --upgrade-package NAME` and `uv sync --locked`. Commit both files. Remove the line
  (and run `uv lock`) once the release is more than 7 days old; removing it sooner can move the package
  back to an older version. Don't pass the override only on the command line: the next `uv run` drops it.
- **UI**, in `ui/`: `npm install NAME@VERSION --min-release-age=0` for a package listed in
  `package.json`, or `npm update NAME --min-release-age=0` for one that's only a dependency of another.
  Any other new versions that command pulls in skip the wait too, so read the `package-lock.json` diff.

## Importing statements

In your banking app or website look for "Download statement" or "Export transactions" and choose CSV,
or OFX / Money / Quicken. Each file goes into one account, and the preview shows how Finigan read it
before anything is saved.

- **CSV.** Finigan finds the header row (banks often put account details above it) and recognises the
  usual column names: date, description / name / details / memo, amount, or separate paid in / paid out
  (debit / credit) columns, and balance and category if present. It handles £ signs, thousands commas,
  brackets and DR/CR for negatives, and UK or US dates (it picks whichever format parses the file).
- **Credit cards** often export purchases as positive numbers. With the sign setting on auto, a credit
  card account whose rows are mostly positive gets flipped so money out is negative. You can force it.
- **Overlaps are fine.** The same file twice is refused. Transactions already imported are skipped (by
  the bank's transaction id in OFX, or date + amount + description + how many times that repeats).
  Each import can be undone.
- **PDF statements** are read by Claude through your Claude Code login (see below).

### PDF statements

Drop a PDF on the Import page. Finigan copies it into an empty folder and runs Claude Code there with
only the Read tool (`--safe-mode` keeps it inside that folder) and a fixed JSON answer format. The rows
are checked against the statement's own opening and closing balance and its running balance, and any
mismatch is shown. Then the rows go through the same preview as a CSV, so you see what was read before
anything is saved. The PDF goes to Claude and nowhere else, and the copy is deleted afterwards. A long
statement takes a minute or two.

You can also do it from the Claude Code chat window: ask Claude to read the PDF and write a CSV
(`Date,Description,Amount,Balance`, ISO dates, money out negative), then
`uv run finigan-import --account "Kiwibank" --dry-run statement.csv` to check it and the same without
`--dry-run` to import it. `uv run finigan-import --list` shows the accounts.

## Bank connections

Accounts & import → Bank connections. Read-only. Keys and tokens are never returned by the API. They
are encrypted with Windows DPAPI in `secrets.dpapi.json` in the data folder, not in the database, so
only your Windows login on this PC can read the file (programs running as you still can). On another
PC, after restoring a backup made elsewhere, or if the file is damaged, the connection says
"Reconnect needed": enter both keys again in its Settings. Logins saved in plain text by an older
version are encrypted and purged from the database on start.

| Connection | Covers | What you need |
|---|---|---|
| **Monzo** | your Monzo accounts and pots | a free OAuth client at developers.monzo.com (confidential, redirect URL `http://127.0.0.1:47618/monzo/callback`) |
| **Akahu** | Kiwibank, ANZ, ASB, BNZ, Westpac and other NZ banks, and Wise | a free *personal app* at my.akahu.nz, with your banks connected there |

- **Monzo**: *Log in to Monzo* opens Monzo's login in your browser. Monzo emails you a link (open it
  on this computer), then you approve Finigan in the Monzo app. Monzo lets an app read the full history
  only in the first 5 minutes after approval, so Finigan fetches everything then. After that it syncs
  the last 90 days (refreshing its login itself). Pots appear as a separate "Monzo pots" account, and
  moves into and out of pots pair up as transfers.
- **Akahu** gives about a year of history. Its New Zealand dates are used, so an evening payment in
  Auckland isn't filed under the previous day.
- **Wise** directly: Wise's personal API tokens no longer give transaction history for UK accounts
  (statements via API are limited to accounts based in a few other countries), so Wise comes through
  Akahu, or as CSV statements from wise.com.
- Each bank account is linked to a Finigan account: a new one, or one you've already imported
  statements into. In that case only transactions after its newest one are imported, so nothing is
  doubled. Fetched transactions are cached, so linking later still has the full history.
- While the app runs it syncs every 12 hours (Settings), and AI categorising runs on what's new.

## Currencies

Each account has its own currency, and every total is in your home currency (Settings, GBP by default).
Rows from an account in another currency are converted at that day's European Central Bank rate (from
Frankfurter, cached: only currency codes and dates are sent). The original amount is kept and shown
next to the converted one, and account balances show both. Transfers between accounts in different
currencies (Kiwibank NZD to Wise GBP) are matched within 3%, which allows for the exchange spread.
Changing the home currency, or correcting an account's currency, converts everything again.

## Splitting a transaction

Transactions → ⋯ → *Split across categories*: share one payment between categories (a supermarket shop
that was partly household things, a dinner you paid for friends). The parts must add up to the
transaction exactly, and every chart counts each part in its own category. A split is a manual choice,
so rules and the AI leave it alone. Choosing a single category again replaces the split.

## How categorising works

In this order, first match wins:

1. **Transfers.** The same amount out of one of your accounts and into another within 3 days (a
   setting) is a transfer, or a credit card payment. Transfers never count as spending or income.
2. **Your rules** (Budgets & rules → Rules): "description contains" (or a regular expression with a
   `re:` prefix), optionally only money in or out, or only in one account.
3. **Merchant memory.** When you change a transaction's category, Finigan remembers that merchant and
   applies it to its other transactions in the same direction (you can turn that off per change).
4. **Built-in rules** for common UK merchants (supermarkets, TfL, energy companies, streaming...).
5. **The bank's own category**, if the export has one (Monzo, Starling and others).
6. **AI**, for what's still uncategorised: merchants are sent in batches, as merchant name + typical
   amount + count (never account details), to Ollama (default, local, free) or the Claude API. The
   answer is constrained to your category names. Guesses below the confidence setting go to the
   review queue. It runs after each import (a setting), or from Transactions → Suggest with AI.

Each transaction shows where its category came from: You, Rule, Remembered, Auto, Bank, AI or Transfer.

## The views, and why these charts

The aim is that every number is shown in the form that answers its question best, and every chart has
a table view.

| View | Chart | Why |
|---|---|---|
| This month | hero figure, stat tiles with 12-month sparklines | "Am I OK this month?" is one number, not a chart. |
| | cumulative pace line vs typical month and budget pace | Shows *when* in the month you're running fast, which totals can't. |
| | meter list for budgets | Bars on one baseline with over/near/ok said in words, not just colour. |
| | tall segmented bar | Part-to-whole of a handful of groups, read at a glance (no pie). |
| Spending | stacked monthly columns by group, drill down group → category | Change over time and its make-up. |
| | ranked horizontal bars with a budget tick | Comparing categories and merchants: the longest bar wins. |
| | calendar heatmap by weekday, with weekday averages | Daily habits and spikes (weekends, payday). |
| Cash flow | mirrored columns (in above, out below) with a net tick | In vs out on one axis, no dual axis. |
| | savings rate line with a 20% reference | A ratio over time. |
| | Sankey: income → groups → categories | Where every pound went in one picture. |
| Forecast | balance line, solid history then dashed forecast, shaded 80% range | Uncertainty shown, not hidden; dots mark big costs and goal dates. |
| | costs coming up as stacked columns | Lumpy months (yearly bills, trips) stand out. |
| | annual cost of recurring payments as ranked bars | £12 a month becomes £144 a year. |
| Goals | progress bars with a "where you should be" tick | Ahead or behind in one look. |
| | contribution schedule as stacked columns | What to move into each goal each month. |

Colours: each group keeps one colour everywhere (Bills, Everyday, Lifestyle, Travel, Finance, Income,
Savings; transfers and other are grey). The palette was checked for colour-blind separation in light
and dark mode. Status (over budget, behind) always comes with a word or symbol, not colour alone.

## Forecast and goals

- **Income** = recurring income (salary...) on its schedule, plus the median of other income.
- **Bills and subscriptions** = each recurring payment on its own schedule (weekly to yearly).
- **Day-to-day** = the median of your recent months (6 by default) without the recurring payments.
- **Planned** = dated goals (trips, yearly bills) land as a cost in their target month.
- **Range** = the spread of your day-to-day spending, growing with the square root of time (p10-p90).
- **Goals**: a dated goal needs (target - saved) ÷ months left each month, until the month before its
  date. Open-ended goals (an emergency fund) get whatever is spare after that, by priority. "Ahead" or
  "behind" compares what's saved with a straight line from the goal's start to its date.

Saved money is tracked per goal (Add / Take out); it's earmarked within your balance, not a separate
account. The forecast shows how much of the balance is set aside.

## Advice from Claude

The Ask Claude page offers four ways to get advice:

| Backend | What it needs | Cost |
|---|---|---|
| **Claude (your subscription)** | Claude Code signed in with your Claude account (the VS Code extension's binary is found automatically, or `claude` on PATH, or `CLAUDE_CLI`) | included in your plan |
| Claude API | `ANTHROPIC_API_KEY` in `.env` | per use |
| Ollama | Ollama running locally | free, local |
| Copy to claude.ai | nothing: copies the prompt; paste it into a chat | included in your plan |

The subscription route runs `claude -p` with no tools, no MCP servers, no session saved and an empty
working folder. Any `ANTHROPIC_API_KEY` is removed from its environment, so it can't fall back to API
billing.

**What is sent** is a summary only: monthly totals, category averages, budgets, recurring payments,
goals and the forecast, plus top merchant names if you leave that on. Never account names or numbers,
statement descriptions or individual transactions. "See exactly what's sent" shows the text first.
The advice is general guidance, not regulated financial advice.

## Settings

Home currency, how often bank connections sync, categorisation backend and model (Ollama `qwen3:4b`
by default, or a Claude model), the confidence
needed before an AI guess is trusted, whether AI runs after each import, the transfer matching window,
the forecast horizon, how many months count as "typical", and the low-balance warning line.

## Hub contract (v1)

This is the same contract as TheInformantGUI (`hubcontract.py` is a copy of
Orpheus's `shared/hubcontract.py`). The backend:
- listens on `127.0.0.1:{port}` and answers `GET /health` without a token;
- requires the session token on everything else, as the `X-Hub-Token` header only (never `?token=`).
  It's never optional: `finigan-api` started by hand without `HUB_TOKEN` makes one and prints a link;
- refuses non-loopback `Host` headers;
- allows cross-origin calls and framing only from `HUB_ORIGIN` (the hub; `--dev` adds the Vite dev
  server). With none, it's same-origin only;
- sends security headers: a self-only CSP, nosniff, no referrer, `no-store` on `/api`. `/docs` only
  with `--dev`.

The manifest passes `{token}` and `{origin}`. The UI is either the ES module `FiniganModule` or the
iframe page at `/#token={token}`. The module takes the hub's `themePackage`: Finigan's `--fin-*`
colours, font and corner radius map from its `--hub-*` properties, falling back to Finigan's own
light/dark look.

The desktop app (`finigan-gui`) uses a stable port, 47617 (`FINIGAN_GUI_PORT`), next to Dealer's 47616.
