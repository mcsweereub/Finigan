"""Language models, for two jobs:

- categorising merchants the rules couldn't place (Ollama locally by default, or the Claude API);
- advice on your finances (Claude Code CLI on your Claude subscription by default, or the Claude
  API, or Ollama, or a prompt you copy into claude.ai yourself).

What a model sees when categorising: merchant names, one example description each, whether the
money went out or came in, and a rough typical amount. Never account names or numbers, balances
or dates.
"""

from __future__ import annotations

import glob
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from . import settings
from .categories import UNCATEGORISED
from .store import Store, now


class LLMError(RuntimeError):
    """A model call failed (message is safe to show: no keys, no prompt contents)."""


# -- Ollama -------------------------------------------------------------------------------------
class OllamaProbe:
    """Ollama's /api/tags can take seconds on a laptop: cache the answer for a minute."""

    def __init__(self, host: str | None = None, ttl: float = 60):
        self.host = host or settings.ollama_host()
        self.ttl = ttl
        self._at = 0.0
        self._models: list[str] = []
        self._up = False
        self._lock = threading.Lock()

    def status(self, refresh: bool = False) -> dict[str, Any]:
        with self._lock:
            if refresh or time.monotonic() - self._at > self.ttl:
                try:
                    r = httpx.get(f"{self.host}/api/tags", timeout=20)
                    r.raise_for_status()
                    self._models = sorted(m["name"] for m in r.json().get("models", []))
                    self._up = True
                except (httpx.HTTPError, ValueError, KeyError):
                    self._models, self._up = [], False
                self._at = time.monotonic()
            return {"running": self._up, "models": list(self._models), "host": self.host}


def ollama_chat(model: str, system: str, user: str, *, schema: dict | None = None, timeout: float = 600,
                http: httpx.Client | None = None) -> str:
    body: dict[str, Any] = {
        "model": model,
        "stream": False,
        "think": False,  # qwen3-style models: no long reasoning trace, just the answer
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "options": {"temperature": 0.1, "num_ctx": 8192},
    }
    if schema:
        body["format"] = schema
    client = http or httpx.Client(timeout=httpx.Timeout(timeout, connect=5))
    try:
        r = client.post(f"{settings.ollama_host()}/api/chat", json=body)
    except httpx.ConnectError as e:
        raise LLMError(f"Couldn't reach Ollama at {settings.ollama_host()}: start the Ollama app.") from e
    except httpx.TimeoutException as e:
        raise LLMError(f"Ollama ({model}) didn't answer within {timeout / 60:.0f} minutes.") from e
    if r.status_code == 404:
        raise LLMError(f"Ollama model '{model}' isn't installed: run  ollama pull {model}")
    if r.status_code >= 400 and "think" in r.text.lower():
        body.pop("think", None)  # models without a thinking switch reject the option
        r = client.post(f"{settings.ollama_host()}/api/chat", json=body)
    if r.status_code >= 400:
        raise LLMError(f"Ollama request failed ({r.status_code}).")
    return r.json().get("message", {}).get("content", "")


# -- Claude API ---------------------------------------------------------------------------------
def anthropic_message(model: str, system: str, user: str, *, max_tokens: int = 4000, client: Any = None) -> str:
    if not settings.anthropic_key() and client is None:
        raise LLMError("ANTHROPIC_API_KEY isn't set (add it to .env).")
    import anthropic

    client = client or anthropic.Anthropic()
    try:
        msg = client.messages.create(
            model=model, max_tokens=max_tokens, system=system, messages=[{"role": "user", "content": user}]
        )
    except anthropic.AuthenticationError as e:
        raise LLMError("The Anthropic API key was rejected.") from e
    except anthropic.APIConnectionError as e:
        raise LLMError("Couldn't reach the Anthropic API.") from e
    except anthropic.APIStatusError as e:
        raise LLMError(f"Anthropic API error ({e.status_code}).") from e
    return "".join(getattr(b, "text", "") for b in msg.content)


# -- Claude Code CLI (your Claude subscription, no API key) -------------------------------------
def find_claude_cli() -> str | None:
    """CLAUDE_CLI, then `claude` on PATH, then the binary inside the newest VS Code extension."""
    env = os.environ.get("CLAUDE_CLI")
    if env and Path(env).is_file():
        return env
    on_path = shutil.which("claude")
    if on_path:
        return on_path
    home = Path.home()
    exe = "claude.exe" if sys.platform == "win32" else "claude"
    found: list[str] = []
    for ext_dir in (".vscode", ".vscode-insiders", ".cursor"):
        found += glob.glob(str(home / ext_dir / "extensions" / "anthropic.claude-code-*" / "resources" / "native-binary" / exe))

    def version(p: str) -> tuple[int, ...]:
        m = re.search(r"claude-code-(\d+)\.(\d+)\.(\d+)", p)
        return tuple(int(x) for x in m.groups()) if m else (0,)

    return max(found, key=version) if found else None


def claude_cli_message(system: str, user: str, *, model: str = "sonnet", timeout: float = 300,
                       cli: str | None = None, run=subprocess.run) -> str:
    """One answer from Claude Code in print mode, with every tool switched off: it can only read
    the prompt and reply. ANTHROPIC_API_KEY is removed from its environment so it uses your
    Claude login (subscription), not the API."""
    return str(_claude_cli(system, user, model=model, timeout=timeout, cli=cli, run=run).get("result") or "")


def claude_cli_json(system: str, user: str, schema: dict[str, Any], *, folder: Path, model: str = "sonnet",
                    timeout: float = 900, cli: str | None = None, run=subprocess.run) -> Any:
    """Like claude_cli_message, but Claude Code may use the Read tool on files in `folder` (its
    working directory; --safe-mode keeps file tools inside it) and must answer in `schema`."""
    data = _claude_cli(system, user, model=model, timeout=timeout, cli=cli, run=run, tools="Read", folder=folder,
                       schema=schema)
    out = data.get("structured_output")
    if out is None:
        try:
            out = json.loads(str(data.get("result") or ""))
        except json.JSONDecodeError as e:
            raise LLMError("Claude Code didn't return the expected JSON.") from e
    return out


def _claude_cli(system: str, user: str, *, model: str, timeout: float, cli: str | None, run,
                tools: str = "", folder: Path | None = None, schema: dict[str, Any] | None = None) -> dict[str, Any]:
    cli = cli or find_claude_cli()
    if not cli:
        raise LLMError("Claude Code isn't installed (or set CLAUDE_CLI to the path of claude / claude.exe).")
    if folder is None:
        folder = settings.data_dir() / "claude-sandbox"  # empty folder: no project files or CLAUDE.md to pick up
        folder.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    args = [cli, "-p", "--output-format", "json", "--tools", tools, "--strict-mcp-config", "--no-session-persistence",
            "--model", model, "--system-prompt", system]
    if tools:
        # only the named tools, approved without prompting; nothing else is even offered
        args += ["--allowedTools", tools, "--permission-mode", "dontAsk", "--safe-mode"]
    if schema is not None:
        args += ["--json-schema", json.dumps(schema)]
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0  # type: ignore[attr-defined]
    try:
        proc = run(args, input=user, capture_output=True, text=True, encoding="utf-8", timeout=timeout,
                   cwd=str(folder), env=env, creationflags=flags)
    except subprocess.TimeoutExpired as e:
        raise LLMError(f"Claude Code didn't answer within {timeout / 60:.0f} minutes.") from e
    except OSError as e:
        raise LLMError(f"Couldn't start Claude Code ({e.__class__.__name__}).") from e
    out = (proc.stdout or "").strip()
    try:
        data = json.loads(out.splitlines()[-1] if out else "{}")
    except json.JSONDecodeError:
        data = {}
    report_hub_usage(data, model, "pdf" if tools else "advice")
    if proc.returncode != 0 or data.get("is_error"):
        detail = str(data.get("result") or (proc.stderr or "").strip()[:300] or f"exit code {proc.returncode}")
        if re.search(r"log(?:ged)? ?in|auth|sign(?:ed)? ?in", detail, re.I):
            detail += " Open Claude Code once and sign in with your Claude account."
        raise LLMError(f"Claude Code failed: {detail}")
    return data


def report_hub_usage(data: Any, model: str, feature: str) -> None:
    """Note one Claude Code call in the file MyHub names in HUB_USAGE_FILE, for its usage meter.
    Token counts and cost only: never the prompt, the answer or any of your data."""
    path = os.environ.get("HUB_USAGE_FILE")
    if not path or not isinstance(data, dict) or not isinstance(data.get("usage"), dict):
        return
    u = data["usage"]

    def n(key: str) -> int:
        try:
            return max(0, int(u.get(key) or 0))
        except (TypeError, ValueError):
            return 0

    cost = data.get("total_cost_usd")
    line = {"at": datetime.now(UTC).isoformat(), "model": model, "feature": feature,
            "input_tokens": n("input_tokens"), "output_tokens": n("output_tokens"),
            "cache_read_tokens": n("cache_read_input_tokens"), "cache_write_tokens": n("cache_creation_input_tokens"),
            "cost_usd": cost if isinstance(cost, (int, float)) else None}
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(line) + "\n")
    except OSError:
        pass


# -- categorising -------------------------------------------------------------------------------
CAT_SYSTEM = (
    "You categorise UK and New Zealand bank transactions for a personal budgeting app. For each merchant pick the "
    "single best category from the list, using its exact name. Use 'Uncategorised' when you can't "
    "tell (a person's name, a vague reference). Give a confidence from 0 to 1. Reply with JSON only."
)


def _schema(names: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "results": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "i": {"type": "integer"},
                        "category": {"type": "string", "enum": names},
                        "confidence": {"type": "number"},
                    },
                    "required": ["i", "category", "confidence"],
                },
            }
        },
        "required": ["results"],
    }


def _parse_json(text: str) -> dict[str, Any]:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise LLMError("The model didn't reply with JSON.")
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError as e:
        raise LLMError("The model's JSON couldn't be read.") from e


@dataclass
class CategoriseResult:
    merchants: int = 0
    categorised: int = 0
    transactions: int = 0
    model: str = ""
    errors: list[str] | None = None


def pending_merchants(store: Store) -> list[dict[str, Any]]:
    """Merchants whose transactions are uncategorised and not already decided by memory."""
    return store.q(
        "SELECT merchant_key, MIN(merchant) AS merchant, MIN(description) AS example, COUNT(*) AS n, "
        "SUM(CASE WHEN amount_p < 0 THEN 1 ELSE 0 END) AS outs, CAST(AVG(ABS(amount_p)) AS INTEGER) AS avg_p "
        "FROM transactions WHERE cat_source = 'none' AND excluded = 0 "
        "AND merchant_key NOT IN (SELECT merchant_key FROM merchant_memory) "
        "GROUP BY merchant_key ORDER BY n DESC LIMIT 400"
    )


def categorise_with_llm(store: Store, *, progress=None, chat=None, batch: int = 25) -> CategoriseResult:
    """Ask the configured model about each uncategorised merchant, store the answers in merchant
    memory (source 'llm', with confidence) and apply them. `chat(system, user, schema) -> str`
    can be injected for tests."""
    s = store.settings()
    backend = s["llm_backend"]
    if backend == "off" and chat is None:
        return CategoriseResult(errors=["LLM categorising is off (Settings)."])
    cats = [c for c in store.categories()]
    names = [c["name"] for c in cats]
    by_name = {c["name"].lower(): c for c in cats}
    model = s["ollama_model"] if backend == "ollama" else (settings.hub_claude_model() or s["anthropic_model"])
    if chat is None:
        if backend == "ollama":
            chat = lambda sys_, user, schema: ollama_chat(model, sys_, user, schema=schema)  # noqa: E731
        else:
            chat = lambda sys_, user, schema: anthropic_message(model, sys_, user, max_tokens=4000)  # noqa: E731
    todo = pending_merchants(store)
    res = CategoriseResult(merchants=len(todo), model=f"{backend}/{model}", errors=[])
    home = store.settings()["home_currency"]
    cat_list = "\n".join(f"- {c['name']}: {c['description']}" for c in cats if c["kind"] != "transfer")
    for start in range(0, len(todo), batch):
        chunk = todo[start:start + batch]
        lines = []
        for i, m in enumerate(chunk, 1):
            direction = "money out" if m["outs"] * 2 >= m["n"] else "money in"
            lines.append(f'{i}. "{m["merchant"]}" (e.g. "{m["example"][:80]}"; {direction}; typically {home} {m["avg_p"] / 100:.0f})')
        user = (f"Categories:\n{cat_list}\n\nMerchants:\n" + "\n".join(lines)
                + '\n\nReply as {"results": [{"i": 1, "category": "...", "confidence": 0.9}, ...]}')
        try:
            data = _parse_json(chat(CAT_SYSTEM, user, _schema(names)))
        except LLMError as e:
            res.errors.append(str(e))  # type: ignore[union-attr]
            break
        stamp = now()
        with store.lock:
            for item in data.get("results", []):
                try:
                    m = chunk[int(item["i"]) - 1]
                except (KeyError, ValueError, IndexError, TypeError):
                    continue
                c = by_name.get(str(item.get("category", "")).lower())
                if not c or c["name"] == UNCATEGORISED:
                    continue
                conf = max(0.0, min(1.0, float(item.get("confidence") or 0.5)))
                store.db.execute(
                    "INSERT INTO merchant_memory(merchant_key, category_id, source, confidence, model, updated_at) "
                    "VALUES (?, ?, 'llm', ?, ?, ?) ON CONFLICT(merchant_key) DO NOTHING",
                    (m["merchant_key"], c["id"], conf, res.model, stamp),
                )
                cur = store.db.execute(
                    "UPDATE transactions SET category_id = ?, cat_source = 'llm', confidence = ? "
                    "WHERE merchant_key = ? AND cat_source = 'none' AND (? != 'income' OR amount_p > 0)",
                    (c["id"], conf, m["merchant_key"], c["kind"]),
                )
                res.categorised += 1
                res.transactions += cur.rowcount
            store.db.commit()
        if progress:
            progress(min(len(todo), start + batch), len(todo))
    return res


class LLMJobs:
    """One categorising run at a time, in a background thread (Ollama on a CPU takes minutes)."""

    def __init__(self, store: Store):
        self.store = store
        self.state: dict[str, Any] = {"status": "idle"}
        self._lock = threading.Lock()

    def start(self) -> dict[str, Any]:
        with self._lock:
            if self.state.get("status") == "running":
                return self.state
            self.state = {"status": "running", "done": 0, "total": len(pending_merchants(self.store)), "started_at": now()}
        threading.Thread(target=self._run, daemon=True).start()
        return self.state

    def _run(self) -> None:
        def progress(done: int, total: int) -> None:
            self.state.update(done=done, total=total)

        try:
            r = categorise_with_llm(self.store, progress=progress)
            self.state = {"status": "done", "finished_at": now(), "merchants": r.merchants, "categorised": r.categorised,
                          "transactions": r.transactions, "model": r.model, "errors": r.errors or []}
        except Exception as e:  # noqa: BLE001 - surfaced to the UI as a failed run
            self.state = {"status": "failed", "finished_at": now(), "errors": [f"{e.__class__.__name__}: {e}"[:300]]}
