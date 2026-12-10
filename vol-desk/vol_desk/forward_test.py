"""Score journaled picks against what price actually did afterwards.

Simplified on purpose: daily bars only, so the "first 5-minute close above
pTrans" trigger is approximated by "next session's open, if the session
closes above pTrans". Results are on the underlying, not option P&L.
"""
from __future__ import annotations

import csv
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .exits import ExitConfig, Position, evaluate_exit
from .io import load_bars


@dataclass
class Outcome:
    asof: str
    symbol: str
    result: str  # WIN_T1 | LOSS | TIME_OR_STALL | OPEN | NO_TRIGGER | NO_DATA
    entry: float | None
    exit: float | None
    ret: float | None
    sessions: int


def score_journal(journal: str | Path, bars_dir: str | Path, cfg: ExitConfig | None = None) -> list[Outcome]:
    out: list[Outcome] = []
    with Path(journal).open() as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        sym, asof = r["symbol"], date.fromisoformat(r["asof"])
        bars = [b for b in load_bars(Path(bars_dir) / f"{sym}.csv") if b.day > asof]
        if not bars or not r.get("t1") or not r.get("n_trans") or not r.get("p_trans"):
            out.append(Outcome(r["asof"], sym, "NO_DATA", None, None, None, 0))
            continue
        p_trans, n_trans, t1 = float(r["p_trans"]), float(r["n_trans"]), float(r["t1"])
        first = bars[0]
        if first.close < p_trans:
            out.append(Outcome(r["asof"], sym, "NO_TRIGGER", None, None, None, 0))
            continue
        entry = max(first.open, p_trans)
        pos = Position(sym, first.day, entry, p_trans, n_trans, t1)
        result, exit_px, n = "OPEN", bars[-1].close, len(bars) - 1
        for i in range(1, len(bars)):
            d = evaluate_exit(pos, bars[1:i + 1], cfg)
            if d.action == "T1_HIT":
                result, exit_px, n = "WIN_T1", t1, i
                break
            if d.action in ("EXIT", "EXIT_NEXT_OPEN"):
                px = bars[i + 1].open if d.action == "EXIT_NEXT_OPEN" and i + 1 < len(bars) else bars[i].close
                result = "LOSS" if px < entry else "TIME_OR_STALL"
                exit_px, n = px, i
                break
        out.append(Outcome(r["asof"], sym, result, entry, exit_px, (exit_px - entry) / entry, n))
    return out


def summarize(outcomes: list[Outcome]) -> str:
    c = Counter(o.result for o in outcomes)
    closed = [o for o in outcomes if o.result in ("WIN_T1", "LOSS", "TIME_OR_STALL")]
    wins = [o for o in closed if (o.ret or 0) > 0]
    lines = [f"picks: {len(outcomes)}  " + "  ".join(f"{k}: {v}" for k, v in sorted(c.items()))]
    if closed:
        avg = sum(o.ret for o in closed) / len(closed)
        lines.append(f"closed: {len(closed)}  win rate: {len(wins) / len(closed):.0%}  "
                     f"avg underlying return: {avg:+.2%}")
        if len(closed) < 30:
            lines.append("warning: fewer than 30 closed trades; the win rate is mostly noise.")
    return "\n".join(lines)
