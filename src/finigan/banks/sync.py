"""Connections: store their secrets, fetch into the cache (remote_accounts / remote_tx), import the
linked accounts, run Monzo's login, and sync on a timer.

Secrets are encrypted in this PC's secrets file (vault.py), named by a random `secret_ref` on the
connection, and are never returned by the API. All of one connection's keys and tokens are one item.
"""

from __future__ import annotations

import hashlib
import html
import json
import logging
import secrets
import sqlite3
import threading
import time
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx

from .. import vault
from ..importers import ImportError_, Row, Statement
from ..ingest import store_statement
from ..store import Store, now
from . import BankError, NeedsApproval, NeedsReconnect, RemoteAccount, RemoteTx, akahu, monzo

PROVIDERS = ("monzo", "akahu")


# -- connections ------------------------------------------------------------------------------
FIELDS = {"monzo": ("client_id", "client_secret"), "akahu": ("app_token", "user_token")}
RECONNECT = ("This PC can't read the saved login for this connection (a different PC or Windows login, "
             "or a damaged file). Enter both keys again in its Settings to reconnect.")
# Extra rows in the settings table (not user settings).
NOTICE = "old_backups_notice"      # plain-text secrets were found: tell the owner until dismissed
PURGE = "secrets_purge_pending"    # their old bytes may still be in the database files
log = logging.getLogger(__name__)


def _read(row: dict[str, Any]) -> dict[str, Any] | None:
    """A connection row's secrets. None: something is saved but it can't be read here."""
    if (row["secrets"] or "{}") != "{}":
        return None  # plain text that couldn't be moved: never used
    if not row["secret_ref"]:
        return {}
    try:
        s = json.loads(vault.get(row["secret_ref"]) or "null")
    except ValueError:
        return None
    return s if isinstance(s, dict) else None


def _row(store: Store, conn_id: int) -> dict[str, Any]:
    c = store.one("SELECT provider, secrets, secret_ref FROM connections WHERE id = ?", (conn_id,))
    if not c:
        raise KeyError(conn_id)
    return c


def _secrets(store: Store, conn_id: int) -> dict[str, Any]:
    s = _read(_row(store, conn_id))
    if s is None:
        raise NeedsReconnect(RECONNECT)
    return s


def _put(ref: str, s: dict[str, Any]) -> None:
    try:
        vault.put(ref, json.dumps(s))
    except OSError as e:
        raise BankError(f"Couldn't save the login securely ({type(e).__name__}); try again.") from e


def _save_secrets(store: Store, conn_id: int, s: dict[str, Any]) -> None:
    """Replace a connection's secrets."""
    with store.lock:
        row = _row(store, conn_id)
        ref = row["secret_ref"] or secrets.token_hex(16)
        _put(ref, s)
        plain = (row["secrets"] or "{}") != "{}"
        if plain:
            _flag(store, NOTICE)
            _flag(store, PURGE)
        store.x("UPDATE connections SET secrets = '{}', secret_ref = ? WHERE id = ?", (ref, conn_id))
        if plain:
            _purge(store)


def _save_changes(store: Store, conn_id: int, before: dict[str, Any], after: dict[str, Any]) -> None:
    """Save what a bank client changed (new tokens), on top of what's stored now: the connection may
    have been edited or removed while it was working."""
    changed = {k: v for k, v in after.items() if before.get(k) != v}
    if not changed:
        return
    with store.lock:
        try:
            current = _secrets(store, conn_id)
        except (KeyError, NeedsReconnect):
            return  # removed, or unreadable: never save over that
        _save_secrets(store, conn_id, {**current, **changed})


def _flag(store: Store, key: str) -> None:
    store.x("INSERT OR IGNORE INTO settings(key, value) VALUES (?, '1')", (key,))


def _flagged(store: Store, key: str) -> bool:
    return store.one("SELECT 1 AS y FROM settings WHERE key = ?", (key,)) is not None


def old_backups_notice(store: Store) -> bool:
    return _flagged(store, NOTICE)


def dismiss_old_backups_notice(store: Store) -> None:
    store.x("DELETE FROM settings WHERE key = ?", (NOTICE,))


def _purge(store: Store) -> None:
    """Remove old bytes from the database file and its write-ahead log. If another program has the
    database open this can't finish, so the flag stays and the next start tries again."""
    with store.lock:
        try:
            store.db.execute("VACUUM")
            busy = store.db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]
        except sqlite3.Error as e:
            log.warning("couldn't purge old secrets yet (%s)", type(e).__name__)
            return
        if not busy:
            store.x("DELETE FROM settings WHERE key = ?", (PURGE,))


def migrate_plaintext(store: Store) -> None:
    """Move secrets an older version left in the database into the secrets file (run on start). The
    column is cleared only after the encrypted copy has been read back."""
    with store.lock:
        for c in store.q("SELECT id, secrets, secret_ref FROM connections WHERE secrets NOT IN ('', '{}')"):
            try:
                plain = {k: v for k, v in json.loads(c["secrets"]).items() if v}
                ref = c["secret_ref"]
                stored = vault.get(ref) if ref else None
                if stored is None:
                    ref = secrets.token_hex(16)  # leave an unreadable item alone
                if plain:
                    value = {**json.loads(stored or "{}"), **plain}
                    _put(ref, value)
                    if vault.get(ref) != json.dumps(value):
                        raise BankError("the encrypted copy didn't read back")
                    _flag(store, NOTICE)
                    _flag(store, PURGE)
                store.x("UPDATE connections SET secrets = '{}', secret_ref = ? WHERE id = ?",
                        (ref if plain or stored is not None else None, c["id"]))
            except (AttributeError, TypeError, ValueError, BankError) as e:
                # Only the type: the message of a parse error could quote the secret.
                log.warning("connection %s: secrets not encrypted yet (%s)", c["id"], type(e).__name__)
        if _flagged(store, PURGE):
            _purge(store)


def _status(store: Store, conn_id: int, status: str, error: str | None = None, synced: bool = False) -> None:
    if synced:
        store.x("UPDATE connections SET status = ?, last_error = ?, last_sync = ? WHERE id = ?",
                (status, error, now(), conn_id))
    else:
        store.x("UPDATE connections SET status = ?, last_error = ? WHERE id = ?", (status, error, conn_id))


def public(store: Store) -> list[dict[str, Any]]:
    """Connections for the UI: which secrets are set (never their values), plus the cached accounts."""
    out = []
    for c in store.q("SELECT * FROM connections ORDER BY id"):
        s = _read(c)
        del c["secrets"], c["secret_ref"]
        c["needs_reconnect"] = s is None
        s = s or {}
        c["configured"] = {k: bool(s.get(k)) for k in FIELDS[c["provider"]]}
        c["logged_in"] = bool(s.get("access_token")) if c["provider"] == "monzo" else all(c["configured"].values())
        c["accounts"] = store.q(
            "SELECT r.remote_id, r.name, r.institution, r.kind, r.currency, r.balance, r.balance_at, r.account_id, "
            "r.import_from, r.hidden, a.name AS account_name, "
            "(SELECT COUNT(*) FROM remote_tx t WHERE t.connection_id = r.connection_id AND t.remote_account = r.remote_id) "
            "AS cached, (SELECT MIN(date) FROM remote_tx t WHERE t.connection_id = r.connection_id AND "
            "t.remote_account = r.remote_id) AS cached_from "
            "FROM remote_accounts r LEFT JOIN accounts a ON a.id = r.account_id WHERE r.connection_id = ? "
            "ORDER BY r.name", (c["id"],))
        out.append(c)
    return out


def create(store: Store, provider: str, name: str, values: dict[str, str]) -> int:
    if provider not in PROVIDERS:
        raise BankError("unknown provider")
    values = {k: v for k, v in values.items() if v}
    ref = secrets.token_hex(16) if values else None
    if ref:
        _put(ref, values)  # first, so a failure leaves no half-made connection
    return store.x("INSERT INTO connections(provider, name, secret_ref, created_at) VALUES (?,?,?,?)",
                   (provider, name, ref, now()))


def update_secrets(store: Store, conn_id: int, values: dict[str, str]) -> None:
    """Set the non-empty values (an empty field keeps what's stored). If what's stored can't be read,
    it is only replaced once all the keys are entered again."""
    values = {k: v for k, v in values.items() if v}
    if not values:
        return
    with store.lock:
        row = _row(store, conn_id)
        current = _read(row)
        if current is None:
            if not all(values.get(k) for k in FIELDS[row["provider"]]):
                raise NeedsReconnect(RECONNECT)
            current = {}
        _save_secrets(store, conn_id, {**current, **values})


def delete(store: Store, conn_id: int) -> None:
    """Forget a connection: its secrets, and (by cascade) its cache."""
    with store.lock:
        ref = _row(store, conn_id)["secret_ref"]
        if ref:
            try:
                vault.delete(ref)
            except OSError as e:
                raise BankError(f"Couldn't delete the saved login ({type(e).__name__}); try again.") from e
        store.x("DELETE FROM connections WHERE id = ?", (conn_id,))


def client(store: Store, conn_id: int, http: httpx.Client | None = None):
    c = store.one("SELECT provider FROM connections WHERE id = ?", (conn_id,))
    if not c:
        raise KeyError(conn_id)
    s = _secrets(store, conn_id)
    return (monzo.MonzoClient if c["provider"] == "monzo" else akahu.AkahuClient)(s, http)


# -- fetching ---------------------------------------------------------------------------------
def _save_accounts(store: Store, conn_id: int, accounts: list[RemoteAccount]) -> None:
    with store.lock:
        for a in accounts:
            store.db.execute(
                "INSERT INTO remote_accounts(connection_id, remote_id, name, institution, kind, currency, balance, "
                "balance_at) VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(connection_id, remote_id) DO UPDATE SET "
                "name = excluded.name, institution = excluded.institution, kind = excluded.kind, "
                "currency = excluded.currency, balance = excluded.balance, balance_at = excluded.balance_at",
                (conn_id, a.remote_id, a.name, a.institution, a.kind, a.currency, a.balance, now()))
        store.db.commit()


def _save_tx(store: Store, conn_id: int, txs: list[RemoteTx]) -> int:
    with store.lock:
        before = store.db.total_changes
        store.db.executemany(
            "INSERT OR REPLACE INTO remote_tx(connection_id, remote_account, ext_id, date, amount, description, "
            "balance, category) VALUES (?,?,?,?,?,?,?,?)",
            [(conn_id, t.remote_account, t.ext_id, t.date, t.amount, t.description, t.balance, t.category) for t in txs])
        store.db.commit()
        return store.db.total_changes - before


def fetch(store: Store, conn_id: int, *, full: bool = False, http: httpx.Client | None = None) -> dict[str, Any]:
    """Fetch accounts and recent transactions into the cache. Returns counts."""
    cl = client(store, conn_id, http)
    before = dict(cl.s)
    provider = "monzo" if isinstance(cl, monzo.MonzoClient) else "akahu"
    try:
        if provider == "akahu":
            cl.refresh()
        accounts = cl.accounts()
        _save_accounts(store, conn_id, accounts)
        hidden = {r["remote_id"] for r in store.q(
            "SELECT remote_id FROM remote_accounts WHERE connection_id = ? AND hidden = 1", (conn_id,))}
        fetched = 0
        for a in accounts:
            if a.remote_id.startswith("pots:") or a.remote_id in hidden:
                continue  # Monzo pot rows come with their main account
            last = store.one("SELECT MAX(date) AS d FROM remote_tx WHERE connection_id = ? AND remote_account = ?",
                             (conn_id, a.remote_id))
            last_d = last["d"] if last else None
            if provider == "monzo":
                txs = cl.transactions(a.remote_id, monzo.since_for(last_d, full=full))
            else:
                txs = cl.transactions(a.remote_id, date.fromisoformat(last_d) - timedelta(days=7) if last_d else None)
            fetched += len(txs)
            _save_tx(store, conn_id, txs)
    finally:
        _save_changes(store, conn_id, before, cl.s)  # Monzo may have refreshed its tokens
    return {"accounts": len(accounts), "fetched": fetched}


# -- linking & importing ----------------------------------------------------------------------
def link(store: Store, conn_id: int, remote_id: str, account_id: int | None, *, create_account: bool = False,
         import_from: str | None = None, hidden: bool = False) -> dict[str, Any]:
    """Link a remote account to a Finigan account (or create one for it). Linking to an account that
    already has statements imports only after its newest transaction, so nothing is doubled."""
    r = store.one("SELECT * FROM remote_accounts WHERE connection_id = ? AND remote_id = ?", (conn_id, remote_id))
    if not r:
        raise KeyError(remote_id)
    if create_account:
        account_id = store.x("INSERT INTO accounts(name, institution, kind, currency, created_at) VALUES (?,?,?,?,?)",
                             (r["name"], r["institution"], r["kind"], r["currency"], now()))
    if account_id is not None:
        acct = store.one("SELECT * FROM accounts WHERE id = ?", (account_id,))
        if not acct:
            raise KeyError(account_id)
        if acct["currency"] != r["currency"]:
            raise BankError(f"That account is in {acct['currency']} but this one is in {r['currency']}.")
        if import_from is None:
            last = store.one("SELECT MAX(date) AS d FROM transactions WHERE account_id = ?", (account_id,))
            if last and last["d"]:
                import_from = (date.fromisoformat(last["d"]) + timedelta(days=1)).isoformat()
    store.x("UPDATE remote_accounts SET account_id = ?, import_from = ?, hidden = ? WHERE connection_id = ? AND "
            "remote_id = ?", (account_id, import_from, int(hidden), conn_id, remote_id))
    return {"account_id": account_id, "import_from": import_from}


def import_linked(store: Store, conn_id: int) -> dict[str, Any]:
    conn = store.one("SELECT provider, name FROM connections WHERE id = ?", (conn_id,))
    if not conn:
        raise KeyError(conn_id)
    added = 0
    new_ids: list[int] = []
    warnings: list[str] = []
    for r in store.q("SELECT * FROM remote_accounts WHERE connection_id = ? AND account_id IS NOT NULL AND hidden = 0",
                     (conn_id,)):
        acct = store.one("SELECT * FROM accounts WHERE id = ?", (r["account_id"],))
        if not acct:
            continue
        txs = store.q("SELECT * FROM remote_tx WHERE connection_id = ? AND remote_account = ? AND date >= ? "
                      "ORDER BY date, rowid", (conn_id, r["remote_id"], r["import_from"] or "0000"))
        rows = [Row(date=date.fromisoformat(t["date"]), amount_p=t["amount"], description=t["description"],
                    balance_p=t["balance"], bank_category=t["category"], fitid=f"{conn['provider']}:{t['ext_id']}")
                for t in txs]
        digest = hashlib.sha256(f"sync:{conn_id}:{r['remote_id']}:{time.time()}:{secrets.token_hex(4)}".encode()).hexdigest()
        try:
            res = store_statement(store, acct, Statement(format=conn["provider"], rows=rows),
                                  filename=f"{conn['name']} sync", digest=digest, keep_empty=False)
        except ImportError_ as e:
            warnings.append(f"{r['name']}: {e}")
            continue
        added += res["added"]
        new_ids += res["new_ids"]
        if rows and all(x.balance_p is None for x in rows) and r["balance"] is not None:
            _anchor(store, acct["id"], r["balance"])
    return {"added": added, "new_ids": new_ids, "warnings": warnings}


def _anchor(store: Store, account_id: int, native_balance: int) -> None:
    """Pin the account's balance (as the bank reports it now) to its newest transaction."""
    t = store.one("SELECT id, fx_rate FROM transactions WHERE account_id = ? ORDER BY date DESC, id DESC LIMIT 1",
                  (account_id,))
    if t:
        store.x("UPDATE transactions SET orig_balance = ?, balance_p = ? WHERE id = ?",
                (native_balance, round(native_balance * (t["fx_rate"] or 1.0)), t["id"]))


def sync(store: Store, conn_id: int, *, full: bool = False, http: httpx.Client | None = None) -> dict[str, Any]:
    try:
        got = fetch(store, conn_id, full=full, http=http)
        res = import_linked(store, conn_id)
    except NeedsReconnect:
        raise  # not stored as a status: it clears by itself if the login becomes readable again
    except NeedsApproval as e:
        _status(store, conn_id, "waiting", str(e))
        raise
    except BankError as e:
        _status(store, conn_id, "error", str(e))
        raise
    except httpx.HTTPError as e:
        msg = f"couldn't reach the bank ({type(e).__name__}); are you online?"
        _status(store, conn_id, "error", msg)
        raise BankError(msg) from e
    _status(store, conn_id, "ok", "; ".join(res["warnings"]) or None, synced=True)
    return {**got, **res}


# -- Monzo login (OAuth redirect to a one-off loopback listener) ------------------------------
class MonzoLogin:
    """Monzo redirects the browser to http://127.0.0.1:47618/monzo/callback after login. That page
    isn't part of the hub-guarded API: a tiny listener runs only while a login is in progress,
    accepts exactly one request carrying the expected random `state`, and stops."""

    def __init__(self, store: Store, on_connected, http: httpx.Client | None = None):
        self.store = store
        self.on_connected = on_connected  # called with conn_id after the code is exchanged
        self.http = http
        self.pending: dict[str, int] = {}
        self.server: HTTPServer | None = None
        self._lock = threading.Lock()

    def start(self, conn_id: int) -> str:
        s = _secrets(self.store, conn_id)
        if not s.get("client_id") or not s.get("client_secret"):
            raise BankError("Add the Monzo client id and secret first.")
        state = monzo.new_state()
        with self._lock:
            self.pending = {state: conn_id}
            if self.server is None:
                try:
                    self.server = HTTPServer(("127.0.0.1", monzo.CALLBACK_PORT), self._handler())
                except OSError as e:
                    raise BankError(f"Port {monzo.CALLBACK_PORT} is busy, so Monzo can't send you back to Finigan.") from e
                threading.Thread(target=self._serve, daemon=True).start()
        _status(self.store, conn_id, "login", None)
        return monzo.authorize_url(s["client_id"], state)

    def _serve(self) -> None:
        srv = self.server
        if not srv:
            return
        srv.timeout = 1
        deadline = time.time() + 15 * 60
        while self.pending and time.time() < deadline:
            srv.handle_request()
        with self._lock:
            srv.server_close()
            self.server = None
            self.pending = {}

    def _handler(self):
        login = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:  # keep the console quiet
                pass

            def do_GET(self) -> None:  # noqa: N802 - http.server API
                u = urlparse(self.path)
                q = parse_qs(u.query)
                state = (q.get("state") or [""])[0]
                conn_id = login.pending.get(state) if u.path == "/monzo/callback" else None
                if conn_id is None:
                    self._page(400, "This link isn't from a Finigan login in progress.")
                    return
                login.pending = {}
                code = (q.get("code") or [""])[0]
                try:
                    cl = client(login.store, conn_id, login.http)
                    before = dict(cl.s)
                    cl.exchange(code)
                    _save_changes(login.store, conn_id, before, cl.s)
                except (BankError, httpx.HTTPError) as e:
                    _status(login.store, conn_id, "error", str(e))
                    self._page(400, "Monzo login failed: " + html.escape(str(e)))
                    return
                _status(login.store, conn_id, "waiting", "Approve Finigan's access in the Monzo app.")
                self._page(200, "Logged in to Monzo. Now open the Monzo app and approve Finigan's access; "
                                "Finigan fetches your history as soon as you do. You can close this tab.")
                login.on_connected(conn_id)

            def _page(self, code: int, text: str) -> None:
                body = (f"<!doctype html><meta charset=utf-8><title>Finigan</title><body style='font:16px system-ui;"
                        f"max-width:36em;margin:4em auto'><h1>Finigan</h1><p>{text}</p>").encode()
                self.send_response(code)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        return Handler


# -- background work --------------------------------------------------------------------------
class BankJobs:
    """Syncs in background threads (one per connection at a time), Monzo's wait-for-approval
    loop, and the periodic sync while the app runs."""

    def __init__(self, store: Store, after_import=None, http: httpx.Client | None = None):
        self.store = store
        self.after_import = after_import  # called with new transaction ids (starts AI categorising)
        self.http = http
        self.state: dict[int, dict[str, Any]] = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.login = MonzoLogin(store, self.await_approval, http)

    def _begin(self, conn_id: int, label: str) -> bool:
        with self._lock:
            if self.state.get(conn_id, {}).get("status") == "running":
                return False
            self.state[conn_id] = {"status": "running", "step": label, "started_at": now()}
            return True

    def _finish(self, conn_id: int, res: dict[str, Any] | None = None, error: str | None = None) -> None:
        self.state[conn_id] = ({"status": "failed", "error": error, "finished_at": now()} if error else
                               {"status": "done", "finished_at": now(), "added": (res or {}).get("added", 0),
                                "fetched": (res or {}).get("fetched", 0)})
        if res and res.get("new_ids") and self.after_import:
            self.after_import(res["new_ids"])

    def sync(self, conn_id: int, full: bool = False) -> dict[str, Any]:
        if self._begin(conn_id, "syncing"):
            threading.Thread(target=self._sync, args=(conn_id, full), daemon=True).start()
        return self.state[conn_id]

    def _sync(self, conn_id: int, full: bool) -> None:
        try:
            self._finish(conn_id, sync(self.store, conn_id, full=full, http=self.http))
        except BankError as e:
            self._finish(conn_id, error=str(e))
        except Exception as e:  # noqa: BLE001 - surfaced to the UI
            self._finish(conn_id, error=f"{type(e).__name__}: {e}"[:300])

    def import_now(self, conn_id: int) -> dict[str, Any]:
        """After linking: import from the cache (no fetching)."""
        res = import_linked(self.store, conn_id)
        if res["new_ids"] and self.after_import:
            self.after_import(res["new_ids"])
        return {"added": res["added"], "warnings": res["warnings"]}

    def await_approval(self, conn_id: int) -> None:
        """Monzo: poll until access is approved in the app, then fetch the full history at once
        (it's only available for 5 minutes after approval)."""
        if not self._begin(conn_id, "waiting for approval in the Monzo app"):
            return

        def run() -> None:
            deadline = time.time() + 10 * 60
            while time.time() < deadline and not self._stop.is_set():
                try:
                    self._finish(conn_id, sync(self.store, conn_id, full=True, http=self.http))
                    return
                except NeedsApproval:
                    time.sleep(5)
                except BankError as e:
                    self._finish(conn_id, error=str(e))
                    return
                except Exception as e:  # noqa: BLE001
                    self._finish(conn_id, error=f"{type(e).__name__}: {e}"[:300])
                    return
            self._finish(conn_id, error="Access wasn't approved in the Monzo app within 10 minutes: connect again.")

        threading.Thread(target=run, daemon=True).start()

    def start_timer(self) -> None:
        def loop() -> None:
            while not self._stop.wait(600):
                hours = float(self.store.settings().get("sync_hours") or 0)
                if hours <= 0:
                    continue
                cutoff = time.time() - hours * 3600
                for c in self.store.q("SELECT * FROM connections WHERE status = 'ok'"):
                    if _read(c) is None:
                        continue  # waiting for the user to reconnect
                    last = c["last_sync"]
                    from datetime import datetime
                    if not last or datetime.fromisoformat(last).timestamp() < cutoff:
                        self.sync(c["id"])

        threading.Thread(target=loop, daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
