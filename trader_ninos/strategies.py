"""Handelsstrategier.

Varje strategi tar en kursserie och returnerar en position per dag:
1 = äg aktien, 0 = stå utanför (endast köp, ingen blankning).
Positionen bestäms vid dagens stängning och får bara använda data fram
till och med den dagen. Det kontrolleras i tests/test_strategies.py.
"""
from __future__ import annotations

import itertools
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
import pandas as pd


def _hold_between(enter: pd.Series, exit_: pd.Series) -> pd.Series:
    """Gå in när enter är sant, gå ur när exit_ är sant, annars behåll läget."""
    state = pd.Series(np.nan, index=enter.index)
    state[exit_.to_numpy()] = 0.0
    state[enter.to_numpy()] = 1.0
    return state.ffill().fillna(0.0)


def _rsi(close: pd.Series, period: int) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    rs = gain / loss.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(50)


def sma_crossover(close: pd.Series, fast: int, slow: int) -> pd.Series:
    f = close.rolling(fast).mean()
    s = close.rolling(slow).mean()
    return (f > s).astype(float)


def time_series_momentum(close: pd.Series, lookback: int, threshold: float) -> pd.Series:
    past = close.pct_change(lookback)
    return (past > threshold).astype(float)


def trend_filter(close: pd.Series, window: int) -> pd.Series:
    return (close > close.rolling(window).mean()).astype(float)


def rsi_reversion(close: pd.Series, period: int, entry: int, exit: int) -> pd.Series:
    rsi = _rsi(close, period)
    return _hold_between(rsi < entry, rsi > exit)


def bollinger_reversion(close: pd.Series, window: int, k: float) -> pd.Series:
    ma = close.rolling(window).mean()
    sd = close.rolling(window).std()
    return _hold_between(close < ma - k * sd, close > ma)


def donchian_breakout(close: pd.Series, entry: int, exit: int) -> pd.Series:
    upper = close.rolling(entry).max().shift(1)
    lower = close.rolling(exit).min().shift(1)
    return _hold_between(close > upper, close < lower)


def turn_of_month(close: pd.Series, days_before: int, days_after: int) -> pd.Series:
    """Äg aktien kring månadsskiftet.

    Handelskalendern är känd i förväg, så att veta vilken dag som är
    månadens sista handelsdag är inte att titta in i framtiden.
    """
    idx = pd.DatetimeIndex(close.index)
    month = idx.to_period("M")
    # 1 = månadens första handelsdag (räknas bara bakåt i datan)
    from_start = pd.Series(1, index=idx).groupby(month).cumsum().to_numpy()
    # 1 = månadens sista bankdag (räknas från kalendern, inte från framtida data)
    days = idx.values.astype("datetime64[D]")
    month_end = (idx + pd.offsets.BMonthEnd(0)).values.astype("datetime64[D]")
    from_end = np.busday_count(days, month_end) + 1
    # Positionen gäller nästa dag: gå in days_before+1 dagar före slutet
    # och behåll till och med dag days_after-1 i nya månaden.
    hold = (from_end <= days_before + 1) | (from_start <= days_after - 1)
    return pd.Series(hold.astype(float), index=close.index)


@dataclass(frozen=True)
class Strategy:
    key: str
    name: str
    description: str
    func: Callable[..., pd.Series]
    grid: dict[str, list] = field(default_factory=dict)
    valid: Callable[[dict], bool] = lambda p: True

    def variants(self) -> list[dict]:
        keys = list(self.grid)
        combos = (dict(zip(keys, vals, strict=True)) for vals in itertools.product(*self.grid.values()))
        return [c for c in combos if self.valid(c)]

    def positions(self, close: pd.Series, **params) -> pd.Series:
        return self.func(close, **params).reindex(close.index).fillna(0.0)


STRATEGIES: dict[str, Strategy] = {
    s.key: s
    for s in [
        Strategy(
            "sma_crossover", "Glidande medelvärden (korsning)",
            "Äg när det korta medelvärdet ligger över det långa.",
            sma_crossover,
            {"fast": [5, 10, 20, 50], "slow": [50, 100, 150, 200]},
            lambda p: p["fast"] < p["slow"],
        ),
        Strategy(
            "momentum", "Tidsseriemomentum",
            "Äg när kursen har stigit mer än tröskeln under en period.",
            time_series_momentum,
            {"lookback": [21, 63, 126, 189, 252], "threshold": [0.0, 0.05]},
        ),
        Strategy(
            "trend_filter", "Trendfilter",
            "Äg när kursen ligger över sitt glidande medelvärde.",
            trend_filter,
            {"window": [50, 100, 150, 200, 250]},
        ),
        Strategy(
            "rsi_reversion", "RSI-återgång",
            "Köp när RSI är lågt (översålt), sälj när det har återhämtat sig.",
            rsi_reversion,
            {"period": [2, 5, 14], "entry": [10, 20, 30], "exit": [50, 70]},
        ),
        Strategy(
            "bollinger", "Bollinger-återgång",
            "Köp när kursen faller k standardavvikelser under medelvärdet, sälj vid medelvärdet.",
            bollinger_reversion,
            {"window": [10, 20, 50], "k": [1.5, 2.0, 2.5]},
        ),
        Strategy(
            "donchian", "Donchian-utbrott",
            "Köp vid ny högsta kurs för perioden, sälj vid ny lägsta för en kortare period.",
            donchian_breakout,
            {"entry": [20, 55, 100], "exit": [10, 20, 50]},
            lambda p: p["exit"] < p["entry"],
        ),
        Strategy(
            "turn_of_month", "Månadsskifteseffekt",
            "Äg några dagar före och efter varje månadsskifte.",
            turn_of_month,
            {"days_before": [1, 2, 3], "days_after": [1, 3, 5]},
        ),
    ]
}


def all_variants() -> list[tuple[Strategy, dict]]:
    return [(s, p) for s in STRATEGIES.values() for p in s.variants()]


def variant_id(strategy_key: str, params: dict) -> str:
    return strategy_key + "(" + ", ".join(f"{k}={v}" for k, v in params.items()) + ")"
