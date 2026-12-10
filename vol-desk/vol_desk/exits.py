"""Mechanical position management (the post's four stops plus the T1/T2 rule).

Levels are measured on the *underlying*. The option you hold is only the
vehicle; its P&L also depends on IV, time decay and the spread.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional, Sequence

from .models import Bar


@dataclass
class Position:
    symbol: str
    entry_date: date
    entry_price: float  # underlying price at entry
    p_trans: float
    n_trans: float
    t1: float
    t2: Optional[float] = None
    locked: bool = False  # True once T1 hit and stop moved to entry (riding to T2)


@dataclass
class ExitConfig:
    hard_stop_pct: float = 0.10
    time_stop_day: int = 7
    time_stop_progress: float = 0.50
    stall_sessions: int = 3
    stall_daily_progress: float = 0.10


@dataclass
class ExitDecision:
    action: str  # HOLD | WATCH | EXIT | EXIT_NEXT_OPEN | T1_HIT | T2_HIT
    reason: str
    progress: float  # 0..1 progress from entry to T1
    sessions: int


def _progress(px: float, entry: float, target: float) -> float:
    span = target - entry
    return (px - entry) / span if span > 0 else 0.0


def evaluate_exit(pos: Position, bars_since_entry: Sequence[Bar], cfg: ExitConfig | None = None) -> ExitDecision:
    """Decide what to do after the latest close in ``bars_since_entry``.

    ``bars_since_entry`` are daily bars strictly after the entry day, oldest first.
    """
    cfg = cfg or ExitConfig()
    if not bars_since_entry:
        return ExitDecision("HOLD", "no sessions since entry", 0.0, 0)
    closes = [b.close for b in bars_since_entry]
    px = closes[-1]
    n = len(closes)
    prog = _progress(px, pos.entry_price, pos.t1)

    if pos.locked:
        if pos.t2 is not None and px >= pos.t2:
            return ExitDecision("T2_HIT", f"close {px:g} >= T2 {pos.t2:g}", prog, n)
        if px < pos.entry_price:
            return ExitDecision("EXIT", "locked stop: close back below entry", prog, n)
        return ExitDecision("HOLD", "riding to T2 with stop at entry", prog, n)

    if px >= pos.t1:
        return ExitDecision("T1_HIT", "T1 reached: bank it, or lock stop to entry and ride to T2", prog, n)
    # Stop 1: structural
    if px < pos.n_trans:
        return ExitDecision("EXIT_NEXT_OPEN", f"Stop 1: close {px:g} < nTrans {pos.n_trans:g}", prog, n)
    # Stop 2: hard cap while below pTrans
    if px <= pos.entry_price * (1 - cfg.hard_stop_pct) and px < pos.p_trans:
        return ExitDecision("EXIT", f"Stop 2: -{cfg.hard_stop_pct:.0%} from entry and below pTrans", prog, n)
    # Stop 3: time stop
    if n >= cfg.time_stop_day and prog < cfg.time_stop_progress:
        return ExitDecision("EXIT", f"Stop 3: day {n}, only {prog:.0%} of the way to T1", prog, n)
    # Stop 4: stalling
    if n >= cfg.stall_sessions:
        progs = [_progress(c, pos.entry_price, pos.t1) for c in [pos.entry_price] + closes]
        gains = [progs[i] - progs[i - 1] for i in range(1, len(progs))][-cfg.stall_sessions:]
        if all(g < cfg.stall_daily_progress for g in gains):
            return ExitDecision("EXIT", f"Stop 4: <{cfg.stall_daily_progress:.0%}/day progress for "
                                        f"{cfg.stall_sessions} sessions", prog, n)
    if px >= pos.p_trans:
        return ExitDecision("HOLD", "CONFIRMED: above pTrans, below T1", prog, n)
    return ExitDecision("WATCH", "below pTrans but above nTrans: hold, add nothing", prog, n)
