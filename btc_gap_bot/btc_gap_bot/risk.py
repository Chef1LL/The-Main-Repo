"""Risk and execution-safety layer.

Every order passes through :meth:`RiskManager.pre_trade_check`. A failed check
is logged as a ``rejection`` event and the caller must not trade.

Guards
------
* max daily loss: realised PnL for the UTC day <= -max_daily_loss_pct * day-start equity
  halts new entries until the next UTC day.
* loss-streak cooldown: ``max_consecutive_losses`` losers in a row pause entries for
  ``cooldown_minutes``.
* stale-data kill switch: ticker older than ``stale_data_seconds`` or last closed
  candle older than ``stale_candle_grace_bars`` bars.
* API-error kill switch: ``max_api_errors`` errors inside ``api_error_window_seconds``
  latches a halt that needs a manual reset (delete the state file or call reset_kill()).
* manual kill file: if ``kill_switch_file`` exists, nothing trades.
* max open positions.
"""
from __future__ import annotations

import json
import os
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List, Optional

from .config import BotConfig
from .events import log_event


def _utc_day(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")


@dataclass
class RiskState:
    day: str = ""
    day_start_equity: float = 0.0
    day_realized_pnl: float = 0.0
    consecutive_losses: int = 0
    cooldown_until: float = 0.0
    killed: bool = False
    kill_reason: str = ""
    api_errors: List[float] = field(default_factory=list)


class RiskManager:
    def __init__(self, cfg: BotConfig, state_path: Optional[str] = None, quiet: bool = False):
        self.cfg = cfg
        self.state_path = state_path
        self.quiet = quiet
        self.state = RiskState()
        self._errors: deque = deque()
        if state_path and os.path.exists(state_path):
            with open(state_path) as fh:
                self.state = RiskState(**json.load(fh))
            self._errors.extend(self.state.api_errors)

    # ---- persistence --------------------------------------------------
    def _save(self) -> None:
        if not self.state_path:
            return
        self.state.api_errors = list(self._errors)
        os.makedirs(os.path.dirname(self.state_path) or ".", exist_ok=True)
        tmp = self.state_path + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(self.state.__dict__, fh)
        os.replace(tmp, self.state_path)

    def _log(self, event: str, **kw) -> None:
        if not self.quiet:
            log_event(event, **kw)

    # ---- day roll -----------------------------------------------------
    def roll_day(self, now: float, equity: float) -> None:
        d = _utc_day(now)
        if d != self.state.day:
            self.state.day = d
            self.state.day_start_equity = equity
            self.state.day_realized_pnl = 0.0
            self._save()

    # ---- events -------------------------------------------------------
    def record_trade_close(self, pnl: float, now: float) -> None:
        self.state.day_realized_pnl += pnl
        if pnl < 0:
            self.state.consecutive_losses += 1
            if self.state.consecutive_losses >= self.cfg.max_consecutive_losses:
                self.state.cooldown_until = now + self.cfg.cooldown_minutes * 60
                self._log("risk_cooldown_start", losses=self.state.consecutive_losses,
                          until=self.state.cooldown_until)
                self.state.consecutive_losses = 0
        else:
            self.state.consecutive_losses = 0
        self._save()

    def record_api_error(self, now: float, detail: str = "") -> None:
        self._errors.append(now)
        while self._errors and self._errors[0] < now - self.cfg.api_error_window_seconds:
            self._errors.popleft()
        self._log("api_error", detail=detail, errors_in_window=len(self._errors))
        if len(self._errors) >= self.cfg.max_api_errors:
            self.kill(f"{len(self._errors)} API errors in {self.cfg.api_error_window_seconds}s")
        self._save()

    def kill(self, reason: str) -> None:
        if not self.state.killed:
            self.state.killed = True
            self.state.kill_reason = reason
            self._log("kill_switch", reason=reason)
            self._save()

    def reset_kill(self) -> None:
        self.state.killed = False
        self.state.kill_reason = ""
        self._errors.clear()
        self._save()

    # ---- checks -------------------------------------------------------
    def data_problems(self, now: float, ticker_time: Optional[float],
                      candle_staleness_bars: Optional[float]) -> List[str]:
        out = []
        if ticker_time is not None and now - ticker_time > self.cfg.stale_data_seconds:
            out.append(f"stale ticker ({now - ticker_time:.0f}s old)")
        if candle_staleness_bars is not None and candle_staleness_bars > self.cfg.stale_candle_grace_bars:
            out.append(f"stale candles ({candle_staleness_bars:.1f} bars behind)")
        return out

    def blocking_reasons(self, now: float, equity: float, open_positions: int,
                         ticker_time: Optional[float] = None,
                         candle_staleness_bars: Optional[float] = None) -> List[str]:
        self.roll_day(now, equity)
        reasons = []
        if self.cfg.kill_switch_file and os.path.exists(self.cfg.kill_switch_file):
            reasons.append(f"manual kill file '{self.cfg.kill_switch_file}' present")
        if self.state.killed:
            reasons.append(f"kill switch latched: {self.state.kill_reason}")
        limit = -self.cfg.max_daily_loss_pct * max(self.state.day_start_equity, 1e-9)
        if self.state.day_realized_pnl <= limit:
            reasons.append(f"daily loss limit hit ({self.state.day_realized_pnl:.2f} <= {limit:.2f})")
        if now < self.state.cooldown_until:
            reasons.append(f"loss-streak cooldown until {datetime.fromtimestamp(self.state.cooldown_until, tz=timezone.utc).isoformat()}")
        if open_positions >= self.cfg.max_open_positions:
            reasons.append(f"max open positions ({open_positions})")
        reasons.extend(self.data_problems(now, ticker_time, candle_staleness_bars))
        return reasons

    def pre_trade_check(self, now: float, equity: float, open_positions: int, **kw) -> bool:
        reasons = self.blocking_reasons(now, equity, open_positions, **kw)
        if reasons:
            self._log("rejection", stage="risk", reasons=reasons)
            return False
        return True
