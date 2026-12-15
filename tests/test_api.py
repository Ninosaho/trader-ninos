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


def test_rejects_unsafe_sources_and_ids():
    # Sökvägar och konstiga tecken ska stoppas innan något läses från disk eller nätet
    for bad in ["../../etc/passwd", "a b c", "x" * 50]:
        assert client.post("/api/research", json={"source": bad}).status_code == 400
    assert client.get("/api/research/inte.giltig").status_code == 404


def test_public_mode_blocks_csv(monkeypatch):
    monkeypatch.setattr("trader_ninos.api.PUBLIC", True)
    assert client.post("/api/research", json={"source": "data/egen.csv"}).status_code == 400


def test_memory_is_capped(monkeypatch):
    from trader_ninos import api

    monkeypatch.setattr(api, "MAX_ITEMS", 3)
    store: dict = {}
    for i in range(10):
        api._remember(store, str(i), i)
    assert list(store) == ["7", "8", "9"]


def test_prices_endpoint():
    data = client.get("/api/prices/synthetic").json()
    assert len(data["dates"]) == len(data["close"]) > 1000
    assert data["dates"] == sorted(data["dates"])


def test_stock_and_search_endpoints(monkeypatch):
    from trader_ninos import market

    def fail(*_args, **_kwargs):
        raise ConnectionError

    monkeypatch.setattr(market, "_yahoo_search", fail)
    assert client.get("/api/stock/synthetic").json()["name"] == "Syntetisk testdata"
    assert "VOLV-B.ST" in [r["symbol"] for r in client.get("/api/search", params={"q": "volvo"}).json()]
    assert client.get("/api/search", params={"q": ""}).status_code == 422
    assert client.get("/api/stock/inte giltig").status_code == 400


def test_quotes_and_news_endpoints(monkeypatch):
    q = client.get("/api/quotes", params={"tickers": "synthetic,synthetic:trend"}).json()
    assert [x["symbol"] for x in q] == ["synthetic", "synthetic:trend"]
    assert q[0]["price"] > 0 and q[0]["change_day"] is not None and q[0]["change_1y"] is not None
    assert client.get("/api/quotes", params={"tickers": ","}).status_code == 400
    assert client.get("/api/quotes", params={"tickers": "../x"}).status_code == 400

    from trader_ninos import market

    monkeypatch.setattr(market, "news", lambda t, limit=10: ([
        {"title": f"Nyhet om {t}", "link": f"https://example.com/{t}", "publisher": "X",
         "time": "2026-12-15T10:00:00+00:00", "ticker": t}], None))
    n = client.get("/api/news", params={"tickers": "NVDA,AAPL"}).json()
    assert {i["ticker"] for i in n["items"]} == {"NVDA", "AAPL"} and n["errors"] == []
