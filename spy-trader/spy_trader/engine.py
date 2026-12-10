"""One decision cycle: mark the book, apply exits, then consider one new entry."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from . import risk as riskmod
from . import strategy
from .brokers.base import Broker
from .config import TraderConfig
from .models import Chain, MarketContext, Position, SpreadOrder
from .risk import ET
from .state import State


@dataclass
class CycleReport:
    lines: list[str] = field(default_factory=list)
    orders: list[tuple[SpreadOrder, str]] = field(default_factory=list)

    def log(self, msg: str) -> None:
        self.lines.append(msg)


def _apply_fill(state: State, order: SpreadOrder, fill, today, report: CycleReport) -> None:
    if order.intent == "open":
        if fill.status == "filled":
            pos = Position(state.new_id(), order.short.expiry, order.short.strike, order.long.strike, order.qty,
                           entry_credit=fill.price, entry_date=today, entry_fees=fill.fees,
                           short_id=order.short.contract_id, long_id=order.long.contract_id)
        elif fill.status in ("pending_approval", "submitted"):
            pos = Position(state.new_id(), order.short.expiry, order.short.strike, order.long.strike, order.qty,
                           entry_credit=order.limit, entry_date=today, short_id=order.short.contract_id,
                           long_id=order.long.contract_id, status="pending_open", pending_ref=fill.broker_ref)
        else:
            report.log(f"open rejected: {fill.detail}")
            state.journal("rejected", intent="open", detail=fill.detail, reason=order.reason)
            return
        pos.last_mark = strategy.spread_mark(order.short, order.long)
        state.positions.append(pos)
        state.new_today += 1
        state.journal("open", id=pos.id, status=pos.status, qty=pos.qty, credit=pos.entry_credit,
                      short=pos.short_strike, long=pos.long_strike, expiry=pos.expiry, ref=fill.broker_ref,
                      reason=order.reason)
        report.log(f"OPEN {pos.id} [{pos.status}] {order.reason} x{pos.qty}")
        return
    pos = next(p for p in state.positions if p.id == order.position_id)
    if fill.status == "filled":
        pos.status, pos.exit_debit, pos.exit_date, pos.exit_fees = "closed", fill.price, today, fill.fees
        pos.exit_reason = order.reason
        state.journal("close", id=pos.id, debit=fill.price, pnl=pos.realized(), reason=order.reason)
        report.log(f"CLOSE {pos.id} at {fill.price:.2f}: {order.reason}; P&L {pos.realized():+.0f}")
    elif fill.status in ("pending_approval", "submitted"):
        pos.status, pos.pending_ref, pos.exit_reason = "pending_close", fill.broker_ref, order.reason
        state.journal("close_pending", id=pos.id, ref=fill.broker_ref, reason=order.reason)
        report.log(f"CLOSE {pos.id} pending ({fill.broker_ref}): {order.reason}")
    else:
        report.log(f"close of {pos.id} rejected: {fill.detail}")
        state.journal("rejected", intent="close", id=pos.id, detail=fill.detail)


def run_cycle(cfg: TraderConfig, state: State, broker: Broker, chain: Chain, ctx: MarketContext,
              now: datetime, equity: float | None = None, check_hours: bool = True,
              check_age: bool = True) -> CycleReport:
    rep = CycleReport()
    today = now.astimezone(ET).date()
    state.roll_day(today)

    # 1. mark
    for p in state.positions:
        if p.status in ("open", "pending_close"):
            m = strategy.spread_mark(chain.find(p.expiry, p.short_strike, "P"),
                                     chain.find(p.expiry, p.long_strike, "P"))
            if m is not None:
                p.last_mark = m
            elif p.expiry < today:
                # expired: settle at intrinsic value
                p.last_mark = min(max(p.short_strike - chain.spot, 0.0), p.width)

    loss = riskmod.daily_loss(state)
    if loss >= cfg.risk.daily_loss_limit_usd and state.halted_day != today.isoformat():
        state.halted_day = today.isoformat()
        state.journal("daily_limit", loss=loss)
        rep.log(f"daily loss {loss:.0f} hit the {cfg.risk.daily_loss_limit_usd:.0f} limit: no new entries today")

    flatten = state.killed and "flatten" in (state.dir / "KILL").read_text()

    # 2. exits
    for p in [p for p in state.positions if p.status == "open"]:
        if p.last_mark is None:
            rep.log(f"{p.id}: no mark available, holding")
            continue
        reason = "kill switch flatten" if flatten else strategy.exit_reason(p, p.last_mark, today, cfg.strategy)
        if reason is None:
            rep.log(f"{p.id}: hold, mark {p.last_mark:.2f} vs credit {p.entry_credit:.2f}, "
                    f"{(p.expiry - today).days} DTE")
            continue
        order = strategy.build_close(p, chain, cfg.strategy, reason)
        if order is None:
            rep.log(f"{p.id}: wants to close ({reason}) but legs are not quoted")
            continue
        chk = riskmod.check_close(order, cfg, now, check_hours)
        if not chk.ok:
            rep.log(f"{p.id}: close blocked: {'; '.join(chk.reasons)}")
            continue
        _apply_fill(state, order, broker.submit(order), today, rep)
        rep.orders.append((order, broker.name))

    # 3. entry
    if state.killed:
        rep.log("kill switch on: no entries")
    else:
        d = strategy.select_entry(chain, today, ctx, cfg.strategy)
        if not d.ok:
            rep.log(f"no entry: {d.reason}")
        else:
            chk = riskmod.check_entry(d.order, state, cfg, now, equity, check_hours, check_age)
            if not chk.ok:
                rep.log(f"entry blocked ({d.reason}): {'; '.join(chk.reasons)}")
            else:
                d.order.qty = chk.qty
                _apply_fill(state, d.order, broker.submit(d.order), today, rep)
                rep.orders.append((d.order, broker.name))

    rep.log(f"P&L realized {state.realized_total():+.0f}, unrealized {state.unrealized_total():+.0f}, "
            f"open {len(state.open_positions())}")
    state.save()
    return rep


def confirm(state: State, ref: str, price: float, fees: float, today) -> Position:
    """Record the real fill of an approval ticket or submitted live order."""
    pos = next((p for p in state.positions if p.pending_ref == ref), None)
    if pos is None:
        raise KeyError(f"no pending position with ref {ref}")
    if pos.status == "pending_open":
        pos.status, pos.entry_credit, pos.entry_fees = "open", price, fees
    elif pos.status == "pending_close":
        pos.status, pos.exit_debit, pos.exit_fees, pos.exit_date = "closed", price, fees, today
    pos.pending_ref = None
    state.journal("confirm", id=pos.id, ref=ref, price=price, fees=fees, status=pos.status)
    state.save()
    return pos


def cancel(state: State, ref: str) -> Position:
    """The ticket or order did not fill: drop a pending open, or revert a pending close."""
    pos = next((p for p in state.positions if p.pending_ref == ref), None)
    if pos is None:
        raise KeyError(f"no pending position with ref {ref}")
    if pos.status == "pending_open":
        state.positions.remove(pos)
    else:
        pos.status = "open"
    pos.pending_ref = None
    state.journal("cancel", id=pos.id, ref=ref)
    state.save()
    return pos


def reconcile(state: State, broker, cfg: TraderConfig, today) -> list[str]:
    """Read back submitted broker orders: record fills, drop dead orders.

    Works with any broker that has ``order_state(ref)``; others are left for the
    manual ``confirm`` and ``cancel`` commands.
    """
    lines: list[str] = []
    if not hasattr(broker, "order_state"):
        return lines
    for p in [p for p in state.positions if p.pending_ref and p.status in ("pending_open", "pending_close")]:
        ref = p.pending_ref
        status, price = broker.order_state(ref)
        if status == "filled":
            if price is None:
                price = p.entry_credit if p.status == "pending_open" else (p.last_mark or 0.0)
            fees = 2 * p.qty * cfg.costs.commission_per_contract
            pos = confirm(state, ref, price, fees, today)
            lines.append(f"{pos.id}: order {ref} filled at {price:.2f}, now {pos.status}")
        elif status == "dead":
            pos = cancel(state, ref)
            lines.append(f"{pos.id}: order {ref} did not fill, {'dropped' if pos.status == 'pending_open' else 'reopened'}")
        else:
            lines.append(f"{p.id}: order {ref} still working")
    return lines
