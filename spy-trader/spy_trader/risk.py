"""Hard risk limits. Every opening order passes through ``check_entry``; closes
are only blocked by stale or missing quotes, never by P&L limits."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo

from .config import TraderConfig
from .models import OptionQuote, SpreadOrder
from .state import State

ET = ZoneInfo("America/New_York")


@dataclass
class RiskResult:
    ok: bool
    reasons: list[str]
    qty: int = 0


def _hhmm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def in_window(now: datetime, window: tuple[str, str]) -> bool:
    et = now.astimezone(ET)
    if et.weekday() >= 5:
        return False
    return _hhmm(window[0]) <= et.time() <= _hhmm(window[1])


def quote_problems(q: OptionQuote, now: datetime, cfg: TraderConfig, check_age: bool) -> list[str]:
    r = cfg.risk
    out = []
    if q.mid is None:
        out.append(f"{q.strike:g}P has no two-sided quote")
        return out
    w = q.width
    if w is not None and (w > r.max_leg_bid_ask or w > r.max_leg_bid_ask_pct * q.mid):
        out.append(f"{q.strike:g}P bid/ask {q.bid}/{q.ask} too wide")
    if check_age and q.quote_time is not None:
        age = (now - q.quote_time).total_seconds()
        if age > r.max_quote_age_sec:
            out.append(f"{q.strike:g}P quote is {age:.0f}s old")
    return out


def daily_loss(state: State) -> float:
    return max(state.day_start_pnl - state.total_pnl(), 0.0)


def check_entry(order: SpreadOrder, state: State, cfg: TraderConfig, now: datetime,
                equity: float | None = None, check_hours: bool = True, check_age: bool = True) -> RiskResult:
    """Decide whether ``order`` may be opened and with how many contracts."""
    r = cfg.risk
    reasons: list[str] = []
    if state.killed:
        reasons.append("kill switch is on")
    if state.halted_day == now.astimezone(ET).date().isoformat():
        reasons.append("daily loss limit already hit today")
    loss = daily_loss(state)
    if loss >= r.daily_loss_limit_usd:
        reasons.append(f"down {loss:.0f} today, limit {r.daily_loss_limit_usd:.0f}")
    if check_hours and not in_window(now, r.entry_window_et):
        reasons.append(f"outside entry window {r.entry_window_et[0]}-{r.entry_window_et[1]} ET")
    open_pos = state.open_positions()
    if len(open_pos) >= r.max_open_positions:
        reasons.append(f"{len(open_pos)} positions open, max {r.max_open_positions}")
    if state.new_today >= r.max_new_positions_per_day:
        reasons.append(f"already opened {state.new_today} today, max {r.max_new_positions_per_day}")
    for leg in (order.short, order.long):
        reasons += quote_problems(leg, now, cfg, check_age)

    eq = equity if equity is not None else r.account_equity
    per_contract = max(order.width - order.limit, 0.0) * 100
    if per_contract <= 0:
        reasons.append("non-positive risk per contract: refusing a quote that looks wrong")
        return RiskResult(False, reasons)
    trade_budget = min(r.max_risk_per_trade_usd, r.max_risk_per_trade_pct * eq)
    total_budget = r.max_total_risk_pct * eq - sum(p.max_loss for p in open_pos)
    budget = min(trade_budget, total_budget)
    cap = r.max_contracts_per_order
    if cfg.mode == "live":
        cap = min(cap, cfg.live.max_contracts)
    qty = min(int(budget // per_contract), cap)
    if qty < 1:
        reasons.append(f"one contract risks {per_contract:.0f}, budget left {max(budget, 0):.0f}")
    return RiskResult(not reasons, reasons, max(qty, 0))


def check_close(order: SpreadOrder, cfg: TraderConfig, now: datetime, check_hours: bool = True) -> RiskResult:
    reasons = []
    if check_hours and not in_window(now, cfg.risk.exit_window_et):
        reasons.append(f"outside exit window {cfg.risk.exit_window_et[0]}-{cfg.risk.exit_window_et[1]} ET")
    for leg in (order.short, order.long):
        if leg.mid is None:
            reasons.append(f"{leg.strike:g}P has no two-sided quote")
    return RiskResult(not reasons, reasons, order.qty)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
