"""CSV statements from any bank: find the header row, work out which column is which, parse UK
dates and money. Tolerant by design: banks rename columns, add preamble lines and footers."""

from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime

from . import ImportError_, Row, Statement

# Header synonyms per role, best first. Matched against lower-cased, trimmed header cells.
ROLES: dict[str, list[str]] = {
    "date": ["transaction date", "date", "completed date", "posting date", "posted date", "booking date",
             "value date", "started date", "date posted", "trans date", "created"],
    "name": ["name", "counter party", "counterparty", "payee", "merchant", "merchant name", "beneficiary",
             "payee name", "party"],
    "description": ["description", "transaction description", "details", "narrative", "memo", "reference",
                    "transaction details", "particulars", "notes"],
    "amount": ["amount", "amount (gbp)", "amount(gbp)", "value", "transaction amount", "amount gbp", "net amount",
               "billing amount"],
    "out": ["paid out", "money out", "debit", "debit amount", "withdrawals", "withdrawn", "out", "spent", "payments"],
    "in": ["paid in", "money in", "credit", "credit amount", "deposits", "in", "received", "receipts"],
    "balance": ["balance", "running balance", "balance (gbp)", "account balance", "balance gbp"],
    "type": ["type", "transaction type"],
    "category": ["category", "spending category"],
}

_DATE_FORMATS = ["%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d", "%d-%m-%Y", "%d-%m-%y", "%d.%m.%Y", "%d %b %Y", "%d %B %Y",
                 "%d-%b-%Y", "%d-%b-%y", "%d %b %y", "%Y/%m/%d", "%m/%d/%Y", "%b %d, %Y"]


def _cell(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().strip("﻿").strip('"')).lower()


def _match_roles(header: list[str]) -> dict[str, int]:
    cells = [_cell(h) for h in header]
    found: dict[str, int] = {}
    for role, names in ROLES.items():
        for n in names:  # best synonym first
            if n in cells and cells.index(n) not in found.values():
                found[role] = cells.index(n)
                break
    return found


def parse_money(raw: str) -> int | None:
    """'£1,234.56' -> 123456; '(12.30)', '-12.30', '12.30 DR' -> -1230; '' -> None."""
    s = (raw or "").strip()
    if not s:
        return None
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg, s = True, s[1:-1]
    up = s.upper()
    if up.endswith("DR") or up.endswith(" D"):
        neg, s = True, s[:-2]
    elif up.endswith("CR") or up.endswith(" C"):
        s = s[:-2]
    s = s.replace("£", "").replace("GBP", "").replace(",", "").replace(" ", "").strip()
    if s.startswith("+"):
        s = s[1:]
    if s.startswith("-"):
        neg, s = not neg, s[1:]
    if s.endswith("-"):
        neg, s = not neg, s[:-1]
    if not re.fullmatch(r"\d+(\.\d{1,4})?|\.\d{1,4}", s):
        return None
    p = round(float(s) * 100)
    return -p if neg else p


def _date_format(values: list[str]) -> str | None:
    """The format that parses the most samples (at least 60%: footers like "Total" don't count).
    dd/mm vs mm/dd: UK unless the data proves otherwise (mm/dd must parse strictly more)."""
    vals = [v.strip()[:19] for v in values if v.strip()]
    if not vals:
        return None
    vals = [v[:10] if re.match(r"\d{4}-\d{2}-\d{2}[T ]", v) else v for v in vals]
    best, best_n = None, 0
    for fmt in _DATE_FORMATS:
        n = 0
        for v in vals:
            try:
                datetime.strptime(v, fmt)
                n += 1
            except ValueError:
                pass
        if n > best_n:
            best, best_n = fmt, n
    return best if best_n >= 0.6 * len(vals) else None


def _parse_date(v: str, fmt: str) -> date:
    v = v.strip()[:19]
    if re.match(r"\d{4}-\d{2}-\d{2}[T ]", v):
        v = v[:10]
    return datetime.strptime(v, fmt).date()


def _rows(content: str) -> list[list[str]]:
    text = content.lstrip("﻿")
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return [r for r in csv.reader(io.StringIO(text), dialect) if any(c.strip() for c in r)]


def parse_csv(content: str) -> Statement:
    rows = _rows(content)
    if not rows:
        raise ImportError_("The file is empty.")
    head_i, roles = -1, {}
    for i, r in enumerate(rows[:20]):  # skip preamble lines (account name, period...) above the header
        m = _match_roles(r)
        if "date" in m and ("amount" in m or "out" in m or "in" in m):
            head_i, roles = i, m
            break
    if head_i < 0:
        raise ImportError_(
            "Couldn't find the header row: expected columns like Date, Description and Amount "
            "(or Paid in / Paid out)."
        )
    header = rows[head_i]
    body = rows[head_i + 1:]
    width = len(header)
    get = lambda r, role: r[roles[role]].strip() if role in roles and roles[role] < len(r) else ""  # noqa: E731

    fmt = _date_format([get(r, "date") for r in body if get(r, "date")][:200])
    if not fmt:
        raise ImportError_(f"Couldn't read the dates in the '{header[roles['date']].strip()}' column.")

    out: list[Row] = []
    skipped = 0
    warnings: list[str] = []
    for r in body:
        if len(r) < min(width, max(roles.values()) + 1):
            skipped += 1
            continue
        try:
            d = _parse_date(get(r, "date"), fmt)
        except ValueError:
            skipped += 1  # footer lines, totals, page breaks
            continue
        if "amount" in roles:
            amt = parse_money(get(r, "amount"))
        else:
            o, i_ = parse_money(get(r, "out")), parse_money(get(r, "in"))
            amt = None if o is None and i_ is None else (i_ or 0) - abs(o or 0)
        if amt is None:
            skipped += 1
            continue
        name, desc = get(r, "name"), get(r, "description")
        typ = get(r, "type")
        parts = [p for p in (name, desc) if p]
        if not parts and typ:
            parts = [typ]
        text = " ".join(dict.fromkeys(parts)) or "(no description)"
        out.append(Row(date=d, amount_p=amt, description=text[:300], balance_p=parse_money(get(r, "balance")),
                       bank_category=get(r, "category") or None))
    if not out:
        raise ImportError_("No transactions found in the file.")
    if skipped:
        warnings.append(f"{skipped} line(s) weren't transactions and were skipped.")
    columns = {role: header[i].strip() for role, i in roles.items()}
    return Statement(format="csv", rows=out, columns=columns, warnings=warnings, skipped=skipped)
