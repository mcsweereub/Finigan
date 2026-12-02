"""PDF statements, read by Claude Code through your Claude login (no API key).

The PDF is written to a fresh, otherwise empty folder; Claude Code runs there with only the Read
tool (--safe-mode keeps it inside that folder) and must answer in a fixed JSON shape. The rows are
checked against the statement's own balances, then turned into a plain CSV so they go through the
normal preview -> import path: you see what was read before anything is saved.
"""

from __future__ import annotations

import csv
import io
import secrets
import shutil
import threading
from datetime import date
from typing import Any

from . import llm, settings
from .store import Store, now

MAX_BYTES = 15 * 1024 * 1024

SYSTEM = (
    "You read bank and credit card statements for a personal budgeting app. Read the PDF file you're "
    "pointed to (every page) and list every transaction exactly as printed: no summarising, no "
    "skipping, no invented rows. Dates as YYYY-MM-DD (work out the year from the statement period). "
    "Amount: money out of the account negative, money in positive (on a credit card statement, "
    "purchases negative and payments to the card positive). Balance: the running balance printed on "
    "that row, else null (negative when overdrawn or owed). Leave out balance-brought-forward, "
    "subtotal and summary lines. Reply in the JSON shape only."
)

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "rows": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "date": {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"},
                    "description": {"type": "string"},
                    "amount": {"type": "number"},
                    "balance": {"type": ["number", "null"]},
                },
                "required": ["date", "description", "amount", "balance"],
            },
        },
        "opening_balance": {"type": ["number", "null"]},
        "closing_balance": {"type": ["number", "null"]},
        "currency": {"type": "string", "description": "ISO code, e.g. GBP"},
        "account": {"type": ["string", "null"], "description": "bank and last 4 digits if printed"},
    },
    "required": ["rows", "opening_balance", "closing_balance", "currency", "account"],
}


class PdfError(ValueError):
    """Message is safe to show."""


def check(data: dict[str, Any]) -> list[str]:
    """Cross-check the rows against the statement's own figures. Returns warnings."""
    warnings: list[str] = []
    rows = data.get("rows") or []
    total = round(sum(float(r["amount"]) for r in rows) * 100)
    ob, cb = data.get("opening_balance"), data.get("closing_balance")
    if ob is not None and cb is not None:
        diff = round(float(cb) * 100) - round(float(ob) * 100) - total
        if abs(diff) > 1:
            warnings.append(
                f"The rows add up to {total / 100:,.2f} but the statement goes from {float(ob):,.2f} to "
                f"{float(cb):,.2f} (a difference of {diff / 100:,.2f}): some rows may be missing or misread. "
                "Check against the PDF before importing.")
    prev = round(float(ob) * 100) if ob is not None else None
    bad = 0
    for r in rows:
        if r.get("balance") is None:
            prev = None
            continue
        b = round(float(r["balance"]) * 100)
        if prev is not None and abs(prev + round(float(r["amount"]) * 100) - b) > 1:
            bad += 1
        prev = b
    if bad:
        warnings.append(f"{bad} row{'s' if bad != 1 else ''} don't follow from the running balance (often a sign "
                        "read the wrong way round, or same-day rows printed in another order).")
    for r in rows:
        try:
            date.fromisoformat(r["date"])
        except ValueError:
            warnings.append(f"Unreadable date '{r['date']}' on '{r['description'][:40]}'.")
    return warnings


def to_csv(data: dict[str, Any]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Date", "Description", "Amount", "Balance"])
    for r in data.get("rows") or []:
        bal = r.get("balance")
        w.writerow([r["date"], " ".join(str(r["description"]).split()), f"{float(r['amount']):.2f}",
                    "" if bal is None else f"{float(bal):.2f}"])
    return buf.getvalue()


def read_pdf(content: bytes, *, model: str = "sonnet", run=None) -> dict[str, Any]:
    if not content.startswith(b"%PDF"):
        raise PdfError("That isn't a PDF file.")
    if len(content) > MAX_BYTES:
        raise PdfError("That PDF is over 15 MB.")
    folder = settings.data_dir() / "pdf-sandbox" / secrets.token_hex(8)
    folder.mkdir(parents=True)
    try:
        (folder / "statement.pdf").write_bytes(content)
        kw = {"run": run} if run else {}
        data = llm.claude_cli_json(SYSTEM, "Read statement.pdf in the current folder and return its transactions.",
                                   SCHEMA, folder=folder, model=model, **kw)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    if not isinstance(data, dict) or not data.get("rows"):
        raise PdfError("Claude didn't find any transactions in that PDF.")
    return {
        "csv": to_csv(data),
        "rows": len(data["rows"]),
        "currency": data.get("currency"),
        "account": data.get("account"),
        "opening_balance": data.get("opening_balance"),
        "closing_balance": data.get("closing_balance"),
        "warnings": check(data),
    }


class PdfJobs:
    """One PDF at a time, in the background (a long statement takes a minute or two)."""

    def __init__(self, store: Store, run=None):
        self.store = store
        self.run = run
        self.state: dict[str, Any] = {"status": "idle"}
        self._lock = threading.Lock()

    def start(self, filename: str, content: bytes, model: str) -> dict[str, Any]:
        with self._lock:
            if self.state.get("status") == "running":
                raise PdfError("Another PDF is still being read.")
            self.state = {"status": "running", "filename": filename, "started_at": now()}
        threading.Thread(target=self._run, args=(filename, content, model), daemon=True).start()
        return self.state

    def _run(self, filename: str, content: bytes, model: str) -> None:
        try:
            res = read_pdf(content, model=model, run=self.run)
            self.state = {"status": "done", "filename": filename, "finished_at": now(), **res}
        except (PdfError, llm.LLMError) as e:
            self.state = {"status": "failed", "filename": filename, "finished_at": now(), "error": str(e)}
        except Exception as e:  # noqa: BLE001 - surfaced to the UI
            self.state = {"status": "failed", "filename": filename, "finished_at": now(),
                          "error": f"{e.__class__.__name__}: {e}"[:300]}
