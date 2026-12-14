"""Nyckeltal och statistiska test.

Sharpekvot räknas utan riskfri ränta (förenkling som gäller både strategier
och köp-och-behåll, så jämförelsen blir rättvis).

Deflated Sharpe Ratio följer Bailey & López de Prado (2014), "The Deflated
Sharpe Ratio: Correcting for Selection Bias, Backtest Overfitting and
Non-Normality", Journal of Portfolio Management 40(5).
"""
from __future__ import annotations

import math

import numpy as np
from scipy import stats

TRADING_DAYS = 252
EULER_GAMMA = 0.5772156649015329


def sharpe(r: np.ndarray, annualize: bool = True) -> float:
    r = np.asarray(r, dtype=float)
    if r.size < 2:
        return 0.0
    sd = r.std(ddof=1)
    if sd == 0 or not np.isfinite(sd):
        return 0.0
    sr = r.mean() / sd
    return float(sr * math.sqrt(TRADING_DAYS)) if annualize else float(sr)


def cagr(r: np.ndarray) -> float:
    r = np.asarray(r, dtype=float)
    if r.size == 0:
        return 0.0
    growth = float(np.prod(1 + r))
    years = r.size / TRADING_DAYS
    return growth ** (1 / years) - 1 if growth > 0 else -1.0


def max_drawdown(r: np.ndarray) -> float:
    eq = np.cumprod(1 + np.asarray(r, dtype=float))
    peak = np.maximum.accumulate(np.concatenate([[1.0], eq]))[1:]
    return float((eq / peak - 1).min()) if eq.size else 0.0


def ann_vol(r: np.ndarray) -> float:
    r = np.asarray(r, dtype=float)
    return float(r.std(ddof=1) * math.sqrt(TRADING_DAYS)) if r.size > 1 else 0.0


def summary(r: np.ndarray) -> dict:
    return {
        "sharpe": round(sharpe(r), 3),
        "cagr": round(cagr(r), 4),
        "volatility": round(ann_vol(r), 4),
        "max_drawdown": round(max_drawdown(r), 4),
    }


def probabilistic_sharpe(r: np.ndarray, sr_benchmark: float = 0.0) -> float:
    """Sannolikheten att den sanna Sharpekvoten är högre än sr_benchmark.

    sr_benchmark anges per dag (inte årstakt). Tar hänsyn till skevhet och
    tjocka svansar i avkastningen.
    """
    r = np.asarray(r, dtype=float)
    n = r.size
    if n < 3 or r.std(ddof=1) == 0:
        return 0.0
    sr = sharpe(r, annualize=False)
    skew = float(stats.skew(r))
    kurt = float(stats.kurtosis(r, fisher=False))
    denom = 1 - skew * sr + (kurt - 1) / 4 * sr ** 2
    if denom <= 0:
        return 0.0
    z = (sr - sr_benchmark) * math.sqrt(n - 1) / math.sqrt(denom)
    return float(stats.norm.cdf(z))


def expected_max_sharpe(sharpe_variance: float, n_trials: int) -> float:
    """Förväntad högsta Sharpekvot (per dag) bland n_trials strategier helt utan fördel."""
    if n_trials < 2 or sharpe_variance <= 0:
        return 0.0
    a = stats.norm.ppf(1 - 1 / n_trials)
    b = stats.norm.ppf(1 - 1 / (n_trials * math.e))
    return float(math.sqrt(sharpe_variance) * ((1 - EULER_GAMMA) * a + EULER_GAMMA * b))


def deflated_sharpe(r: np.ndarray, sharpe_variance: float, n_trials: int) -> float:
    """PSR mot den Sharpekvot man förväntar sig av ren tur efter n_trials försök."""
    return probabilistic_sharpe(r, expected_max_sharpe(sharpe_variance, n_trials))


def block_bootstrap_sharpe(r: np.ndarray, n_samples: int = 2000, block: int = 21,
                           seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    """Monte Carlo: dra om avkastningen i block (behåller kortsiktiga mönster).

    Returnerar fördelningen av Sharpekvot och maximal nedgång.
    """
    r = np.asarray(r, dtype=float)
    n = r.size
    rng = np.random.default_rng(seed)
    n_blocks = math.ceil(n / block)
    starts = rng.integers(0, n - block + 1, size=(n_samples, n_blocks))
    idx = (starts[:, :, None] + np.arange(block)[None, None, :]).reshape(n_samples, -1)[:, :n]
    sims = r[idx]
    sd = sims.std(axis=1, ddof=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        srs = np.where(sd > 0, sims.mean(axis=1) / sd * math.sqrt(TRADING_DAYS), 0.0)
    eq = np.cumprod(1 + sims, axis=1)
    peak = np.maximum.accumulate(eq, axis=1)
    dds = (eq / np.maximum(peak, 1.0) - 1).min(axis=1)
    return srs, dds
