"""Plain data containers used across the screener."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Literal, Optional

Right = Literal["C", "P"]


@dataclass(frozen=True)
class OptionContract:
    strike: float
    right: Right
    expiry: date
    open_interest: float
    iv: Optional[float] = None  # annualised, e.g. 0.45
    gamma: Optional[float] = None  # per 1.00 move in the underlying, per share
    delta: Optional[float] = None
    bid: Optional[float] = None
    ask: Optional[float] = None
    volume: Optional[float] = None
    symbol: Optional[str] = None  # broker contract symbol, informational only

    @property
    def mid(self) -> Optional[float]:
        if self.bid is None or self.ask is None or self.ask <= 0:
            return None
        return (self.bid + self.ask) / 2


@dataclass
class ChainSnapshot:
    """One end-of-day option chain for one underlying."""

    underlying: str
    asof: date
    spot: float
    contracts: list[OptionContract]
    rate: float = 0.04
    dividend_yield: float = 0.0


@dataclass(frozen=True)
class Bar:
    day: date
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


@dataclass
class GexLevels:
    """Key levels derived from a chain. Names follow the Reddit post's vocabulary.

    pTrans / nTrans are vendor terms (GammaEdge / Tanuki). Their exact vendor
    formulas are not public; see ``gex.py`` for the approximation used here.
    """

    spot: float
    zero_gex: Optional[float]  # spot price where total dealer gamma flips sign
    p_trans: Optional[float]  # start of the positive-gamma zone above zero_gex
    n_trans: Optional[float]  # start of the negative-gamma zone below zero_gex
    plus_gex: Optional[float]  # largest positive net-GEX strike above spot (call wall / T1)
    plus_gex_next: Optional[float]  # next positive-GEX node above plus_gex (T2 candidate)
    minus_gex: Optional[float]  # largest negative net-GEX strike (put wall)
    cotmp: Optional[float]  # centre of put mass (put-OI-weighted mean strike)
    cotmc: Optional[float]  # centre of call mass
    total_gex: float  # net dealer $ gamma per 1% move at spot
    call_gex: float
    put_gex: float  # reported as a positive magnitude
    delta_balance: float  # -1..+1: (call delta OI - put delta OI) / total; +1 = all call-side
    total_oi: float
    strike_gex: dict[float, float] = field(default_factory=dict)
