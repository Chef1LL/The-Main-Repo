"""Put credit spread on SPY: entry selection, entry filters and exit rules.

Pure functions, so the live engine and the backtest use exactly the same logic.

Why this structure: index options have historically been priced above the
volatility that followed (the variance risk premium), so a seller of
out-of-the-money puts has been paid on average. The long put caps the loss.
The edge is small and comes with rare, large losses, which is why position
sizing in ``risk.py`` matters more than anything here.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from .config import StrategyConfig
from .models import Chain, MarketContext, OptionQuote, Position, SpreadOrder


@dataclass
class Decision:
    ok: bool
    reason: str
    order: SpreadOrder | None = None


def entry_filters(chain: Chain, ctx: MarketContext, cfg: StrategyConfig) -> Decision:
    if ctx.vix is not None:
        if ctx.vix > cfg.vix_max:
            return Decision(False, f"VIX {ctx.vix:.1f} above vix_max {cfg.vix_max}")
        if ctx.vix < cfg.vix_min:
            return Decision(False, f"VIX {ctx.vix:.1f} below vix_min {cfg.vix_min}")
    if cfg.trend_sma_days:
        if ctx.sma is None:
            return Decision(False, "trend filter on but no SMA supplied")
        if chain.spot < ctx.sma:
            return Decision(False, f"spot {chain.spot:.2f} below {cfg.trend_sma_days}d SMA {ctx.sma:.2f}")
    return Decision(True, "filters passed")


def pick_expiry(chain: Chain, today: date, cfg: StrategyConfig) -> date | None:
    candidates = [e for e in chain.expiries() if cfg.min_dte <= (e - today).days <= cfg.max_dte]
    if not candidates:
        return None
    return min(candidates, key=lambda e: (abs((e - today).days - cfg.target_dte), e))


def _limit_price(sell: OptionQuote, buy: OptionQuote, improve: float, opening: bool) -> float | None:
    """Net limit for a two-leg order, from mid towards the natural price by ``improve``."""
    if sell.mid is None or buy.mid is None:
        return None
    mid = sell.mid - buy.mid
    natural = sell.bid - buy.ask          # worst credit (opening) / best case for us to receive
    if opening:
        return round(mid - improve * (mid - natural), 2)
    # closing: we buy the short back and sell the long, paying a debit
    mid_debit = buy.mid - sell.mid        # here ``buy`` is the short leg we buy back
    natural_debit = buy.ask - sell.bid
    return round(mid_debit + improve * (natural_debit - mid_debit), 2)


def spread_width(spot: float, cfg: StrategyConfig) -> float:
    return float(max(1, round(spot * cfg.width_pct)))


def select_entry(chain: Chain, today: date, ctx: MarketContext, cfg: StrategyConfig) -> Decision:
    f = entry_filters(chain, ctx, cfg)
    if not f.ok:
        return f
    expiry = pick_expiry(chain, today, cfg)
    if expiry is None:
        return Decision(False, f"no expiry between {cfg.min_dte} and {cfg.max_dte} DTE")
    puts = [q for q in chain.puts(expiry) if q.delta is not None and q.mid is not None and q.strike < chain.spot]
    eligible = [q for q in puts if abs(q.delta) <= cfg.max_short_delta]
    if not eligible:
        return Decision(False, f"no OTM put at or below {cfg.max_short_delta} delta with a two-sided quote")
    short = min(eligible, key=lambda q: (abs(abs(q.delta) - cfg.short_delta), -q.strike))
    width = spread_width(chain.spot, cfg)
    long = chain.find(expiry, short.strike - width, "P")
    if long is None or long.mid is None:
        return Decision(False, f"no quoted long put at {short.strike - width:g}")
    credit = _limit_price(short, long, cfg.entry_price_improve, opening=True)
    if credit is None or credit <= 0:
        return Decision(False, "spread has no positive credit")
    if credit < cfg.min_credit_pct * width:
        return Decision(False, f"credit {credit:.2f} below {cfg.min_credit_pct:.0%} of width {width:g}")
    order = SpreadOrder("open", short, long, qty=1, limit=credit,
                        reason=f"{(expiry - today).days}DTE {short.strike:g}/{long.strike:g}P "
                               f"short delta {abs(short.delta):.2f}, credit {credit:.2f}")
    return Decision(True, order.reason, order)


def spread_mark(short: OptionQuote | None, long: OptionQuote | None) -> float | None:
    """Cost to close per share at mid (short mid - long mid)."""
    if short is None or long is None or short.mid is None or long.mid is None:
        return None
    return max(short.mid - long.mid, 0.0)


def exit_reason(pos: Position, mark: float, today: date, cfg: StrategyConfig) -> str | None:
    """Return why ``pos`` should be closed at ``mark``, or None to hold."""
    dte = (pos.expiry - today).days
    if mark <= pos.entry_credit * (1 - cfg.take_profit_pct):
        return f"take profit: mark {mark:.2f} vs credit {pos.entry_credit:.2f}"
    if mark >= pos.entry_credit * (1 + cfg.stop_loss_mult):
        return f"stop loss: mark {mark:.2f} vs credit {pos.entry_credit:.2f}"
    if dte <= cfg.exit_dte:
        return f"time exit at {dte} DTE"
    return None


def build_close(pos: Position, chain: Chain, cfg: StrategyConfig, reason: str) -> SpreadOrder | None:
    short = chain.find(pos.expiry, pos.short_strike, "P")
    long = chain.find(pos.expiry, pos.long_strike, "P")
    if short is None or long is None:
        return None
    debit = _limit_price(long, short, cfg.exit_price_improve, opening=False)
    if debit is None:
        return None
    return SpreadOrder("close", short, long, qty=pos.qty, limit=max(debit, 0.01), reason=reason, position_id=pos.id)
