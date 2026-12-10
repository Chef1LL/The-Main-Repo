"""Price-history helpers: Minervini trend-template score and the spike-crash check."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

from .models import Bar


def _sma(values: Sequence[float], n: int, end: Optional[int] = None) -> Optional[float]:
    end = len(values) if end is None else end
    if end < n:
        return None
    window = values[end - n:end]
    return sum(window) / n


@dataclass
class TrendTemplate:
    score: int  # 0..100, 100 = every criterion met (the post's "Minervini >= 100")
    checks: dict[str, bool]


def minervini_score(bars: Sequence[Bar]) -> TrendTemplate:
    """Mark Minervini's trend template, the 7 price-only criteria.

    The post never defines its "Minervini momentum score" scale; this uses the
    share of criteria met, scaled to 100, so ">= 100" means a full pass. The 8th
    criterion (relative-strength rank >= 70) needs a whole universe and is left out.
    """
    closes = [b.close for b in bars]
    if len(closes) < 220:
        return TrendTemplate(0, {"enough_history": False})
    px = closes[-1]
    s50, s150, s200 = _sma(closes, 50), _sma(closes, 150), _sma(closes, 200)
    s200_month_ago = _sma(closes, 200, len(closes) - 21)
    year = bars[-252:]
    lo52 = min(b.low for b in year)
    hi52 = max(b.high for b in year)
    checks = {
        "price_above_150_and_200": px > s150 and px > s200,
        "sma150_above_sma200": s150 > s200,
        "sma200_rising_1m": s200_month_ago is not None and s200 > s200_month_ago,
        "sma50_above_150_and_200": s50 > s150 and s50 > s200,
        "price_above_sma50": px > s50,
        "30pct_above_52w_low": px >= 1.30 * lo52,
        "within_25pct_of_52w_high": px >= 0.75 * hi52,
    }
    return TrendTemplate(round(100 * sum(checks.values()) / len(checks)), checks)


@dataclass
class SpikeCrash:
    hit: bool
    spike_day: Optional[str] = None
    spike_high: Optional[float] = None
    drawdown: Optional[float] = None


def spike_crash(
    bars: Sequence[Bar],
    target: Optional[float],
    lookback: int = 120,
    window: int = 5,
    crash_pct: float = 0.15,
    crash_within: int = 10,
    near_pct: float = 0.02,
) -> SpikeCrash:
    """Is ``target`` sitting at a prior spike high that was sold hard afterwards?

    A spike high is a local maximum (highest high within +/- ``window`` bars)
    followed, within ``crash_within`` bars, by a close at least ``crash_pct``
    below it. If the +GEX target is within ``near_pct`` of such a high, the post
    treats it as a level where supply already showed up and blocks the trade.
    """
    if target is None or len(bars) < 2 * window + 1:
        return SpikeCrash(False)
    recent = list(bars[-lookback:])
    for i in range(window, len(recent) - window):
        h = recent[i].high
        if h < max(b.high for b in recent[i - window:i + window + 1]):
            continue
        after = recent[i + 1:i + 1 + crash_within]
        if not after:
            continue
        worst = min(b.close for b in after)
        dd = (h - worst) / h
        if dd >= crash_pct and abs(target - h) / h <= near_pct:
            return SpikeCrash(True, recent[i].day.isoformat(), h, dd)
    return SpikeCrash(False)
