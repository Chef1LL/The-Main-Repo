"""Optional free data source: Yahoo Finance via ``yfinance`` (pip install yfinance).

Yahoo's open interest updates once a day and its IVs are noisy; it is fine
for learning the workflow, not a substitute for a paid GEX feed (the post used
GammaEdge and Tanuki) or broker chains. Run this after the close.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from .io import save_bars, save_chain
from .models import Bar, ChainSnapshot, OptionContract


def fetch(tickers: list[str], out_dir: str | Path, max_expiries: int = 6, asof: date | None = None) -> list[str]:
    import yfinance as yf  # imported lazily so the rest of the package has no hard dependency

    asof = asof or date.today()
    out = Path(out_dir)
    done = []
    for t in tickers:
        tk = yf.Ticker(t)
        hist = tk.history(period="14mo", auto_adjust=False)
        if hist.empty:
            continue
        bars = [Bar(ix.date(), float(r.Open), float(r.High), float(r.Low), float(r.Close), float(r.Volume))
                for ix, r in hist.iterrows()]
        save_bars(bars, out / "bars" / f"{t.upper()}.csv")
        spot = bars[-1].close
        contracts = []
        for exp in list(tk.options)[:max_expiries]:
            ch = tk.option_chain(exp)
            for right, df in (("C", ch.calls), ("P", ch.puts)):
                for r in df.itertuples():
                    oi = getattr(r, "openInterest", 0) or 0
                    if oi != oi:  # NaN
                        oi = 0
                    contracts.append(OptionContract(
                        strike=float(r.strike), right=right, expiry=date.fromisoformat(exp),
                        open_interest=float(oi), iv=float(r.impliedVolatility) or None,
                        bid=float(r.bid), ask=float(r.ask), volume=float(r.volume or 0) if r.volume == r.volume else 0,
                    ))
        save_chain(ChainSnapshot(t.upper(), asof, spot, contracts),
                   out / "chains" / asof.isoformat() / f"{t.upper()}.json")
        done.append(t.upper())
    return done
