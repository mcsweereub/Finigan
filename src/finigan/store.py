"""SQLite storage: accounts, imports, transactions, categories, rules, merchant memory, goals,
advice history and settings.

Money is stored as integer pence (`amount_p`): negative = money out of the account, positive = in.
One connection shared across threads behind a lock (the API is small and local).
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .categories import DEFAULT_CATEGORIES, GROUP_ORDER

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  institution TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL DEFAULT 'current',          -- current | savings | credit | cash
  opening_balance_p INTEGER NOT NULL DEFAULT 0,  -- used when statements carry no balance column
  identifier TEXT NOT NULL DEFAULT '',           -- last 4 digits / OFX account id, to match imports
  currency TEXT NOT NULL DEFAULT 'GBP',          -- the account's own currency (ISO 4217)
  archived INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS imports (
  id INTEGER PRIMARY KEY,
  account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
  filename TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  format TEXT NOT NULL,
  rows INTEGER NOT NULL,
  added INTEGER NOT NULL,
  duplicates INTEGER NOT NULL,
  date_from TEXT, date_to TEXT,
  imported_at TEXT NOT NULL,
  UNIQUE(account_id, sha256)
);
CREATE TABLE IF NOT EXISTS categories (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  grp TEXT NOT NULL,
  kind TEXT NOT NULL,                 -- income | spend | saving | transfer
  description TEXT NOT NULL DEFAULT '',
  budget_p INTEGER,                   -- monthly target (spend) / expected (income); NULL = none
  sort INTEGER NOT NULL DEFAULT 0,
  builtin INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS transactions (
  id INTEGER PRIMARY KEY,
  account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
  import_id INTEGER REFERENCES imports(id) ON DELETE SET NULL,
  date TEXT NOT NULL,
  amount_p INTEGER NOT NULL,          -- in the home currency (converted at that day's rate)
  orig_amount INTEGER,                -- in the account's currency, hundredths (NULL = same as amount_p)
  currency TEXT,                      -- the account's currency when the row was stored
  fx_rate REAL,                       -- home units per account unit used for amount_p
  description TEXT NOT NULL,
  merchant TEXT NOT NULL,
  merchant_key TEXT NOT NULL,
  bank_category TEXT,
  balance_p INTEGER,
  orig_balance INTEGER,
  category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL,
  cat_source TEXT NOT NULL DEFAULT 'none',  -- manual | rule | memory | builtin | bank | llm | transfer | none
  confidence REAL,
  reviewed INTEGER NOT NULL DEFAULT 0,
  transfer_id INTEGER,
  excluded INTEGER NOT NULL DEFAULT 0,
  notes TEXT NOT NULL DEFAULT '',
  dedupe_key TEXT NOT NULL,
  demo INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  UNIQUE(account_id, dedupe_key)
);
CREATE INDEX IF NOT EXISTS tx_date ON transactions(date);
CREATE INDEX IF NOT EXISTS tx_merchant ON transactions(merchant_key);
CREATE INDEX IF NOT EXISTS tx_category ON transactions(category_id);
CREATE TABLE IF NOT EXISTS rules (
  id INTEGER PRIMARY KEY,
  pattern TEXT NOT NULL,              -- case-insensitive text; "re:" prefix = regular expression
  category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
  direction TEXT NOT NULL DEFAULT 'any',  -- any | out | in
  account_id INTEGER REFERENCES accounts(id) ON DELETE CASCADE,
  priority INTEGER NOT NULL DEFAULT 100,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS merchant_memory (
  merchant_key TEXT PRIMARY KEY,
  category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
  source TEXT NOT NULL,               -- manual | llm
  confidence REAL,
  model TEXT,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS recurring_flags (
  merchant_key TEXT PRIMARY KEY,
  state TEXT NOT NULL                 -- confirmed | ignored
);
CREATE TABLE IF NOT EXISTS goals (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'trip',  -- trip | sinking | emergency | purchase
  target_p INTEGER NOT NULL,
  target_date TEXT,
  start_date TEXT NOT NULL,
  priority INTEGER NOT NULL DEFAULT 3,
  category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL,
  notes TEXT NOT NULL DEFAULT '',
  archived INTEGER NOT NULL DEFAULT 0,
  demo INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS goal_contributions (
  id INTEGER PRIMARY KEY,
  goal_id INTEGER NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
  date TEXT NOT NULL,
  amount_p INTEGER NOT NULL,
  note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS advice (
  id INTEGER PRIMARY KEY,
  created_at TEXT NOT NULL,
  backend TEXT NOT NULL,
  model TEXT,
  question TEXT NOT NULL,
  answer TEXT,
  error TEXT
);
CREATE TABLE IF NOT EXISTS splits (
  id INTEGER PRIMARY KEY,
  tx_id INTEGER NOT NULL REFERENCES transactions(id) ON DELETE CASCADE,
  category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL,
  amount INTEGER NOT NULL,            -- in the account's currency, same sign as the transaction;
                                      -- parts sum to its original amount (home share is pro rata)
  note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS split_tx ON splits(tx_id);
CREATE TABLE IF NOT EXISTS fx_rates (
  date TEXT NOT NULL,
  base TEXT NOT NULL,
  quote TEXT NOT NULL,
  rate REAL NOT NULL,
  PRIMARY KEY (date, base, quote)
);
CREATE TABLE IF NOT EXISTS connections (
  id INTEGER PRIMARY KEY,
  provider TEXT NOT NULL,             -- monzo | akahu
  name TEXT NOT NULL,
  secrets TEXT NOT NULL DEFAULT '{}', -- old plain-text column: emptied on start, see banks/sync.py
  secret_ref TEXT,                    -- random name of the login in secrets.dpapi.json (vault.py)
  status TEXT NOT NULL DEFAULT 'new', -- new | waiting | ok | error
  last_sync TEXT,
  last_error TEXT,
  created_at TEXT NOT NULL
);
-- What a connection's bank reports, cached: accounts and their transactions, normalised. Fetching
-- and importing are separate so Monzo's full history (only fetchable in the first 5 minutes) is
-- kept even before you've linked its accounts.
CREATE TABLE IF NOT EXISTS remote_accounts (
  connection_id INTEGER NOT NULL REFERENCES connections(id) ON DELETE CASCADE,
  remote_id TEXT NOT NULL,
  name TEXT NOT NULL,
  institution TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL DEFAULT 'current',
  currency TEXT NOT NULL DEFAULT 'GBP',
  balance INTEGER,                    -- hundredths, in its currency, as last reported
  balance_at TEXT,
  account_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL,  -- the linked Finigan account
  import_from TEXT,                   -- only import rows on/after this date
  hidden INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (connection_id, remote_id)
);
CREATE TABLE IF NOT EXISTS remote_tx (
  connection_id INTEGER NOT NULL REFERENCES connections(id) ON DELETE CASCADE,
  remote_account TEXT NOT NULL,
  ext_id TEXT NOT NULL,
  date TEXT NOT NULL,
  amount INTEGER NOT NULL,            -- hundredths, in the account's currency, negative = out
  description TEXT NOT NULL,
  balance INTEGER,
  category TEXT,
  PRIMARY KEY (connection_id, ext_id)
);
CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
"""

SETTINGS_DEFAULTS: dict[str, Any] = {
    "llm_backend": "ollama",          # ollama | anthropic | off  (categorising)
    "ollama_model": "qwen3:4b",
    "anthropic_model": "claude-haiku-5-5",
    "advice_backend": "claude_cli",   # claude_cli | anthropic | ollama | copy
    "advice_model": "sonnet",         # Claude Code alias / API model id / Ollama model
    "advice_include_merchants": True,
    "auto_categorise_llm": True,      # run the LLM after each import
    "llm_min_confidence": 0.6,        # below this an LLM guess stays in the review queue
    "transfer_window_days": 3,
    "forecast_months": 12,
    "history_months": 6,              # months a "typical month" is built from
    "month_start_day": 1,             # payday-based months later; calendar months for now
    "low_balance_warning": 20000,     # pence: forecast flags months that dip below this
    "home_currency": "GBP",           # every total is in this; other accounts convert at the day's rate
    "sync_hours": 12,                 # bank connections sync this often while the app runs (0 = by hand)
}

# Columns added after the first release: (table, column, definition). Applied on open.
MIGRATIONS = [
    ("accounts", "currency", "TEXT NOT NULL DEFAULT 'GBP'"),
    ("transactions", "orig_amount", "INTEGER"),
    ("transactions", "currency", "TEXT"),
    ("transactions", "fx_rate", "REAL"),
    ("transactions", "orig_balance", "INTEGER"),
    ("connections", "secret_ref", "TEXT"),
]


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path | str):
        self.path = str(path)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.execute("PRAGMA secure_delete = ON")  # deleted rows are zeroed, not left on disk
        self._migrate()
        self.db.executescript(SCHEMA)
        self._seed_categories()

    def _migrate(self) -> None:
        for table, col, decl in MIGRATIONS:
            cols = {r[1] for r in self.db.execute(f"PRAGMA table_info({table})")}
            if cols and col not in cols:
                self.db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
        self.db.commit()

    # -- low level -------------------------------------------------------------------------
    def q(self, sql: str, args: Iterable[Any] = ()) -> list[dict[str, Any]]:
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, tuple(args)).fetchall()]

    def one(self, sql: str, args: Iterable[Any] = ()) -> dict[str, Any] | None:
        rows = self.q(sql, args)
        return rows[0] if rows else None

    def x(self, sql: str, args: Iterable[Any] = ()) -> int:
        """Execute and commit; returns lastrowid (inserts) or rowcount (updates)."""
        with self.lock:
            cur = self.db.execute(sql, tuple(args))
            self.db.commit()
            return cur.lastrowid if sql.lstrip().upper().startswith("INSERT") else cur.rowcount

    def close(self) -> None:
        with self.lock:
            self.db.close()

    # -- categories ------------------------------------------------------------------------
    def _seed_categories(self) -> None:
        with self.lock:
            if self.db.execute("SELECT COUNT(*) FROM categories").fetchone()[0]:
                return
            for i, (name, grp, kind, desc) in enumerate(DEFAULT_CATEGORIES):
                self.db.execute(
                    "INSERT INTO categories(name, grp, kind, description, sort, builtin) VALUES (?,?,?,?,?,1)",
                    (name, grp, kind, desc, i),
                )
            self.db.commit()

    def categories(self) -> list[dict[str, Any]]:
        rows = self.q("SELECT * FROM categories ORDER BY sort, name")
        order = {g: i for i, g in enumerate(GROUP_ORDER)}
        return sorted(rows, key=lambda r: (order.get(r["grp"], 99), r["sort"], r["name"]))

    def category_by_name(self, name: str) -> dict[str, Any] | None:
        return self.one("SELECT * FROM categories WHERE lower(name) = lower(?)", (name,))

    def category_id(self, name: str) -> int | None:
        c = self.category_by_name(name)
        return c["id"] if c else None

    # -- settings --------------------------------------------------------------------------
    def settings(self) -> dict[str, Any]:
        out = dict(SETTINGS_DEFAULTS)
        for r in self.q("SELECT key, value FROM settings"):
            if r["key"] in SETTINGS_DEFAULTS:
                out[r["key"]] = json.loads(r["value"])
        return out

    def save_settings(self, values: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            for k, v in values.items():
                if k in SETTINGS_DEFAULTS:
                    self.db.execute(
                        "INSERT INTO settings(key, value) VALUES (?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                        (k, json.dumps(v)),
                    )
            self.db.commit()
        return self.settings()

    # -- accounts --------------------------------------------------------------------------
    def accounts(self, include_archived: bool = False) -> list[dict[str, Any]]:
        rows = self.q(
            "SELECT a.*, "
            " (SELECT COUNT(*) FROM transactions t WHERE t.account_id = a.id) AS tx_count, "
            " (SELECT MIN(date) FROM transactions t WHERE t.account_id = a.id) AS first_date, "
            " (SELECT MAX(date) FROM transactions t WHERE t.account_id = a.id) AS last_date, "
            " (SELECT COALESCE(SUM(amount_p), 0) FROM transactions t WHERE t.account_id = a.id) AS total_p "
            "FROM accounts a " + ("" if include_archived else "WHERE a.archived = 0 ") + "ORDER BY a.id"
        )
        home = self.settings()["home_currency"]
        for a in rows:
            a["balance_p"] = self.account_balance(a["id"], a)
            a["native_balance"] = self.account_balance(a["id"], a, native=True) if a["currency"] != home else None
        return rows

    def account_balance(self, account_id: int, acct: dict[str, Any] | None = None, on: str | None = None,
                        *, native: bool = False) -> int:
        """Balance at the end of `on` (default: latest), in the home currency (or, with native, the
        account's own). Uses the statement's own balance column when it has one (most recent row
        carrying a balance, plus anything after it), else the opening balance plus every
        transaction."""
        acct = acct or self.one("SELECT * FROM accounts WHERE id = ?", (account_id,)) or {}
        amt = "COALESCE(orig_amount, amount_p)" if native else "amount_p"
        bal = "COALESCE(orig_balance, balance_p)" if native else "balance_p"
        cond, args = ("AND date <= ?", [on]) if on else ("", [])
        anchor = self.one(
            f"SELECT id, date, {bal} AS b FROM transactions WHERE account_id = ? AND balance_p IS NOT NULL {cond} "
            "ORDER BY date DESC, id DESC LIMIT 1",
            [account_id, *args],
        )
        if anchor:
            after = self.one(
                f"SELECT COALESCE(SUM({amt}), 0) AS s FROM transactions WHERE account_id = ? "
                f"AND (date > ? OR (date = ? AND id > ?)) {cond}",
                [account_id, anchor["date"], anchor["date"], anchor["id"], *args],
            )
            return anchor["b"] + (after["s"] if after else 0)
        total = self.one(
            f"SELECT COALESCE(SUM({amt}), 0) AS s FROM transactions WHERE account_id = ? {cond}",
            [account_id, *args],
        )
        opening = int(acct.get("opening_balance_p") or 0)
        if not native and (acct.get("currency") or "GBP") != self.settings()["home_currency"]:
            from .fx import convert_latest
            opening = convert_latest(self, opening, acct.get("currency") or "GBP")
        return opening + (total["s"] if total else 0)

    # -- transactions ----------------------------------------------------------------------
    def tx_with_category(self, where: str = "1=1", args: Iterable[Any] = (), order: str = "t.date DESC, t.id DESC",
                         limit: int | None = None, offset: int = 0) -> list[dict[str, Any]]:
        sql = (
            "SELECT t.*, c.name AS category, c.grp AS grp, c.kind AS kind, a.name AS account, "
            "(SELECT COUNT(*) FROM splits s WHERE s.tx_id = t.id) AS split_count "
            "FROM transactions t LEFT JOIN categories c ON c.id = t.category_id "
            "JOIN accounts a ON a.id = t.account_id "
            f"WHERE {where} ORDER BY {order}"
        )
        if limit is not None:
            sql += f" LIMIT {int(limit)} OFFSET {int(offset)}"
        return self.q(sql, args)

    def date_range(self) -> tuple[str | None, str | None]:
        r = self.one("SELECT MIN(date) AS lo, MAX(date) AS hi FROM transactions WHERE excluded = 0")
        return (r["lo"], r["hi"]) if r else (None, None)

    def has_demo(self) -> bool:
        r = self.one("SELECT COUNT(*) AS n FROM transactions WHERE demo = 1")
        return bool(r and r["n"])

    def recurring_flags(self) -> dict[str, str]:
        return {r["merchant_key"]: r["state"] for r in self.q("SELECT * FROM recurring_flags")}

    # -- goals -----------------------------------------------------------------------------
    def goals(self, include_archived: bool = False) -> list[dict[str, Any]]:
        rows = self.q(
            "SELECT g.*, COALESCE((SELECT SUM(amount_p) FROM goal_contributions c WHERE c.goal_id = g.id), 0) AS saved_p, "
            "cat.name AS category FROM goals g LEFT JOIN categories cat ON cat.id = g.category_id "
            + ("" if include_archived else "WHERE g.archived = 0 ")
            + "ORDER BY g.archived, COALESCE(g.target_date, '9999'), g.priority, g.id"
        )
        return rows
