"""Synthetic chains and bars so the pipeline can be run and tested offline.

Nothing here is market data. It exists to exercise the code paths.
"""
from __future__ import annotations

import math
import random
from datetime import date, timedelta

from . import greeks
from .models import Bar, ChainSnapshot, OptionContract


def make_chain(
    symbol: str,
    asof: date,
    spot: float,
    call_wall: float,
    put_wall: float,
    call_oi: float = 30_000,
    put_oi: float = 12_000,
    iv: float = 0.40,
    step: float | None = None,
) -> ChainSnapshot:
    step = step or max(0.5, round(spot * 0.01 * 2) / 2)
    strikes = [round(spot * 0.7 + i * step, 2) for i in range(int(spot * 0.6 / step) + 1)]
    contracts = []
    for dte in (7, 21, 45):
        exp = asof + timedelta(days=dte)
        t = dte / 365
        for k in strikes:
            for right, wall, base in (("C", call_wall, call_oi), ("P", put_wall, put_oi)):
                width = spot * 0.04
                oi = base * math.exp(-((k - wall) / width) ** 2) + base * 0.03
                skew_iv = iv * (1 + 0.25 * max(0.0, (spot - k) / spot))
                px = greeks.price(spot, k, t, skew_iv, right)
                spread = max(0.02, px * 0.03)
                contracts.append(OptionContract(
                    strike=k, right=right, expiry=exp, open_interest=round(oi), iv=round(skew_iv, 4),
                    bid=round(max(px - spread / 2, 0.01), 2), ask=round(px + spread / 2, 2),
                ))
    return ChainSnapshot(symbol, asof, spot, contracts)


def make_bars(end: date, start_price: float, end_price: float, n: int = 260, vol: float = 0.02,
              seed: int = 7, spike_at: int | None = None) -> list[Bar]:
    rng = random.Random(seed)
    drift = math.log(end_price / start_price) / n
    px = start_price
    bars = []
    day = end - timedelta(days=int(n * 7 / 5))
    i = 0
    while len(bars) < n:
        day += timedelta(days=1)
        if day.weekday() >= 5:
            continue
        r = drift + rng.gauss(0, vol)
        if spike_at is not None and len(bars) == spike_at:
            r += 0.25
        if spike_at is not None and spike_at < len(bars) <= spike_at + 4:
            r -= 0.07
        o = px
        px = px * math.exp(r)
        hi = max(o, px) * (1 + abs(rng.gauss(0, vol / 2)))
        lo = min(o, px) * (1 - abs(rng.gauss(0, vol / 2)))
        bars.append(Bar(day, round(o, 2), round(hi, 2), round(lo, 2), round(px, 2), 1e6))
        i += 1
    # pin the final close
    last = bars[-1]
    scale = end_price / last.close
    return [Bar(b.day, round(b.open * scale, 2), round(b.high * scale, 2), round(b.low * scale, 2),
                round(b.close * scale, 2), b.volume) for b in bars]
