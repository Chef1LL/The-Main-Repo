"""The signal: long a product while its daily close is above its N-day average,
sized so the position's realized volatility is about ``target_vol``; flat otherwise.

Pure functions over a list of daily closes (oldest first), shared by the live
engine and the backtest so both trade exactly the same rule.
"""
from __future__ import annotations

import math
import statistics

from .config import StrategyConfig


def realized_vol(closes: list[float], days: int) -> float | None:
    if len(closes) < days + 1:
        return None
    rets = [closes[i] / closes[i - 1] - 1 for i in range(len(closes) - days, len(closes))]
    sd = statistics.pstdev(rets)
    return sd * math.sqrt(365) if sd > 0 else None


def target_weight(closes: list[float], s: StrategyConfig) -> tuple[float, str]:
    """Return (weight of the sleeve to hold, 0..max_weight) and a short reason."""
    need = max(s.sma_days, s.vol_days + 1)
    if len(closes) < need:
        return 0.0, f"only {len(closes)} closes, need {need}"
    sma = sum(closes[-s.sma_days:]) / s.sma_days
    last = closes[-1]
    if last <= sma:
        return 0.0, f"close {last:,.2f} <= {s.sma_days}d avg {sma:,.2f}: flat"
    vol = realized_vol(closes, s.vol_days)
    if vol is None:
        return 0.0, "no volatility estimate"
    w = min(s.max_weight, s.target_vol / vol)
    return w, f"close {last:,.2f} > {s.sma_days}d avg {sma:,.2f}, vol {vol:.0%}: hold {w:.0%}"


def needs_trade(target: float, current: float, band: float) -> bool:
    """Trade when the gap exceeds the band, and always when the target is flat but we hold some."""
    if target == 0.0 and current > 1e-9:
        return True
    return abs(target - current) > band
