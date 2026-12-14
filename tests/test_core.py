import numpy as np
import pandas as pd
import pytest

from trader_ninos import metrics as m
from trader_ninos.backtest import Costs, run_backtest, strategy_returns
from trader_ninos.data import synthetic_prices
from trader_ninos.paper import PaperAccount
from trader_ninos.research import ResearchConfig, run_research
from trader_ninos.strategies import STRATEGIES, all_variants


@pytest.fixture(scope="module")
def noise():
    return synthetic_prices(years=30, seed=0)


# ---------- Backtest ----------

def test_position_is_applied_next_day():
    close = pd.Series([100, 110, 121, 121.0], index=pd.bdate_range("2020-01-01", periods=4))
    pos = pd.Series([1, 0, 0, 0.0], index=close.index)  # köp dag 0, sälj dag 1
    r = run_backtest(close, pos, Costs(0, 0)).returns
    # Bara dagen efter köpet ger avkastning: +10 %. Dag 2 (+10 %) missas.
    assert r.tolist() == pytest.approx([0, 0.10, 0, 0])


def test_costs_charged_per_side():
    close = pd.Series([100.0] * 5, index=pd.bdate_range("2020-01-01", periods=5))
    pos = pd.Series([1, 1, 0, 0, 0.0], index=close.index)
    r = run_backtest(close, pos, Costs(commission_bps=5, slippage_bps=5)).returns
    assert r.sum() == pytest.approx(-2 * 0.001)  # köp + sälj, 0,1 % per sida


def test_buy_and_hold_matches_price_change(noise):
    pos = pd.Series(1.0, index=noise.index)
    r = run_backtest(noise, pos, Costs(0, 0)).returns
    assert np.prod(1 + r) == pytest.approx(noise.iloc[-1] / noise.iloc[0])


# ---------- Inget framtidsläckage ----------

@pytest.mark.parametrize("strategy,params", all_variants(), ids=lambda x: str(x))
def test_no_lookahead(noise, strategy, params):
    """Positionen en viss dag ska bli densamma om framtida data inte finns."""
    full = strategy.positions(noise, **params).to_numpy()
    cut = 4000
    part = strategy.positions(noise.iloc[:cut], **params).to_numpy()
    np.testing.assert_array_equal(full[:cut], part)


def test_variant_count():
    assert len(all_variants()) == sum(len(s.variants()) for s in STRATEGIES.values()) == 73


# ---------- Statistik ----------

def test_psr_is_half_when_sharpe_equals_benchmark():
    r = np.random.default_rng(1).normal(0.001, 0.01, 5000)
    assert m.probabilistic_sharpe(r, m.sharpe(r, annualize=False)) == pytest.approx(0.5)


def test_more_trials_lowers_deflated_sharpe():
    r = np.random.default_rng(2).normal(0.0005, 0.01, 5000)
    var = 1 / 5000
    assert m.deflated_sharpe(r, var, 1000) < m.deflated_sharpe(r, var, 10) < m.probabilistic_sharpe(r)


def test_max_drawdown():
    assert m.max_drawdown(np.array([0.1, -0.5, 0.2])) == pytest.approx(-0.5)


def test_bootstrap_shapes():
    srs, dds = m.block_bootstrap_sharpe(np.random.default_rng(3).normal(0, 0.01, 1000), 200)
    assert srs.shape == dds.shape == (200,) and (dds <= 0).all()


# ---------- Hela forskningsflödet ----------

@pytest.mark.parametrize("seed", [0, 1, 2])
def test_noise_is_rejected(seed):
    """På data utan mönster får ingen strategi bli godkänd."""
    rep = run_research(synthetic_prices(seed=seed), ResearchConfig(n_permutations=100))
    assert rep["summary"]["n_passed"] == 0


def test_real_edge_is_found():
    """Om det finns en verklig trend ska plattformen hitta den, annars är den värdelös."""
    rep = run_research(synthetic_prices(trend_strength=0.2, seed=4), ResearchConfig(n_permutations=100))
    passed = [v for v in rep["variants"] if v["passed"]]
    assert passed
    assert {v["strategy"] for v in passed} <= {"sma_crossover", "momentum", "trend_filter", "donchian"}


def test_report_is_json_safe(noise):
    import json
    rep = run_research(noise, ResearchConfig(n_permutations=50))
    json.dumps(rep, allow_nan=False)


# ---------- Demohandel ----------

def test_paper_account_consistent(noise):
    acc = PaperAccount(noise, "trend_filter", {"window": 200}, "2020-01-01", 100_000)
    st = acc.step(100_000)
    assert st["done"]
    assert st["equity"] == pytest.approx(st["cash"] + st["shares"] * st["price"], abs=0.01)
    assert st["paid_costs"] > 0 and st["n_orders"] > 0


def test_paper_matches_backtest_without_costs(noise):
    """Utan kostnader ska demohandeln ge samma resultat som backtesten."""
    start = "2015-01-02"
    acc = PaperAccount(noise, "sma_crossover", {"fast": 20, "slow": 100}, start, 1e6, Costs(0, 0))
    acc.step(100_000)
    pos = STRATEGIES["sma_crossover"].positions(noise, fast=20, slow=100).to_numpy()
    c = noise.to_numpy()
    i0 = acc.start_i
    r = strategy_returns(c[i0:], pos[i0:], Costs(0, 0))
    expected = 1e6 * np.prod(1 + r)
    assert acc.equity == pytest.approx(expected, rel=1e-3)
