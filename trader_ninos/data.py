"""Prisdata: läs CSV, hämta från Yahoo Finance eller generera syntetisk testdata.

Alla funktioner returnerar en pd.Series med justerad stängningskurs
(utdelningar och splittar inräknade) indexerad på handelsdag.
"""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pandas as pd

DATA_DIR = Path(os.environ.get("TT_DATA_DIR", "data"))


def load_csv(path: str | Path) -> pd.Series:
    """Läs en CSV med kolumnerna Date och Close (eller Adj Close)."""
    df = pd.read_csv(path)
    cols = {c.lower().strip().replace(" ", "_"): c for c in df.columns}
    if "date" not in cols:
        raise ValueError("CSV-filen saknar kolumnen 'Date'")
    close_col = cols.get("adj_close") or cols.get("close")
    if close_col is None:
        raise ValueError("CSV-filen saknar kolumnen 'Close' eller 'Adj Close'")
    s = pd.Series(
        pd.to_numeric(df[close_col], errors="coerce").to_numpy(),
        index=pd.to_datetime(df[cols["date"]]),
        name="close",
    )
    s = s.dropna().sort_index()
    s = s[~s.index.duplicated(keep="last")]
    s = s[s > 0]
    if len(s) < 500:
        raise ValueError(f"För lite data ({len(s)} dagar) – minst 500 handelsdagar krävs")
    return s


def download_yahoo(ticker: str, start: str = "1995-01-01", end: str | None = None,
                   use_cache: bool = True) -> pd.Series:
    """Hämta justerade dagskurser från Yahoo Finance och spara en lokal kopia."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    cache = DATA_DIR / f"{ticker.upper()}_{start}_{end or 'latest'}.csv"
    if use_cache and cache.exists():
        return load_csv(cache)
    try:
        import yfinance as yf
    except ImportError as exc:  # pragma: no cover - beror på miljön
        raise RuntimeError("Installera yfinance: pip install yfinance") from exc

    df = yf.download(ticker, start=start, end=end, auto_adjust=True, progress=False)
    if df is None or df.empty:
        raise RuntimeError(f"Ingen data hittades för {ticker}")
    close = df["Close"]
    if isinstance(close, pd.DataFrame):  # nyare yfinance ger MultiIndex-kolumner
        close = close.iloc[:, 0]
    out = pd.DataFrame({"Date": close.index, "Close": close.to_numpy()})
    out.to_csv(cache, index=False)
    return load_csv(cache)


def synthetic_prices(years: float = 30, seed: int = 42, annual_drift: float = 0.07,
                     annual_vol: float = 0.18, trend_strength: float = 0.0,
                     start_price: float = 100.0, end: str = "2025-12-31") -> pd.Series:
    """Syntetisk aktiekurs med volatilitetskluster (GARCH(1,1)).

    trend_strength = 0 ger en kurs utan förutsägbart mönster: ingen strategi
    ska då klara testerna. trend_strength > 0 lägger in en dold, långsam
    trend som trendföljande strategier faktiskt kan tjäna pengar på. Den
    används i testerna för att visa att plattformen kan hitta en verklig fördel.
    """
    n = int(years * 252)
    rng = np.random.default_rng(seed)
    z = rng.standard_normal(n)
    u = rng.standard_normal(n)

    target_var = annual_vol ** 2 / 252
    alpha, beta = 0.08, 0.90
    omega = target_var * (1 - alpha - beta)
    mu = annual_drift / 252 - target_var / 2

    phi = 0.995  # hur länge den dolda trenden består
    sigma_d = trend_strength * np.sqrt(target_var) * np.sqrt(1 - phi ** 2)

    r = np.empty(n)
    var, eps_prev, drift = target_var, 0.0, 0.0
    for t in range(n):
        var = omega + alpha * eps_prev ** 2 + beta * var
        eps = np.sqrt(var) * z[t]
        drift = phi * drift + sigma_d * u[t]
        r[t] = mu + drift + eps
        eps_prev = eps

    idx = pd.bdate_range(end=end, periods=n)
    return pd.Series(start_price * np.exp(np.cumsum(r)), index=idx, name="close")


def get_prices(source: str, start: str = "1995-01-01", end: str | None = None,
               fresh: bool = False) -> pd.Series:
    """Välj datakälla med en sträng.

    'synthetic'          – brus utan fördel (standard för demo utan internet)
    'synthetic:trend'    – syntetisk data med en inbyggd trend
    'synthetic:<seed>'   – brus med valfritt seed
    sökväg som slutar på .csv – egen fil
    annat                – ticker på Yahoo Finance, t.ex. SPY eller ^OMX

    fresh=True hämtar om från Yahoo i stället för att läsa den sparade kopian.
    """
    src = source.strip()
    if src.lower().startswith("synthetic"):
        _, _, arg = src.partition(":")
        if arg == "trend":
            return synthetic_prices(trend_strength=0.2, seed=4)
        return synthetic_prices(seed=int(arg) if arg.isdigit() else 42)
    if src.lower().endswith(".csv"):
        return load_csv(src)
    return download_yahoo(src, start=start, end=end, use_cache=not fresh)
