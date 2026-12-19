from __future__ import annotations

import json
import subprocess

from finigan import advice, llm, settings
from finigan.ingest import import_statement


def test_llm_categorising_stores_memory_and_applies(store, account):
    import_statement(store, account, "a.csv",
                     "Date,Description,Amount\n01/11/2026,ZEBRA YOGA STUDIO,-15\n08/11/2026,ZEBRA YOGA STUDIO,-15\n"
                     "02/11/2026,QQQ,-5\n")
    seen = {}

    def chat(system, user, schema):
        seen["user"] = user
        return json.dumps({"results": [{"i": 1, "category": "Fitness & hobbies", "confidence": 0.9},
                                       {"i": 2, "category": "Not a category", "confidence": 0.9}]})

    r = llm.categorise_with_llm(store, chat=chat)
    assert r.categorised == 1 and r.transactions == 2
    assert "Current" not in seen["user"]  # no account names sent
    mem = store.one("SELECT * FROM merchant_memory")
    assert mem["source"] == "llm" and mem["confidence"] == 0.9
    assert store.one("SELECT COUNT(*) AS n FROM transactions WHERE cat_source = 'none'")["n"] == 1


def test_claude_cli_runs_without_tools_or_api_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-leak")
    calls = {}

    def fake_run(args, **kw):
        calls["args"], calls["kw"] = args, kw
        return subprocess.CompletedProcess(args, 0, stdout=json.dumps({"result": "Spend less on takeaways.", "is_error": False}), stderr="")

    out = llm.claude_cli_message("sys", "my summary", cli="claude", run=fake_run)
    assert out == "Spend less on takeaways."
    a = calls["args"]
    assert a[a.index("--tools") + 1] == "" and "--strict-mcp-config" in a and "-p" in a
    assert "ANTHROPIC_API_KEY" not in calls["kw"]["env"]
    assert calls["kw"]["input"] == "my summary"


def test_claude_cli_error_is_reported():
    def fake_run(args, **kw):
        return subprocess.CompletedProcess(args, 1, stdout=json.dumps({"result": "Not logged in", "is_error": True}), stderr="")

    try:
        llm.claude_cli_message("s", "u", cli="claude", run=fake_run)
    except llm.LLMError as e:
        assert "sign in" in str(e)
    else:
        raise AssertionError("expected LLMError")


def test_advice_summary_has_no_account_details(demo_store):
    text = advice.summary(demo_store, include_merchants=False)
    assert "Demo current account" not in text and "Netflix" not in text
    assert "Typical month" in text and "Goals" in text
    assert "Netflix" in advice.summary(demo_store, include_merchants=True)


def test_hub_claude_model_overrides_claude_settings(demo_store, monkeypatch):
    seen = {}
    monkeypatch.setattr(llm, "claude_cli_message", lambda system, prompt, model: seen.setdefault("model", model) and "ok")
    monkeypatch.setenv("HUB_CLAUDE_MODEL", "claude-haiku-5-5")
    r = advice.ask(demo_store, "How am I doing?", backend="claude_cli", model="sonnet")
    assert seen["model"] == "claude-haiku-5-5" and r["model"] == "claude-haiku-5-5"
    monkeypatch.setenv("HUB_CLAUDE_MODEL", "bad model; rm -rf")  # not a model id: ignored
    assert settings.hub_claude_model() is None


def test_copy_backend_returns_prompt(demo_store):
    r = advice.ask(demo_store, "Can I afford Japan?", backend="copy")
    assert r["answer"] is None and "Can I afford Japan?" in r["prompt"]
