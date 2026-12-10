"""Load and save chains, price bars and positions.

Chain JSON (one file per underlying per day, e.g. ``chains/2026-12-09/NVDA.json``)::

    {"underlying": "NVDA", "asof": "2026-12-09", "spot": 182.4,
     "contracts": [{"strike": 185, "right": "C", "expiry": "2027-01-15",
                    "open_interest": 41200, "iv": 0.42, "bid": 7.1, "ask": 7.3,
                    "delta": 0.48, "gamma": 0.017}, ...]}

``oi`` / ``openInterest`` and ``impliedVolatility`` are accepted as aliases so
yfinance, Questrade or IBKR exports can be dropped in with little massaging.

Bars CSV (``bars/NVDA.csv``): ``date,open,high,low,close,volume``.
"""
from __future__ import annotations

import csv
import json
from datetime import date
from pathlib import Path
from typing import Any

from .exits import Position
from .models import Bar, ChainSnapshot, OptionContract

_ALIASES = {
    "open_interest": ("open_interest", "oi", "openInterest", "OpenInterest"),
    "iv": ("iv", "impliedVolatility", "volatility", "IV"),
    "right": ("right", "type", "putCall", "option_type"),
    "expiry": ("expiry", "expiration", "expirationDate", "expiryDate"),
}


def _pick(d: dict, key: str, default=None):
    for k in _ALIASES.get(key, (key,)):
        if k in d and d[k] not in (None, ""):
            return d[k]
    return default


def _f(v):
    try:
        return None if v in (None, "") else float(v)
    except (TypeError, ValueError):
        return None


def _right(v: Any) -> str:
    s = str(v).strip().upper()
    return "C" if s.startswith("C") else "P"


def _date(v: Any) -> date:
    return date.fromisoformat(str(v)[:10])


def contract_from_dict(d: dict) -> OptionContract:
    iv = _f(_pick(d, "iv"))
    if iv is not None and iv > 5:  # given in percent
        iv /= 100
    return OptionContract(
        strike=float(d["strike"]), right=_right(_pick(d, "right")), expiry=_date(_pick(d, "expiry")),
        open_interest=_f(_pick(d, "open_interest")) or 0.0, iv=iv,
        gamma=_f(d.get("gamma")), delta=_f(d.get("delta")), bid=_f(d.get("bid")), ask=_f(d.get("ask")),
        volume=_f(d.get("volume")), symbol=d.get("symbol"),
    )


def load_chain(path: str | Path) -> ChainSnapshot:
    raw = json.loads(Path(path).read_text())
    return ChainSnapshot(
        underlying=raw["underlying"].upper(), asof=_date(raw["asof"]), spot=float(raw["spot"]),
        contracts=[contract_from_dict(c) for c in raw["contracts"]],
        rate=float(raw.get("rate", 0.04)), dividend_yield=float(raw.get("dividend_yield", 0.0)),
    )


def save_chain(snap: ChainSnapshot, path: str | Path) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps({
        "underlying": snap.underlying, "asof": snap.asof.isoformat(), "spot": snap.spot,
        "rate": snap.rate, "dividend_yield": snap.dividend_yield,
        "contracts": [{
            "strike": c.strike, "right": c.right, "expiry": c.expiry.isoformat(),
            "open_interest": c.open_interest, "iv": c.iv, "gamma": c.gamma, "delta": c.delta,
            "bid": c.bid, "ask": c.ask, "volume": c.volume,
        } for c in snap.contracts],
    }))


def load_bars(path: str | Path) -> list[Bar]:
    p = Path(path)
    if not p.exists():
        return []
    out = []
    with p.open() as fh:
        for r in csv.DictReader(fh):
            r = {k.lower(): v for k, v in r.items()}
            out.append(Bar(_date(r["date"]), float(r["open"]), float(r["high"]), float(r["low"]),
                           float(r["close"]), float(r.get("volume") or 0)))
    out.sort(key=lambda b: b.day)
    return out


def save_bars(bars: list[Bar], path: str | Path) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with Path(path).open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["date", "open", "high", "low", "close", "volume"])
        for b in bars:
            w.writerow([b.day.isoformat(), b.open, b.high, b.low, b.close, b.volume])


def load_positions(path: str | Path) -> list[Position]:
    raw = json.loads(Path(path).read_text())
    return [Position(
        symbol=p["symbol"].upper(), entry_date=_date(p["entry_date"]), entry_price=float(p["entry_price"]),
        p_trans=float(p["p_trans"]), n_trans=float(p["n_trans"]), t1=float(p["t1"]),
        t2=_f(p.get("t2")), locked=bool(p.get("locked", False)),
    ) for p in raw]


def fill_missing_iv(snap: ChainSnapshot) -> ChainSnapshot:
    """Back out IV from the mid price for contracts that arrived without it
    (Questrade returns null greeks outside market hours, for example)."""
    from dataclasses import replace
    from . import greeks

    out = []
    for c in snap.contracts:
        if not c.iv and c.mid:
            t = max((c.expiry - snap.asof).days, 0.5) / 365
            iv = greeks.implied_vol(c.mid, snap.spot, c.strike, t, c.right, snap.rate, snap.dividend_yield)
            c = replace(c, iv=iv)
        out.append(c)
    snap.contracts = out
    return snap


def from_questrade(pages: list[dict], underlying: str, asof: date, spot: float) -> ChainSnapshot:
    """Convert ``get_option_chain`` results from the Questrade connector
    (called with includeQuotes / includeGreeks) into a ChainSnapshot."""
    contracts = []
    for page in pages:
        for o in page.get("options", []):
            q = o.get("quote") or {}
            g = o.get("greeks") or {}
            iv = _f(g.get("impliedVolatility"))
            if iv is not None and iv > 5:
                iv /= 100
            contracts.append(OptionContract(
                strike=float(o["strikePrice"]), right=_right(o["type"]),
                expiry=_date(o["expiryDateTime"]), open_interest=_f(q.get("openInterest")) or 0.0,
                iv=iv, gamma=_f(g.get("gamma")), delta=_f(g.get("delta")),
                bid=_f(q.get("bidPrice")), ask=_f(q.get("askPrice")), volume=_f(q.get("volume")),
                symbol=o.get("securityUuid"),
            ))
    return fill_missing_iv(ChainSnapshot(underlying.upper(), asof, spot, contracts))
