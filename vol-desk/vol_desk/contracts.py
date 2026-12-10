"""Turn an underlying setup into candidate call contracts, with an honest option-level R/R.

The post never says which contracts it buys. A 2:1 move on the stock is not a
2:1 trade on the option: theta, IV changes and the bid/ask spread all eat into
it. This module re-prices each candidate at T1 and at the stop with
Black-Scholes (IV held constant, which is itself an assumption) so you can see
the trade you would actually be taking.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Optional

from . import greeks
from .models import ChainSnapshot


@dataclass
class ContractIdea:
    expiry: str
    strike: float
    mid: float
    spread_pct: float
    delta: float
    value_at_t1: float
    value_at_stop: float
    option_rr: float
    breakeven_move_pct: float


def candidate_calls(
    snap: ChainSnapshot,
    t1: float,
    stop: float,
    hold_days: int = 7,
    min_dte: int = 14,
    max_dte: int = 60,
    delta_range: tuple[float, float] = (0.40, 0.75),
    max_spread_pct: float = 0.10,
    top: int = 3,
) -> list[ContractIdea]:
    ideas: list[ContractIdea] = []
    exit_day = snap.asof + timedelta(days=hold_days)
    for c in snap.contracts:
        if c.right != "C" or not c.iv or c.mid is None or c.mid <= 0:
            continue
        dte = (c.expiry - snap.asof).days
        if not (min_dte <= dte <= max_dte):
            continue
        t_now = dte / 365
        d = c.delta if c.delta is not None else greeks.delta(snap.spot, c.strike, t_now, c.iv, "C", snap.rate)
        if not (delta_range[0] <= d <= delta_range[1]):
            continue
        spread = (c.ask - c.bid) / c.mid
        if spread > max_spread_pct:
            continue
        t_exit = max((c.expiry - exit_day).days, 0.5) / 365
        v_t1 = greeks.price(t1, c.strike, t_exit, c.iv, "C", snap.rate)
        v_stop = greeks.price(stop, c.strike, t_exit, c.iv, "C", snap.rate)
        cost = c.ask  # assume you pay the ask
        gain = v_t1 - cost
        loss = max(cost - v_stop, 1e-9)
        ideas.append(ContractIdea(
            expiry=c.expiry.isoformat(), strike=c.strike, mid=round(c.mid, 2),
            spread_pct=round(spread, 3), delta=round(d, 2), value_at_t1=round(v_t1, 2),
            value_at_stop=round(v_stop, 2), option_rr=round(gain / loss, 2),
            breakeven_move_pct=round((c.strike + cost - snap.spot) / snap.spot, 4),
        ))
    ideas.sort(key=lambda i: i.option_rr, reverse=True)
    return ideas[:top]
