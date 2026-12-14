"""Kommandorad.

  python -m trader_ninos research --source SPY --start 1995-01-01
  python -m trader_ninos research --source synthetic:trend
  python -m trader_ninos serve --port 8000
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .data import get_prices
from .research import ResearchConfig, report_markdown, run_research


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="trader_ninos", description="Trader Ninos")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("research", help="testa alla strategier på en datakälla")
    r.add_argument("--source", default="synthetic", help="ticker, synthetic, synthetic:trend eller fil.csv")
    r.add_argument("--start", default="1995-01-01")
    r.add_argument("--commission-bps", type=float, default=3.0)
    r.add_argument("--slippage-bps", type=float, default=5.0)
    r.add_argument("--permutations", type=int, default=500)
    r.add_argument("--min-oos-sharpe", type=float, default=0.5)
    r.add_argument("--out", default="reports")

    s = sub.add_parser("serve", help="starta webbdashboarden")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)

    a = ap.parse_args(argv)
    # Windows-konsoler klarar inte alltid tecken som ≈; byt ut dem i stället för att krascha
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    if a.cmd == "serve":
        import uvicorn
        uvicorn.run("trader_ninos.api:app", host=a.host, port=a.port)
        return

    cfg = ResearchConfig(commission_bps=a.commission_bps, slippage_bps=a.slippage_bps,
                         n_permutations=a.permutations, min_oos_sharpe=a.min_oos_sharpe)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    sources = [s.strip() for s in a.source.split(",") if s.strip()]
    totals = []
    for src in sources:
        print(f"\n=== {src} ===")
        close = get_prices(src, start=a.start)
        rep = run_research(close, cfg, source=src, progress=lambda m: print("…", m))
        (out / f"{rep['id']}.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
        md = report_markdown(rep)
        (out / f"{rep['id']}.md").write_text(md, encoding="utf-8")
        print(md)
        print(f"Sparat: {out / rep['id']}.json och .md")
        totals.append((src, rep["data"], rep["summary"]))
    if len(totals) > 1:
        print("\n=== Sammanställning ===")
        for src, d, s in totals:
            print(f"{src:>10}: {d['start']} – {d['end']} ({d['years']} år), "
                  f"{s['n_passed']} av {s['n_variants']} godkända")
        print(f"Totalt: {sum(s['n_passed'] for *_, s in totals)} av "
              f"{sum(s['n_variants'] for *_, s in totals)} testade varianter klarade alla krav")


if __name__ == "__main__":
    main()
