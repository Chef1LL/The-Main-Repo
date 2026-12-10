"""Configuration: strategy parameters, hard risk limits and the execution mode.

Loaded from TOML (see ``config.example.toml``). Every field has a conservative
default, so an empty file gives a paper-trading bot.
"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any

MODES = ("paper", "sandbox", "live")
LIVE_CONFIRM_ENV = "COINBASE_TRADER_LIVE_CONFIRM"
LIVE_CONFIRM_VALUE = "I accept that this can lose real money"


@dataclass
class StrategyConfig:
    # Equal capital sleeves, one per product. All products must share one quote currency.
    products: tuple[str, ...] = ("BTC-USD", "ETH-USD")
    sma_days: int = 50            # long only while the daily close is above its 50-day average
    vol_days: int = 30            # realized-volatility lookback for sizing
    target_vol: float = 0.40      # annualized vol each sleeve aims for while long
    max_weight: float = 1.0       # never more than 100% of a sleeve (no leverage)
    rebalance_band: float = 0.10  # skip trades smaller than 10% of a sleeve, to save fees


@dataclass
class RiskConfig:
    capital_cap: float = 1_000.0        # the bot never treats more than this (in quote currency) as its equity
    min_order: float = 10.0             # smaller trades are skipped
    max_order: float = 500.0            # any single order is clipped to this
    max_orders_per_day: int = 4
    daily_loss_limit_pct: float = 0.05  # equity down 5% since the day's first run: no new buys today
    max_drawdown_pct: float = 0.25      # equity 25% below its peak: kill switch on, flatten
    max_data_age_hours: float = 36.0    # newest daily candle older than this: refuse to trade
    max_spread_pct: float = 0.005       # refuse buys when bid/ask is wider than 0.5%
    limit_slippage_pct: float = 0.005   # marketable limit price: ask x 1.005 for buys, bid x 0.995 for sells


@dataclass
class CostConfig:
    taker_fee: float = 0.006   # assumed fee rate; check your tier with `coinbase-trader fees`
    slippage: float = 0.001    # paper/backtest fills give up this much beyond the quote


@dataclass
class PaperConfig:
    starting_cash: float = 1_000.0


@dataclass
class LiveConfig:
    enabled: bool = False
    max_order: float = 100.0   # extra cap that applies only in live mode


@dataclass
class ApprovalConfig:
    # Live mode ALWAYS needs approval. Set required = true to rehearse the same flow in paper/sandbox.
    required: bool = False
    expires_hours: float = 6.0       # a proposal not approved within this is dropped
    max_price_move_pct: float = 0.02  # refuse an approval if the price moved more than 2% since the proposal


@dataclass
class TraderConfig:
    mode: str = "paper"
    state_dir: str = "state"
    strategy: StrategyConfig = field(default_factory=StrategyConfig)
    risk: RiskConfig = field(default_factory=RiskConfig)
    costs: CostConfig = field(default_factory=CostConfig)
    paper: PaperConfig = field(default_factory=PaperConfig)
    live: LiveConfig = field(default_factory=LiveConfig)
    approval: ApprovalConfig = field(default_factory=ApprovalConfig)

    @property
    def needs_approval(self) -> bool:
        return self.mode == "live" or self.approval.required

    @property
    def quote_currency(self) -> str:
        return self.strategy.products[0].split("-")[1]

    def validate(self) -> None:
        if self.mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}, got {self.mode!r}")
        s, r = self.strategy, self.risk
        if not s.products:
            raise ValueError("need at least one product")
        quotes = {p.split("-")[1] if "-" in p else None for p in s.products}
        if len(quotes) != 1 or None in quotes:
            raise ValueError(f"products must look like BASE-QUOTE and share one quote currency, got {s.products}")
        if s.sma_days < 2 or s.vol_days < 2:
            raise ValueError("sma_days and vol_days must be at least 2")
        if not 0 < s.target_vol <= 3 or not 0 < s.max_weight <= 1:
            raise ValueError("need 0 < target_vol <= 3 and 0 < max_weight <= 1 (no leverage)")
        if not 0 <= s.rebalance_band < 1:
            raise ValueError("rebalance_band must be in [0, 1)")
        if r.capital_cap <= 0 or r.max_order <= 0 or r.min_order < 0 or r.min_order >= r.max_order:
            raise ValueError("need capital_cap > 0 and 0 <= min_order < max_order")
        if not 0 < r.daily_loss_limit_pct < 1 or not 0 < r.max_drawdown_pct < 1:
            raise ValueError("loss limits must be fractions between 0 and 1")
        a = self.approval
        if a.expires_hours <= 0 or not 0 < a.max_price_move_pct < 1:
            raise ValueError("need approval.expires_hours > 0 and 0 < approval.max_price_move_pct < 1")


def _build(cls, data: dict[str, Any]):
    known = {f.name for f in fields(cls)}
    unknown = set(data) - known
    if unknown:
        raise ValueError(f"unknown {cls.__name__} keys: {sorted(unknown)}")
    kwargs = {}
    for name, value in data.items():
        default = getattr(cls(), name)
        if is_dataclass(default):
            kwargs[name] = _build(type(default), value)
        elif isinstance(default, tuple):
            kwargs[name] = tuple(value)
        else:
            kwargs[name] = value
    return cls(**kwargs)


def load_config(path: str | Path | None) -> TraderConfig:
    data: dict[str, Any] = {}
    if path:
        data = tomllib.loads(Path(path).read_text())
    cfg = _build(TraderConfig, data)
    cfg.validate()
    return cfg
