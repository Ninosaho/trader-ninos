"""Backtestmotor med handelskostnader och utan framtidsläckage.

Tidslinje: positionen som bestäms vid stängning dag t hålls under dag t+1.
Avkastningen dag t+1 räknas alltså på en position som var känd dagen innan.
Varje gång positionen ändras dras courtage + slippage (i baspunkter, 1 bp = 0,01 %)
på det belopp som handlas.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class Costs:
    commission_bps: float = 3.0   # courtage per affär och sida
    slippage_bps: float = 5.0     # halva spreaden + prispåverkan per sida

    @property
    def per_side(self) -> float:
        return (self.commission_bps + self.slippage_bps) / 1e4


def strategy_returns(close: np.ndarray, position: np.ndarray, costs: Costs) -> np.ndarray:
    """Daglig nettoavkastning för en strategi (snabb numpy-version)."""
    market = np.zeros_like(close, dtype=float)
    market[1:] = close[1:] / close[:-1] - 1.0
    held = np.zeros_like(market)
    held[1:] = position[:-1]
    turnover = np.abs(np.diff(held, prepend=0.0))
    return held * market - turnover * costs.per_side


@dataclass
class BacktestResult:
    returns: pd.Series
    held: pd.Series
    n_trades: int
    exposure: float
    turnover_per_year: float

    @property
    def equity(self) -> pd.Series:
        return (1 + self.returns).cumprod()


def run_backtest(close: pd.Series, position: pd.Series, costs: Costs | None = None) -> BacktestResult:
    costs = costs or Costs()
    pos = position.reindex(close.index).fillna(0.0).clip(0, 1).to_numpy(dtype=float)
    r = strategy_returns(close.to_numpy(dtype=float), pos, costs)
    held = np.zeros_like(pos)
    held[1:] = pos[:-1]
    entries = int(np.sum((held[1:] > 0) & (held[:-1] == 0)) + (held[0] > 0))
    turnover = np.abs(np.diff(held, prepend=0.0)).sum()
    years = len(close) / 252
    return BacktestResult(
        returns=pd.Series(r, index=close.index, name="strategy"),
        held=pd.Series(held, index=close.index, name="held"),
        n_trades=entries,
        exposure=float(held.mean()),
        turnover_per_year=float(turnover / years) if years else 0.0,
    )


def count_trades(position: np.ndarray) -> int:
    """Antal köp (gå från 0 till 1) i en positionsserie."""
    p = np.asarray(position) > 0
    return int(p[0]) + int(np.sum(p[1:] & ~p[:-1]))
