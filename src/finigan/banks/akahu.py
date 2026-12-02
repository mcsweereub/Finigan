"""Akahu (developers.akahu.nz) personal apps: free API access to your own accounts at New Zealand
banks (Kiwibank, ANZ, ASB, BNZ, Westpac...) and some other providers, including Wise.

Setup (once): sign up at my.akahu.nz, connect your banks there, create a personal app under
Developers, and give Finigan its App ID token and User access token. Personal apps have read-only,
ongoing access to the accounts you connected (Akahu keeps about a year of history).

Akahu reports times in UTC; dates here are New Zealand dates (an 11:00Z timestamp is the next day
in Auckland). Amounts are decimals in the account's currency, negative = money out.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from . import BankError, RemoteAccount, RemoteTx, cents

API = "https://api.akahu.io/v1"
AUCKLAND = ZoneInfo("Pacific/Auckland")
KINDS = {"CHECKING": "current", "SAVINGS": "savings", "CREDITCARD": "credit", "LOAN": "credit",
         "KIWISAVER": "savings", "INVESTMENT": "savings", "TERMDEPOSIT": "savings", "FOREIGN": "current",
         "WALLET": "current", "TAX": "current", "REWARDS": "savings"}


class AkahuClient:
    def __init__(self, secrets_: dict[str, Any], http: httpx.Client | None = None):
        self.s = secrets_
        self.http = http or httpx.Client(timeout=30, headers={"User-Agent": "Finigan (personal finance app)"})

    def _get(self, path: str, params: dict[str, Any] | None, what: str) -> dict[str, Any]:
        if not self.s.get("app_token") or not self.s.get("user_token"):
            raise BankError("Add the Akahu App ID token and User access token first.")
        r = self.http.get(f"{API}{path}", params=params or {},
                          headers={"Authorization": f"Bearer {self.s['user_token']}", "X-Akahu-Id": self.s["app_token"]})
        if r.status_code in (401, 403):
            raise BankError(f"Akahu refused the tokens while {what} (HTTP {r.status_code}): check them in my.akahu.nz.")
        if r.status_code != 200:
            raise BankError(f"Akahu error while {what}: HTTP {r.status_code}")
        d = r.json()
        if d.get("success") is False:
            raise BankError(f"Akahu error while {what}: {str(d.get('message') or 'failed')[:200]}")
        return d

    def refresh(self) -> None:
        """Ask Akahu to fetch fresh data from the banks (rate-limited by Akahu; failures ignored)."""
        try:
            self.http.post(f"{API}/refresh", headers={"Authorization": f"Bearer {self.s.get('user_token', '')}",
                                                      "X-Akahu-Id": self.s.get("app_token", "")})
        except httpx.HTTPError:
            pass

    def accounts(self) -> list[RemoteAccount]:
        out = []
        for a in self._get("/accounts", None, "listing accounts").get("items", []):
            if a.get("status") not in (None, "ACTIVE"):
                continue
            bal = a.get("balance") or {}
            inst = (a.get("connection") or {}).get("name") or ""
            name = a.get("name") or "Account"
            out.append(RemoteAccount(a["_id"], name if inst.lower() in name.lower() else f"{inst} {name}".strip(), inst,
                                     KINDS.get(str(a.get("type") or "").upper(), "current"),
                                     str(bal.get("currency") or "NZD").upper(), cents(bal.get("current"))))
        return out

    def transactions(self, account_id: str, since: date | None = None) -> list[RemoteTx]:
        start = since or (date.today() - timedelta(days=400))
        params: dict[str, Any] = {"start": f"{start.isoformat()}T00:00:00.000Z",
                                  "end": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")}
        out: list[RemoteTx] = []
        for _ in range(500):
            d = self._get(f"/accounts/{account_id}/transactions", params, "reading transactions")
            for t in d.get("items", []):
                day = datetime.fromisoformat(str(t["date"]).replace("Z", "+00:00")).astimezone(AUCKLAND).date()
                merchant = (t.get("merchant") or {}).get("name")
                desc = t.get("description") or merchant or ""
                cat = t.get("category") or {}
                group = ((cat.get("groups") or {}).get("personal_finance") or {}).get("name")
                out.append(RemoteTx(account_id, t["_id"], day.isoformat(), cents(t.get("amount")) or 0,
                                    " ".join(str(desc).split()) or "Transaction", cents(t.get("balance")),
                                    cat.get("name") or group))
            nxt = (d.get("cursor") or {}).get("next")
            if not nxt:
                break
            params["cursor"] = nxt
        # Akahu lists newest first: reverse, then a stable sort keeps same-day rows oldest first,
        # so the last row of a day carries that day's closing balance.
        out.reverse()
        out.sort(key=lambda t: t.date)
        return out
