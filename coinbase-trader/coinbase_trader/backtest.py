"""Daily backtest of the exact rule in ``strategy.py``, with fees and slippage.

Each product gets an equal sleeve, rebalanced once a day at the close using only data up
to that close (the live bot trades a few minutes after the 00:00 UTC daily close, so the
fill is near that close; ``slippage`` covers the gap). Weights drift with price between
rebalances, and a trade happens only when ``needs_trade`` says so, as in the live engine.
"""
from __future__ import annotations

import csv
import math
import statistics
from dataclasses import dataclass, replace
from pathlib import Path

from .config import CostConfig, StrategyConfig
from .strategy import needs_trade, target_weight


def load_csv(path: str | Path) -> tuple[list[str], list[float]]:
    rows = list(csv.DictReader(Path(path).open()))
    return [r["date"] for r in rows], [float(r["close"]) for r in rows]


@dataclass
class Result:
    dates: list[str]
    equity: list[float]
    turnover: float         # sum of |trade| / portfolio value at the time
    fees: float             # total fees as a share of starting capital
    exposure: float          # average share of capital in coins

    def stats(self) -> dict:
        e = self.equity
        rets = [e[i] / e[i - 1] - 1 for i in range(1, len(e))]
        years = len(e) / 365
        sd = statistics.pstdev(rets) if len(rets) > 1 else 0
        peak, mdd = e[0], 0.0
        for v in e:
            peak = max(peak, v)
            mdd = min(mdd, v / peak - 1)
        return {"start": self.dates[0], "end": self.dates[-1], "multiple": e[-1] / e[0],
                "cagr": (e[-1] / e[0]) ** (1 / years) - 1 if years > 0 else 0.0,
                "vol": sd * math.sqrt(365), "sharpe": statistics.mean(rets) / sd * math.sqrt(365) if sd else 0.0,
                "max_dd": mdd, "turnover_per_year": self.turnover / years if years else 0.0,
                "fees_pct_of_start": self.fees, "exposure": self.exposure}


def run(series: dict[str, tuple[list[str], list[float]]], s: StrategyConfig, costs: CostConfig,
        start: str | None = None, end: str | None = None, buy_and_hold: bool = False,
        capital: float = 1.0) -> Result:
    """``series`` maps product -> (dates, closes). Only dates common to all products are traded."""
    common = sorted(set.intersection(*(set(d) for d, _ in series.values())))
    idx = {p: {d: i for i, d in enumerate(dates)} for p, (dates, _) in series.items()}
    n = len(series)
    cash = {p: capital / n for p in series}
    units = {p: 0.0 for p in series}
    out_d, out_e, turnover, fees, expo = [], [], 0.0, 0.0, []
    started = False
    cost = costs.taker_fee + costs.slippage
    need = max(s.sma_days, s.vol_days + 1)
    for d in common:
        if start and d < start:
            continue
        if end and d > end:
            break
        total, coin_val = 0.0, 0.0
        before = sum(cash[q] + units[q] * series[q][1][idx[q][d]] for q in series)
        for p, (dates, closes) in series.items():
            i = idx[p][d]
            px = closes[i]
            sleeve = cash[p] + units[p] * px
            cur_w = units[p] * px / sleeve if sleeve > 0 else 0.0
            w = 1.0 if buy_and_hold else target_weight(closes[max(0, i + 1 - need): i + 1], s)[0]
            if (buy_and_hold and not started) or (not buy_and_hold and needs_trade(w, cur_w, s.rebalance_band)):
                trade = w * sleeve - units[p] * px          # quote amount to buy (+) or sell (-)
                fee = abs(trade) * cost
                units[p] += trade / px
                cash[p] -= trade + fee
                turnover += abs(trade) / before
                fees += fee
            total += cash[p] + units[p] * px
            coin_val += units[p] * px
        started = True
        out_d.append(d)
        out_e.append(total)
        expo.append(coin_val / total if total else 0.0)
    return Result(out_d, out_e, turnover, fees / capital, statistics.mean(expo) if expo else 0.0)


def fmt(name: str, st: dict) -> str:
    return (f"| {name} | {st['cagr']:+.1%} | {st['max_dd']:.0%} | {st['sharpe']:.2f} | {st['vol']:.0%} | "
            f"{st['multiple']:.2f}x | {st['exposure']:.0%} | {st['turnover_per_year']:.1f}x |")


HEADER = ("| strategy | CAGR | max drawdown | Sharpe | vol | end / start | avg in coins | turnover/yr |\n"
          "|---|---|---|---|---|---|---|---|")


def report(series, s: StrategyConfig, costs: CostConfig, split: str = "2022-01-01") -> str:
    """The tables in BACKTEST.md: in-sample, out-of-sample, fee stress and parameter neighbours."""
    first = max(d[0] for d, _ in series.values())
    periods = {f"in-sample {first[:4]}-{int(split[:4]) - 1}": (None, split),
               f"out-of-sample {split[:4]}-now": (split, None), "full history": (None, None)}
    lines = []
    for name, (a, b) in periods.items():
        lines += [f"\n### {name}\n", HEADER]
        lines.append(fmt("buy and hold, 50/50", run(series, s, costs, a, b, buy_and_hold=True).stats()))
        lines.append(fmt(f"trend: SMA{s.sma_days}, {s.target_vol:.0%} vol target", run(series, s, costs, a, b).stats()))
        for p in series:
            one = {p: series[p]}
            lines.append(fmt(f"{p} only, buy and hold", run(one, s, costs, a, b, buy_and_hold=True).stats()))
            lines.append(fmt(f"{p} only, trend", run(one, s, costs, a, b).stats()))
    lines += ["\n### fee stress (out-of-sample)\n", HEADER]
    for fee in (0.0025, 0.006, 0.012):
        c = replace(costs, taker_fee=fee)
        lines.append(fmt(f"trend, fee {fee:.2%} + slippage {costs.slippage:.2%}", run(series, s, c, split).stats()))
    lines += ["\n### neighbouring parameters (out-of-sample), to show the result is not one lucky setting\n", HEADER]
    for sma in (30, 50, 100, 200):
        for tv in (0.3, 0.4, 0.6):
            lines.append(fmt(f"SMA{sma}, {tv:.0%} vol target", run(series, replace(s, sma_days=sma, target_vol=tv), costs, split).stats()))
    return "\n".join(lines)
