"""Where things are and which keys are set. Everything can be overridden with environment variables.

Keys live in `.env` at the repo root (see .env.example) or in the environment; the API only ever
reports whether they are set, never their values.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]


def load_env() -> None:
    load_dotenv(REPO_ROOT / ".env", override=False)


def data_dir() -> Path:
    d = Path(os.environ.get("FINIGAN_DATA_DIR") or REPO_ROOT / ".finigan_data")
    d.mkdir(parents=True, exist_ok=True)
    return d


def default_db_path() -> Path:
    return data_dir() / "finigan.sqlite3"


def default_static_dir() -> Path:
    return Path(os.environ.get("FINIGAN_GUI_STATIC") or REPO_ROOT / "ui" / "dist")


def anthropic_key() -> str | None:
    return os.environ.get("ANTHROPIC_API_KEY") or None


def ollama_host() -> str:
    return (os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434").rstrip("/")


def hub_claude_model() -> str | None:
    """The Claude model MyHub gave this module (HUB_CLAUDE_MODEL), when it started Finigan with one.
    It takes the place of the Claude model settings (advice, PDF reading, categorising); Ollama is unaffected."""
    m = (os.environ.get("HUB_CLAUDE_MODEL") or "").strip()
    return m if re.fullmatch(r"[A-Za-z0-9._:-]{1,100}", m) else None
