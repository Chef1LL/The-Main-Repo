"""All tunable parameters in one place.

Every placeholder from the original brief ([X]%, $[Y], timeframe, markets) is a
field here with a documented default. Override any field with an environment
variable named ``GAPBOT_<FIELD_NAME_UPPER>`` or a JSON file via ``--config``.
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from typing import Optional

GRANULARITY_SECONDS = {
    "ONE_MINUTE": 60,
    "FIVE_MINUTE": 300,
    "FIFTEEN_MINUTE": 900,
    "THIRTY_MINUTE": 1800,
    "ONE_HOUR": 3600,
    "TWO_HOUR": 7200,
    "FOUR_HOUR": 14400,
    "SIX_HOUR": 21600,
    "ONE_DAY": 86400,
}


@dataclass
class BotConfig:
    # ---- market / timeframe ([timeframe/markets] placeholder) -------------
    product_id: str = "BTC-USD"            # Coinbase Advanced Trade spot product
    granularity: str = "ONE_HOUR"          # candle size used for gap detection
    history_bars: int = 300                # bars loaded each live cycle

    # ---- gap thresholds ([X]% and $[Y] placeholders) ----------------------
    gap_pct_threshold: float = 0.012       # X = 1.2 % of price
    gap_abs_threshold: float = 800.0       # Y = $800
    gap_threshold_mode: str = "either"     # "pct" | "abs" | "either" | "both"
    detectors: tuple = ("open_gap", "impulse", "fvg")
    # optional cross-exchange spread detector (live only; no history for backtests)
    cross_exchange_enabled: bool = False
    cross_exchange_min_spread_pct: float = 0.004

    # ---- signal features ---------------------------------------------------
    atr_period: int = 14
    volume_lookback: int = 48
    trend_ema_period: int = 50
    volume_confirm_ratio: float = 1.5      # vol / avg vol needed to trust a move
    strong_close_frac: float = 0.30        # close within 30 % of bar extreme
    continuation_max_atr: float = 3.0      # gaps bigger than this are not chased
    fade_min_atr: float = 2.0              # gaps must be at least this big to fade
    stop_buffer_atr: float = 0.25
    reward_risk: float = 1.5               # continuation target in R multiples
    min_reward_risk_after_fees: float = 1.2
    entry_ttl_bars: int = 3                # unfilled limit entries expire
    max_hold_bars: int = 24
    max_signal_age_bars: int = 1           # only act on the latest closed bar

    # ---- sizing / fees -----------------------------------------------------
    risk_per_trade: float = 0.005          # 0.5 % of equity at risk per trade
    max_position_pct: float = 0.25         # notional cap as fraction of equity
    min_base_size: float = 0.00001         # Coinbase BTC-USD base_min_size
    base_increment: float = 0.00000001
    quote_increment: float = 0.01
    # Coinbase "Intro" spot tier (0-$10k 30d volume) at time of writing.
    maker_fee: float = 0.0025
    taker_fee: float = 0.0050

    # ---- backtest execution model -----------------------------------------
    slippage_bps: float = 2.0              # applied to every market / stop fill
    slippage_atr_frac: float = 0.02        # extra slippage as fraction of ATR
    touch_fill_fraction: float = 0.5       # limit only touched -> partial fill
    max_volume_participation: float = 0.05 # never fill more than 5 % of bar volume
    starting_equity: float = 10_000.0

    # ---- risk & execution safety layer ------------------------------------
    max_daily_loss_pct: float = 0.02       # halt for the UTC day after -2 %
    max_consecutive_losses: int = 3
    cooldown_minutes: int = 240
    stale_data_seconds: int = 90           # ticker older than this -> kill switch
    stale_candle_grace_bars: float = 1.5   # last closed candle must be this fresh
    max_api_errors: int = 5
    api_error_window_seconds: int = 300
    max_open_positions: int = 1
    kill_switch_file: str = "KILL"         # touch this file to halt the bot

    # ---- live trading ------------------------------------------------------
    live_trading: bool = False             # paper trading is the default
    allow_short_live: bool = False         # spot cannot short; keep False
    poll_seconds: int = 30
    state_dir: str = "state"
    log_file: Optional[str] = "logs/gapbot.jsonl"

    @property
    def bar_seconds(self) -> int:
        return GRANULARITY_SECONDS[self.granularity]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["detectors"] = list(self.detectors)
        return d

    @classmethod
    def load(cls, path: Optional[str] = None, **overrides) -> "BotConfig":
        data: dict = {}
        if path:
            with open(path) as fh:
                data.update(json.load(fh))
        for f in fields(cls):
            env = os.environ.get(f"GAPBOT_{f.name.upper()}")
            if env is not None:
                data[f.name] = _coerce(env, f.type)
        data.update({k: v for k, v in overrides.items() if v is not None})
        if "detectors" in data and isinstance(data["detectors"], (list, str)):
            d = data["detectors"]
            data["detectors"] = tuple(d.split(",") if isinstance(d, str) else d)
        cfg = cls(**data)
        cfg.validate()
        return cfg

    def validate(self) -> None:
        if self.granularity not in GRANULARITY_SECONDS:
            raise ValueError(f"unknown granularity {self.granularity}")
        if self.gap_threshold_mode not in ("pct", "abs", "either", "both"):
            raise ValueError("gap_threshold_mode must be pct|abs|either|both")
        if not 0 < self.risk_per_trade <= 0.05:
            raise ValueError("risk_per_trade must be in (0, 5%]")
        if not 0 < self.max_daily_loss_pct <= 0.2:
            raise ValueError("max_daily_loss_pct must be in (0, 20%]")


def _coerce(raw: str, typ) -> object:
    t = str(typ)
    if "bool" in t:
        return raw.strip().lower() in ("1", "true", "yes", "on")
    if "int" in t and "float" not in t:
        return int(raw)
    if "float" in t:
        return float(raw)
    return raw
