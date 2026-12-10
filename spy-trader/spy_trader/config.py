"""Configuration: strategy parameters, hard risk limits and the execution mode.

Loaded from TOML (see ``config.example.toml``). Every field has a conservative
default, so an empty file gives a paper-trading bot.
"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any

MODES = ("paper", "approval", "alpaca-paper", "live")
DATA_SOURCES = ("auto", "questrade", "alpaca")
LIVE_BROKERS = ("questrade", "alpaca")
LIVE_CONFIRM_ENV = "SPY_TRADER_LIVE_CONFIRM"
LIVE_CONFIRM_VALUE = "I accept that this can lose real money"


@dataclass
class StrategyConfig:
    underlying: str = "SPY"
    min_dte: int = 30
    max_dte: int = 45
    target_dte: int = 38
    short_delta: float = 0.16          # absolute delta of the short put
    max_short_delta: float = 0.22      # never sell a put richer than this
    width_pct: float = 0.007           # strike width as a share of spot, rounded to whole dollars ($5 at SPY 720)
    min_credit_pct: float = 0.08       # credit must be at least this share of width
    # entry filters
    vix_min: float = 0.0
    vix_max: float = 40.0
    trend_sma_days: int = 0            # 0 disables the "spot above SMA" filter
    # exits
    take_profit_pct: float = 0.75      # close when 75% of the credit is captured (see BACKTEST.md)
    stop_loss_mult: float = 2.0        # close when the loss reaches 2x the credit
    exit_dte: int = 14                 # close any position at or below this DTE
    # order pricing
    entry_price_improve: float = 0.3   # share of the mid-to-natural gap to give up (0 = mid, 1 = natural)
    exit_price_improve: float = 0.5


@dataclass
class RiskConfig:
    account_equity: float = 25_000.0       # used for % limits in paper mode; live/approval read it if available
    max_risk_per_trade_pct: float = 0.02
    max_risk_per_trade_usd: float = 500.0
    max_total_risk_pct: float = 0.06
    max_open_positions: int = 3
    max_contracts_per_order: int = 2
    max_new_positions_per_day: int = 1
    daily_loss_limit_usd: float = 500.0    # realized + unrealized drop from the day's start halts new entries
    max_leg_bid_ask: float = 0.25          # dollars; wider legs are refused
    max_leg_bid_ask_pct: float = 0.15      # of the leg's mid
    max_quote_age_sec: int = 120
    entry_window_et: tuple[str, str] = ("10:00", "15:30")
    exit_window_et: tuple[str, str] = ("09:45", "15:55")


@dataclass
class CostConfig:
    commission_per_contract: float = 0.05   # Questrade US options are $0/contract since 2026-07-30; this covers regulatory/exchange pass-through fees
    paper_slippage_frac: float = 0.25        # paper fills give up this share of each leg's half-spread


@dataclass
class QuestradeConfig:
    token_file: str = "~/.spy_trader/questrade_token.json"
    practice: bool = False
    account_number: str = ""                  # required for live mode


@dataclass
class AlpacaConfig:
    data_feed: str = "indicative"             # "opra" needs a paid Alpaca data plan
    stock_feed: str = "iex"                   # "sip" needs a paid plan


@dataclass
class LiveConfig:
    enabled: bool = False
    broker: str = "questrade"                 # "questrade" (partner API only) or "alpaca"
    max_contracts: int = 1                    # extra hard cap that applies only in live mode


@dataclass
class TraderConfig:
    mode: str = "paper"
    data_source: str = "auto"   # auto: Alpaca for alpaca-paper and Alpaca live, Questrade otherwise
    state_dir: str = "state"
    strategy: StrategyConfig = field(default_factory=StrategyConfig)
    risk: RiskConfig = field(default_factory=RiskConfig)
    costs: CostConfig = field(default_factory=CostConfig)
    questrade: QuestradeConfig = field(default_factory=QuestradeConfig)
    alpaca: AlpacaConfig = field(default_factory=AlpacaConfig)
    live: LiveConfig = field(default_factory=LiveConfig)

    def validate(self) -> None:
        if self.mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}, got {self.mode!r}")
        if self.data_source not in DATA_SOURCES:
            raise ValueError(f"data_source must be one of {DATA_SOURCES}")
        if self.live.broker not in LIVE_BROKERS:
            raise ValueError(f"[live] broker must be one of {LIVE_BROKERS}")
        s, r = self.strategy, self.risk
        if not 0 < s.short_delta <= s.max_short_delta < 0.5:
            raise ValueError("need 0 < short_delta <= max_short_delta < 0.5")
        if s.min_dte > s.max_dte or not s.min_dte <= s.target_dte <= s.max_dte:
            raise ValueError("need min_dte <= target_dte <= max_dte")
        if s.width_pct <= 0 or not 0 < s.take_profit_pct < 1 or s.stop_loss_mult <= 0:
            raise ValueError("width_pct, take_profit_pct and stop_loss_mult must be positive (take_profit_pct < 1)")
        if s.exit_dte >= s.min_dte:
            raise ValueError("exit_dte must be below min_dte, or every new trade would exit at once")
        if r.max_contracts_per_order < 1 or r.max_open_positions < 1:
            raise ValueError("contract and position limits must be at least 1")
        if not 0 < r.max_risk_per_trade_pct <= r.max_total_risk_pct <= 1:
            raise ValueError("need 0 < max_risk_per_trade_pct <= max_total_risk_pct <= 1")


def resolved_data_source(cfg: TraderConfig) -> str:
    if cfg.data_source != "auto":
        return cfg.data_source
    if cfg.mode == "alpaca-paper" or (cfg.mode == "live" and cfg.live.broker == "alpaca"):
        return "alpaca"
    return "questrade"


def _build(cls, data: dict[str, Any]):
    known = {f.name: f for f in fields(cls)}
    unknown = set(data) - set(known)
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
