"""Market-regime gates that decide whether *new* entries are allowed today."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class RegimeInputs:
    spy_change_pct: Optional[float] = None  # session % change, e.g. 0.8 for +0.8%
    qqq_change_pct: Optional[float] = None
    bull_count: Optional[int] = None  # names in the universe classified bullish
    bear_count: Optional[int] = None
    vix_delta_balance: Optional[float] = None  # dealer delta balance on VIX options
    hyg_bearish: Optional[bool] = None  # credit overlay


@dataclass
class Regime:
    gates: dict[str, Optional[bool]]
    passed: int
    notes: list[str] = field(default_factory=list)

    def allows(self, track: str, strong: bool) -> bool:
        if track == "B-CONT":
            return self.passed == 3
        if track == "P2P":
            return self.passed == 3 or (self.passed == 2 and strong)
        return False


def evaluate_regime(x: RegimeInputs, basket_min: float = 0.5, bull_bear_min: float = 3.0) -> Regime:
    basket = None
    moves = [m for m in (x.spy_change_pct, x.qqq_change_pct) if m is not None]
    if moves:
        basket = any(m > basket_min for m in moves)
    ratio = None
    if x.bull_count is not None and x.bear_count is not None:
        ratio = x.bull_count / max(x.bear_count, 1)
    gates = {
        "basket (SPY or QQQ > +0.5%)": basket,
        "bull:bear > 3.0": None if ratio is None else ratio > bull_bear_min,
        "VIX dealer delta negative": None if x.vix_delta_balance is None else x.vix_delta_balance < 0,
    }
    notes = []
    if ratio is not None:
        notes.append(f"bull:bear = {ratio:.2f}")
    if any(v is None for v in gates.values()):
        notes.append("missing regime input counts as a failed gate")
    if x.hyg_bearish:
        notes.append("HYG bearish while equities bid: size new entries smaller")
    return Regime(gates, sum(1 for v in gates.values() if v), notes)
