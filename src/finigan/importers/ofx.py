"""OFX / QFX (both the SGML v1 and XML v2 flavours): read <STMTTRN> blocks with tolerant regexes
rather than a strict parser, since bank exports are often not well-formed."""

from __future__ import annotations

import re
from datetime import date

from . import ImportError_, Row, Statement


def looks_like_ofx(content: str) -> bool:
    head = content[:2000].upper()
    return "OFXHEADER" in head or "<OFX>" in head


def _tag(block: str, name: str) -> str | None:
    m = re.search(rf"<{name}>\s*([^<\r\n]*)", block, re.I)
    return m.group(1).strip() if m and m.group(1).strip() else None


def _date(v: str | None) -> date | None:
    if not v or len(v) < 8 or not v[:8].isdigit():
        return None
    try:
        return date(int(v[:4]), int(v[4:6]), int(v[6:8]))
    except ValueError:
        return None


def _money(v: str | None) -> int | None:
    if not v:
        return None
    v = v.replace(",", ".") if v.count(",") == 1 and "." not in v else v.replace(",", "")
    try:
        return round(float(v) * 100)
    except ValueError:
        return None


def parse_ofx(content: str) -> Statement:
    blocks = re.findall(r"<STMTTRN>(.*?)(?:</STMTTRN>|(?=<STMTTRN>)|(?=</BANKTRANLIST>))", content, re.I | re.S)
    rows: list[Row] = []
    skipped = 0
    for b in blocks:
        d = _date(_tag(b, "DTPOSTED") or _tag(b, "DTUSER"))
        amt = _money(_tag(b, "TRNAMT"))
        if d is None or amt is None:
            skipped += 1
            continue
        name, memo = _tag(b, "NAME") or "", _tag(b, "MEMO") or ""
        text = " ".join(dict.fromkeys(p for p in (name, memo) if p)) or (_tag(b, "TRNTYPE") or "(no description)")
        rows.append(Row(date=d, amount_p=amt, description=text[:300], fitid=_tag(b, "FITID")))
    if not rows:
        raise ImportError_("No transactions found in the OFX file.")
    acct = _tag(content, "ACCTID")
    warnings = [f"{skipped} transaction(s) without a date or amount were skipped."] if skipped else []
    # The ledger balance is the closing balance on its own date: put it on the last row of that day.
    bal, bal_date = _money(_tag(content, "BALAMT")), _date(_tag(content, "DTASOF"))
    if bal is not None:
        rows.sort(key=lambda r: r.date)
        candidates = [r for r in rows if bal_date is None or r.date <= bal_date]
        if candidates:
            candidates[-1].balance_p = bal
    return Statement(format="ofx", rows=rows, columns={"date": "DTPOSTED", "amount": "TRNAMT", "description": "NAME + MEMO"},
                     account_hint=acct[-4:] if acct else None, warnings=warnings, skipped=skipped)
