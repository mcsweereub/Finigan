"""Monzo developer API (docs.monzo.com), for your own account.

Setup (once): at developers.monzo.com create a *confidential* OAuth client with the redirect URL
`REDIRECT_URI` below, and give Finigan its client id and secret. Connecting opens Monzo's login in
your browser (Monzo emails you a link: open it on this computer), then you approve access in the
Monzo app. Monzo only lets an app read the full history in the first 5 minutes after approval;
after that, the last 90 days. So the first sync after approving fetches everything, and later syncs
keep up from there.

Access tokens last 6 hours; confidential clients get a refresh token, so syncing keeps working
without logging in again. Only one access token per user is active at a time.
"""

from __future__ import annotations

import secrets
import time
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import httpx

from . import BankError, NeedsApproval, RemoteAccount, RemoteTx

API = "https://api.monzo.com"
AUTH = "https://auth.monzo.com/"
CALLBACK_PORT = 47618
REDIRECT_URI = f"http://127.0.0.1:{CALLBACK_PORT}/monzo/callback"
LONDON = ZoneInfo("Europe/London")
KINDS = {"uk_retail": "current", "uk_retail_joint": "current", "uk_monzo_flex": "credit"}


def authorize_url(client_id: str, state: str) -> str:
    return AUTH + "?" + urlencode({"client_id": client_id, "redirect_uri": REDIRECT_URI,
                                   "response_type": "code", "state": state})


def new_state() -> str:
    return secrets.token_urlsafe(24)


def _error(r: httpx.Response, what: str) -> BankError:
    try:
        code = str(r.json().get("code") or "")
    except ValueError:
        code = ""
    if r.status_code == 403 and "insufficient_permissions" in code:
        return NeedsApproval("Approve Finigan's access in the Monzo app (you should have a notification).")
    if r.status_code == 403 and "verification_required" in code:
        return BankError("Monzo only gives the last 90 days now; connect again to fetch older history (within 5 minutes of approving).")
    if r.status_code == 401:
        return BankError(f"Monzo refused the login while {what} ({code or 'unauthorised'}): connect again.")
    return BankError(f"Monzo error while {what}: HTTP {r.status_code} {code}".strip())


class MonzoClient:
    """`secrets` holds client_id, client_secret and, once connected, access_token, refresh_token and
    expires_at. Methods update it in place when tokens change; the caller saves it."""

    def __init__(self, secrets_: dict[str, Any], http: httpx.Client | None = None):
        self.s = secrets_
        self.http = http or httpx.Client(timeout=30, headers={"User-Agent": "Finigan (personal finance app)"})

    # -- auth ----------------------------------------------------------------------------------
    def exchange(self, code: str) -> None:
        self._token({"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT_URI})

    def _token(self, form: dict[str, str]) -> None:
        r = self.http.post(f"{API}/oauth2/token", data={**form, "client_id": self.s.get("client_id", ""),
                                                          "client_secret": self.s.get("client_secret", "")})
        if r.status_code != 200:
            raise _error(r, "logging in")
        d = r.json()
        self.s["access_token"] = d["access_token"]
        if d.get("refresh_token"):
            self.s["refresh_token"] = d["refresh_token"]
        self.s["expires_at"] = int(time.time()) + int(d.get("expires_in") or 21600) - 120

    def _auth(self) -> dict[str, str]:
        if not self.s.get("access_token"):
            raise BankError("Not connected to Monzo yet.")
        if time.time() >= float(self.s.get("expires_at") or 0):
            if not self.s.get("refresh_token"):
                raise BankError("The Monzo login has expired: connect again (use a confidential client to stay logged in).")
            self._token({"grant_type": "refresh_token", "refresh_token": self.s["refresh_token"]})
        return {"Authorization": f"Bearer {self.s['access_token']}"}

    def _get(self, path: str, params: Any, what: str) -> dict[str, Any]:
        r = self.http.get(f"{API}{path}", params=params, headers=self._auth())
        if r.status_code != 200:
            raise _error(r, what)
        return r.json()

    # -- data ----------------------------------------------------------------------------------
    def accounts(self) -> list[RemoteAccount]:
        out = []
        for a in self._get("/accounts", {}, "listing accounts").get("accounts", []):
            if a.get("closed"):
                continue
            bal = self._get("/balance", {"account_id": a["id"]}, "reading the balance")
            kind = KINDS.get(a.get("type", ""), "current")
            name = a.get("description") or "Monzo"
            if name.startswith("user_") or name.startswith("acc_"):
                name = "Joint account" if "joint" in a.get("type", "") else "Current account"
            out.append(RemoteAccount(a["id"], f"Monzo {name}" if "monzo" not in name.lower() else name, "Monzo",
                                     kind, bal.get("currency") or a.get("currency") or "GBP", bal.get("balance")))
            pots = [p for p in self._get("/pots", {"current_account_id": a["id"]}, "listing pots").get("pots", [])
                    if not p.get("deleted")]
            if pots:
                out.append(RemoteAccount(f"pots:{a['id']}", "Monzo pots", "Monzo", "savings",
                                         pots[0].get("currency") or "GBP", sum(int(p.get("balance") or 0) for p in pots)))
        return out

    def transactions(self, account_id: str, since: datetime | None = None) -> list[RemoteTx]:
        """Every settled or pending (not declined) transaction since `since`, oldest first. Moves
        into/out of pots also appear, mirrored, on the account's "pots" remote account so they
        pair up as transfers."""
        out: list[RemoteTx] = []
        cursor = (since or datetime(2015, 1, 1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        for _ in range(2000):  # 100 per page; stops long before this
            page = self._get("/transactions", [("account_id", account_id), ("since", cursor), ("limit", "100"),
                                               ("expand[]", "merchant")], "reading transactions").get("transactions", [])
            for t in page:
                if t.get("decline_reason"):
                    continue
                day = datetime.fromisoformat(t["created"].replace("Z", "+00:00")).astimezone(LONDON).date().isoformat()
                merchant = t.get("merchant") if isinstance(t.get("merchant"), dict) else None
                pot = (t.get("metadata") or {}).get("pot_id")
                desc = (merchant or {}).get("name") or t.get("description") or ""
                if pot:
                    desc = "Pot transfer" if t["amount"] else desc
                elif t.get("counterparty", {}).get("name"):
                    desc = f"{t['counterparty']['name']} {t.get('description') or ''}".strip()
                out.append(RemoteTx(account_id, t["id"], day, int(t["amount"]), " ".join(desc.split()) or "Monzo",
                                    category=t.get("category")))
                if pot and t["amount"]:
                    out.append(RemoteTx(f"pots:{account_id}", f"pot:{t['id']}", day, -int(t["amount"]),
                                        "Pot transfer", category="savings"))
            if len(page) < 100:
                break
            cursor = page[-1]["id"]
        return out


def since_for(last_date: str | None, *, full: bool = False) -> datetime | None:
    """Where a sync starts: everything right after approval (`full`), else a few days before the
    newest stored row (pending payments settle late), never more than 89 days back (Monzo refuses
    older requests once 5 minutes have passed since approval)."""
    if full:
        return None
    floor = datetime.now() - timedelta(days=89)
    if not last_date:
        return floor
    return max(datetime.fromisoformat(last_date) - timedelta(days=5), floor)
