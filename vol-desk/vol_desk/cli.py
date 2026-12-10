"""Command line: ``python -m vol_desk <command>``."""
from __future__ import annotations

import argparse
import json
from datetime import date, timedelta
from pathlib import Path

from .exits import evaluate_exit
from .forward_test import score_journal, summarize
from .io import load_bars, load_positions, save_bars, save_chain
from .pipeline import DISCLAIMER, append_journal, render_markdown, run_scan
from .regime import RegimeInputs


def _regime(path: str | None) -> RegimeInputs | None:
    if not path:
        return None
    return RegimeInputs(**json.loads(Path(path).read_text()))


def cmd_scan(a) -> None:
    asof = date.fromisoformat(a.asof)
    res = run_scan(a.chains, asof, a.store, a.bars, _regime(a.regime))
    md = render_markdown(res)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"scan-{asof.isoformat()}.md").write_text(md)
    n = append_journal(res, out / "journal.csv")
    print(md)
    print(f"[wrote {out / f'scan-{asof.isoformat()}.md'}; {n} picks appended to {out / 'journal.csv'}]")


def cmd_exits(a) -> None:
    print(f"> {DISCLAIMER}\n")
    for p in load_positions(a.positions):
        bars = [b for b in load_bars(Path(a.bars) / f"{p.symbol}.csv") if b.day > p.entry_date]
        d = evaluate_exit(p, bars)
        print(f"{p.symbol:6} {d.action:15} day {d.sessions:<3} progress {d.progress:6.0%}  {d.reason}")


def cmd_score(a) -> None:
    print(summarize(score_journal(a.journal, a.bars)))


def cmd_fetch(a) -> None:
    from .fetch_yf import fetch
    done = fetch([t.strip() for t in a.tickers.split(",") if t.strip()], a.out)
    print(f"fetched {len(done)}: {', '.join(done)}")


def cmd_demo(a) -> None:
    from .synthetic import make_bars, make_chain

    root = Path(a.out)
    d2 = date(2026, 12, 9)
    d1 = d2 - timedelta(days=1)
    # (symbol, spot, call wall, put wall, day-1 call OI, day-2 call OI, put OI, trend end/start)
    names = [
        ("AAA", 100.0, 112, 88, 9_000, 60_000, 20_000, (60, 100), None),   # dealer delta flips call-side
        ("BBB", 50.0, 56, 44, 25_000, 26_000, 9_000, (30, 50), None),       # bullish but no fresh change
        ("CCC", 200.0, 222, 180, 8_000, 70_000, 25_000, (150, 200), 200),  # target on a spike-crash high
        ("DDD", 80.0, 70, 90, 8_000, 9_000, 50_000, (120, 80), None),       # bearish structure
    ]
    for sym, spot, cw, pw, c1, c2, poi, (p0, p1), spike in names:
        save_chain(make_chain(sym, d1, spot * 0.99, cw, pw, call_oi=c1, put_oi=poi), root / "chains" / d1.isoformat() / f"{sym}.json")
        save_chain(make_chain(sym, d2, spot, cw, pw, call_oi=c2, put_oi=poi), root / "chains" / d2.isoformat() / f"{sym}.json")
        bars = make_bars(d2, p0, p1, spike_at=spike)
        if spike is not None:  # move the spike high onto the call wall for the demo
            b = bars[spike]
            scale = cw / b.high
            bars[spike] = type(b)(b.day, b.open, cw, b.low, b.close * scale if b.close * scale < cw else b.close, b.volume)
        save_bars(bars, root / "bars" / f"{sym}.csv")
    regime = RegimeInputs(spy_change_pct=0.7, qqq_change_pct=0.9, vix_delta_balance=-0.3)
    for d in (d1, d2):
        res = run_scan(root / "chains", d, root / "history", root / "bars", regime)
    md = render_markdown(res)
    (root / f"scan-{d2.isoformat()}.md").write_text(md)
    print(md)
    print("[synthetic data: this demonstrates the mechanics only]")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="vol_desk", description="GEX / dealer-positioning options screen (research only)")
    sub = ap.add_subparsers(required=True)

    s = sub.add_parser("scan", help="run the evening scan for one date")
    s.add_argument("--chains", required=True, help="dir of chain JSON (optionally in <date>/ subfolders)")
    s.add_argument("--asof", required=True)
    s.add_argument("--bars", help="dir of <SYMBOL>.csv daily bars")
    s.add_argument("--store", default="data/history", help="day-over-day delta-balance history")
    s.add_argument("--regime", help="JSON with RegimeInputs fields")
    s.add_argument("--out", default="reports")
    s.set_defaults(fn=cmd_scan)

    e = sub.add_parser("exits", help="apply the stop framework to open positions")
    e.add_argument("--positions", required=True)
    e.add_argument("--bars", required=True)
    e.set_defaults(fn=cmd_exits)

    sc = sub.add_parser("score", help="forward-test journaled picks against later price bars")
    sc.add_argument("--journal", required=True)
    sc.add_argument("--bars", required=True)
    sc.set_defaults(fn=cmd_score)

    f = sub.add_parser("fetch", help="download chains + bars from Yahoo (needs yfinance)")
    f.add_argument("--tickers", required=True, help="comma separated")
    f.add_argument("--out", default="data")
    f.set_defaults(fn=cmd_fetch)

    dm = sub.add_parser("demo", help="run end-to-end on synthetic data")
    dm.add_argument("--out", default="demo-data")
    dm.set_defaults(fn=cmd_demo)

    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
