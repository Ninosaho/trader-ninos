"""Aktiesök och bolagsfakta från Yahoo Finance.

Allt här är "bästa möjliga": om Yahoo inte svarar (eller blockerar servern) ska sidan
ändå fungera, så sökningen faller tillbaka på en inbyggd lista med vanliga aktier och
nyckeltal som saknas lämnas tomma i stället för att ge fel.
"""
from __future__ import annotations

import math

import pandas as pd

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


def _short_error(where: str, exc: Exception) -> str:
    return f"{where}: {type(exc).__name__}: {exc}"[:200]


def _fallback_info(yf, ticker: str, errors: list[str]) -> dict:
    """Reservväg när Yahoos bolagsfakta (quoteSummary) är blockerade.

    Kursdatans metadata och sökningen går via andra adresser hos Yahoo, som ofta
    fungerar även när bolagsfakta inte gör det. Då får vi åtminstone namn, börs,
    valuta, sektor, bransch och 52-veckorsspann.
    """
    meta, match = {}, {}
    try:
        t = yf.Ticker(ticker)
        t.history(period="5d")
        meta = t.history_metadata or {}
    except Exception as exc:
        errors.append(_short_error("kursmetadata", exc))
    try:
        quotes = yf.Search(ticker, max_results=5, news_count=0).quotes
        match = next((q for q in quotes if str(q.get("symbol", "")).upper() == ticker.upper()), {})
    except Exception as exc:
        errors.append(_short_error("sök", exc))
    return {
        "longName": meta.get("longName") or match.get("longname"),
        "shortName": meta.get("shortName") or match.get("shortname"),
        "fullExchangeName": meta.get("fullExchangeName") or match.get("exchDisp") or meta.get("exchangeName"),
        "currency": meta.get("currency"),
        "quoteType": meta.get("instrumentType") or match.get("quoteType"),
        "sector": match.get("sectorDisp") or match.get("sector"),
        "industry": match.get("industryDisp") or match.get("industry"),
        "regularMarketPrice": meta.get("regularMarketPrice"),
        "fiftyTwoWeekHigh": meta.get("fiftyTwoWeekHigh"),
        "fiftyTwoWeekLow": meta.get("fiftyTwoWeekLow"),
    }


def _row(df, *names):
    """Första raden som finns i en rapporttabell, utan tomma värden, nyaste först."""
    if df is None or getattr(df, "empty", True):
        return None
    for name in names:
        if name in df.index:
            r = pd.to_numeric(df.loc[name], errors="coerce").dropna()
            r = r[sorted(r.index, reverse=True)]
            if len(r):
                return r
    return None


def _computed_metrics(yf, ticker: str, price: float | None, errors: list[str]) -> dict:
    """Räkna fram nyckeltal ur kvartalsrapporter och utdelningar.

    Används när Yahoo inte lämnar ut färdiga nyckeltal. Rapporterna och utdelningarna
    ligger på andra adresser hos Yahoo än de färdiga nyckeltalen. Värden som ser orimliga
    ut (t.ex. när rapporterna är i en annan valuta än kursen) slängs hellre än visas.
    """
    out: dict = {}
    try:
        t = yf.Ticker(ticker)
    except Exception as exc:
        errors.append(_short_error("rapporter", exc))
        return out
    shares = ni_ttm = None
    try:
        q = t.quarterly_income_stmt
        eps = _row(q, "Diluted EPS", "Basic EPS")
        if eps is not None and len(eps) >= 4 and price:
            ttm = float(eps.iloc[:4].sum())
            if ttm > 0 and 1 <= price / ttm <= 1000:
                out["trailingPE"] = price / ttm
        rev = _row(q, "Total Revenue", "Operating Revenue")
        ni = _row(q, "Net Income Common Stockholders", "Net Income")
        if ni is not None and len(ni) >= 4:
            ni_ttm = float(ni.iloc[:4].sum())
        if rev is not None and ni_ttm is not None and len(rev) >= 4 and rev.iloc[:4].sum() > 0:
            margin = ni_ttm / float(rev.iloc[:4].sum())
            if -5 < margin < 1:
                out["profitMargins"] = margin
        if rev is not None and len(rev) >= 5 and rev.iloc[4] > 0:
            gap = (rev.index[0] - rev.index[4]).days  # samma kvartal ett år tidigare
            if 330 <= gap <= 400:
                out["revenueGrowth"] = float(rev.iloc[0] / rev.iloc[4] - 1)
        avg = _row(q, "Diluted Average Shares", "Basic Average Shares")
        if avg is not None:
            shares = float(avg.iloc[0])
        missing = []
        if eps is None or len(eps) < 4:
            missing.append("vinst per aktie")
        if avg is None:
            missing.append("antal aktier")
        if missing and q is not None and not q.empty:
            errors.append(f"kvartalsrapporter ({q.shape[1]} kvartal) saknar: {', '.join(missing)}")
    except Exception as exc:
        errors.append(_short_error("rapporter", exc))
    equity = None
    try:
        bs = t.quarterly_balance_sheet
        eq = _row(bs, "Stockholders Equity", "Common Stock Equity")
        equity = float(eq.iloc[0]) if eq is not None else None
        if shares is None:  # reserv 1: antal aktier enligt balansräkningen
            sh = _row(bs, "Ordinary Shares Number", "Share Issued")
            shares = float(sh.iloc[0]) if sh is not None else None
    except Exception as exc:
        errors.append(_short_error("balansräkning", exc))
    if shares is None:
        try:  # reserv 2: Yahoos tidsserie över utestående aktier
            sh = t.get_shares_full(start=(pd.Timestamp.now() - pd.Timedelta(days=550)).strftime("%Y-%m-%d"))
            if sh is not None and len(sh.dropna()):
                shares = float(sh.dropna().iloc[-1])
        except Exception as exc:
            errors.append(_short_error("antal aktier", exc))
    if shares and price:
        out["marketCap"] = price * shares
        if "trailingPE" not in out and ni_ttm and ni_ttm > 0:  # P/E = börsvärde / vinst senaste året
            pe = out["marketCap"] / ni_ttm
            if 1 <= pe <= 1000:
                out["trailingPE"] = pe
        if equity and equity > 0:
            pb = out["marketCap"] / equity
            if 0.05 <= pb <= 500:
                out["priceToBook"] = pb
    try:
        div = t.dividends
        if price and div is not None:
            if len(div):
                cutoff = div.index.max() - pd.Timedelta(days=365)
                recent = div[div.index > max(cutoff, pd.Timestamp.now(tz=div.index.tz) - pd.Timedelta(days=400))]
                out["computedYield"] = float(recent.sum()) / price
            else:
                out["computedYield"] = 0.0
    except Exception as exc:
        errors.append(_short_error("utdelningar", exc))
    return out


def beta(stock: pd.Series, bench: pd.Series, years: int = 5) -> float | None:
    """Beta på månadsavkastning de senaste fem åren, som de flesta börssajter räknar."""
    if stock is None or bench is None or not len(stock) or not len(bench):
        return None
    start = stock.index.max() - pd.DateOffset(years=years)
    m = pd.concat({"s": stock[stock.index >= start], "b": bench[bench.index >= start]}, axis=1).dropna()
    m = m.groupby([m.index.year, m.index.month]).last().pct_change().dropna()
    if len(m) < 24 or m["b"].var() == 0:
        return None
    return float(m["s"].cov(m["b"]) / m["b"].var())


def stock_info(ticker: str) -> dict:
    """Bolagsfakta och nyckeltal. Fält som Yahoo inte har blir None.

    "source" berättar hur det gick: "full" (färdiga nyckeltal från Yahoo), "computed"
    (nyckeltalen är uträknade här ur rapporter och utdelningar), "partial" (bara namn,
    sektor och liknande via reservvägen) eller "none" (Yahoo svarade inte alls).
    """
    if ticker.lower().startswith("synthetic"):
        return {"symbol": ticker, "name": "Syntetisk testdata", "exchange": "Simulerad", "currency": "",
                "source": "full", "error": None,
                "summary": "Påhittade kurser som används för att kontrollera att plattformen fungerar."}
    import yfinance as yf

    errors: list[str] = []
    try:
        info = yf.Ticker(ticker).info or {}
    except Exception as exc:
        info = {}
        errors.append(_short_error("bolagsfakta", exc))
    source = "full"
    if not (info.get("marketCap") or info.get("sector") or info.get("trailingPE") or info.get("quoteType") in
            ("ETF", "INDEX", "CRYPTOCURRENCY", "MUTUALFUND")):
        if info and not errors:
            errors.append("bolagsfakta: Yahoo svarade utan nyckeltal")
        info = {**_fallback_info(yf, ticker, errors), **{k: v for k, v in info.items() if v}}
        source = "partial" if info.get("longName") or info.get("shortName") or info.get("currency") else "none"
        if info.get("quoteType") in (None, "", "EQUITY", "ETF"):
            computed = _computed_metrics(yf, ticker, _num(info.get("regularMarketPrice")), errors)
            info.update(computed)
            if set(computed) - {"computedYield"}:
                source = "computed"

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
        "dividend_yield": div_rate / price if div_rate and price else _num(info.get("computedYield")),
        "beta": _num(info.get("beta")),
        "high_52w": _num(info.get("fiftyTwoWeekHigh")),
        "low_52w": _num(info.get("fiftyTwoWeekLow")),
        "profit_margin": _num(info.get("profitMargins")),
        "revenue_growth": _num(info.get("revenueGrowth")),
        "summary": summary[:600] + ("…" if len(summary) > 600 else ""),
        "source": source,
        "error": "; ".join(errors) or None,
    }


def _news_item(raw: dict, ticker: str) -> dict | None:
    """Gör om en nyhet från Yahoo till ett enkelt format. Klarar både gamla och nya svarsformatet."""
    c = raw.get("content") if isinstance(raw.get("content"), dict) else raw
    title = c.get("title")
    link = ((c.get("canonicalUrl") or {}).get("url") or (c.get("clickThroughUrl") or {}).get("url")
            or c.get("link") or "")
    if not title or not str(link).startswith(("http://", "https://")):
        return None
    when = c.get("pubDate") or c.get("displayTime")
    if not when and raw.get("providerPublishTime"):
        when = pd.Timestamp(int(raw["providerPublishTime"]), unit="s", tz="UTC").isoformat()
    try:
        when = pd.Timestamp(when).tz_convert("UTC").isoformat() if when else None
    except (TypeError, ValueError):
        try:
            when = pd.Timestamp(when).tz_localize("UTC").isoformat()
        except (TypeError, ValueError):
            when = None
    publisher = (c.get("provider") or {}).get("displayName") or c.get("publisher") or ""
    return {"title": str(title), "link": str(link), "publisher": str(publisher), "time": when, "ticker": ticker}


def news(ticker: str, limit: int = 10) -> tuple[list[dict], str | None]:
    """Senaste nyheterna om en aktie. Provar aktiens nyhetsflöde först och Yahoos sökning sedan."""
    import yfinance as yf

    errors, items = [], []
    for where, fetch in (("nyhetsflöde", lambda: yf.Ticker(ticker).news),
                         ("sök", lambda: yf.Search(ticker, max_results=1, news_count=limit).news)):
        try:
            items = [n for n in (_news_item(r, ticker) for r in (fetch() or [])) if n]
        except Exception as exc:
            errors.append(_short_error(where, exc))
        if items:
            break
    items.sort(key=lambda n: n["time"] or "", reverse=True)
    return items[:limit], "; ".join(errors) or None


# Valuta gissas på tickerns ändelse, så att portföljen slipper fråga Yahoo om varje aktie
_SUFFIX_CURRENCY = {".ST": "SEK", ".OL": "NOK", ".CO": "DKK", ".HE": "EUR", ".DE": "EUR", ".PA": "EUR",
                    ".AS": "EUR", ".MI": "EUR", ".MC": "EUR", ".L": "GBp", ".TO": "CAD", ".SW": "CHF",
                    ".T": "JPY", ".HK": "HKD"}


def guess_currency(ticker: str) -> str:
    t = ticker.upper()
    if t.startswith("^") or t.startswith("SYNTHETIC"):
        return ""
    if "-" in t and t.rsplit("-", 1)[1] in ("USD", "EUR", "SEK"):
        return t.rsplit("-", 1)[1]
    for suffix, cur in _SUFFIX_CURRENCY.items():
        if t.endswith(suffix):
            return cur
    return "USD"
