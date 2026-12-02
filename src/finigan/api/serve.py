"""`finigan-api`: run the API on 127.0.0.1 (what the hub and the desktop launcher start).

The session token comes from HUB_TOKEN (set by the hub or launcher). Run by hand without one, a
random token is generated and printed, with a link that hands it to the UI; it is never optional.
HUB_ORIGIN lists the origins (the hub) allowed to call and frame the app.
"""

from __future__ import annotations

import argparse
import os
import secrets
from pathlib import Path

import uvicorn

from .. import settings
from ..hubcontract import ORIGIN_ENV, TOKEN_ENV, parse_origins
from ..llm import OllamaProbe
from ..store import Store
from .app import create_app

DEV_UI = "http://localhost:5173"


def build(db: Path | None = None, static: Path | None = None, *, token: str, origins: list[str] | None = None,
          docs: bool = False):
    settings.load_env()
    store = Store(db or settings.default_db_path())
    probe = OllamaProbe()
    return create_app(store, token=token,
                      origins=origins if origins is not None else parse_origins(os.environ.get(ORIGIN_ENV)),
                      docs=docs, static_dir=static or settings.default_static_dir(), probe=probe,
                      background=True)


def main() -> None:
    ap = argparse.ArgumentParser(description="Finigan local API (hub backend contract).")
    ap.add_argument("--port", type=int, default=8767)
    ap.add_argument("--db", type=Path, help="SQLite file (default: .finigan_data/finigan.sqlite3)")
    ap.add_argument("--static", type=Path, help="built UI folder to serve (default: ui/dist)")
    ap.add_argument("--dev", action="store_true", help=f"allow the Vite dev server ({DEV_UI}) and expose /docs")
    args = ap.parse_args()

    token = os.environ.get(TOKEN_ENV) or secrets.token_urlsafe(24)
    origins = parse_origins(os.environ.get(ORIGIN_ENV)) + ([DEV_UI] if args.dev else [])
    app = build(args.db, args.static, token=token, origins=origins, docs=args.dev)
    if not os.environ.get(TOKEN_ENV):
        # The fragment (#...) is never sent to a server; the UI reads the token from it once.
        ui = DEV_UI if args.dev else f"http://127.0.0.1:{args.port}"
        print(f"Session token generated. Open the UI with:\n  {ui}/#token={token}\n", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="info")


if __name__ == "__main__":
    main()
