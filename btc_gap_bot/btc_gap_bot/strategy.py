"""Fade vs continuation evaluation with explicit entry, invalidation and target.

Rules for an UP gap (mirror for down):

CONTINUATION (trade with the gap), all must hold:
  * trend aligned: EMA slope > 0 and close > EMA
  * participation: volume ratio >= ``volume_confirm_ratio``
  * strong close: close in top ``strong_close_frac`` of the bar range
  * not over-extended: gap size <= ``continuation_max_atr`` ATRs
  Entry: post-only LIMIT at the gap-zone midpoint (buy the pullback), maker fee.
  Invalidation: zone_low - ``stop_buffer_atr`` * ATR (the gap fully fills => thesis dead).
  Target: entry + ``reward_risk`` * (entry - stop).

FADE (trade against the gap), gap >= ``fade_min_atr`` ATRs and at least one of:
  * counter-trend, * weak volume, * rejection close (bottom half of range)
  Entry: MARKET at next bar open (taker fee).
  Invalidation: bar extreme + ``stop_buffer_atr`` * ATR (new high => gap is not filling).
  Target: ``fill_level`` (the pre-gap price, i.e. a full gap fill).

Signals whose reward:risk after fees is below ``min_reward_risk_after_fees`` are rejected.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import List, Optional, Tuple, Union

from .config import BotConfig
from .gaps import Gap
from .sizing import net_reward_risk


@dataclass
class Signal:
    side: str               # "long" | "short"
    mode: str               # "fade" | "continuation"
    entry_type: str         # "limit" | "market"
    entry_price: float
    entry_zone: Tuple[float, float]
    stop: float
    take_profit: float
    rr_net: float
    confidence: float
    gap: Gap
    reasons: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["gap"] = self.gap.to_dict()
        return d


@dataclass
class Rejection:
    gap: Gap
    reason: str

    def to_dict(self) -> dict:
        return {"gap": self.gap.to_dict(), "reason": self.reason}


def _confidence(mode: str, gap: Gap, rr: float, cfg: BotConfig) -> float:
    c = 0.45 if mode == "continuation" else 0.40
    if mode == "continuation":
        c += min(0.15, 0.05 * (gap.vol_ratio - cfg.volume_confirm_ratio))
    else:
        c += 0.10 if not gap.trend_aligned else 0.0
        c += 0.05 if gap.vol_ratio < 1.0 else 0.0
    c += min(0.15, 0.05 * (rr - cfg.min_reward_risk_after_fees))
    c += 0.05 if gap.kind == "fvg" else 0.0
    return round(max(0.05, min(0.85, c)), 3)


def evaluate_gap(gap: Gap, atr_value: float, cfg: BotConfig) -> Union[Signal, Rejection]:
    up = gap.direction == "up"
    strong_close = gap.close_location >= 1 - cfg.strong_close_frac if up else gap.close_location <= cfg.strong_close_frac
    rejection_close = gap.close_location <= 0.5 if up else gap.close_location >= 0.5
    vol_ok = gap.vol_ratio >= cfg.volume_confirm_ratio
    buf = cfg.stop_buffer_atr * atr_value

    if gap.trend_aligned and vol_ok and strong_close and gap.size_atr <= cfg.continuation_max_atr:
        mode, side = "continuation", ("long" if up else "short")
        entry = (gap.zone_low + gap.zone_high) / 2
        stop = gap.zone_low - buf if up else gap.zone_high + buf
        tp = entry + cfg.reward_risk * (entry - stop)
        entry_type, maker = "limit", True
        zone = (min(entry, gap.zone_high if up else gap.zone_low), max(entry, gap.zone_high if up else gap.zone_low))
        reasons = ["trend aligned", f"volume x{gap.vol_ratio:.2f}", "strong close",
                   f"gap {gap.size_atr:.2f} ATR <= {cfg.continuation_max_atr}"]
    elif gap.size_atr >= cfg.fade_min_atr and (not gap.trend_aligned or not vol_ok or rejection_close):
        mode, side = "fade", ("short" if up else "long")
        entry = gap.close
        stop = gap.extreme + buf if up else gap.extreme - buf
        tp = gap.fill_level
        entry_type, maker = "market", False
        zone = (min(entry, gap.extreme), max(entry, gap.extreme))
        reasons = [f"gap {gap.size_atr:.2f} ATR >= {cfg.fade_min_atr}"]
        if not gap.trend_aligned:
            reasons.append("counter-trend")
        if not vol_ok:
            reasons.append(f"weak volume x{gap.vol_ratio:.2f}")
        if rejection_close:
            reasons.append("rejection close")
    else:
        return Rejection(gap, "no fade/continuation setup")

    if (side == "long" and not (stop < entry < tp)) or (side == "short" and not (tp < entry < stop)):
        return Rejection(gap, "target/stop on wrong side of entry")
    rr = net_reward_risk(entry, stop, tp, cfg, entry_is_maker=maker, target_is_maker=True)
    if rr < cfg.min_reward_risk_after_fees:
        return Rejection(gap, f"reward:risk after fees {rr:.2f} < {cfg.min_reward_risk_after_fees}")
    return Signal(side, mode, entry_type, float(entry), (float(zone[0]), float(zone[1])), float(stop),
                  float(tp), round(rr, 3), _confidence(mode, gap, rr, cfg), gap, reasons)


def best_signal(gaps: List[Gap], atr_value: float, cfg: BotConfig) -> Tuple[Optional[Signal], List[Rejection]]:
    """Evaluate every gap on the bar; return the highest-confidence signal and all rejections."""
    signals, rejections = [], []
    for g in gaps:
        r = evaluate_gap(g, atr_value, cfg)
        (signals if isinstance(r, Signal) else rejections).append(r)
    if not signals:
        return None, rejections
    signals.sort(key=lambda s: (s.confidence, s.rr_net), reverse=True)
    # conflicting directions on the same bar -> stand aside
    if len({s.side for s in signals}) > 1:
        rejections.extend(Rejection(s.gap, "conflicting signals on same bar") for s in signals)
        return None, rejections
    return signals[0], rejections
