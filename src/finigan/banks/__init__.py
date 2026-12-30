"""Bank connections: fetch accounts and transactions straight from a bank's API instead of
downloading statements.

- monzo: Monzo's developer API (your own account only; OAuth with a client you create).
- akahu: Akahu personal apps (New Zealand): Kiwibank, the other NZ banks, and Wise.

A connector only fetches and normalises (RemoteAccount / RemoteTx, amounts in hundredths of the
account's currency, negative = out). `sync.py` caches what it fetched and imports it into the
linked Finigan accounts through the same path as statement files.
"""

from __future__ import annotations

from dataclasses import dataclass


class BankError(RuntimeError):
    """A connection problem; the message is safe to show (never contains a token)."""


class NeedsReconnect(BankError):
    """The saved login can't be read on this PC: the user has to enter the keys again."""


class NeedsApproval(BankError):
    """Monzo: the login worked but access hasn't been approved in the app yet."""


@dataclass
class RemoteAccount:
    remote_id: str
    name: str
    institution: str
    kind: str  # current | savings | credit | cash
    currency: str
    balance: int | None  # hundredths, in its currency


@dataclass
class RemoteTx:
    remote_account: str
    ext_id: str
    date: str  # YYYY-MM-DD, the bank's local date
    amount: int  # hundredths, negative = money out
    description: str
    balance: int | None = None
    category: str | None = None


def cents(value: float | int | str | None) -> int | None:
    if value is None or value == "":
        return None
    return round(float(value) * 100)
