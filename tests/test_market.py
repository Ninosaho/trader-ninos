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
    assert s["source"] == "full" and s["error"] is None


def test_stock_info_synthetic():
    assert market.stock_info("synthetic")["name"] == "Syntetisk testdata"


class _BlockedTicker:
    """Som när Yahoo blockerar bolagsfakta men släpper igenom kursdata."""

    history_metadata = {"longName": "NVIDIA Corporation", "currency": "USD", "fullExchangeName": "NasdaqGS",
                        "regularMarketPrice": 180.0, "fiftyTwoWeekHigh": 210.0, "fiftyTwoWeekLow": 90.0}

    def __init__(self, ticker):
        pass

    @property
    def info(self):
        raise RuntimeError("Too Many Requests")

    def history(self, period):
        return None


def test_stock_info_falls_back_when_info_is_blocked(monkeypatch):
    quotes = [{"symbol": "NVDA", "sectorDisp": "Technology", "industryDisp": "Semiconductors"}]
    fake = types.SimpleNamespace(Ticker=_BlockedTicker,
                                 Search=lambda *a, **k: types.SimpleNamespace(quotes=quotes))
    monkeypatch.setitem(sys.modules, "yfinance", fake)
    s = market.stock_info("NVDA")
    assert s["source"] == "partial" and s["name"] == "NVIDIA Corporation"
    assert s["sector"] == "Technology" and s["high_52w"] == 210.0 and s["currency"] == "USD"
    assert s["pe"] is None and "Too Many Requests" in s["error"]


def test_stock_info_when_yahoo_is_down(monkeypatch):
    def down(*_a, **_k):
        raise ConnectionError("nere")

    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=down, Search=down))
    s = market.stock_info("NVDA")
    assert s["source"] == "none" and s["name"] == "NVDA" and s["error"]
