"""Webb-API och dashboard. Starta med:  uvicorn trader_ninos.api:app --reload"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__, market
from .backtest import Costs
from .data import get_prices
from .paper import PaperAccount
from .research import ResearchConfig, report_markdown, run_research
from .strategies import STRATEGIES

STATIC = Path(__file__).parent / "static"
REPORTS = Path(os.environ.get("TT_REPORTS_DIR", "reports"))

app = FastAPI(title="Trader Ninos", version=__version__,
              description="Plattform för kvantitativ strategiforskning")
app.mount("/static", StaticFiles(directory=STATIC), name="static")

# TN_PUBLIC=1 när appen körs öppet på nätet: då stängs egna CSV-filer av
# och de tyngsta inställningarna begränsas.
PUBLIC = os.environ.get("TN_PUBLIC") == "1"
MAX_ITEMS = 100  # max antal sparade dataserier, rapporter och demokonton i minnet
SOURCE_RE = re.compile(r"synthetic(:\w+)?|[A-Za-z0-9^.=\-]{1,20}")
ID_RE = re.compile(r"[A-Za-z0-9_\-]{1,64}")

_prices: dict[str, object] = {}
_reports: dict[str, dict] = {}
_sessions: dict[str, PaperAccount] = {}
_lock = threading.Lock()


def _remember(store: dict, key: str, value) -> None:
    """Spara i minnet men släng det äldsta när det blir för många, så att minnet inte tar slut."""
    with _lock:
        store[key] = value
        while len(store) > MAX_ITEMS:
            store.pop(next(iter(store)))


PRICE_TTL = 6 * 3600  # kurser hämtas om efter sex timmar, så att grafen visar dagens läge
INFO_TTL = 12 * 3600
_info: dict[str, tuple[float, dict]] = {}
_searches: dict[str, tuple[float, list]] = {}


def _check_source(source: str) -> str:
    source = source.strip()
    is_csv = source.lower().endswith(".csv")
    if not SOURCE_RE.fullmatch(source) and not (is_csv and not PUBLIC):
        raise HTTPException(400, "Ange en ticker (t.ex. SPY eller ^OMX) eller 'synthetic'")
    return source


def _load(source: str, start: str):
    source = _check_source(source)
    key = f"{source.upper()}|{start}"
    hit = _prices.get(key)
    if hit is None or time.time() - hit[0] > PRICE_TTL:
        try:
            series = get_prices(source, start=start, fresh=hit is not None)
        except Exception as exc:
            if hit is not None:  # Yahoo svarar inte just nu: visa hellre gårdagens data än ett fel
                return hit[1]
            raise HTTPException(400, f"Kunde inte hämta data för {source}: {exc}") from exc
        hit = (time.time(), series)
        _remember(_prices, key, hit)
    return hit[1]


class ResearchRequest(BaseModel):
    source: str = Field(
        "synthetic", description="Ticker (t.ex. SPY), 'synthetic', 'synthetic:trend' eller sökväg till CSV"
    )
    start: str = "1995-01-01"
    commission_bps: float = Field(3.0, ge=0, le=100)
    slippage_bps: float = Field(5.0, ge=0, le=100)
    in_sample_fraction: float = Field(0.7, ge=0.3, le=0.9)
    min_oos_sharpe: float = 0.5
    n_permutations: int = Field(500, ge=50, le=5000)
    strategies: list[str] | None = None


class PaperRequest(BaseModel):
    source: str = "synthetic"
    start: str = "1995-01-01"
    strategy: str
    params: dict
    start_date: str | None = None
    capital: float = Field(100_000, gt=0)
    commission_bps: float = 3.0
    slippage_bps: float = 5.0


class StepRequest(BaseModel):
    days: int = Field(1, ge=1, le=100_000)


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/health")
def health():
    return {"status": "ok", "version": __version__}


@app.get("/api/search")
def search(q: str = Query(..., min_length=1, max_length=40)):
    """Sök aktier på namn eller ticker, t.ex. 'nvidia' eller 'volvo'."""
    key = q.strip().lower()
    hit = _searches.get(key)
    if hit is None or time.time() - hit[0] > INFO_TTL:
        hit = (time.time(), market.search(key))
        _remember(_searches, key, hit)
    return hit[1]


@app.get("/api/stock/{ticker}")
def stock(ticker: str):
    """Bolagsfakta och nyckeltal. Saknas uppgifter från Yahoo blir fälten tomma."""
    ticker = _check_source(ticker).upper()
    if ticker.endswith(".CSV"):
        raise HTTPException(400, "Bolagsfakta finns bara för tickers")
    hit = _info.get(ticker)
    # Lyckade svar sparas i 12 timmar, misslyckade bara i 10 minuter så att sidan snart försöker igen
    ttl = INFO_TTL if hit and hit[1].get("source") in ("full", "computed") else 600
    if hit is None or time.time() - hit[0] > ttl:
        try:
            data = market.stock_info(ticker)
        except Exception as exc:
            data = {"symbol": ticker, "name": ticker, "summary": "", "source": "none",
                    "error": f"{type(exc).__name__}: {exc}"[:200]}  # kursgrafen fungerar ändå
        if data.get("beta") is None and not ticker.startswith(("^", "SYNTHETIC")):
            # Beta räknas själv ur kurserna mot börsen aktien handlas på
            bench = "^OMX" if ticker.endswith(".ST") else "^GSPC"
            try:
                data["beta"] = market.beta(_load(ticker, "1990-01-01"), _load(bench, "1990-01-01"))
                data["beta_benchmark"] = "OMXS30" if bench == "^OMX" else "S&P 500"
            except HTTPException:
                pass
        hit = (time.time(), data)
        _remember(_info, ticker, hit)
    return hit[1]


_news: dict[str, tuple[float, list, str | None]] = {}
NEWS_TTL = 15 * 60


def _tickers(raw: str, most: int) -> list[str]:
    out = []
    for t in raw.split(","):
        t = t.strip()
        if not t:
            continue
        t = _check_source(t)
        t = t.lower() if t.lower().startswith("synthetic") else t.upper()
        if t not in out:
            out.append(t)
    if not out or len(out) > most:
        raise HTTPException(400, f"Ange 1–{most} tickers, separerade med kommatecken")
    return out


@app.get("/api/news")
def news(tickers: str = Query(..., max_length=300)):
    """Senaste nyheterna om en eller flera aktier, nyaste först."""
    items, errors = [], []
    for t in _tickers(tickers, 12):
        if t.startswith("synthetic"):
            continue
        hit = _news.get(t)
        if hit is None or time.time() - hit[0] > NEWS_TTL:
            try:
                got, err = market.news(t)
            except Exception as exc:
                got, err = [], f"{type(exc).__name__}: {exc}"[:200]
            hit = (time.time(), got, err)
            _remember(_news, t, hit)
        items += hit[1]
        if hit[2]:
            errors.append(f"{t}: {hit[2]}")
    seen, unique = set(), []
    for n in sorted(items, key=lambda n: n["time"] or "", reverse=True):
        key = n["link"].split("?")[0]
        if key not in seen:
            seen.add(key)
            unique.append(n)
    return {"items": unique[:40], "errors": errors}


@app.get("/api/quotes")
def quotes(tickers: str = Query(..., max_length=400)):
    """Senaste kurs, dagens och årets förändring för flera aktier på en gång (till Mina aktier)."""
    out = []
    for t in _tickers(tickers, 30):
        try:
            close = _load(t, "1990-01-01")
        except HTTPException as exc:
            out.append({"symbol": t, "error": exc.detail})
            continue
        last = float(close.iloc[-1])
        year_ago = close[close.index <= close.index[-1] - pd.Timedelta(days=365)]
        info = _info.get(t)
        out.append({
            "symbol": t,
            "name": info[1].get("name") if info else None,
            "price": last,
            "date": close.index[-1].strftime("%Y-%m-%d"),
            "change_day": last / float(close.iloc[-2]) - 1 if len(close) > 1 else None,
            "change_1y": last / float(year_ago.iloc[-1]) - 1 if len(year_ago) else None,
            "currency": (info[1].get("currency") if info else None) or market.guess_currency(t),
        })
    return out


@app.get("/api/prices/{ticker}")
def prices(ticker: str, start: str = "1990-01-01"):
    """Hela kurshistoriken som två listor, för kursgrafen."""
    close = _load(ticker, start)
    return {
        "symbol": ticker.upper(),
        "dates": [d.strftime("%Y-%m-%d") for d in close.index],
        "close": [float(f"{v:.6g}") for v in close.to_numpy()],
    }


@app.get("/api/strategies")
def strategies():
    return [
        {"key": s.key, "name": s.name, "description": s.description,
         "grid": s.grid, "variants": s.variants()}
        for s in STRATEGIES.values()
    ]


@app.post("/api/research")
def research(req: ResearchRequest):
    if req.strategies:
        unknown = set(req.strategies) - set(STRATEGIES)
        if unknown:
            raise HTTPException(400, f"Okända strategier: {sorted(unknown)}")
    close = _load(req.source, req.start)
    cfg = ResearchConfig(
        in_sample_fraction=req.in_sample_fraction,
        commission_bps=req.commission_bps,
        slippage_bps=req.slippage_bps,
        min_oos_sharpe=req.min_oos_sharpe,
        n_permutations=min(req.n_permutations, 1000) if PUBLIC else req.n_permutations,
        strategies=req.strategies,
    )
    rep = run_research(close, cfg, source=req.source)
    _remember(_reports, rep["id"], rep)
    try:
        REPORTS.mkdir(parents=True, exist_ok=True)
        (REPORTS / f"{rep['id']}.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
        (REPORTS / f"{rep['id']}.md").write_text(report_markdown(rep), encoding="utf-8")
    except (OSError, UnicodeError):
        pass  # att spara till disk är en bonus, inte ett krav
    return rep


@app.get("/api/research")
def list_research():
    return [{"id": r["id"], "created": r["created"], "source": r["source"],
             "verdict": r["summary"]["verdict"]} for r in _reports.values()]


@app.get("/api/research/{rid}")
def get_research(rid: str):
    if not ID_RE.fullmatch(rid):
        raise HTTPException(404, "Rapporten finns inte")
    if rid not in _reports:
        path = REPORTS / f"{rid}.json"
        if not path.exists():
            raise HTTPException(404, "Rapporten finns inte")
        _reports[rid] = json.loads(path.read_text(encoding="utf-8"))
    return _reports[rid]


@app.post("/api/paper")
def paper_start(req: PaperRequest):
    if req.strategy not in STRATEGIES:
        raise HTTPException(400, f"Okänd strategi: {req.strategy}")
    close = _load(req.source, req.start)
    try:
        acc = PaperAccount(close, req.strategy, req.params, req.start_date, req.capital,
                           Costs(req.commission_bps, req.slippage_bps), source=req.source)
    except TypeError as exc:
        raise HTTPException(400, f"Fel parametrar för strategin: {exc}") from exc
    _remember(_sessions, acc.id, acc)
    return acc.state()


@app.post("/api/paper/{sid}/step")
def paper_step(sid: str, req: StepRequest):
    acc = _sessions.get(sid)
    if acc is None:
        raise HTTPException(404, "Demokontot finns inte")
    with _lock:
        return acc.step(req.days)


@app.get("/api/paper/{sid}")
def paper_state(sid: str):
    acc = _sessions.get(sid)
    if acc is None:
        raise HTTPException(404, "Demokontot finns inte")
    return acc.state()
