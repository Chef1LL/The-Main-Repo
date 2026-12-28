"""Gap detection.

BTC trades 24/7, so classic session "open gaps" are rare on Coinbase spot. The
detector therefore supports four kinds of gap, each measured as a price zone:

* ``open_gap``  - bar opens away from the previous close (exchange outages, thin books)
* ``impulse``   - a single bar moves close-to-close by more than the threshold,
                  leaving an un-traded "air pocket" that fades often target
* ``fvg``       - three-bar fair-value gap: low[i] > high[i-2] (up) or
                  high[i] < low[i-2] (down); the zone between never traded
* ``cross_exchange`` - Coinbase price vs a reference venue (live only)

A gap qualifies when its size passes the [X]% and/or $[Y] thresholds
(``gap_threshold_mode``).
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import List, Optional

import pandas as pd

from .config import BotConfig


@dataclass
class Gap:
    kind: str
    direction: str          # "up" or "down"
    bar_index: int
    bar_time: str
    zone_low: float
    zone_high: float
    fill_level: float       # price at which the gap counts as fully filled
    extreme: float          # bar high for up gaps, bar low for down gaps
    close: float
    size_abs: float
    size_pct: float
    size_atr: float
    vol_ratio: float
    trend_aligned: bool
    close_location: float   # 0 = closed at bar low, 1 = at bar high

    def to_dict(self) -> dict:
        return asdict(self)


def passes_threshold(size_abs: float, size_pct: float, cfg: BotConfig) -> bool:
    p = size_pct >= cfg.gap_pct_threshold
    a = size_abs >= cfg.gap_abs_threshold
    return {"pct": p, "abs": a, "either": p or a, "both": p and a}[cfg.gap_threshold_mode]


def _nan(x: float) -> bool:
    return x is None or (isinstance(x, float) and math.isnan(x))


def detect_at(df: pd.DataFrame, i: int, cfg: BotConfig) -> List[Gap]:
    """Detect qualifying gaps that complete on closed bar ``i`` (df must have features)."""
    if i < 2:
        return []
    o, h, l, c = (df[k].iat[i] for k in ("open", "high", "low", "close"))
    pc = df["close"].iat[i - 1]
    a = df["atr"].iat[i]
    if _nan(a) or a <= 0:
        return []
    vr = df["vol_ratio"].iat[i]
    vr = 1.0 if _nan(vr) else float(vr)
    slope = df["ema_slope"].iat[i]
    ema_v = df["ema"].iat[i]
    rng = h - l
    loc = 0.5 if rng <= 0 else (c - l) / rng
    t = str(df.index[i])

    def make(kind, direction, zlo, zhi, fill):
        size = zhi - zlo
        if size <= 0:
            return None
        pct = size / fill
        if not passes_threshold(size, pct, cfg):
            return None
        up = direction == "up"
        aligned = (not _nan(slope)) and (not _nan(ema_v)) and (
            (slope > 0 and c > ema_v) if up else (slope < 0 and c < ema_v)
        )
        return Gap(kind, direction, i, t, float(zlo), float(zhi), float(fill),
                   float(h if up else l), float(c), float(size), float(pct),
                   float(size / a), vr, bool(aligned), float(loc))

    out: List[Optional[Gap]] = []
    if "open_gap" in cfg.detectors:
        if o > pc:
            out.append(make("open_gap", "up", pc, o, pc))
        elif o < pc:
            out.append(make("open_gap", "down", o, pc, pc))
    if "impulse" in cfg.detectors:
        if c > pc:
            out.append(make("impulse", "up", pc, c, pc))
        elif c < pc:
            out.append(make("impulse", "down", c, pc, pc))
    if "fvg" in cfg.detectors:
        h2, l2 = df["high"].iat[i - 2], df["low"].iat[i - 2]
        if l > h2:
            out.append(make("fvg", "up", h2, l, h2))
        elif h < l2:
            out.append(make("fvg", "down", h, l2, l2))
    return [g for g in out if g is not None]


def detect_cross_exchange(coinbase_price: float, reference_price: float, atr_value: float,
                          cfg: BotConfig, bar_time: str = "") -> Optional[Gap]:
    """Cross-venue spread as a gap. Direction is Coinbase relative to the reference."""
    if not cfg.cross_exchange_enabled or reference_price <= 0 or atr_value <= 0:
        return None
    spread = coinbase_price - reference_price
    pct = abs(spread) / reference_price
    if pct < cfg.cross_exchange_min_spread_pct:
        return None
    up = spread > 0
    lo, hi = sorted((coinbase_price, reference_price))
    return Gap("cross_exchange", "up" if up else "down", -1, bar_time, lo, hi, reference_price,
               coinbase_price, coinbase_price, abs(spread), pct, abs(spread) / atr_value,
               1.0, False, 1.0 if up else 0.0)
