"""Risk-based position sizing with maker/taker fee accounting."""
from __future__ import annotations

import math

from .config import BotConfig


def fee_rate(cfg: BotConfig, maker: bool) -> float:
    return cfg.maker_fee if maker else cfg.taker_fee


def round_down(x: float, inc: float) -> float:
    return math.floor(x / inc + 1e-9) * inc


def round_price(x: float, inc: float) -> float:
    return round(round(x / inc) * inc, 10)


def risk_per_unit(entry: float, stop: float, entry_fee: float, exit_fee: float) -> float:
    """Loss per 1 BTC if the stop is hit, including both fees."""
    return abs(entry - stop) + entry * entry_fee + stop * exit_fee


def position_size(equity: float, entry: float, stop: float, cfg: BotConfig,
                  entry_is_maker: bool, stop_is_maker: bool = False) -> float:
    """Size so that a stop-out (plus fees) loses ``risk_per_trade`` of equity.

    Capped by ``max_position_pct`` of equity in notional, rounded down to the
    product's base increment, and zero if below the exchange minimum.
    """
    if equity <= 0 or entry <= 0 or stop <= 0 or entry == stop:
        return 0.0
    per_unit = risk_per_unit(entry, stop, fee_rate(cfg, entry_is_maker), fee_rate(cfg, stop_is_maker))
    qty = (equity * cfg.risk_per_trade) / per_unit
    qty = min(qty, equity * cfg.max_position_pct / entry)
    qty = round_down(qty, cfg.base_increment)
    return qty if qty >= cfg.min_base_size else 0.0


def net_reward_risk(entry: float, stop: float, target: float, cfg: BotConfig,
                    entry_is_maker: bool, target_is_maker: bool = True) -> float:
    """Reward:risk per unit after round-trip fees on both outcomes."""
    fin = fee_rate(cfg, entry_is_maker)
    reward = abs(target - entry) - entry * fin - target * fee_rate(cfg, target_is_maker)
    risk = risk_per_unit(entry, stop, fin, cfg.taker_fee)
    return reward / risk if risk > 0 else 0.0
