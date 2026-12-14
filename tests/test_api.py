import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from trader_ninos.api import app  # noqa: E402

client = TestClient(app)


def test_health_and_dashboard():
    assert client.get("/api/health").json()["status"] == "ok"
    assert "Trader Ninos" in client.get("/").text


def test_research_and_paper_flow(tmp_path, monkeypatch):
    monkeypatch.setattr("trader_ninos.api.REPORTS", tmp_path)
    rep = client.post("/api/research", json={"source": "synthetic", "n_permutations": 50}).json()
    assert rep["summary"]["n_variants"] == 73
    assert client.get(f"/api/research/{rep['id']}").status_code == 200

    acc = client.post("/api/paper", json={"source": "synthetic", "strategy": "trend_filter",
                                          "params": {"window": 200}}).json()
    st = client.post(f"/api/paper/{acc['id']}/step", json={"days": 100000}).json()
    assert st["done"]


def test_bad_input():
    assert client.post("/api/paper", json={"strategy": "finns_inte", "params": {}}).status_code == 400
    assert client.get("/api/paper/okand").status_code == 404
