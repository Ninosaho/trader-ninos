"""Simulerad demohandel (pappershandel).

Spelar upp historisk data dag för dag som om den vore live. Strategin får
bara se kurserna fram till "idag", lägger order vid dagens stängningskurs
och betalar courtage och slippage. Inga riktiga pengar eller mäklare är
inblandade.
"""
from __future__ import annotations

import math
import uuid

import numpy as np
import pandas as pd

from .backtest import Costs
from .strategies import STRATEGIES


class PaperAccount:
    def __init__(self, close: pd.Series, strategy_key: str, params: dict,
                 start_date: str | None = None, capital: float = 100_000.0,
                 costs: Costs | None = None, source: str = ""):
        if strategy_key not in STRATEGIES:
            raise ValueError(f"Okänd strategi: {strategy_key}")
        self.id = uuid.uuid4().hex[:10]
        self.source = source
        self.strategy = STRATEGIES[strategy_key]
        self.params = params
        self.close = close
        self.costs = costs or Costs()
        self.capital = float(capital)
        # Signalen räknas på hela serien men varje dag använder bara sitt eget
        # värde, som enbart bygger på data fram till den dagen.
        self.signal = self.strategy.positions(close, **params).to_numpy(dtype=float)
        dates = pd.DatetimeIndex(close.index)
        if start_date:
            i = int(dates.searchsorted(pd.Timestamp(start_date)))
        else:
            i = max(0, len(dates) - 252 * 3)
        self.start_i = self.i = min(max(i, 250), len(dates) - 2)
        self.cash = self.capital
        self.shares = 0.0
        self.orders: list[dict] = []
        self.history: list[tuple[str, float, float]] = []
        self.paid_costs = 0.0
        self._trade_today()

    @property
    def dates(self) -> pd.DatetimeIndex:
        return pd.DatetimeIndex(self.close.index)

    def _price(self) -> float:
        return float(self.close.iloc[self.i])

    def _trade_today(self) -> None:
        price = self._price()
        target = self.signal[self.i] > 0
        date = str(self.dates[self.i].date())
        if target and self.shares == 0:
            fill = price * (1 + self.costs.slippage_bps / 1e4)
            fee_rate = self.costs.commission_bps / 1e4
            # Bråkdelar av aktier tillåts (4 decimaler) så att hela kapitalet kan investeras
            qty = math.floor(self.cash / (fill * (1 + fee_rate)) * 1e4) / 1e4
            if qty > 0:
                fee = qty * fill * fee_rate
                self.cash -= qty * fill + fee
                self.shares = qty
                self.paid_costs += fee + qty * (fill - price)
                self.orders.append({"date": date, "side": "KÖP", "qty": qty,
                                    "price": round(fill, 2), "fee": round(fee, 2)})
        elif not target and self.shares > 0:
            fill = price * (1 - self.costs.slippage_bps / 1e4)
            fee = self.shares * fill * self.costs.commission_bps / 1e4
            self.cash += self.shares * fill - fee
            self.paid_costs += fee + self.shares * (price - fill)
            self.orders.append({"date": date, "side": "SÄLJ", "qty": self.shares,
                                "price": round(fill, 2), "fee": round(fee, 2)})
            self.shares = 0.0
        bh = self.capital * price / float(self.close.iloc[self.start_i])
        self.history.append((date, round(self.equity, 2), round(bh, 2)))

    @property
    def equity(self) -> float:
        return self.cash + self.shares * self._price()

    @property
    def done(self) -> bool:
        return self.i >= len(self.close) - 1

    def step(self, days: int = 1) -> dict:
        for _ in range(max(1, int(days))):
            if self.done:
                break
            self.i += 1
            self._trade_today()
        return self.state()

    def state(self, history_points: int = 400) -> dict:
        hist = self.history
        if len(hist) > history_points:  # glesa ut för grafen, behåll sista punkten
            idx = np.unique(np.linspace(0, len(hist) - 1, history_points).astype(int))
            hist = [hist[k] for k in idx]
        bh_now = self.history[-1][2]
        return {
            "id": self.id,
            "source": self.source,
            "strategy": self.strategy.key,
            "strategy_name": self.strategy.name,
            "params": self.params,
            "date": str(self.dates[self.i].date()),
            "start_date": str(self.dates[self.start_i].date()),
            "last_date": str(self.dates[-1].date()),
            "done": self.done,
            "price": round(self._price(), 2),
            "signal": "ÄG" if self.signal[self.i] > 0 else "STÅ UTANFÖR",
            "cash": round(self.cash, 2),
            "shares": round(self.shares, 4),
            "equity": round(self.equity, 2),
            "return_pct": round((self.equity / self.capital - 1) * 100, 2),
            "buy_hold_return_pct": round((bh_now / self.capital - 1) * 100, 2),
            "paid_costs": round(self.paid_costs, 2),
            "n_orders": len(self.orders),
            "orders": self.orders[-50:][::-1],
            "history": {"dates": [h[0] for h in hist], "equity": [h[1] for h in hist],
                        "buy_hold": [h[2] for h in hist]},
        }
