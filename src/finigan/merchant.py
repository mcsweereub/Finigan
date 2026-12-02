"""Turn raw statement descriptions into a merchant name and a stable key.

"CARD PAYMENT TO TESCO STORES 3297 ON 01 DEC LONDON GB" -> name "Tesco Stores", key "tesco stores".
The key is what merchant memory and recurring detection group by, so it must not contain dates,
card numbers or references that change from one payment to the next.
"""

from __future__ import annotations

import re

_PREFIXES = re.compile(
    r"^(?:card payment to|card purchase|purchase at|payment to|payment from|direct debit to|direct debit|"
    r"standing order to|standing order|bill payment to|bill payment|faster payment to|faster payment from|"
    r"bank credit|bank giro credit|contactless payment|contactless|apple pay|google pay|debit card|"
    r"pos|vis|visa|dd|so|bgc|fpi|fpo|tfr|deb|chq|atm|cpt|bac|bacs|mobile payment|online payment|"
    r"cash withdrawal at|cash withdrawal)\b[\s:.-]*",
    re.I,
)
_NOISE = [
    re.compile(r"\b\d{1,2}\s*(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s*(?:\d{2,4})?\b", re.I),
    re.compile(r"\b(?:on|dated)\s+\d{1,2}[/.-]\d{1,2}(?:[/.-]\d{2,4})?\b", re.I),
    re.compile(r"\b\d{1,2}[/.-]\d{1,2}(?:[/.-]\d{2,4})?\b"),
    re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b"),
    re.compile(r"\bcard\s*(?:no\.?|ending|number)?\s*[x*]*\d{4}\b", re.I),
    re.compile(r"\b[x*]{2,}\d{2,}\b", re.I),
    re.compile(r"\b(?:ref|reference|mandate|txn|trans)\b[:.\s]*\S+", re.I),
    re.compile(r"\*(?=\S*\d)\S+"),  # AMZNMKTPLACE*AB12CD34 -> AMZNMKTPLACE (UBER *EATS keeps EATS)
    re.compile(r"\*"),
    re.compile(r"\b(?:gbr|gb|uk|united kingdom|london|internet|www|online)\b\.?$", re.I),
    re.compile(r"\bgbp\s*[\d.,]+\b", re.I),
    re.compile(r"\b(?:usd|eur)\s*[\d.,]+\b", re.I),
    re.compile(r"\brate\s*[\d.]+\b", re.I),
    re.compile(r"\b\d{4,}\b"),  # store numbers, references
    re.compile(r"\b[a-z]*\d+[a-z\d]*\b", re.I),  # mixed tokens like 3PZ9X1
]
_ALIASES = {
    "amznmktplace": "Amazon",
    "amzn mktp": "Amazon",
    "amazon co uk": "Amazon",
    "amazon": "Amazon",
    "sainsburys": "Sainsbury's",
    "sainsburys s mkts": "Sainsbury's",
    "tfl travel ch": "TfL",
    "tfl travel charge": "TfL",
    "tfl gov uk cp": "TfL",
    "paypal": "PayPal",
    "apple bill": "Apple",
    "tfl": "TfL",
    "apple": "Apple",
}
_SMALL = {"and", "of", "the", "to", "for", "at", "on", "in"}


def _title(s: str) -> str:
    words = s.split()
    out = []
    for i, w in enumerate(words):
        lw = w.lower()
        if len(w) <= 3 and w.isupper() and w.isalpha() and lw not in _SMALL and lw not in {"ltd", "plc"}:
            out.append(w)  # TfL-like acronyms: BP, EE, TFL stay upper
        elif i and lw in _SMALL:
            out.append(lw)
        else:
            out.append(lw[:1].upper() + lw[1:])
    return " ".join(out)


def normalise(description: str) -> tuple[str, str]:
    """(display name, key) for a raw description."""
    s = re.sub(r"\s+", " ", (description or "").strip())
    for _ in range(3):  # "DD DIRECT DEBIT TO" style stacked prefixes
        t = _PREFIXES.sub("", s).strip()
        if t == s:
            break
        s = t
    s = re.sub(r"\.(?:com|co\.uk|org\.uk|gov\.uk|net|org|io|uk)\b", " ", s, flags=re.I)  # BOOKING.COM -> BOOKING
    for rx in _NOISE:
        s = rx.sub(" ", s)
    s = re.sub(r"[^\w&'+.\- ]", " ", s)
    trailing = re.compile(r"\s+(?:pending|on|at|ref|gb|gbr|uk|london|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\.?\s*$", re.I)
    s = " " + s.strip()
    while trailing.search(s):
        s = trailing.sub("", s)
    s = re.sub(r"\s+", " ", s).strip(" .-'")
    s = re.sub(r"\b(?:ltd|limited|plc|llp|inc|co uk|com)\b\.?", "", s, flags=re.I).strip(" .-")
    if not s:
        s = (description or "Unknown").strip()[:40] or "Unknown"
    words = s.split()[:4]
    key = " ".join(re.sub(r"[^a-z0-9&]", "", w.lower()) for w in words[:3]).strip()
    key = re.sub(r"\s+", " ", key) or "unknown"
    for alias, name in _ALIASES.items():
        if key == alias or key.startswith(alias + " ") or key.replace(" ", "") == alias.replace(" ", ""):
            return name, name.lower()
    return _title(" ".join(words)), key
