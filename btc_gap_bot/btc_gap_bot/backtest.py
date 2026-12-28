"""Backtest harness for the gap strategy.

* Chronological train / validation / out-of-sample split (default 60/20/20).
* Parameters are tuned on TRAIN only (small grid), checked on VALIDATION, and
  reported once on OUT-OF-SAMPLE. Indicators are causal so earlier bars warm them up.
* Execution model: market entries fill at next bar open +/- slippage (bps + ATR
  fraction) at taker fee; limit entries fill at the limit at maker fee only if the
  bar trades through it (a bare touch fills ``touch_fill_fraction``); every fill is
  capped at ``max_volume_participation`` of bar volume (partial fills); stops fill at
  the stop minus slippage, or at the open if price gaps through; if stop and target
  are both inside one bar the stop is assumed first; positions time out after
  ``max_hold_bars`` at the close.
* The same RiskManager rules as live (daily loss limit, loss-streak cooldown) apply.

Usage::

    python -m btc_gap_bot.backtest --fetch --start 2023-01-01 --end 2026-12-01
    python -m btc_gap_bot.backtest --csv data/btc_usd_1h.csv --report reports/backtest.md
"""
from __future__ import annotations

import argparse
import itertools
import json
import math
import time
from dataclasses import asdict, dataclass, field, replace
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from .config import BotConfig
from .gaps import detect_at
from .indicators import add_features
from .risk import RiskManager
from .sizing import position_size
from .strategy import best_signal

WARMUP_BARS = 120
TOUCH_TOL = 0.0002  # price within 2 bps of the limit counts as a bare touch


@dataclass
class Trade:
    side: str
    mode: str
    kind: str
    entry_time: str
    exit_time: str
    entry: float
    exit: float
    qty: float
    requested_qty: float
    stop: float
    target: float
    pnl: float
    gross_pnl: float
    fees: float
    r_multiple: float
    exit_reason: str        # target | stop | stop_gap_through | timeout
    bars_held: int
    flags: List[str] = field(default_factory=list)


@dataclass
class SplitResult:
    name: str
    start: str
    end: str
    bars: int
    metrics: Dict[str, float]
    benchmark: Dict[str, float]
    edge_cases: Dict[str, int]
    trades: List[Trade]


def _slip(price: float, atr_v: float, cfg: BotConfig) -> float:
    return price * cfg.slippage_bps / 1e4 + (0 if math.isnan(atr_v) else atr_v * cfg.slippage_atr_frac)


def simulate(df: pd.DataFrame, cfg: BotConfig, start: int, end: int) -> Tuple[List[Trade], pd.Series, Dict[str, int]]:
    """Run the strategy over bars [start, end) of a feature frame. Returns trades, equity curve, edge-case counts."""
    o, h, l, c, v = (df[k].to_numpy() for k in ("open", "high", "low", "close", "volume"))
    atr_a = df["atr"].to_numpy()
    times = df.index
    bar_s = cfg.bar_seconds
    risk = RiskManager(cfg, quiet=True)
    equity = cfg.starting_equity
    trades: List[Trade] = []
    curve = np.empty(end - start)
    ec = dict(signals=0, risk_blocked=0, size_zero=0, missed_limit_entries=0, partial_fills=0,
              entry_cancel_gap_through=0, stop_gap_through=0, same_bar_stop_and_target=0,
              fade_gap_not_filled=0, fade_gap_filled=0, timeouts=0)
    pend = None   # dict(signal, qty, expires, created)
    pos = None    # dict(...)

    def close_pos(i: int, price: float, reason: str, maker: bool) -> None:
        nonlocal pos, equity
        sgn = 1 if pos["side"] == "long" else -1
        exit_fee = price * pos["qty"] * (cfg.maker_fee if maker else cfg.taker_fee)
        gross = (price - pos["entry"]) * pos["qty"] * sgn
        fees = pos["entry_fee"] + exit_fee
        pnl = gross - fees
        equity += pnl
        risk_amt = abs(pos["entry"] - pos["stop"]) * pos["qty"]
        flags = list(pos["flags"])
        if pos["mode"] == "fade":
            if reason == "target":
                ec["fade_gap_filled"] += 1
            else:
                ec["fade_gap_not_filled"] += 1
                flags.append("gap_fill_failed")
        trades.append(Trade(pos["side"], pos["mode"], pos["kind"], str(times[pos["bar"]]), str(times[i]),
                            pos["entry"], price, pos["qty"], pos["req_qty"], pos["stop"], pos["target"],
                            pnl, gross, fees, pnl / risk_amt if risk_amt > 0 else 0.0, reason,
                            i - pos["bar"], flags))
        risk.record_trade_close(pnl, times[i].timestamp() + bar_s)
        pos = None

    def open_pos(i: int, price: float, qty: float, maker: bool, sig, flags) -> None:
        nonlocal pos
        fee = price * qty * (cfg.maker_fee if maker else cfg.taker_fee)
        pos = dict(side=sig.side, mode=sig.mode, kind=sig.gap.kind, entry=price, qty=qty,
                   req_qty=pend["qty"], stop=sig.stop, target=sig.take_profit, bar=i,
                   entry_fee=fee, flags=flags)

    def check_exit(i: int, entry_bar: bool) -> None:
        if pos is None:
            return
        long = pos["side"] == "long"
        stop, tgt, slip = pos["stop"], pos["target"], _slip(c[i], atr_a[i], cfg)
        stop_hit = l[i] <= stop if long else h[i] >= stop
        tgt_hit = (h[i] >= tgt * (1 + TOUCH_TOL)) if long else (l[i] <= tgt * (1 - TOUCH_TOL))
        if not entry_bar and ((long and o[i] <= stop) or (not long and o[i] >= stop)):
            ec["stop_gap_through"] += 1
            pos["flags"].append("stop_gap_through")
            close_pos(i, o[i] - slip if long else o[i] + slip, "stop_gap_through", False)
            return
        if stop_hit:
            if tgt_hit:
                ec["same_bar_stop_and_target"] += 1
                pos["flags"].append("same_bar_ambiguous")
            close_pos(i, stop - slip if long else stop + slip, "stop", False)
            return
        if tgt_hit and not entry_bar:
            close_pos(i, tgt, "target", True)
            return
        if i - pos["bar"] >= cfg.max_hold_bars:
            ec["timeouts"] += 1
            close_pos(i, c[i] - slip if long else c[i] + slip, "timeout", False)

    for k, i in enumerate(range(start, end)):
        # 1) pending entry
        if pend is not None and pos is None:
            sig = pend["signal"]
            long = sig.side == "long"
            cap = cfg.max_volume_participation * v[i]
            if sig.entry_type == "market":
                px = o[i] + (_slip(o[i], atr_a[i], cfg) if long else -_slip(o[i], atr_a[i], cfg))
                if (long and not (sig.stop < px < sig.take_profit)) or (not long and not (sig.take_profit < px < sig.stop)):
                    ec["entry_cancel_gap_through"] += 1
                else:
                    qty = min(pend["qty"], cap)
                    flags = []
                    if qty < pend["qty"]:
                        ec["partial_fills"] += 1
                        flags.append("partial_fill")
                    if qty >= cfg.min_base_size:
                        open_pos(i, px, qty, False, sig, flags)
                        check_exit(i, entry_bar=True)
                pend = None
            else:
                lim = sig.entry_price
                through = l[i] < lim * (1 - TOUCH_TOL) if long else h[i] > lim * (1 + TOUCH_TOL)
                touched = l[i] <= lim if long else h[i] >= lim
                if touched:
                    frac = 1.0 if through else cfg.touch_fill_fraction
                    qty = min(pend["qty"] * frac, cap)
                    flags = []
                    if qty < pend["qty"]:
                        ec["partial_fills"] += 1
                        flags.append("partial_fill")
                    if qty >= cfg.min_base_size:
                        open_pos(i, lim, qty, True, sig, flags)
                        check_exit(i, entry_bar=True)
                    pend = None
                elif i >= pend["expires"]:
                    ec["missed_limit_entries"] += 1
                    pend = None
        elif pos is not None:
            check_exit(i, entry_bar=False)

        # 2) new signal on this closed bar
        if pos is None and pend is None:
            gaps = detect_at(df, i, cfg)
            if gaps:
                sig, _ = best_signal(gaps, atr_a[i], cfg)
                if sig is not None:
                    ec["signals"] += 1
                    now = times[i].timestamp() + bar_s
                    if risk.blocking_reasons(now, equity, 0):
                        ec["risk_blocked"] += 1
                    else:
                        qty = position_size(equity, sig.entry_price, sig.stop, cfg,
                                            entry_is_maker=sig.entry_type == "limit")
                        if qty <= 0:
                            ec["size_zero"] += 1
                        else:
                            pend = dict(signal=sig, qty=qty, expires=i + cfg.entry_ttl_bars)
        # mark to market
        mtm = equity
        if pos is not None:
            sgn = 1 if pos["side"] == "long" else -1
            mtm += (c[i] - pos["entry"]) * pos["qty"] * sgn - pos["entry_fee"]
        curve[k] = mtm

    if pos is not None:  # flatten at the end of the window
        close_pos(end - 1, c[end - 1], "timeout", False)
        curve[-1] = equity
    return trades, pd.Series(curve, index=times[start:end]), ec


def max_drawdown(curve: pd.Series) -> float:
    if curve.empty:
        return 0.0
    peak = curve.cummax()
    return float(((curve - peak) / peak).min())


def compute_metrics(trades: List[Trade], curve: pd.Series, cfg: BotConfig) -> Dict[str, float]:
    n = len(trades)
    wins = [t for t in trades if t.pnl > 0]
    gp = sum(t.pnl for t in wins)
    gl = -sum(t.pnl for t in trades if t.pnl <= 0)
    gross_w = sum(t.gross_pnl for t in trades if t.gross_pnl > 0)
    gross_l = -sum(t.gross_pnl for t in trades if t.gross_pnl <= 0)
    rets = curve.pct_change().dropna()
    bars_per_year = 365 * 86400 / cfg.bar_seconds
    sharpe = float(rets.mean() / rets.std() * math.sqrt(bars_per_year)) if len(rets) > 1 and rets.std() > 0 else 0.0
    return {
        "trades": n,
        "win_rate": len(wins) / n if n else 0.0,
        "profit_factor": gp / gl if gl > 0 else (float("inf") if gp > 0 else 0.0),
        "gross_profit_factor_before_fees": gross_w / gross_l if gross_l > 0 else (float("inf") if gross_w > 0 else 0.0),
        "net_return": float(curve.iloc[-1] / cfg.starting_equity - 1) if len(curve) else 0.0,
        "max_drawdown": max_drawdown(curve),
        "sharpe": sharpe,
        "avg_r": float(np.mean([t.r_multiple for t in trades])) if n else 0.0,
        "fees_paid": float(sum(t.fees for t in trades)),
        "fade_trades": sum(1 for t in trades if t.mode == "fade"),
        "continuation_trades": sum(1 for t in trades if t.mode == "continuation"),
        "long_trades": sum(1 for t in trades if t.side == "long"),
        "short_trades": sum(1 for t in trades if t.side == "short"),
    }


def buy_and_hold(df: pd.DataFrame, start: int, end: int, cfg: BotConfig) -> Dict[str, float]:
    entry = df["open"].iat[start] * (1 + cfg.taker_fee)
    closes = df["close"].iloc[start:end]
    curve = cfg.starting_equity * closes / entry
    final = closes.iat[-1] * (1 - cfg.taker_fee) / entry
    return {"net_return": float(final - 1), "max_drawdown": max_drawdown(curve)}


def run_split(df: pd.DataFrame, cfg: BotConfig, name: str, start: int, end: int) -> SplitResult:
    trades, curve, ec = simulate(df, cfg, start, end)
    return SplitResult(name, str(df.index[start]), str(df.index[end - 1]), end - start,
                       compute_metrics(trades, curve, cfg), buy_and_hold(df, start, end, cfg), ec, trades)


def split_bounds(n: int, fractions=(0.6, 0.2, 0.2)) -> List[Tuple[int, int]]:
    usable = n - WARMUP_BARS
    if usable < 300:
        raise ValueError(f"need at least {WARMUP_BARS + 300} bars, got {n}")
    a = WARMUP_BARS
    b = a + int(usable * fractions[0])
    c = b + int(usable * fractions[1])
    return [(a, b), (b, c), (c, n)]


DEFAULT_GRID = {
    "gap_pct_threshold": [0.008, 0.012, 0.02],
    "fade_min_atr": [1.5, 2.0, 3.0],
    "reward_risk": [1.5, 2.5],
}


def _objective(m: Dict[str, float], min_trades: int) -> float:
    if m["trades"] < min_trades:
        return -1e9 + m["trades"]
    pf = m["profit_factor"]
    return (5.0 if math.isinf(pf) else pf) + 0.1 * m["net_return"]


def optimise(df: pd.DataFrame, cfg: BotConfig, start: int, end: int, grid: Dict[str, list],
             min_trades: int = 20) -> Tuple[BotConfig, List[dict]]:
    rows = []
    keys = list(grid)
    for combo in itertools.product(*(grid[k] for k in keys)):
        trial = replace(cfg, **dict(zip(keys, combo)))
        trades, curve, _ = simulate(df, trial, start, end)
        m = compute_metrics(trades, curve, trial)
        rows.append({"params": dict(zip(keys, combo)), **m, "score": _objective(m, min_trades)})
    rows.sort(key=lambda r: r["score"], reverse=True)
    return replace(cfg, **rows[0]["params"]), rows


def flag_results(results: Dict[str, SplitResult], grid_rows: List[dict], data_issues: List[str]) -> List[str]:
    flags = list(f"data quality: {d}" for d in data_issues)
    tr, va, oos = results["train"].metrics, results["validation"].metrics, results["out_of_sample"].metrics
    for name, r in results.items():
        if r.metrics["trades"] < 30:
            flags.append(f"LOW SAMPLE: only {r.metrics['trades']} trades in {name}; win rate/PF are not statistically meaningful")
    def pf(x):
        return 5.0 if math.isinf(x) else x
    if pf(tr["profit_factor"]) > 1.2 and (pf(va["profit_factor"]) < 1.0 or pf(oos["profit_factor"]) < 1.0):
        flags.append("OVERFITTING: profitable on train but PF < 1 on validation or out-of-sample")
    if pf(tr["profit_factor"]) > 0 and pf(oos["profit_factor"]) < 0.6 * pf(tr["profit_factor"]):
        flags.append(f"DEGRADATION: out-of-sample PF {oos['profit_factor']:.2f} is <60% of train PF {tr['profit_factor']:.2f}")
    if grid_rows:
        frac = sum(1 for r in grid_rows if r["trades"] >= 10 and pf(r["profit_factor"]) > 1.0) / len(grid_rows)
        if frac < 0.3:
            flags.append(f"PARAMETER FRAGILITY: only {frac:.0%} of the train grid had PF > 1; the chosen set is likely luck")
    for name, r in results.items():
        m = r.metrics
        if m["gross_profit_factor_before_fees"] > 1.0 and m["profit_factor"] < 1.0:
            flags.append(f"FEES EAT THE EDGE in {name}: gross PF {m['gross_profit_factor_before_fees']:.2f} -> net PF {m['profit_factor']:.2f}")
    o = results["out_of_sample"]
    if o.metrics["net_return"] < o.benchmark["net_return"]:
        flags.append(f"UNDERPERFORMS BUY-AND-HOLD out-of-sample ({o.metrics['net_return']:.2%} vs {o.benchmark['net_return']:.2%})")
    for name, r in results.items():
        e = r.edge_cases
        fades = e["fade_gap_filled"] + e["fade_gap_not_filled"]
        if fades and e["fade_gap_not_filled"] / fades > 0.5:
            flags.append(f"GAP-FILL ASSUMPTION FAILS in {name}: {e['fade_gap_not_filled']}/{fades} fades never reached the fill level")
        if e["stop_gap_through"]:
            flags.append(f"{name}: {e['stop_gap_through']} stops gapped through (filled worse than the stop)")
        if e["same_bar_stop_and_target"]:
            flags.append(f"{name}: {e['same_bar_stop_and_target']} bars hit stop and target together (assumed stop; use smaller bars to resolve)")
        if e["missed_limit_entries"]:
            flags.append(f"{name}: {e['missed_limit_entries']} continuation limit entries never filled (pullback did not come)")
        if e["entry_cancel_gap_through"]:
            flags.append(f"{name}: {e['entry_cancel_gap_through']} market entries cancelled because the next open was already past stop/target")
    return flags


def run_full(df_raw: pd.DataFrame, cfg: BotConfig, grid: Optional[Dict[str, list]] = None,
             data_issues: Optional[List[str]] = None) -> dict:
    df = add_features(df_raw, cfg.atr_period, cfg.volume_lookback, cfg.trend_ema_period)
    (a, b), (b2, c), (c2, d) = split_bounds(len(df))
    grid_rows: List[dict] = []
    best = cfg
    if grid:
        best, grid_rows = optimise(df, cfg, a, b, grid)
    results = {
        "train": run_split(df, best, "train", a, b),
        "validation": run_split(df, best, "validation", b2, c),
        "out_of_sample": run_split(df, best, "out_of_sample", c2, d),
    }
    flags = flag_results(results, grid_rows, data_issues or [])
    return {"config": best.to_dict(), "results": results, "grid": grid_rows, "flags": flags}


def format_report(out: dict) -> str:
    res: Dict[str, SplitResult] = out["results"]
    lines = ["# BTC gap strategy backtest", ""]
    cfg = out["config"]
    lines += [f"Product {cfg['product_id']}, {cfg['granularity']} candles, maker {cfg['maker_fee']:.2%} / taker {cfg['taker_fee']:.2%}, "
              f"slippage {cfg['slippage_bps']} bps + {cfg['slippage_atr_frac']} ATR, risk {cfg['risk_per_trade']:.2%}/trade.", ""]
    lines += ["Chosen (train-tuned) parameters: " + ", ".join(f"{k}={cfg[k]}" for k in DEFAULT_GRID), ""]
    hdr = "| Split | Window | Trades | Win rate | Profit factor | Gross PF (pre-fee) | Net return | Max DD | Sharpe | Fees | Buy & hold return | B&H max DD |"
    lines += [hdr, "|" + "---|" * 12]
    for r in res.values():
        m, bh = r.metrics, r.benchmark
        lines.append(f"| {r.name} | {r.start[:10]} → {r.end[:10]} | {m['trades']} | {m['win_rate']:.1%} | {m['profit_factor']:.2f} | "
                     f"{m['gross_profit_factor_before_fees']:.2f} | {m['net_return']:.2%} | {m['max_drawdown']:.2%} | {m['sharpe']:.2f} | "
                     f"${m['fees_paid']:,.0f} | {bh['net_return']:.2%} | {bh['max_drawdown']:.2%} |")
    lines += ["", "## Edge cases", "", "| Split | " + " | ".join(next(iter(res.values())).edge_cases) + " |",
              "|" + "---|" * (1 + len(next(iter(res.values())).edge_cases))]
    for r in res.values():
        lines.append(f"| {r.name} | " + " | ".join(str(x) for x in r.edge_cases.values()) + " |")
    lines += ["", "## Flags", ""] + [f"- {f}" for f in out["flags"] or ["none"]]
    if out["grid"]:
        lines += ["", "## Train grid (top 10 of %d)" % len(out["grid"]), "", "| params | trades | PF | net return |", "|---|---|---|---|"]
        for g in out["grid"][:10]:
            lines.append(f"| {g['params']} | {g['trades']} | {g['profit_factor']:.2f} | {g['net_return']:.2%} |")
    return "\n".join(lines) + "\n"


def main(argv=None) -> None:
    from .data import CoinbaseMarketData, load_csv, save_csv, validate_candles

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config")
    ap.add_argument("--csv", help="load candles from CSV (columns start,open,high,low,close,volume)")
    ap.add_argument("--fetch", action="store_true", help="download candles from Coinbase public API")
    ap.add_argument("--start", default="2023-01-01")
    ap.add_argument("--end", default=None)
    ap.add_argument("--save-csv", default=None)
    ap.add_argument("--no-optimise", action="store_true")
    ap.add_argument("--report", default="reports/backtest.md")
    ap.add_argument("--json", default=None, help="write trades + metrics JSON here")
    args = ap.parse_args(argv)

    cfg = BotConfig.load(args.config)
    if args.csv:
        df = load_csv(args.csv)
    elif args.fetch:
        s = int(pd.Timestamp(args.start, tz="UTC").timestamp())
        e = int(pd.Timestamp(args.end, tz="UTC").timestamp()) if args.end else int(time.time())
        df = CoinbaseMarketData().candles(cfg.product_id, cfg.granularity, s, e)
        if args.save_csv:
            save_csv(df, args.save_csv)
    else:
        ap.error("pass --csv or --fetch")
    issues = validate_candles(df, cfg.bar_seconds)
    out = run_full(df, cfg, None if args.no_optimise else DEFAULT_GRID, issues)
    report = format_report(out)
    import os
    os.makedirs(os.path.dirname(args.report) or ".", exist_ok=True)
    with open(args.report, "w") as fh:
        fh.write(report)
    print(report)
    if args.json:
        with open(args.json, "w") as fh:
            json.dump({"config": out["config"], "flags": out["flags"],
                       "results": {k: {**asdict(v)} for k, v in out["results"].items()}}, fh, default=str, indent=1)


if __name__ == "__main__":
    main()
