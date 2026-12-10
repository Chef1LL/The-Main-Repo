"""Gamma-exposure (GEX) profile and key levels from an option chain.

Convention (the common "naive dealer" model used by SpotGamma, GammaEdge,
Tanuki and most retail GEX tools): customers are assumed to be net long calls
and net long puts, so dealers are short both. Dealer $-gamma per 1% move is

    GEX_k = sign * gamma_k * OI_k * 100 * S^2 * 0.01,  sign = +1 calls, -1 puts

That assumption is the single biggest weakness of all GEX data: real dealer
positioning is unknown (covered calls, put-writing, spreads break it). Treat
every level here as a model output, not a fact about the market.

pTrans / nTrans are GammaEdge vocabulary. Their formula is proprietary, so here
they are approximated as the spot prices, either side of the gamma flip, where
the re-priced total GEX curve first reaches +/- ``transition_frac`` of its
largest absolute value, i.e. where the market moves from "near the flip" into
clearly positive / clearly negative gamma.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Optional

from . import greeks
from .models import ChainSnapshot, GexLevels, OptionContract

CONTRACT_MULTIPLIER = 100


def _years(snapshot: ChainSnapshot, c: OptionContract) -> float:
    days = (c.expiry - snapshot.asof).days
    return max(days, 0.5) / 365.0


def _gamma_at(snapshot: ChainSnapshot, c: OptionContract, s: float) -> float:
    if c.iv:
        return greeks.gamma(s, c.strike, _years(snapshot, c), c.iv, snapshot.rate, snapshot.dividend_yield)
    if c.gamma is not None and s == snapshot.spot:
        return c.gamma
    return 0.0


def _delta_of(snapshot: ChainSnapshot, c: OptionContract) -> float:
    if c.delta is not None:
        return c.delta
    if c.iv:
        return greeks.delta(snapshot.spot, c.strike, _years(snapshot, c), c.iv, c.right,
                            snapshot.rate, snapshot.dividend_yield)
    return 0.0


def usable_contracts(snapshot: ChainSnapshot, max_dte: int = 60) -> list[OptionContract]:
    out = []
    for c in snapshot.contracts:
        dte = (c.expiry - snapshot.asof).days
        if dte < 0 or dte > max_dte or c.open_interest <= 0:
            continue
        if not c.iv and c.gamma is None:
            continue
        out.append(c)
    return out


def total_gex_at(snapshot: ChainSnapshot, contracts: list[OptionContract], s: float) -> float:
    tot = 0.0
    for c in contracts:
        sign = 1.0 if c.right == "C" else -1.0
        tot += sign * _gamma_at(snapshot, c, s) * c.open_interest * CONTRACT_MULTIPLIER * s * s * 0.01
    return tot


def _weighted_centre(pairs: list[tuple[float, float]]) -> Optional[float]:
    w = sum(oi for _, oi in pairs)
    if w <= 0:
        return None
    return sum(k * oi for k, oi in pairs) / w


def compute_levels(
    snapshot: ChainSnapshot,
    max_dte: int = 60,
    transition_frac: float = 0.10,
    grid_width: float = 0.30,
    grid_points: int = 241,
) -> GexLevels:
    spot = snapshot.spot
    contracts = usable_contracts(snapshot, max_dte)

    strike_gex: dict[float, float] = defaultdict(float)
    call_gex = put_gex = 0.0
    call_delta_oi = put_delta_oi = 0.0
    puts: list[tuple[float, float]] = []
    calls: list[tuple[float, float]] = []
    total_oi = 0.0
    for c in contracts:
        g = _gamma_at(snapshot, c, spot) * c.open_interest * CONTRACT_MULTIPLIER * spot * spot * 0.01
        d = abs(_delta_of(snapshot, c)) * c.open_interest
        total_oi += c.open_interest
        if c.right == "C":
            strike_gex[c.strike] += g
            call_gex += g
            call_delta_oi += d
            calls.append((c.strike, c.open_interest))
        else:
            strike_gex[c.strike] -= g
            put_gex += g
            put_delta_oi += d
            puts.append((c.strike, c.open_interest))

    # Re-priced GEX curve across hypothetical spot prices (needs IV).
    zero_gex = p_trans = n_trans = None
    if any(c.iv for c in contracts):
        lo, hi = spot * (1 - grid_width), spot * (1 + grid_width)
        grid = [lo + (hi - lo) * i / (grid_points - 1) for i in range(grid_points)]
        curve = [total_gex_at(snapshot, contracts, s) for s in grid]
        peak = max((abs(v) for v in curve), default=0.0)
        if peak > 0:
            crossings = []
            for i in range(1, len(grid)):
                a, b = curve[i - 1], curve[i]
                if (a < 0 <= b) or (a >= 0 > b):
                    # linear interpolation of the root
                    x = grid[i - 1] + (grid[i] - grid[i - 1]) * (-a / (b - a)) if b != a else grid[i]
                    crossings.append(x)
            if crossings:
                zero_gex = min(crossings, key=lambda x: abs(x - spot))
            thr = transition_frac * peak
            pivot = zero_gex
            above = [s for s, v in zip(grid, curve) if v >= thr and (pivot is None or s >= pivot)]
            below = [s for s, v in zip(grid, curve) if v <= -thr and (pivot is None or s <= pivot)]
            p_trans = min(above) if above else None
            n_trans = max(below) if below else None
    else:
        # Fallback without IV: cumulative strike GEX sign change.
        run = 0.0
        prev = None
        for k in sorted(strike_gex):
            nxt = run + strike_gex[k]
            if prev is not None and run < 0 <= nxt:
                zero_gex = k
            run, prev = nxt, k

    pos_above = {k: v for k, v in strike_gex.items() if k > spot and v > 0}
    plus_gex = max(pos_above, key=pos_above.get) if pos_above else None
    plus_gex_next = None
    if plus_gex is not None:
        further = {k: v for k, v in pos_above.items() if k > plus_gex}
        plus_gex_next = max(further, key=further.get) if further else None
    neg = {k: v for k, v in strike_gex.items() if v < 0}
    minus_gex = min(neg, key=neg.get) if neg else None

    denom = call_delta_oi + put_delta_oi
    return GexLevels(
        spot=spot,
        zero_gex=zero_gex,
        p_trans=p_trans,
        n_trans=n_trans,
        plus_gex=plus_gex,
        plus_gex_next=plus_gex_next,
        minus_gex=minus_gex,
        cotmp=_weighted_centre(puts),
        cotmc=_weighted_centre(calls),
        total_gex=call_gex - put_gex,
        call_gex=call_gex,
        put_gex=put_gex,
        delta_balance=((call_delta_oi - put_delta_oi) / denom) if denom > 0 else 0.0,
        total_oi=total_oi,
        strike_gex=dict(sorted(strike_gex.items())),
    )
