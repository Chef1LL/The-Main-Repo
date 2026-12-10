"""One trading cycle: reconcile open orders, check limits, compute targets, place orders."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .coinbase import Candle, OrderResult, round_down
from .config import TraderConfig
from .state import State
from .strategy import needs_trade, target_weight


@dataclass
class Report:
    lines: list[str] = field(default_factory=list)
    orders: list[dict] = field(default_factory=list)
    equity: float = 0.0

    def add(self, s: str) -> None:
        self.lines.append(s)


def _base(product_id: str) -> str:
    return product_id.split("-")[0]


def _apply_fill(state: State, oid: str, res: OrderResult) -> float:
    """Book the part of ``res`` not booked before; return the newly booked base amount."""
    rec = state.open_orders.get(oid)
    if rec is None:
        return 0.0
    new = max(res.filled_size - rec.get("applied", 0.0), 0.0)
    if new > 0:
        b = _base(rec["product"])
        sign = 1 if rec["side"] == "BUY" else -1
        state.holdings[b] = max(state.holdings.get(b, 0.0) + sign * new, 0.0)
        rec["applied"] = res.filled_size
    return new


def reconcile(state: State, broker) -> list[str]:
    """Book late fills of orders left open by an earlier run, then cancel what is still resting."""
    lines, still_open = [], []
    for oid in list(state.open_orders):
        try:
            res = broker.refresh(oid)
        except KeyError:
            state.open_orders.pop(oid)
            continue
        got = _apply_fill(state, oid, res)
        if got:
            lines.append(f"late fill {oid}: {got:g} {_base(state.open_orders[oid]['product'])}")
        if res.status in ("OPEN", "PENDING", "QUEUED"):
            still_open.append(oid)
        else:
            state.journal("order_done", order_id=oid, status=res.status, filled=res.filled_size)
            state.open_orders.pop(oid)
    if still_open:
        broker.cancel(still_open)
        lines.append(f"cancelled {len(still_open)} resting order(s); they are re-checked next run")
    return lines


def run_cycle(cfg: TraderConfig, state: State, broker, closes: dict[str, list[Candle]], now: datetime) -> Report:
    s, r = cfg.strategy, cfg.risk
    rep = Report()
    rep.lines += reconcile(state, broker)

    quotes = {p: broker.quote(p) for p in s.products}
    cash = broker.quote_balance()
    # Only coins the bot bought count, capped by what the account really holds.
    if broker.name == "paper":
        held = {p: state.holdings.get(_base(p), 0.0) for p in s.products}
    else:
        held = {p: min(state.holdings.get(_base(p), 0.0), broker.base_balance(_base(p))) for p in s.products}
    held_value = sum(held[p] * quotes[p].mid for p in s.products)
    equity = min(r.capital_cap, cash + held_value)
    rep.equity = equity
    state.roll_day(now.date(), equity)
    sleeve = equity / len(s.products)
    budget_cash = max(min(cash, r.capital_cap - held_value), 0.0)
    rep.add(f"equity {equity:,.2f} {cfg.quote_currency} (cash {cash:,.2f}, coins {held_value:,.2f}), "
            f"peak {state.peak_equity:,.2f}")

    # ---- account-level limits ----
    if state.peak_equity and equity < state.peak_equity * (1 - r.max_drawdown_pct) and not state.killed:
        state.kill(f"drawdown {1 - equity / state.peak_equity:.0%} from peak {state.peak_equity:,.2f}", flatten=True)
        rep.add("MAX DRAWDOWN hit: kill switch on, flattening")
    day_loss = (state.day_start_equity or equity) - equity
    if state.day_start_equity and day_loss >= r.daily_loss_limit_pct * state.day_start_equity:
        if state.halted_day != state.day:
            state.halted_day = state.day
            state.journal("halt_day", loss=day_loss)
        rep.add(f"daily loss {day_loss:,.2f} hit the limit: no buys until tomorrow (UTC)")
    buys_blocked = []
    if state.killed:
        buys_blocked.append("kill switch on")
    if state.halted_day == state.day:
        buys_blocked.append("daily loss limit")

    limit = r.max_order if cfg.mode != "live" else min(r.max_order, cfg.live.max_order)
    for p in s.products:
        q = quotes[p]
        cur_val = held[p] * q.mid
        cur_w = cur_val / sleeve if sleeve > 0 else 0.0
        series = closes.get(p, [])
        age_h = (now - (series[-1].start + timedelta(days=1))).total_seconds() / 3600 if series else 1e9
        if state.flatten_requested:
            w, why = 0.0, "flatten requested"
        elif age_h > r.max_data_age_hours:
            rep.add(f"{p}: newest daily candle is {age_h:.0f}h old (limit {r.max_data_age_hours:.0f}h): skipped")
            continue
        else:
            w, why = target_weight([c.close for c in series], s)
        rep.add(f"{p}: {why}; holding {cur_w:.0%} of sleeve")
        if not needs_trade(w, cur_w, s.rebalance_band) and not state.flatten_requested:
            continue
        diff = w * sleeve - cur_val
        info = broker.info(p)
        if info.trading_disabled:
            rep.add(f"{p}: trading disabled on Coinbase, skipped")
            continue
        if diff > 0:
            reasons = list(buys_blocked)
            if state.orders_today >= r.max_orders_per_day:
                reasons.append(f"{state.orders_today} orders today, max {r.max_orders_per_day}")
            if q.spread_pct > r.max_spread_pct:
                reasons.append(f"spread {q.spread_pct:.2%} > {r.max_spread_pct:.2%}")
            notional = min(diff, limit, budget_cash / (1 + cfg.costs.taker_fee))
            if notional < r.min_order:
                reasons.append(f"buy of {notional:,.2f} is below min_order {r.min_order:,.2f}")
            if reasons:
                rep.add(f"{p}: buy blocked: " + "; ".join(reasons))
                continue
            side, price = "BUY", q.ask * (1 + r.limit_slippage_pct)
            size = round_down(notional / price, info.base_increment)
            budget_cash -= size * price
        else:
            side, price = "SELL", q.bid * (1 - r.limit_slippage_pct)
            size = held[p] if w == 0.0 else min(held[p], -diff / q.mid)
            size = round_down(size, info.base_increment)
            if size * q.mid < r.min_order and w != 0.0:
                continue
        if size <= 0 or size < info.base_min_size:
            rep.add(f"{p}: {side.lower()} size {size:g} below the exchange minimum, skipped")
            continue
        cid = f"cbt-{now:%Y%m%d}-{p}-{side}-{state.orders_today + 1}"
        state.open_orders[cid] = {"product": p, "side": side, "applied": 0.0}
        res = broker.submit(p, side, size, price, cid)
        if res.order_id != cid:
            state.open_orders[res.order_id] = state.open_orders.pop(cid)
        state.orders_today += 1
        got = _apply_fill(state, res.order_id, res)
        if res.status not in ("OPEN", "PENDING", "QUEUED", "SUBMITTED"):
            state.open_orders.pop(res.order_id, None)
        order = {"product": p, "side": side, "size": size, "limit": round(price, 2), "status": res.status,
                 "filled": got, "avg_price": res.average_price, "fees": res.fees, "order_id": res.order_id}
        rep.orders.append(order)
        state.journal("order", mode=cfg.mode, **order)
        rep.add(f"{p}: {side} {size:g} @ limit {price:,.2f} -> {res.status}"
                + (f", filled {got:g} @ {res.average_price:,.2f}" if got else ""))
    state.save()
    return rep
