"""Daily simulation of the live engine on historical S&P 500 and VIX closes.

There is no free historical SPY option-chain data, so each day's chain is
*modelled*: SPY = S&P 500 / 10, at-the-money IV = ``vix_to_atm`` x VIX, a linear
put skew in log-moneyness, and bid/ask widths that grow with price and VIX. The
two parameters were fit with ``calibrate`` on one real Questrade chain
(2026-12-10, 36 DTE, VIX 24.6, see tests/fixtures). The variance risk premium in the results comes from the
real gap between VIX and the S&P 500 moves that followed, but the option prices
are a model, so treat the output as a sanity check of the rules, not a forecast.

Each day runs the same ``engine.run_cycle`` the live bot uses, with a PaperBroker,
at the close. Intraday moves are not seen: stops fire at the next close, so the
real worst case is worse than the backtest's.
"""
from __future__ import annotations

import csv
import math
import statistics
import tempfile
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from pathlib import Path

from . import bs
from .brokers.paper import PaperBroker
from .config import TraderConfig
from .engine import run_cycle
from .models import Chain, MarketContext, OptionQuote
from .risk import ET
from .state import State


@dataclass
class ModelParams:
    spx_to_spy: float = 10.0
    vix_to_atm: float = 0.81     # ATM 36-DTE IV / VIX on the calibration day (fit by ``calibrate``)
    skew: float = 4.5            # iv(K) = atm * (1 - skew * ln(K/S))
    rate: float = 0.03
    div_yield: float = 0.013
    strike_lo: float = 0.80      # generate strikes from 80% of spot ...
    strike_step: float = 1.0


def load_series(path: str | Path) -> list[tuple[date, float, float]]:
    out = []
    with Path(path).open() as fh:
        for r in csv.DictReader(fh):
            out.append((date.fromisoformat(r["date"]), float(r["close"]), float(r["vix"])))
    out.sort()
    return out


def _fridays(start: date, lo: int, hi: int) -> list[date]:
    d = start + timedelta(days=lo)
    d += timedelta(days=(4 - d.weekday()) % 7)
    out = []
    while (d - start).days <= hi:
        out.append(d)
        d += timedelta(days=7)
    return out


def half_spread(mid: float, vix: float) -> float:
    """Half the bid/ask width. Fits OTM SPY puts on the calibration day (about $0.07 wide
    at $5, $0.10 at $13). Widening with VIX above 20 is an assumption, not a fit."""
    return max(0.01, min(0.02 + 0.002 * mid, 0.15)) * max(1.0, vix / 20)


def calibrate(chain: Chain, vix: float) -> tuple[float, float]:
    """Least-squares fit of iv = atm + b * ln(K/S) on one expiry's puts.
    Returns (vix_to_atm, skew) in the form ``ModelParams`` uses."""
    pts = [(math.log(q.strike / chain.spot), q.iv) for q in chain.quotes if q.iv]
    n = len(pts)
    mx = sum(x for x, _ in pts) / n
    my = sum(y for _, y in pts) / n
    b = sum((x - mx) * (y - my) for x, y in pts) / sum((x - mx) ** 2 for x, _ in pts)
    atm = my - b * mx
    return atm / (vix / 100), -b / atm


def model_chain(today: date, spot: float, vix: float, expiries: list[date], extra_strikes: set[tuple[date, float]],
                m: ModelParams) -> Chain:
    atm = m.vix_to_atm * vix / 100
    asof = datetime.combine(today, time(15, 0), ET)
    quotes = []
    strikes = [float(k) for k in range(math.floor(spot * m.strike_lo), math.floor(spot) + 1, int(m.strike_step))]
    wanted = {(e, k) for e in expiries for k in strikes} | extra_strikes
    for e, k in wanted:
        t = max((e - today).days, 0) / 365
        iv = min(max(atm * (1 - m.skew * math.log(k / spot)), 0.05), 3.0)
        mid = bs.price(spot, k, t, iv, "P", m.rate, m.div_yield)
        h = half_spread(mid, vix)
        quotes.append(OptionQuote(k, "P", e, bid=max(round(mid - h, 2), 0.0), ask=round(mid + h, 2),
                                  delta=bs.delta(spot, k, t, iv, "P", m.rate, m.div_yield), iv=iv,
                                  quote_time=asof))
    return Chain("SPY", spot, asof, quotes)


@dataclass
class Result:
    days: list[date]
    equity: list[float]
    trades: list[dict]
    start_equity: float

    def stats(self) -> dict:
        eq = self.equity
        rets = [eq[i] / eq[i - 1] - 1 for i in range(1, len(eq))]
        years = (self.days[-1] - self.days[0]).days / 365.25
        peak, mdd = eq[0], 0.0
        for v in eq:
            peak = max(peak, v)
            mdd = min(mdd, v / peak - 1)
        pnls = [t["pnl"] for t in self.trades]
        wins = [p for p in pnls if p > 0]
        losses = [p for p in pnls if p <= 0]
        sharpe = (statistics.mean(rets) / statistics.pstdev(rets) * math.sqrt(252)) if rets and statistics.pstdev(rets) else 0.0
        return {
            "years": round(years, 2), "trades": len(pnls),
            "win_rate": round(len(wins) / len(pnls), 3) if pnls else 0.0,
            "total_pnl": round(eq[-1] - self.start_equity, 0),
            "cagr": round((eq[-1] / self.start_equity) ** (1 / years) - 1, 4) if years > 0 else 0.0,
            "max_drawdown": round(mdd, 4), "sharpe": round(sharpe, 2),
            "avg_win": round(statistics.mean(wins), 0) if wins else 0.0,
            "avg_loss": round(statistics.mean(losses), 0) if losses else 0.0,
            "worst_trade": round(min(pnls), 0) if pnls else 0.0,
            "profit_factor": round(sum(wins) / -sum(losses), 2) if losses and sum(losses) < 0 else float("inf"),
        }

    def by_year(self) -> dict[int, float]:
        out: dict[int, float] = {}
        for t in self.trades:
            out[t["exit"].year] = out.get(t["exit"].year, 0.0) + t["pnl"]
        return {k: round(v, 0) for k, v in sorted(out.items())}


def run_backtest(series: list[tuple[date, float, float]], cfg: TraderConfig, m: ModelParams | None = None,
                 start: date | None = None, end: date | None = None) -> Result:
    m = m or ModelParams()
    cfg = replace(cfg, mode="paper")
    s = cfg.strategy
    closes = [c / m.spx_to_spy for _, c, _ in series]
    tmp = tempfile.TemporaryDirectory()
    state = State.load(tmp.name)
    broker = PaperBroker(cfg)
    days, equity = [], []
    for i, (d, close, vix) in enumerate(series):
        if (start and d < start) or (end and d > end):
            continue
        spot = closes[i]
        sma = None
        if s.trend_sma_days:
            if i + 1 < s.trend_sma_days:
                continue
            sma = sum(closes[i + 1 - s.trend_sma_days:i + 1]) / s.trend_sma_days
        held = {(p.expiry, p.short_strike) for p in state.open_positions()} | \
               {(p.expiry, p.long_strike) for p in state.open_positions()}
        chain = model_chain(d, spot, vix, _fridays(d, s.min_dte, s.max_dte),
                            {(e, k) for e, k in held if e >= d}, m)
        now = datetime.combine(d, time(15, 0), ET)
        run_cycle(cfg, state, broker, chain, MarketContext(vix=vix, sma=sma), now,
                  equity=cfg.risk.account_equity + state.realized_total(), check_hours=False, check_age=False)
        days.append(d)
        equity.append(cfg.risk.account_equity + state.total_pnl())
    trades = [{"id": p.id, "entry": p.entry_date, "exit": p.exit_date, "qty": p.qty, "credit": p.entry_credit,
               "debit": p.exit_debit, "pnl": p.realized(), "reason": p.exit_reason.split(":")[0]}
              for p in state.positions if p.status == "closed"]
    tmp.cleanup()
    return Result(days, equity, trades, cfg.risk.account_equity)


def buy_and_hold(series, start_equity: float, start: date | None = None, end: date | None = None) -> dict:
    pts = [(d, c) for d, c, _ in series if (not start or d >= start) and (not end or d <= end)]
    eq = [start_equity * c / pts[0][1] for _, c in pts]
    peak, mdd = eq[0], 0.0
    for v in eq:
        peak = max(peak, v)
        mdd = min(mdd, v / peak - 1)
    years = (pts[-1][0] - pts[0][0]).days / 365.25
    return {"total_pnl": round(eq[-1] - start_equity, 0), "cagr": round((eq[-1] / start_equity) ** (1 / years) - 1, 4),
            "max_drawdown": round(mdd, 4)}
