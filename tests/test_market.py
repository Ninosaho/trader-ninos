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


def _reports_ticker():
    import pandas as pd

    q = pd.DataFrame(
        {"Diluted EPS": [1.0, 1.0, 1.0, 1.0, 0.5],
         "Total Revenue": [100.0, 90.0, 80.0, 70.0, 50.0],
         "Net Income": [50.0, 45.0, 40.0, 35.0, 20.0],
         "Diluted Average Shares": [1e9, 1e9, 1e9, 1e9, 1e9]},
        index=pd.to_datetime(["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31", "2025-09-30"]),
    ).T
    now = pd.Timestamp.now(tz="America/New_York")
    divs = pd.Series([0.01, 0.01, 0.02], index=[now - pd.Timedelta(days=d) for d in (500, 200, 20)])

    class T(_BlockedTicker):
        quarterly_income_stmt = q
        quarterly_balance_sheet = pd.DataFrame({"Stockholders Equity": [1e10]},
                                               index=pd.to_datetime(["2026-09-30"])).T
        dividends = divs
        history_metadata = {**_BlockedTicker.history_metadata, "instrumentType": "EQUITY", "regularMarketPrice": 120.0}

    return T


def test_metrics_computed_from_reports(monkeypatch):
    fake = types.SimpleNamespace(Ticker=_reports_ticker(), Search=lambda *a, **k: types.SimpleNamespace(quotes=[]))
    monkeypatch.setitem(sys.modules, "yfinance", fake)
    s = market.stock_info("NVDA")
    assert s["source"] == "computed"
    assert abs(s["pe"] - 30) < 1e-9  # 120 / (4 × 1,0)
    assert abs(s["market_cap"] - 120e9) < 1  # 120 × 1 miljard aktier
    assert abs(s["price_to_book"] - 12) < 1e-9
    assert abs(s["profit_margin"] - 170 / 340) < 1e-9
    assert abs(s["revenue_growth"] - 1.0) < 1e-9  # 100 mot 50 samma kvartal året innan
    assert abs(s["dividend_yield"] - 0.03 / 120) < 1e-12  # bara utdelningarna senaste året


def test_beta():
    import numpy as np
    import pandas as pd

    idx = pd.bdate_range("2019-01-01", "2026-12-01")
    rng = np.random.default_rng(1)
    rb = rng.normal(0, 0.01, len(idx))
    bench = pd.Series(100 * np.cumprod(1 + rb), index=idx)
    monthly = bench.groupby([idx.year, idx.month]).transform("last")
    stock = bench * 0 + 50 * (monthly / monthly.iloc[0]) ** 1.5  # rör sig ungefär 1,5 gånger så mycket
    b = market.beta(stock, bench)
    assert 1.3 < b < 1.7
    assert market.beta(stock.iloc[:100], bench.iloc[:100]) is None  # för kort historik


def test_market_cap_and_pe_without_eps_rows(monkeypatch):
    """Som på Render: rapporterna saknar vinst per aktie och antal aktier."""
    import pandas as pd

    base = _reports_ticker()

    class T(base):
        quarterly_income_stmt = base.quarterly_income_stmt.drop(["Diluted EPS", "Diluted Average Shares"]) * 1e9
        quarterly_balance_sheet = pd.DataFrame({"Stockholders Equity": [1e10], "Ordinary Shares Number": [2e9]},
                                               index=pd.to_datetime(["2026-09-30"])).T

    fake = types.SimpleNamespace(Ticker=T, Search=lambda *a, **k: types.SimpleNamespace(quotes=[]))
    monkeypatch.setitem(sys.modules, "yfinance", fake)
    s = market.stock_info("NVDA")
    assert abs(s["market_cap"] - 240e9) < 1  # 120 × 2 miljarder aktier från balansräkningen
    assert abs(s["pe"] - 240e9 / 170e9) < 1e-9  # börsvärde / vinst senaste fyra kvartalen
    assert abs(s["price_to_book"] - 24) < 1e-9
    assert "saknar: vinst per aktie, antal aktier" in s["error"]


def test_news_handles_both_yahoo_formats(monkeypatch):
    new_style = {"content": {"title": "Nvidia släpper nytt chip", "pubDate": "2026-12-15T14:00:00Z",
                             "provider": {"displayName": "Reuters"},
                             "canonicalUrl": {"url": "https://example.com/a"}}}
    old_style = {"title": "Äldre nyhet", "link": "https://example.com/b", "publisher": "Barron's",
                 "providerPublishTime": 1765800000}
    broken = {"content": {"title": "Saknar länk"}}
    unsafe = {"title": "Farlig länk", "link": "javascript:alert(1)"}
    fake = types.SimpleNamespace(Ticker=lambda t: types.SimpleNamespace(news=[old_style, new_style, broken, unsafe]))
    monkeypatch.setitem(sys.modules, "yfinance", fake)
    items, err = market.news("NVDA")
    assert [n["title"] for n in items] == ["Nvidia släpper nytt chip", "Äldre nyhet"]  # nyast först
    assert items[0]["publisher"] == "Reuters" and items[0]["ticker"] == "NVDA" and err is None


def test_news_falls_back_to_search(monkeypatch):
    def blocked(_t):
        raise RuntimeError("blockerad")

    hit = {"title": "Från sök", "link": "https://example.com/c", "providerPublishTime": 1765800000}
    fake = types.SimpleNamespace(Ticker=blocked, Search=lambda *a, **k: types.SimpleNamespace(news=[hit]))
    monkeypatch.setitem(sys.modules, "yfinance", fake)
    items, err = market.news("VOLV-B.ST")
    assert items[0]["title"] == "Från sök" and "blockerad" in err


def test_guess_currency():
    assert market.guess_currency("VOLV-B.ST") == "SEK"
    assert market.guess_currency("BTC-USD") == "USD"
    assert market.guess_currency("NVDA") == "USD"
    assert market.guess_currency("^OMX") == ""
