"""Aktiesök och bolagsfakta från Yahoo Finance.

Allt här är "bästa möjliga": om Yahoo inte svarar (eller blockerar servern) ska sidan
ändå fungera, så sökningen faller tillbaka på en inbyggd lista med vanliga aktier och
nyckeltal som saknas lämnas tomma i stället för att ge fel.
"""
from __future__ import annotations

import math

# Vanliga aktier, index och fonder som alltid går att söka fram, även utan Yahoo.
POPULAR: list[tuple[str, str, str]] = [
    # USA
    ("NVDA", "NVIDIA Corporation", "NASDAQ"),
    ("AAPL", "Apple Inc.", "NASDAQ"),
    ("MSFT", "Microsoft Corporation", "NASDAQ"),
    ("GOOGL", "Alphabet Inc. (Google)", "NASDAQ"),
    ("AMZN", "Amazon.com, Inc.", "NASDAQ"),
    ("META", "Meta Platforms, Inc.", "NASDAQ"),
    ("TSLA", "Tesla, Inc.", "NASDAQ"),
    ("AMD", "Advanced Micro Devices, Inc.", "NASDAQ"),
    ("INTC", "Intel Corporation", "NASDAQ"),
    ("NFLX", "Netflix, Inc.", "NASDAQ"),
    ("AVGO", "Broadcom Inc.", "NASDAQ"),
    ("TSM", "Taiwan Semiconductor Manufacturing", "NYSE"),
    ("JPM", "JPMorgan Chase & Co.", "NYSE"),
    ("V", "Visa Inc.", "NYSE"),
    ("KO", "The Coca-Cola Company", "NYSE"),
    ("BRK-B", "Berkshire Hathaway Inc.", "NYSE"),
    ("PLTR", "Palantir Technologies Inc.", "NASDAQ"),
    # Index och ETF:er
    ("SPY", "SPDR S&P 500 ETF", "NYSE Arca"),
    ("QQQ", "Invesco QQQ (Nasdaq 100)", "NASDAQ"),
    ("^GSPC", "S&P 500 (index)", "Index"),
    ("^IXIC", "Nasdaq Composite (index)", "Index"),
    ("^OMX", "OMX Stockholm 30 (index)", "Index"),
    ("GLD", "SPDR Gold Shares (guld)", "NYSE Arca"),
    # Stockholmsbörsen
    ("VOLV-B.ST", "Volvo B", "Stockholm"),
    ("ERIC-B.ST", "Ericsson B", "Stockholm"),
    ("INVE-B.ST", "Investor B", "Stockholm"),
    ("ATCO-A.ST", "Atlas Copco A", "Stockholm"),
    ("HM-B.ST", "H&M B", "Stockholm"),
    ("SEB-A.ST", "SEB A", "Stockholm"),
    ("SHB-A.ST", "Handelsbanken A", "Stockholm"),
    ("SWED-A.ST", "Swedbank A", "Stockholm"),
    ("ABB.ST", "ABB Ltd", "Stockholm"),
    ("AZN.ST", "AstraZeneca", "Stockholm"),
    ("SAND.ST", "Sandvik", "Stockholm"),
    ("EVO.ST", "Evolution", "Stockholm"),
    ("SAAB-B.ST", "Saab B", "Stockholm"),
    ("SPOT", "Spotify Technology S.A.", "NYSE"),
    ("TRAT-B.ST", "Traton (Scania)", "Stockholm"),
    # Krypto
    ("BTC-USD", "Bitcoin (USD)", "Krypto"),
    ("ETH-USD", "Ethereum (USD)", "Krypto"),
]

YAHOO_TYPES = {"EQUITY", "ETF", "INDEX", "CRYPTOCURRENCY", "MUTUALFUND"}


def _local_matches(q: str) -> list[dict]:
    ql = q.lower()
    hits = []
    for sym, name, exch in POPULAR:
        s, n = sym.lower(), name.lower()
        if s.startswith(ql) or ql in n or ql in s:
            score = 0 if s == ql else 1 if s.startswith(ql) or n.startswith(ql) else 2
            hits.append((score, {"symbol": sym, "name": name, "exchange": exch, "type": ""}))
    return [h for _, h in sorted(hits, key=lambda h: h[0])]


def _yahoo_search(q: str, limit: int) -> list[dict]:
    import yfinance as yf

    out = []
    for item in yf.Search(q, max_results=limit, news_count=0).quotes:
        if item.get("quoteType") not in YAHOO_TYPES or not item.get("symbol"):
            continue
        out.append({
            "symbol": item["symbol"],
            "name": item.get("longname") or item.get("shortname") or item["symbol"],
            "exchange": item.get("exchDisp") or item.get("exchange") or "",
            "type": item.get("typeDisp") or item.get("quoteType", "").title(),
        })
    return out


def search(q: str, limit: int = 8) -> list[dict]:
    """Sök på namn eller ticker. Inbyggda träffar först, sedan Yahoo."""
    q = q.strip()
    if not q:
        return []
    results = _local_matches(q)
    try:
        results += _yahoo_search(q, limit)
    except Exception:  # Yahoo kan vara nere eller blockera servern; den lokala listan räcker då
        pass
    seen, unique = set(), []
    for r in results:
        if r["symbol"].upper() not in seen:
            seen.add(r["symbol"].upper())
            unique.append(r)
    return unique[:limit]


def _num(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def stock_info(ticker: str) -> dict:
    """Bolagsfakta och nyckeltal. Fält som Yahoo inte har blir None."""
    if ticker.lower().startswith("synthetic"):
        return {"symbol": ticker, "name": "Syntetisk testdata", "exchange": "Simulerad", "currency": "",
                "summary": "Påhittade kurser som används för att kontrollera att plattformen fungerar."}
    import yfinance as yf

    info = yf.Ticker(ticker).info or {}
    price = _num(info.get("currentPrice") or info.get("regularMarketPrice"))
    div_rate = _num(info.get("dividendRate"))
    summary = info.get("longBusinessSummary") or ""
    return {
        "symbol": ticker.upper(),
        "name": info.get("longName") or info.get("shortName") or ticker.upper(),
        "exchange": info.get("fullExchangeName") or info.get("exchange") or "",
        "currency": info.get("currency") or "",
        "type": info.get("quoteType") or "",
        "sector": info.get("sector"),
        "industry": info.get("industry"),
        "country": info.get("country"),
        "website": info.get("website"),
        "employees": _num(info.get("fullTimeEmployees")),
        "price": price,
        "previous_close": _num(info.get("previousClose") or info.get("regularMarketPreviousClose")),
        "market_cap": _num(info.get("marketCap")),
        "pe": _num(info.get("trailingPE")),
        "forward_pe": _num(info.get("forwardPE")),
        "price_to_book": _num(info.get("priceToBook")),
        # Räknas själv: Yahoo har bytt format på dividendYield (andel/procent) över tid
        "dividend_yield": div_rate / price if div_rate and price else None,
        "beta": _num(info.get("beta")),
        "high_52w": _num(info.get("fiftyTwoWeekHigh")),
        "low_52w": _num(info.get("fiftyTwoWeekLow")),
        "profit_margin": _num(info.get("profitMargins")),
        "revenue_growth": _num(info.get("revenueGrowth")),
        "summary": summary[:600] + ("…" if len(summary) > 600 else ""),
    }
