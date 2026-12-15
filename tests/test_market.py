import sys
import types

from trader_ninos import market


def _no_yahoo(monkeypatch):
    def fail(*_args, **_kwargs):
        raise ConnectionError("Yahoo svarar inte")

    monkeypatch.setattr(market, "_yahoo_search", fail)


def test_search_works_without_yahoo(monkeypatch):
    _no_yahoo(monkeypatch)
    assert market.search("nvda")[0]["symbol"] == "NVDA"
    assert market.search("Nvidia")[0]["symbol"] == "NVDA"
    assert "VOLV-B.ST" in [r["symbol"] for r in market.search("volvo")]
    assert market.search("   ") == []


def test_search_merges_and_dedupes(monkeypatch):
    monkeypatch.setattr(market, "_yahoo_search", lambda q, limit: [
        {"symbol": "NVDA", "name": "NVIDIA", "exchange": "NASDAQ", "type": "Equity"},
        {"symbol": "NVD.F", "name": "NVIDIA (Frankfurt)", "exchange": "FRA", "type": "Equity"},
    ])
    symbols = [r["symbol"] for r in market.search("nvidia")]
    assert symbols.count("NVDA") == 1 and "NVD.F" in symbols


def test_stock_info_from_yahoo(monkeypatch):
    info = {"longName": "Testbolaget AB", "currentPrice": 200.0, "dividendRate": 5.0,
            "trailingPE": 18.5, "marketCap": 1e9, "beta": float("nan"), "currency": "SEK"}
    fake = types.SimpleNamespace(Ticker=lambda t: types.SimpleNamespace(info=info))
    monkeypatch.setitem(sys.modules, "yfinance", fake)
    s = market.stock_info("test.st")
    assert s["name"] == "Testbolaget AB" and s["symbol"] == "TEST.ST"
    assert s["dividend_yield"] == 0.025  # 5 / 200, räknat själv
    assert s["pe"] == 18.5 and s["beta"] is None  # NaN blir tomt
    assert s["forward_pe"] is None  # saknas hos Yahoo


def test_stock_info_synthetic():
    assert market.stock_info("synthetic")["name"] == "Syntetisk testdata"
