"""Forskningsflödet: testa alla strategivarianter och avgör vilka som håller.

En variant räknas som godkänd först när den klarar ALLA grindar:

1. oos       – Sharpe ≥ min_oos_sharpe på data som inte användes vid urvalet
2. dsr       – Deflated Sharpe ≥ min_dsr: resultatet i träningsdata är bättre
               än vad den bästa av N slumpstrategier skulle få av ren tur
3. trades    – minst min_trades affärer, annars är underlaget för tunt
4. permutation – Monte Carlo-permutationstest: strategin slår minst 95 % av
               marknader där dagarnas ordning har blandats om (p < max_p_value)
5. bootstrap – Monte Carlo-bootstrap: 5:e percentilen av Sharpe > 0

Grind 4 och 5 är dyra och körs bara på varianter som klarat 1–3.
Varje strategifamilj testas dessutom med walk-forward: inställningarna väljs
om varje år med enbart historisk data, och resultatet visar hur det hade gått
i verkligheten.
"""
from __future__ import annotations

import time
import uuid
from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

from . import metrics as m
from .backtest import Costs, count_trades, strategy_returns
from .strategies import STRATEGIES, Strategy, variant_id

GATES = ["oos", "dsr", "trades", "permutation", "bootstrap"]
GATE_LABELS = {
    "oos": "Lönsam på ny data (Sharpe utanför urval)",
    "dsr": "Bättre än tur trots många försök (Deflated Sharpe)",
    "trades": "Tillräckligt många affärer",
    "permutation": "Slår slumpade marknader (permutationstest)",
    "bootstrap": "Stabil i Monte Carlo (bootstrap)",
}


@dataclass
class ResearchConfig:
    in_sample_fraction: float = 0.7
    commission_bps: float = 3.0
    slippage_bps: float = 5.0
    min_oos_sharpe: float = 0.5
    min_dsr: float = 0.95
    max_p_value: float = 0.05
    min_trades: int = 30
    n_permutations: int = 500
    n_bootstrap: int = 2000
    wf_train_years: int = 5
    wf_test_years: int = 1
    dsr_variance: str = "null"
    seed: int = 0
    strategies: list[str] | None = None

    @property
    def costs(self) -> Costs:
        return Costs(self.commission_bps, self.slippage_bps)


@dataclass
class VariantRuns:
    """Positioner och nettoavkastning för alla varianter, en rad per variant."""
    variants: list[tuple[Strategy, dict]]
    positions: np.ndarray
    returns: np.ndarray
    held: np.ndarray = field(init=False)

    def __post_init__(self):
        self.held = np.zeros_like(self.positions)
        self.held[:, 1:] = self.positions[:, :-1]


def compute_variants(close: pd.Series, strategy_keys: list[str] | None, costs: Costs) -> VariantRuns:
    keys = strategy_keys or list(STRATEGIES)
    variants = [(STRATEGIES[k], p) for k in keys for p in STRATEGIES[k].variants()]
    c = close.to_numpy(dtype=float)
    pos = np.zeros((len(variants), len(c)))
    for i, (s, p) in enumerate(variants):
        pos[i] = s.positions(close, **p).to_numpy(dtype=float)
    pos = np.clip(pos, 0, 1)
    rets = np.vstack([strategy_returns(c, pos[i], costs) for i in range(len(variants))])
    return VariantRuns(variants, pos, rets)


def permutation_test(close: pd.Series, strategy: Strategy, params: dict, split: int,
                     costs: Costs, n: int, seed: int) -> tuple[float, float]:
    """Blanda om dagarnas avkastning efter split och kör strategin igen.

    Blandningen behåller marknadens genomsnittliga uppgång och svängningar men
    tar bort allt tidsmönster. En strategi som bara tjänar på att marknaden
    stiger får därför lika bra resultat på de blandade marknaderna, och p-värdet
    blir högt. Data före split lämnas orörd så att indikatorerna har historik.
    """
    c = close.to_numpy(dtype=float)
    actual = m.sharpe(strategy_returns(c, strategy.positions(close, **params).to_numpy(), costs)[split:])
    logret = np.diff(np.log(c))
    head, tail = logret[: split - 1], logret[split - 1:]
    rng = np.random.default_rng(seed)
    beats = 0
    sims = np.empty(n)
    for i in range(n):
        new_log = np.concatenate([[0.0], np.cumsum(np.concatenate([head, rng.permutation(tail)]))])
        new_close = c[0] * np.exp(new_log)
        series = pd.Series(new_close, index=close.index)
        pos = strategy.positions(series, **params).to_numpy(dtype=float)
        sims[i] = m.sharpe(strategy_returns(new_close, pos, costs)[split:])
        beats += sims[i] >= actual
    return (beats + 1) / (n + 1), float(np.percentile(sims, 95))


def walk_forward(runs: VariantRuns, rows: list[int], train: int, test: int,
                 costs: Costs, dates: pd.DatetimeIndex) -> tuple[np.ndarray, list[dict], int]:
    """Välj bästa variant på de senaste `train` dagarna, handla nästa `test` dagar, upprepa."""
    T = runs.returns.shape[1]
    start = train
    out, folds = [], []
    prev_held = 0.0
    while start < T:
        end = min(start + test, T)
        train_sr = [m.sharpe(runs.returns[r, start - train:start]) for r in rows]
        best = rows[int(np.argmax(train_sr))]
        seg = runs.returns[best, start:end].copy()
        # Byte av variant vid årsskiftet: rätta kostnaden för den första dagen
        h = runs.held[best]
        booked = abs(h[start] - h[start - 1])
        actual = abs(h[start] - prev_held)
        seg[0] -= (actual - booked) * costs.per_side
        prev_held = h[end - 1]
        out.append(seg)
        strat, params = runs.variants[best]
        folds.append({
            "train_from": str(dates[start - train].date()),
            "test_from": str(dates[start].date()),
            "test_to": str(dates[end - 1].date()),
            "chosen": params,
            "train_sharpe": round(float(max(train_sr)), 3),
            "test_sharpe": round(m.sharpe(seg), 3),
        })
        start = end
    return (np.concatenate(out) if out else np.array([])), folds, train


def _weekly(values: np.ndarray, dates: pd.DatetimeIndex) -> tuple[list[str], list[float]]:
    s = pd.Series(values, index=dates).resample("W-FRI").last().dropna()
    return [d.strftime("%Y-%m-%d") for d in s.index], [round(float(v), 4) for v in s.to_numpy()]


def run_research(close: pd.Series, config: ResearchConfig | None = None,
                 source: str = "okänd", progress=None) -> dict:
    cfg = config or ResearchConfig()
    costs = cfg.costs
    t0 = time.time()
    say = progress or (lambda msg: None)

    close = close.dropna()
    dates = pd.DatetimeIndex(close.index)
    c = close.to_numpy(dtype=float)
    T = len(c)
    split = int(T * cfg.in_sample_fraction)
    if split < 300 or T - split < 252:
        raise ValueError("För lite data: behöver minst cirka 2,5 års historik")

    say(f"Beräknar {sum(len(STRATEGIES[k].variants()) for k in (cfg.strategies or STRATEGIES))} varianter")
    runs = compute_variants(close, cfg.strategies, costs)
    V = len(runs.variants)

    bh = np.zeros(T)
    bh[1:] = c[1:] / c[:-1] - 1
    bh[1] -= costs.per_side  # köp en gång vid start
    benchmark = {
        "in_sample": m.summary(bh[1:split]),
        "out_of_sample": m.summary(bh[split:]),
        "full": m.summary(bh[1:]),
    }

    # Variansen i Sharpekvoten som används för att räkna fram "bästa av ren tur".
    # "null": variansen för en strategi utan fördel, 1/(T-1). Robust när
    #   strategifamiljerna gör motsatta satsningar (trend mot återgång).
    # "empirical": spridningen mellan de testade varianterna, som i
    #   Bailey & López de Prado (2014). Blir mycket stor om vissa varianter
    #   har en verklig fördel och andra en verklig nackdel.
    if cfg.dsr_variance == "empirical":
        is_daily_sr = np.array([m.sharpe(runs.returns[i, 1:split], annualize=False) for i in range(V)])
        sr_var = float(np.var(is_daily_sr, ddof=1)) if V > 1 else 0.0
    else:
        sr_var = 1.0 / (split - 2)
    sr0 = m.expected_max_sharpe(sr_var, V)

    rows = []
    for i, (strat, params) in enumerate(runs.variants):
        r_is, r_oos = runs.returns[i, 1:split], runs.returns[i, split:]
        oos_sr = m.sharpe(r_oos)
        dsr = m.deflated_sharpe(r_is, sr_var, V)
        trades = count_trades(runs.positions[i])
        gates = {
            "oos": bool(oos_sr >= cfg.min_oos_sharpe),
            "dsr": bool(dsr >= cfg.min_dsr),
            "trades": bool(trades >= cfg.min_trades),
            "permutation": None,
            "bootstrap": None,
        }
        rows.append({
            "id": variant_id(strat.key, params),
            "strategy": strat.key,
            "strategy_name": strat.name,
            "params": params,
            "in_sample": m.summary(r_is),
            "out_of_sample": m.summary(r_oos),
            "oos_vs_buy_hold": round(oos_sr - benchmark["out_of_sample"]["sharpe"], 3),
            "dsr": round(dsr, 4),
            "trades": trades,
            "trades_oos": count_trades(runs.positions[i, split - 1:]),
            "exposure": round(float(runs.held[i].mean()), 3),
            "p_value": None,
            "bootstrap_sharpe_p5": None,
            "bootstrap_drawdown_p95": None,
            "gates": gates,
            "passed": False,
        })

    candidates = [i for i, r in enumerate(rows) if r["gates"]["oos"] and r["gates"]["dsr"] and r["gates"]["trades"]]
    say(f"{len(candidates)} varianter går vidare till Monte Carlo")
    for i in candidates:
        strat, params = runs.variants[i]
        p, _ = permutation_test(close, strat, params, split, costs, cfg.n_permutations, cfg.seed + i)
        srs, dds = m.block_bootstrap_sharpe(runs.returns[i, split:], cfg.n_bootstrap, seed=cfg.seed + i)
        row = rows[i]
        row["p_value"] = round(p, 4)
        row["bootstrap_sharpe_p5"] = round(float(np.percentile(srs, 5)), 3)
        row["bootstrap_drawdown_p95"] = round(float(np.percentile(dds, 5)), 4)
        row["gates"]["permutation"] = bool(p < cfg.max_p_value)
        row["gates"]["bootstrap"] = bool(row["bootstrap_sharpe_p5"] > 0)
        row["passed"] = all(row["gates"].values())

    # Tratt: hur många som klarar grindarna i tur och ordning
    funnel, alive = [], list(range(V))
    for g in GATES:
        alive = [i for i in alive if rows[i]["gates"][g]]
        funnel.append({"gate": g, "label": GATE_LABELS[g], "remaining": len(alive)})

    # Walk-forward per strategifamilj
    say("Kör walk-forward")
    train, test = cfg.wf_train_years * 252, cfg.wf_test_years * 252
    families, curves = [], {}
    wf_start = train
    if T > train + test:
        bh_eq = np.cumprod(1 + bh[wf_start:])
        curves["Köp och behåll"] = _weekly(bh_eq, dates[wf_start:])
        bh_wf = m.summary(bh[wf_start:])
        for key in dict.fromkeys(s.key for s, _ in runs.variants):
            fam_rows = [i for i, (s, _) in enumerate(runs.variants) if s.key == key]
            wf_r, folds, _ = walk_forward(runs, fam_rows, train, test, costs, dates)
            summ = m.summary(wf_r)
            families.append({
                "strategy": key,
                "name": STRATEGIES[key].name,
                "description": STRATEGIES[key].description,
                "n_variants": len(fam_rows),
                "walk_forward": summ,
                "buy_hold_same_period": bh_wf,
                "beats_buy_hold": bool(summ["sharpe"] > bh_wf["sharpe"]),
                "passed_variants": sum(rows[i]["passed"] for i in fam_rows),
                "folds": folds,
            })
            curves[STRATEGIES[key].name] = _weekly(np.cumprod(1 + wf_r), dates[wf_start:])

    best_is = max(range(V), key=lambda i: rows[i]["in_sample"]["sharpe"])
    n_passed = sum(r["passed"] for r in rows)
    verdict = (
        f"{n_passed} av {V} varianter klarade alla krav."
        if n_passed else
        f"Ingen av {V} testade varianter klarade alla krav. Det som ser bra ut i "
        f"efterhand håller inte när det prövas på ny data och mot slumpen."
    )

    return {
        "id": uuid.uuid4().hex[:10],
        "created": pd.Timestamp.now().isoformat(timespec="seconds"),
        "runtime_seconds": round(time.time() - t0, 1),
        "source": source,
        "data": {
            "start": str(dates[0].date()),
            "end": str(dates[-1].date()),
            "trading_days": T,
            "years": round(T / 252, 1),
            "split_date": str(dates[split].date()),
        },
        "config": asdict(cfg),
        "costs_round_trip_pct": round(2 * costs.per_side * 100, 3),
        "benchmark": benchmark,
        "selection_bias": {
            "n_trials": V,
            "expected_max_sharpe_by_luck": round(sr0 * np.sqrt(252), 3),
            "best_in_sample": {
                "id": rows[best_is]["id"],
                "in_sample_sharpe": rows[best_is]["in_sample"]["sharpe"],
                "out_of_sample_sharpe": rows[best_is]["out_of_sample"]["sharpe"],
            },
        },
        "summary": {"n_variants": V, "n_passed": n_passed, "verdict": verdict, "funnel": funnel},
        "variants": rows,
        "families": families,
        "curves": curves,
    }


def report_markdown(rep: dict) -> str:
    """Kort rapport i Markdown, t.ex. för README eller portfolio."""
    d, s, b = rep["data"], rep["summary"], rep["benchmark"]
    sb = rep["selection_bias"]
    lines = [
        f"# Trader Ninos – forskningsrapport {rep['id']}",
        "",
        f"**Data:** {rep['source']}, {d['start']} – {d['end']} ({d['years']} år, {d['trading_days']} handelsdagar).",
        f"Träningsdata till {d['split_date']}, därefter testdata som inte användes vid urvalet.",
        f"**Kostnad per tur och retur:** {rep['costs_round_trip_pct']} %.",
        "",
        f"## Slutsats\n\n{s['verdict']}",
        "",
        "## Tratt",
        "",
        "| Krav | Varianter kvar |",
        "|---|---|",
        f"| Testade | {s['n_variants']} |",
    ]
    lines += [f"| {f['label']} | {f['remaining']} |" for f in s["funnel"]]
    lines += [
        "",
        "## Urvalsfel",
        "",
        f"Bästa variant i träningsdata: `{sb['best_in_sample']['id']}` med Sharpe "
        f"{sb['best_in_sample']['in_sample_sharpe']}. På testdata: {sb['best_in_sample']['out_of_sample_sharpe']}.",
        f"Bland {sb['n_trials']} försök väntas den bästa få Sharpe ≈ {sb['expected_max_sharpe_by_luck']} av ren tur.",
        "",
        "## Köp och behåll (jämförelse)",
        "",
        f"Träningsdata: Sharpe {b['in_sample']['sharpe']}, testdata: Sharpe {b['out_of_sample']['sharpe']}.",
        "",
        "## Walk-forward per strategifamilj",
        "",
        "| Strategi | Varianter | Sharpe | Årlig avkastning | Max nedgång | Köp och behåll Sharpe |",
        "|---|---|---|---|---|---|",
    ]
    for f in rep["families"]:
        w = f["walk_forward"]
        lines.append(
            f"| {f['name']} | {f['n_variants']} | {w['sharpe']} | {w['cagr']:.1%} | "
            f"{w['max_drawdown']:.1%} | {f['buy_hold_same_period']['sharpe']} |"
        )
    passed = [v for v in rep["variants"] if v["passed"]]
    if passed:
        lines += ["", "## Godkända varianter", ""]
        lines += [f"- `{v['id']}` – testdata-Sharpe {v['out_of_sample']['sharpe']}, p = {v['p_value']}" for v in passed]
    return "\n".join(lines) + "\n"
