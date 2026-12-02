"""`finigan-import`: import statement files from the command line (e.g. a downloads folder).

    uv run finigan-import --account "Current account" statement.csv another.ofx
    uv run finigan-import --list                      # the accounts there are
    uv run finigan-import --account 2 --dry-run x.csv  # how it would be read; nothing saved

A PDF statement can be read in the Claude Code chat: ask Claude to read it and write a CSV
(Date,Description,Amount,Balance; ISO dates; money out negative), check it with --dry-run, then
import the CSV. (The app's own Import page does the same through Claude Code in one step.)
"""

from __future__ import annotations

import argparse
from pathlib import Path

from . import settings
from .importers import ImportError_
from .ingest import import_statement, preview
from .store import Store


def import_main() -> None:
    ap = argparse.ArgumentParser(description="Import bank statements (CSV / OFX) into Finigan.")
    ap.add_argument("files", nargs="*", type=Path)
    ap.add_argument("--account", help="account name or id (create accounts in the app first)")
    ap.add_argument("--sign", choices=["auto", "normal", "inverted"], default="auto")
    ap.add_argument("--dry-run", action="store_true", help="show how each file would be read; save nothing")
    ap.add_argument("--list", action="store_true", help="list the accounts and exit")
    ap.add_argument("--db", type=Path)
    args = ap.parse_args()
    settings.load_env()
    store = Store(args.db or settings.default_db_path())
    if args.list:
        for a in store.accounts():
            print(f"{a['id']:>3}  {a['name']}  ({a['kind']}, {a['currency']}, {a['tx_count']} transactions"
                  + (f", to {a['last_date']}" if a["last_date"] else "") + ")")
        return
    if not args.account or not args.files:
        ap.error("give --account and at least one file (or --list)")
    acct = store.one("SELECT * FROM accounts WHERE id = ? OR lower(name) = lower(?)",
                     (int(args.account) if args.account.isdigit() else -1, args.account))
    if not acct:
        names = ", ".join(a["name"] for a in store.accounts()) or "none yet"
        raise SystemExit(f"No account '{args.account}'. Accounts: {names}")
    for f in args.files:
        if args.dry_run:
            try:
                pv = preview(store, f.name, f.read_text(encoding="utf-8-sig", errors="replace"), acct["id"], args.sign)
            except ImportError_ as e:
                print(f"{f.name}: {e}")
                continue
            print(f"{f.name}: {pv['rows']} rows {pv['date_from']}..{pv['date_to']}, in {pv['money_in_p'] / 100:,.2f}, "
                  f"out {pv['money_out_p'] / 100:,.2f} {pv['currency']}; columns {pv['columns']}"
                  + (" (signs flipped)" if pv["inverted"] else ""))
            for w in pv["warnings"]:
                print(f"  ! {w}")
            for r in pv["sample"][:5]:
                print(f"  {r['date']}  {r['amount_p'] / 100:>10,.2f}  {r['description'][:60]}")
            continue
        try:
            r = import_statement(store, acct["id"], f.name, f.read_text(encoding="utf-8-sig", errors="replace"), args.sign)
        except ImportError_ as e:
            print(f"{f.name}: {e}")
            continue
        if r.get("already_imported"):
            print(f"{f.name}: already imported")
        else:
            print(f"{f.name}: {r['added']} added, {r['duplicates']} duplicates, {r['uncategorised']} uncategorised"
                  + (" (signs flipped: credit card)" if r["inverted"] else ""))
