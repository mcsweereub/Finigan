import json

from finigan import llm


def test_report_hub_usage_writes_counts_only(tmp_path, monkeypatch):
    out = tmp_path / "u.jsonl"
    monkeypatch.setenv("HUB_USAGE_FILE", str(out))
    data = {"result": "secret answer", "total_cost_usd": 0.012,
            "usage": {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 7}}
    llm.report_hub_usage(data, "claude-sonnet-5-5", "advice")
    line = json.loads(out.read_text().strip())
    assert line["input_tokens"] == 10 and line["cache_read_tokens"] == 100 and line["cost_usd"] == 0.012
    assert "secret" not in out.read_text()


def test_report_hub_usage_needs_the_env_var(tmp_path, monkeypatch):
    monkeypatch.delenv("HUB_USAGE_FILE", raising=False)
    llm.report_hub_usage({"usage": {"input_tokens": 1}}, "m", "advice")  # no file, no error
