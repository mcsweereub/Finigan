import base64
import json
import time

from finigan import pdf
from tests.conftest import AUTH

PDF = b"%PDF-1.4 fake"
OUT = {"rows": [{"date": "2026-11-03", "description": "CARD PAYMENT TESCO", "amount": -12.5, "balance": 987.5},
                {"date": "2026-11-05", "description": "SALARY  ACME", "amount": 2000, "balance": 2987.5}],
       "opening_balance": 1000, "closing_balance": 2987.5, "currency": "GBP", "account": "Example ****1234"}


class FakeRun:
    def __init__(self, out):
        self.out, self.args, self.cwd = out, None, None

    def __call__(self, args, **kw):
        import subprocess
        from pathlib import Path

        self.args, self.cwd = args, kw["cwd"]
        assert (Path(kw["cwd"]) / "statement.pdf").read_bytes() == PDF
        assert "ANTHROPIC_API_KEY" not in kw["env"]
        return subprocess.CompletedProcess(args, 0, json.dumps({"is_error": False, "result": "",
                                                                "structured_output": self.out}), "")


def test_read_pdf_tools_and_checks(monkeypatch, tmp_path):
    monkeypatch.setattr("finigan.llm.find_claude_cli", lambda: "claude")
    run = FakeRun(OUT)
    res = pdf.read_pdf(PDF, run=run)
    a = run.args
    assert a[a.index("--tools") + 1] == "Read" and "--safe-mode" in a and "--json-schema" in a
    assert res["warnings"] == [] and res["rows"] == 2
    assert res["csv"].splitlines()[2] == "2026-11-05,SALARY ACME,2000.00,2987.50"
    from pathlib import Path
    assert not Path(run.cwd).exists()  # the PDF copy is deleted afterwards
    bad = {**OUT, "closing_balance": 3000}
    assert "difference" in pdf.read_pdf(PDF, run=FakeRun(bad))["warnings"][0]


def test_pdf_api_to_import(store, account, monkeypatch):
    from fastapi.testclient import TestClient

    from finigan.api.app import create_app
    from tests.conftest import TOKEN, FakeProbe

    monkeypatch.setattr("finigan.llm.find_claude_cli", lambda: "claude")
    app = create_app(store, token=TOKEN, probe=FakeProbe(), claude_run=FakeRun(OUT))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        assert c.post("/api/pdf", headers=AUTH, json={"filename": "s.pdf", "data_b64": "!!!notb64"}).status_code == 422
        r = c.post("/api/pdf", headers=AUTH, json={"filename": "s.pdf", "data_b64": base64.b64encode(PDF).decode()})
        assert r.status_code == 200
        for _ in range(100):
            job = c.get("/api/pdf/job", headers=AUTH).json()["job"]
            if job["status"] != "running":
                break
            time.sleep(0.05)
        assert job["status"] == "done", job
        res = c.post("/api/import", headers=AUTH, json={"filename": "s.pdf.csv", "content": job["csv"], "account_id": account})
        assert res.status_code == 200 and res.json()["added"] == 2
