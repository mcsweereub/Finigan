"""Finigan's local API (hub backend contract v1: loopback only, /health open, token on the rest)."""

from __future__ import annotations

import base64
import datetime as dt
import re
from contextlib import asynccontextmanager
from datetime import date
from importlib.metadata import version
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .. import APP_ID, advice, analytics, demo, forecast, fx, llm, pdf, settings, splits
from ..banks import BankError
from ..banks import sync as banks
from ..categories import GROUP_ORDER, GROUP_SLOT
from ..categorise import categorise_pending, match_transfers, set_category
from ..hubcontract import HubGuard, SecurityHeaders
from ..importers import ImportError_
from ..ingest import import_statement, preview
from ..recurring import add_months, detect
from ..store import SETTINGS_DEFAULTS, Store, now

MAX_FILE_CHARS = 8_000_000
MODEL_RX = r"^[A-Za-z0-9._:/-]{1,100}$"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AccountIn(Strict):
    name: str = Field(min_length=1, max_length=80)
    institution: str = Field(default="", max_length=80)
    kind: Literal["current", "savings", "credit", "cash"] = "current"
    opening_balance_p: int = Field(default=0, ge=-10**11, le=10**11)
    identifier: str = Field(default="", max_length=34)
    currency: str = Field(default="GBP", pattern=r"^[A-Z]{3}$")
    archived: bool = False


class ImportIn(Strict):
    filename: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=MAX_FILE_CHARS)
    account_id: int | None = None
    sign: Literal["auto", "normal", "inverted"] = "auto"


class TxPatch(Strict):
    category_id: int | None = None
    apply_to_merchant: bool = True
    notes: str | None = Field(default=None, max_length=500)
    excluded: bool | None = None
    reviewed: bool | None = None


class SplitPart(Strict):
    category_id: int
    amount: int = Field(ge=-10**11, le=10**11)  # hundredths of the account's currency
    note: str = Field(default="", max_length=200)


class SplitsIn(Strict):
    parts: list[SplitPart] = Field(max_length=20)


class PdfIn(Strict):
    filename: str = Field(min_length=1, max_length=200)
    data_b64: str = Field(min_length=8, max_length=21_000_000)
    model: str | None = Field(default=None, pattern=MODEL_RX)


class ConnectionIn(Strict):
    provider: Literal["monzo", "akahu"]
    name: str = Field(min_length=1, max_length=60)
    values: dict[Literal["client_id", "client_secret", "app_token", "user_token"], str] = Field(default_factory=dict)

    @field_validator("values")
    @classmethod
    def _values(cls, v: dict[str, str]) -> dict[str, str]:
        for k, val in v.items():
            if len(val) > 400 or any(c.isspace() for c in val.strip()):
                raise ValueError(f"{k} doesn't look right")
        return {k: val.strip() for k, val in v.items()}


class ConnectionPatch(Strict):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    values: dict[Literal["client_id", "client_secret", "app_token", "user_token"], str] = Field(default_factory=dict)

    _values = field_validator("values")(ConnectionIn._values.__func__)  # type: ignore[attr-defined]


class LinkIn(Strict):
    remote_id: str = Field(min_length=1, max_length=120)
    account_id: int | None = None
    create: bool = False
    import_from: date | None = None
    hidden: bool = False


class SyncIn(Strict):
    full: bool = False


class BulkIn(Strict):
    ids: list[int] = Field(min_length=1, max_length=5000)
    category_id: int | None = None
    reviewed: bool | None = None


class CategoryIn(Strict):
    name: str = Field(min_length=1, max_length=60)
    grp: str
    kind: Literal["income", "spend", "saving", "transfer"] = "spend"
    description: str = Field(default="", max_length=200)
    budget_p: int | None = Field(default=None, ge=0, le=10**10)

    @field_validator("grp")
    @classmethod
    def _grp(cls, v: str) -> str:
        if v not in GROUP_ORDER:
            raise ValueError(f"group must be one of {', '.join(GROUP_ORDER)}")
        return v


class BudgetsIn(Strict):
    budgets: dict[int, int | None] = Field(max_length=200)


class RuleIn(Strict):
    pattern: str = Field(min_length=2, max_length=200)
    category_id: int
    direction: Literal["any", "out", "in"] = "any"
    account_id: int | None = None
    priority: int = Field(default=100, ge=0, le=1000)
    apply_now: bool = True

    @field_validator("pattern")
    @classmethod
    def _pattern(cls, v: str) -> str:
        if v.startswith("re:"):
            try:
                re.compile(v[3:])
            except re.error as e:
                raise ValueError(f"not a valid regular expression: {e}") from e
        return v


class GoalIn(Strict):
    name: str = Field(min_length=1, max_length=80)
    kind: Literal["trip", "sinking", "emergency", "purchase"] = "trip"
    target_p: int = Field(gt=0, le=10**10)
    target_date: date | None = None
    start_date: date | None = None
    priority: int = Field(default=3, ge=1, le=5)
    category_id: int | None = None
    notes: str = Field(default="", max_length=500)
    archived: bool = False


class ContributionIn(Strict):
    amount_p: int = Field(ge=-10**10, le=10**10)
    date: dt.date | None = None
    note: str = Field(default="", max_length=200)


class RecurringFlagIn(Strict):
    merchant_key: str = Field(min_length=1, max_length=120)
    state: Literal["confirmed", "ignored", "detected"]


class AdviceIn(Strict):
    question: str = Field(default="", max_length=2000)
    backend: Literal["claude_cli", "anthropic", "ollama", "copy"] | None = None
    model: str | None = Field(default=None, pattern=MODEL_RX)
    include_merchants: bool | None = None


class SettingsIn(Strict):
    llm_backend: Literal["ollama", "anthropic", "off"] | None = None
    ollama_model: str | None = Field(default=None, pattern=MODEL_RX)
    anthropic_model: str | None = Field(default=None, pattern=MODEL_RX)
    advice_backend: Literal["claude_cli", "anthropic", "ollama", "copy"] | None = None
    advice_model: str | None = Field(default=None, pattern=MODEL_RX)
    advice_include_merchants: bool | None = None
    auto_categorise_llm: bool | None = None
    llm_min_confidence: float | None = Field(default=None, ge=0, le=1)
    transfer_window_days: int | None = Field(default=None, ge=0, le=10)
    forecast_months: int | None = Field(default=None, ge=3, le=24)
    history_months: int | None = Field(default=None, ge=2, le=24)
    low_balance_warning: int | None = Field(default=None, ge=0, le=10**10)
    home_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    sync_hours: int | None = Field(default=None, ge=0, le=168)


def _accounts(raw: str | None) -> list[int] | None:
    if not raw:
        return None
    try:
        ids = [int(x) for x in raw.split(",") if x.strip()]
    except ValueError as e:
        raise HTTPException(422, "accounts must be a comma-separated list of ids") from e
    return ids or None


def _period(start: date | None, end: date | None, store: Store, default_months: int = 12) -> tuple[date, date]:
    last = analytics.last_data_date(store) or date.today()
    end = end or last
    start = start or add_months(end.replace(day=1), -(default_months - 1))
    if start > end:
        raise HTTPException(422, "from is after to")
    if (end - start).days > 366 * 5:
        raise HTTPException(422, "the period can be at most five years")
    return start, end


def create_app(store: Store, *, token: str, origins: list[str] | None = None, docs: bool = False,
               static_dir: Path | None = None, probe: llm.OllamaProbe | None = None, background: bool = False,
               bank_http=None, claude_run=None):
    jobs = llm.LLMJobs(store)
    probe = probe or llm.OllamaProbe()
    pdf_jobs = pdf.PdfJobs(store, run=claude_run)

    def after_sync(_new_ids: list[int]) -> None:
        s = store.settings()
        if s["auto_categorise_llm"] and s["llm_backend"] != "off" and llm.pending_merchants(store):
            jobs.start()

    banks.migrate_plaintext(store)
    bank_jobs = banks.BankJobs(store, after_import=after_sync, http=bank_http)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if background:
            bank_jobs.start_timer()
        yield
        bank_jobs.stop()
        store.close()

    app = FastAPI(title="Finigan API", version=version("finigan"), lifespan=lifespan,
                  docs_url="/docs" if docs else None, redoc_url=None, openapi_url="/openapi.json" if docs else None)

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "app": APP_ID, "version": version("finigan")}

    # -- status & settings -------------------------------------------------------------------
    @app.get("/api/status")
    def status() -> dict[str, Any]:
        lo, hi = store.date_range()
        unc = store.category_id("Uncategorised")
        s = store.settings()
        review = store.one(
            "SELECT COUNT(*) AS n FROM transactions WHERE excluded = 0 AND reviewed = 0 AND "
            "(category_id = ? OR (cat_source = 'llm' AND COALESCE(confidence, 0) < ?))",
            (unc, s["llm_min_confidence"]),
        )
        return {
            "app": APP_ID,
            "old_backups_notice": banks.old_backups_notice(store),
            "home_currency": s["home_currency"],
            "accounts": len(store.accounts()),
            "transactions": (store.one("SELECT COUNT(*) AS n FROM transactions") or {}).get("n", 0),
            "date_from": lo, "date_to": hi,
            "days_old": (date.today() - date.fromisoformat(hi)).days if hi else None,
            "review": review["n"] if review else 0,
            "demo": store.has_demo(),
            "job": jobs.state,
            "groups": [{"name": g, "slot": slot} for g, slot in GROUP_SLOT.items()],
        }

    @app.get("/api/settings")
    def get_settings() -> dict[str, Any]:
        # hub_claude_model: the Claude model MyHub gave Finigan, which overrides the Claude model settings.
        return {"settings": store.settings(), "defaults": SETTINGS_DEFAULTS, "hub_claude_model": settings.hub_claude_model()}

    @app.put("/api/settings")
    def put_settings(body: SettingsIn) -> dict[str, Any]:
        values = body.model_dump(exclude_none=True)
        before = store.settings()["home_currency"]
        if values.get("home_currency", before) not in fx.CURRENCIES:
            raise HTTPException(422, "that currency can't be converted automatically")
        saved = store.save_settings(values)
        if saved["home_currency"] != before:
            try:
                n = fx.reconvert(store)
            except fx.FxError as e:
                store.save_settings({"home_currency": before})
                raise HTTPException(502, str(e)) from e
            return {"settings": saved, "reconverted": n}
        return {"settings": saved}

    @app.get("/api/llm/status")
    def llm_status(refresh: bool = False) -> dict[str, Any]:
        cli = llm.find_claude_cli()
        return {"ollama": probe.status(refresh), "anthropic_key": bool(settings.anthropic_key()),
                "claude_cli": bool(cli), "claude_cli_source": None if not cli else ("vscode" if ".vscode" in cli else "path")}

    # -- accounts ----------------------------------------------------------------------------
    @app.get("/api/accounts")
    def accounts() -> dict[str, Any]:
        rows = store.accounts(include_archived=True)
        imports = store.q("SELECT id, account_id, filename, format, rows, added, duplicates, date_from, date_to, imported_at "
                          "FROM imports ORDER BY imported_at DESC LIMIT 100")
        return {"accounts": rows, "imports": imports}

    @app.post("/api/accounts")
    def create_account(body: AccountIn) -> dict[str, Any]:
        if body.currency not in fx.CURRENCIES:
            raise HTTPException(422, "that currency can't be converted automatically")
        aid = store.x("INSERT INTO accounts(name, institution, kind, opening_balance_p, identifier, currency, archived, "
                      "created_at) VALUES (?,?,?,?,?,?,?,?)", (body.name, body.institution, body.kind,
                                                               body.opening_balance_p, body.identifier, body.currency,
                                                               int(body.archived), now()))
        return {"account": store.one("SELECT * FROM accounts WHERE id = ?", (aid,))}

    @app.put("/api/accounts/{aid}")
    def update_account(aid: int, body: AccountIn) -> dict[str, Any]:
        old = store.one("SELECT currency FROM accounts WHERE id = ?", (aid,))
        if not old:
            raise HTTPException(404, "no such account")
        if body.currency != old["currency"] and body.currency not in fx.CURRENCIES:
            raise HTTPException(422, "that currency can't be converted automatically")
        store.x("UPDATE accounts SET name=?, institution=?, kind=?, opening_balance_p=?, identifier=?, currency=?, "
                "archived=? WHERE id=?", (body.name, body.institution, body.kind, body.opening_balance_p,
                                          body.identifier, body.currency, int(body.archived), aid))
        if body.currency != old["currency"]:  # the amounts were in this currency all along: redo the conversion
            try:
                fx.reconvert(store)
            except fx.FxError as e:
                store.x("UPDATE accounts SET currency = ? WHERE id = ?", (old["currency"], aid))
                raise HTTPException(502, str(e)) from e
        return {"account": store.one("SELECT * FROM accounts WHERE id = ?", (aid,))}

    @app.delete("/api/accounts/{aid}")
    def delete_account(aid: int) -> dict[str, Any]:
        if not store.x("DELETE FROM accounts WHERE id = ?", (aid,)):
            raise HTTPException(404, "no such account")
        return {"ok": True}

    @app.delete("/api/imports/{iid}")
    def undo_import(iid: int) -> dict[str, Any]:
        n = store.x("DELETE FROM transactions WHERE import_id = ?", (iid,))
        store.x("DELETE FROM imports WHERE id = ?", (iid,))
        return {"removed": n}

    @app.get("/api/balances")
    def balances(months: int = Query(12, ge=2, le=60), accounts: str | None = None) -> dict[str, Any]:
        return analytics.balances(store, months, _accounts(accounts))

    # -- import ------------------------------------------------------------------------------
    @app.post("/api/import/preview")
    def import_preview(body: ImportIn) -> dict[str, Any]:
        try:
            return preview(store, body.filename, body.content, body.account_id, body.sign)
        except ImportError_ as e:
            raise HTTPException(422, str(e)) from e

    @app.post("/api/import")
    def do_import(body: ImportIn) -> dict[str, Any]:
        if not body.account_id:
            raise HTTPException(422, "choose the account this statement belongs to")
        try:
            res = import_statement(store, body.account_id, body.filename, body.content, body.sign)
        except KeyError as e:
            raise HTTPException(404, "no such account") from e
        except ImportError_ as e:
            raise HTTPException(422, str(e)) from e
        s = store.settings()
        res.pop("new_ids", None)
        if res.get("uncategorised") and s["auto_categorise_llm"] and s["llm_backend"] != "off":
            res["llm_job"] = jobs.start()
        return res

    # -- PDF statements (read by Claude Code) -------------------------------------------------
    @app.post("/api/pdf")
    def read_pdf(body: PdfIn) -> dict[str, Any]:
        if not llm.find_claude_cli():
            raise HTTPException(409, "Reading PDFs needs Claude Code (the VS Code extension or the claude command).")
        try:
            content = base64.b64decode(body.data_b64, validate=True)
        except ValueError as e:
            raise HTTPException(422, "data_b64 isn't base64") from e
        try:
            model = settings.hub_claude_model() or body.model or store.settings()["advice_model"]
            return {"job": pdf_jobs.start(body.filename, content, model)}
        except pdf.PdfError as e:
            raise HTTPException(409, str(e)) from e

    @app.get("/api/pdf/job")
    def pdf_job() -> dict[str, Any]:
        return {"job": pdf_jobs.state}

    @app.delete("/api/pdf/job")
    def pdf_clear() -> dict[str, Any]:
        if pdf_jobs.state.get("status") != "running":
            pdf_jobs.state = {"status": "idle"}
        return {"job": pdf_jobs.state}

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError):
        if request.url.path.startswith("/api/connections"):  # don't echo keys back
            errors = [{k: e[k] for k in ("type", "loc", "msg") if k in e} for e in exc.errors()]
            exc = RequestValidationError(errors)
        return await request_validation_exception_handler(request, exc)

    # -- bank connections --------------------------------------------------------------------
    def _conn(cid: int) -> None:
        if not store.one("SELECT id FROM connections WHERE id = ?", (cid,)):
            raise HTTPException(404, "no such connection")

    @app.get("/api/connections")
    def connections() -> dict[str, Any]:
        rows = banks.public(store)
        for c in rows:
            c["job"] = bank_jobs.state.get(c["id"], {"status": "idle"})
        return {"connections": rows, "monzo_redirect_uri": banks.monzo.REDIRECT_URI,
                "currencies": list(fx.CURRENCIES)}

    @app.post("/api/connections")
    def add_connection(body: ConnectionIn) -> dict[str, Any]:
        try:
            return {"id": banks.create(store, body.provider, body.name, dict(body.values))}
        except BankError as e:
            raise HTTPException(409, str(e)) from e

    @app.put("/api/connections/{cid}")
    def edit_connection(cid: int, body: ConnectionPatch) -> dict[str, Any]:
        _conn(cid)
        try:
            banks.update_secrets(store, cid, dict(body.values))
        except BankError as e:
            raise HTTPException(409, str(e)) from e
        if body.name:
            store.x("UPDATE connections SET name = ? WHERE id = ?", (body.name, cid))
        return {"ok": True}

    @app.delete("/api/connections/{cid}")
    def delete_connection(cid: int) -> dict[str, Any]:
        """Forgets the connection, its tokens and its cache; imported transactions stay."""
        _conn(cid)
        try:
            banks.delete(store, cid)
        except BankError as e:
            raise HTTPException(409, str(e)) from e
        return {"ok": True}

    @app.delete("/api/notices/old-backups")
    def dismiss_old_backups() -> dict[str, Any]:
        banks.dismiss_old_backups_notice(store)
        return {"ok": True}

    @app.post("/api/connections/{cid}/login")
    def monzo_login(cid: int) -> dict[str, Any]:
        c = store.one("SELECT provider FROM connections WHERE id = ?", (cid,))
        if not c:
            raise HTTPException(404, "no such connection")
        if c["provider"] != "monzo":
            raise HTTPException(409, "only Monzo uses a login")
        try:
            return {"url": bank_jobs.login.start(cid)}
        except BankError as e:
            raise HTTPException(409, str(e)) from e

    @app.post("/api/connections/{cid}/sync")
    def sync_connection(cid: int, body: SyncIn) -> dict[str, Any]:
        _conn(cid)
        return {"job": bank_jobs.sync(cid, full=body.full)}

    @app.post("/api/connections/{cid}/link")
    def link_account(cid: int, body: LinkIn) -> dict[str, Any]:
        _conn(cid)
        try:
            res = banks.link(store, cid, body.remote_id, body.account_id, create_account=body.create,
                             import_from=body.import_from.isoformat() if body.import_from else None, hidden=body.hidden)
        except KeyError as e:
            raise HTTPException(404, "no such account") from e
        except BankError as e:
            raise HTTPException(422, str(e)) from e
        return {**res, **bank_jobs.import_now(cid)}

    # -- categorising ------------------------------------------------------------------------
    @app.post("/api/categorise/run")
    def run_rules() -> dict[str, Any]:
        pairs = match_transfers(store)
        return {"transfers_matched": pairs, "counts": categorise_pending(store)}

    @app.post("/api/categorise/llm")
    def run_llm() -> dict[str, Any]:
        if store.settings()["llm_backend"] == "off":
            raise HTTPException(409, "LLM categorising is off: choose Ollama or Claude in Settings")
        return {"job": jobs.start(), "pending": len(llm.pending_merchants(store))}

    @app.get("/api/categorise/job")
    def job() -> dict[str, Any]:
        return {"job": jobs.state}

    # -- transactions ------------------------------------------------------------------------
    @app.get("/api/transactions")
    def transactions(q: str | None = Query(None, max_length=100), category_id: int | None = None,
                     group: str | None = None, account_id: int | None = None, start: date | None = Query(None, alias="from"),
                     end: date | None = Query(None, alias="to"), source: str | None = None,
                     review: bool = False, direction: Literal["in", "out"] | None = None,
                     merchant_key: str | None = Query(None, max_length=120),
                     limit: int = Query(200, ge=1, le=2000), offset: int = Query(0, ge=0)) -> dict[str, Any]:
        where, args = ["1=1"], []
        if q:
            where.append("(t.description LIKE ? OR t.merchant LIKE ? OR t.notes LIKE ?)")
            args += [f"%{q}%"] * 3
        if category_id:  # a split transaction matches any of its parts
            where.append("(t.category_id = ? OR t.id IN (SELECT tx_id FROM splits WHERE category_id = ?))")
            args += [category_id, category_id]
        if group:
            where.append("(c.grp = ? OR t.id IN (SELECT s.tx_id FROM splits s JOIN categories sc ON sc.id = s.category_id "
                         "WHERE sc.grp = ?))")
            args += [group, group]
        if account_id:
            where.append("t.account_id = ?")
            args.append(account_id)
        if start:
            where.append("t.date >= ?")
            args.append(start.isoformat())
        if end:
            where.append("t.date <= ?")
            args.append(end.isoformat())
        if source:
            where.append("t.cat_source = ?")
            args.append(source)
        if direction:
            where.append("t.amount_p > 0" if direction == "in" else "t.amount_p < 0")
        if merchant_key:
            where.append("t.merchant_key = ?")
            args.append(merchant_key)
        if review:
            where.append("t.excluded = 0 AND t.reviewed = 0 AND (c.name = 'Uncategorised' OR (t.cat_source = 'llm' AND COALESCE(t.confidence, 0) < ?))")
            args.append(store.settings()["llm_min_confidence"])
        w = " AND ".join(where)
        total = store.one(f"SELECT COUNT(*) AS n, COALESCE(SUM(t.amount_p), 0) AS s FROM transactions t "
                          f"LEFT JOIN categories c ON c.id = t.category_id WHERE {w}", args) or {"n": 0, "s": 0}
        rows = store.tx_with_category(w, args, limit=limit, offset=offset)
        return {"transactions": rows, "total": total["n"], "sum_p": total["s"]}

    @app.patch("/api/transactions/{tid}")
    def patch_tx(tid: int, body: TxPatch) -> dict[str, Any]:
        t = store.one("SELECT * FROM transactions WHERE id = ?", (tid,))
        if not t:
            raise HTTPException(404, "no such transaction")
        changed = 0
        if body.category_id is not None:
            if not store.one("SELECT id FROM categories WHERE id = ?", (body.category_id,)):
                raise HTTPException(422, "no such category")
            changed = set_category(store, tid, body.category_id, apply_to_merchant=body.apply_to_merchant)
        if body.notes is not None:
            store.x("UPDATE transactions SET notes = ? WHERE id = ?", (body.notes, tid))
        if body.excluded is not None:
            store.x("UPDATE transactions SET excluded = ? WHERE id = ?", (int(body.excluded), tid))
        if body.reviewed is not None:
            store.x("UPDATE transactions SET reviewed = ? WHERE id = ?", (int(body.reviewed), tid))
        return {"transaction": store.tx_with_category("t.id = ?", (tid,))[0], "changed": changed}

    @app.get("/api/transactions/{tid}/splits")
    def get_splits(tid: int) -> dict[str, Any]:
        if not store.one("SELECT id FROM transactions WHERE id = ?", (tid,)):
            raise HTTPException(404, "no such transaction")
        return {"parts": splits.get(store, tid)}

    @app.put("/api/transactions/{tid}/splits")
    def put_splits(tid: int, body: SplitsIn) -> dict[str, Any]:
        try:
            parts = splits.set_splits(store, tid, [p.model_dump() for p in body.parts])
        except KeyError as e:
            raise HTTPException(404, "no such transaction") from e
        except splits.SplitError as e:
            raise HTTPException(422, str(e)) from e
        return {"parts": parts, "transaction": store.tx_with_category("t.id = ?", (tid,))[0]}

    @app.post("/api/transactions/bulk")
    def bulk(body: BulkIn) -> dict[str, Any]:
        marks = ",".join("?" * len(body.ids))
        n = 0
        if body.category_id is not None:
            if not store.one("SELECT id FROM categories WHERE id = ?", (body.category_id,)):
                raise HTTPException(422, "no such category")
            store.x(f"DELETE FROM splits WHERE tx_id IN ({marks})", body.ids)
            n = store.x(f"UPDATE transactions SET category_id = ?, cat_source = 'manual', reviewed = 1, transfer_id = NULL "
                        f"WHERE id IN ({marks})", [body.category_id, *body.ids])
        if body.reviewed is not None:
            n = store.x(f"UPDATE transactions SET reviewed = ? WHERE id IN ({marks})", [int(body.reviewed), *body.ids])
        return {"updated": n}

    # -- categories, budgets, rules ----------------------------------------------------------
    @app.get("/api/categories")
    def categories() -> dict[str, Any]:
        return {"categories": store.categories(), "groups": [{"name": g, "slot": s} for g, s in GROUP_SLOT.items()]}

    @app.post("/api/categories")
    def create_category(body: CategoryIn) -> dict[str, Any]:
        if store.category_by_name(body.name):
            raise HTTPException(409, "a category with that name exists")
        cid = store.x("INSERT INTO categories(name, grp, kind, description, budget_p, sort) VALUES (?,?,?,?,?,500)",
                      (body.name, body.grp, body.kind, body.description, body.budget_p))
        return {"category": store.one("SELECT * FROM categories WHERE id = ?", (cid,))}

    @app.put("/api/categories/{cid}")
    def update_category(cid: int, body: CategoryIn) -> dict[str, Any]:
        other = store.category_by_name(body.name)
        if other and other["id"] != cid:
            raise HTTPException(409, "a category with that name exists")
        if not store.x("UPDATE categories SET name=?, grp=?, kind=?, description=?, budget_p=? WHERE id=?",
                       (body.name, body.grp, body.kind, body.description, body.budget_p, cid)):
            raise HTTPException(404, "no such category")
        return {"category": store.one("SELECT * FROM categories WHERE id = ?", (cid,))}

    @app.delete("/api/categories/{cid}")
    def delete_category(cid: int) -> dict[str, Any]:
        c = store.one("SELECT * FROM categories WHERE id = ?", (cid,))
        if not c:
            raise HTTPException(404, "no such category")
        if c["name"] in ("Uncategorised", "Transfer"):
            raise HTTPException(409, "this category is needed")
        unc = store.category_id("Uncategorised")
        store.x("UPDATE transactions SET category_id = ?, cat_source = 'none' WHERE category_id = ?", (unc, cid))
        store.x("DELETE FROM categories WHERE id = ?", (cid,))
        return {"ok": True}

    @app.put("/api/budgets")
    def put_budgets(body: BudgetsIn) -> dict[str, Any]:
        with store.lock:
            for cid, p in body.budgets.items():
                if p is not None and not 0 <= p <= 10**10:
                    raise HTTPException(422, "budgets must be between 0 and 100,000,000")
                store.db.execute("UPDATE categories SET budget_p = ? WHERE id = ?", (p or None, cid))
            store.db.commit()
        return {"categories": store.categories()}

    @app.get("/api/budgets/suggest")
    def suggest_budgets(months: int = Query(3, ge=1, le=12)) -> dict[str, Any]:
        """The median of the last complete months per spending category, rounded up to £5."""
        last = analytics.last_data_date(store)
        if not last:
            return {"suggestions": {}}
        keys = analytics.month_keys(analytics.mkey(add_months(last, -months)), analytics.mkey(add_months(last, -1)))
        mon = analytics.monthly(store, keys)
        out = {}
        for c in store.categories():
            if c["kind"] != "spend" or c["name"] == "Uncategorised":
                continue
            vals = sorted(mon[k]["categories"].get(c["name"], 0) for k in keys)
            med = vals[len(vals) // 2] if vals else 0
            if med > 0:
                out[c["id"]] = -(-med // 500) * 500
        return {"suggestions": out, "months": keys}

    @app.get("/api/rules")
    def rules() -> dict[str, Any]:
        return {"rules": store.q("SELECT r.*, c.name AS category FROM rules r JOIN categories c ON c.id = r.category_id "
                                 "ORDER BY r.priority, r.id")}

    @app.post("/api/rules")
    def create_rule(body: RuleIn) -> dict[str, Any]:
        if not store.one("SELECT id FROM categories WHERE id = ?", (body.category_id,)):
            raise HTTPException(422, "no such category")
        rid = store.x("INSERT INTO rules(pattern, category_id, direction, account_id, priority, created_at) VALUES (?,?,?,?,?,?)",
                      (body.pattern, body.category_id, body.direction, body.account_id, body.priority, now()))
        counts = categorise_pending(store) if body.apply_now else {}
        return {"rule_id": rid, "counts": counts, "matched": counts.get("rule", 0)}

    @app.delete("/api/rules/{rid}")
    def delete_rule(rid: int) -> dict[str, Any]:
        store.x("DELETE FROM rules WHERE id = ?", (rid,))
        store.x("UPDATE transactions SET cat_source = 'none' WHERE cat_source = 'rule'")
        categorise_pending(store)
        return {"ok": True}

    @app.get("/api/merchants/memory")
    def memory() -> dict[str, Any]:
        return {"memory": store.q("SELECT m.*, c.name AS category FROM merchant_memory m JOIN categories c ON "
                                  "c.id = m.category_id ORDER BY m.updated_at DESC LIMIT 500")}

    @app.delete("/api/merchants/memory/{key}")
    def forget(key: str) -> dict[str, Any]:
        store.x("DELETE FROM merchant_memory WHERE merchant_key = ?", (key,))
        store.x("UPDATE transactions SET cat_source = 'none' WHERE merchant_key = ? AND cat_source IN ('memory', 'llm')", (key,))
        categorise_pending(store)
        return {"ok": True}

    # -- analysis ----------------------------------------------------------------------------
    @app.get("/api/overview")
    def overview(month: str | None = Query(None, pattern=r"^\d{4}-\d{2}$"), accounts: str | None = None) -> dict[str, Any]:
        return analytics.overview(store, month, _accounts(accounts))

    @app.get("/api/spending")
    def spending(start: date | None = Query(None, alias="from"), end: date | None = Query(None, alias="to"),
                 accounts: str | None = None, group: str | None = None, category: str | None = None) -> dict[str, Any]:
        a, b = _period(start, end, store)
        return analytics.spending(store, a, b, _accounts(accounts), group, category)

    @app.get("/api/cashflow")
    def cashflow(start: date | None = Query(None, alias="from"), end: date | None = Query(None, alias="to"),
                 accounts: str | None = None) -> dict[str, Any]:
        a, b = _period(start, end, store)
        return analytics.cashflow(store, a, b, _accounts(accounts))

    @app.get("/api/forecast")
    def get_forecast(months: int | None = Query(None, ge=3, le=24), accounts: str | None = None) -> dict[str, Any]:
        return forecast.forecast(store, months, _accounts(accounts))

    @app.get("/api/recurring")
    def recurring(accounts: str | None = None) -> dict[str, Any]:
        items = detect(store, accounts=_accounts(accounts))
        ignored = [{"merchant_key": k} for k, v in store.recurring_flags().items() if v == "ignored"]
        return {"recurring": items, "ignored": ignored}

    @app.post("/api/recurring/flag")
    def flag(body: RecurringFlagIn) -> dict[str, Any]:
        if body.state == "detected":
            store.x("DELETE FROM recurring_flags WHERE merchant_key = ?", (body.merchant_key,))
        else:
            store.x("INSERT INTO recurring_flags(merchant_key, state) VALUES (?, ?) "
                    "ON CONFLICT(merchant_key) DO UPDATE SET state = excluded.state", (body.merchant_key, body.state))
        return {"ok": True}

    # -- goals -------------------------------------------------------------------------------
    @app.get("/api/goals")
    def goals(include_archived: bool = False) -> dict[str, Any]:
        # The same plan, and the same typical surplus, as the Forecast page shows.
        fc = forecast.forecast(store, months=1)
        f = fc["goals_plan"] if not fc.get("empty") else forecast.plan_goals(store)
        rows = store.goals(include_archived)
        for g in rows:
            g["contributions"] = store.q("SELECT * FROM goal_contributions WHERE goal_id = ? ORDER BY date", (g["id"],))
        return {"goals": rows, "plan": f}

    def _goal_args(body: GoalIn) -> tuple[Any, ...]:
        if body.target_date and body.start_date and body.target_date < body.start_date:
            raise HTTPException(422, "the target date is before the start date")
        return (body.name, body.kind, body.target_p, body.target_date.isoformat() if body.target_date else None,
                (body.start_date or date.today()).isoformat(), body.priority, body.category_id, body.notes, int(body.archived))

    @app.post("/api/goals")
    def create_goal(body: GoalIn) -> dict[str, Any]:
        gid = store.x("INSERT INTO goals(name, kind, target_p, target_date, start_date, priority, category_id, notes, archived, "
                      "created_at) VALUES (?,?,?,?,?,?,?,?,?,?)", (*_goal_args(body), now()))
        return {"goal": store.one("SELECT * FROM goals WHERE id = ?", (gid,))}

    @app.put("/api/goals/{gid}")
    def update_goal(gid: int, body: GoalIn) -> dict[str, Any]:
        if not store.x("UPDATE goals SET name=?, kind=?, target_p=?, target_date=?, start_date=?, priority=?, category_id=?, "
                       "notes=?, archived=? WHERE id=?", (*_goal_args(body), gid)):
            raise HTTPException(404, "no such goal")
        return {"goal": store.one("SELECT * FROM goals WHERE id = ?", (gid,))}

    @app.delete("/api/goals/{gid}")
    def delete_goal(gid: int) -> dict[str, Any]:
        store.x("DELETE FROM goals WHERE id = ?", (gid,))
        return {"ok": True}

    @app.post("/api/goals/{gid}/contributions")
    def contribute(gid: int, body: ContributionIn) -> dict[str, Any]:
        if not store.one("SELECT id FROM goals WHERE id = ?", (gid,)):
            raise HTTPException(404, "no such goal")
        cid = store.x("INSERT INTO goal_contributions(goal_id, date, amount_p, note) VALUES (?,?,?,?)",
                      (gid, (body.date or date.today()).isoformat(), body.amount_p, body.note))
        return {"id": cid}

    @app.delete("/api/goals/{gid}/contributions/{cid}")
    def uncontribute(gid: int, cid: int) -> dict[str, Any]:
        store.x("DELETE FROM goal_contributions WHERE id = ? AND goal_id = ?", (cid, gid))
        return {"ok": True}

    # -- advice ------------------------------------------------------------------------------
    @app.post("/api/advice/preview")
    def advice_preview(body: AdviceIn) -> dict[str, Any]:
        return {"system": advice.SYSTEM,
                "prompt": advice.build_prompt(store, body.question, include_merchants=body.include_merchants)}

    @app.post("/api/advice")
    def ask(body: AdviceIn) -> dict[str, Any]:
        return advice.ask(store, body.question, backend=body.backend, model=body.model,
                          include_merchants=body.include_merchants)

    @app.get("/api/advice")
    def advice_history() -> dict[str, Any]:
        return {"history": store.q("SELECT * FROM advice ORDER BY id DESC LIMIT 30")}

    @app.delete("/api/advice/{aid}")
    def delete_advice(aid: int) -> dict[str, Any]:
        store.x("DELETE FROM advice WHERE id = ?", (aid,))
        return {"ok": True}

    # -- demo --------------------------------------------------------------------------------
    @app.post("/api/demo")
    def load_demo() -> dict[str, Any]:
        return demo.load(store)

    @app.delete("/api/demo")
    def clear_demo() -> dict[str, Any]:
        return demo.clear(store)

    # The page shell and assets hold no data and must load before the UI can send the token.
    if static_dir and (static_dir / "index.html").is_file():
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="ui")
    guarded = HubGuard(app, token, open_paths={"/", "/index.html", "/favicon.svg"}, open_prefixes=("/assets/",))
    origins = list(origins or [])
    secured = SecurityHeaders(guarded, origins=origins)
    if not origins:
        return secured  # same origin only (the desktop window loads the UI from this server)
    # The hub (or Vite dev server) is another loopback origin. CORS sits outside the guard so
    # preflights, which never carry the token, are answered.
    return CORSMiddleware(secured, allow_origins=origins, allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                          allow_headers=["X-Hub-Token", "Content-Type"])

