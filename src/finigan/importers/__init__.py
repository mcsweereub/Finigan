"""Bank statement parsers. Every parser returns the same `Statement` shape, so nothing downstream
knows which bank or format a row came from.

Supported: CSV from any UK bank (columns detected from the header), OFX / QFX (Money / Quicken
exports). PDF statements aren't parsed: every UK bank offers a CSV or OFX download.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass
class Row:
    date: date
    amount_p: int  # negative = money out
    description: str
    balance_p: int | None = None
    bank_category: str | None = None
    fitid: str | None = None  # OFX / bank API transaction id: the best de-duplication key when present
    # Filled by fx.convert_rows when the row is stored (amount_p/balance_p become home currency):
    currency: str | None = None
    orig_amount: int | None = None
    orig_balance: int | None = None
    fx_rate: float | None = None


@dataclass
class Statement:
    format: str
    rows: list[Row]
    columns: dict[str, str] = field(default_factory=dict)  # role -> header used
    account_hint: str | None = None  # OFX account id / last digits seen in the file
    warnings: list[str] = field(default_factory=list)
    skipped: int = 0


class ImportError_(ValueError):
    """The file couldn't be read as a statement (message is safe to show)."""


def parse(filename: str, content: str) -> Statement:
    from .csv_import import parse_csv
    from .ofx import looks_like_ofx, parse_ofx

    name = filename.lower()
    if name.endswith((".ofx", ".qfx")) or looks_like_ofx(content):
        return parse_ofx(content)
    if name.endswith(".pdf"):
        raise ImportError_("PDF statements aren't supported: download the statement as CSV or OFX from your bank.")
    return parse_csv(content)


def invert(stmt: Statement) -> Statement:
    """Flip signs (credit card exports that list purchases as positive amounts)."""
    for r in stmt.rows:
        r.amount_p = -r.amount_p
        if r.balance_p is not None:
            r.balance_p = -r.balance_p
    return stmt
