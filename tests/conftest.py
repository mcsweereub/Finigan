from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient

from finigan.api.app import create_app
from finigan.store import Store

TOKEN = "test-token-0123456789"  # the hub contract requires at least 16 characters
AUTH = {"X-Hub-Token": TOKEN}
DEMO_END = date(2026, 11, 30)


class FakeProbe:
    def status(self, refresh: bool = False):
        return {"running": False, "models": [], "host": "http://127.0.0.1:11434"}


RATES = {("NZD", "GBP"): 0.5, ("GBP", "NZD"): 2.0, ("EUR", "GBP"): 0.85, ("GBP", "EUR"): 1 / 0.85,
         ("NZD", "EUR"): 0.5 / 0.85}


def fake_rates(base, quote, start, end):
    """Stands in for Frankfurter: a fixed rate on every working day."""
    from datetime import timedelta

    out, d = {}, start
    while d <= end:
        if d.weekday() < 5:
            out[d.isoformat()] = RATES[(base, quote)]
        d += timedelta(days=1)
    return out


@pytest.fixture(autouse=True)
def _data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("FINIGAN_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr("finigan.fx.frankfurter", fake_rates)  # never fetch real exchange rates


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "t.sqlite3")
    yield s
    s.close()


@pytest.fixture
def account(store):
    from finigan.store import now

    return store.x("INSERT INTO accounts(name, kind, created_at) VALUES ('Current', 'current', ?)", (now(),))


@pytest.fixture
def demo_store(store):
    from finigan import demo

    store.save_settings({"llm_backend": "off"})
    demo.load(store, end=DEMO_END)
    return store


@pytest.fixture
def client(store):
    store.save_settings({"llm_backend": "off"})
    app = create_app(store, token=TOKEN, probe=FakeProbe())
    with TestClient(app, base_url="http://127.0.0.1") as c:
        yield c
