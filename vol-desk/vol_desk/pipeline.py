"""Evening scan: chains -> levels -> grades/filters -> regime -> report + journal."""
from __future__ import annotations

import csv
from dataclasses import dataclass, asdict
from datetime import date
from pathlib import Path
from typing import Optional

from .contracts import candidate_calls
from .gex import compute_levels
from .io import fill_missing_iv, load_bars, load_chain
from .regime import Regime, RegimeInputs, evaluate_regime
from .screen import ScreenConfig, Setup, evaluate
from .store import HistoryStore

DISCLAIMER = (
    "Research output from a rules screen, not financial advice and not an order. "
    "GEX levels rest on an assumed dealer position that nobody can observe; the post's "
    "claimed win rate came from about two weeks of trades. Options can lose 100% of the premium. "
    "Paper-trade and journal this before risking money."
)


@dataclass
class ScanResult:
    asof: date
    setups: list[Setup]
    regime: Regime
    bulls: int
    bears: int
    ideas: dict[str, list]


def run_scan(
    chains_dir: str | Path,
    asof: date,
    store_dir: str | Path,
    bars_dir: Optional[str | Path] = None,
    regime_inputs: Optional[RegimeInputs] = None,
    cfg: Optional[ScreenConfig] = None,
) -> ScanResult:
    cfg = cfg or ScreenConfig()
    store = HistoryStore(store_dir)
    day_dir = Path(chains_dir) / asof.isoformat()
    files = sorted(day_dir.glob("*.json")) if day_dir.exists() else sorted(Path(chains_dir).glob("*.json"))
    setups: list[Setup] = []
    today_rows: dict[str, dict] = {}
    ideas: dict[str, list] = {}
    bulls = bears = 0
    snaps = {}
    for f in files:
        snap = fill_missing_iv(load_chain(f))
        if snap.asof != asof:
            continue
        lv = compute_levels(snap)
        bars = load_bars(Path(bars_dir) / f"{snap.underlying}.csv") if bars_dir else []
        bars = [b for b in bars if b.day <= asof]
        prior = store.prior_delta_balance(snap.underlying, asof)
        st = evaluate(snap.underlying, lv, prior, bars, cfg)
        setups.append(st)
        snaps[snap.underlying] = snap
        today_rows[snap.underlying] = {
            "delta_balance": lv.delta_balance, "spot": lv.spot, "p_trans": lv.p_trans,
            "n_trans": lv.n_trans, "zero_gex": lv.zero_gex, "plus_gex": lv.plus_gex, "grade": st.grade,
        }
        if lv.zero_gex is not None and lv.spot > lv.zero_gex and lv.delta_balance > 0:
            bulls += 1
        elif lv.zero_gex is not None and lv.spot < lv.zero_gex and lv.delta_balance < 0:
            bears += 1
    store.save(asof, today_rows)

    ri = regime_inputs or RegimeInputs()
    if ri.bull_count is None and ri.bear_count is None:
        ri.bull_count, ri.bear_count = bulls, bears
    regime = evaluate_regime(ri)

    for st in setups:
        if st.status == "BLOCKED":
            continue
        strong = st.grade == 11 or (st.db_change is not None and st.db_change >= cfg.high_db_change)
        if not regime.allows(st.track, strong):
            st.reasons.append(f"regime {regime.passed}/3 gates does not allow {st.track} entries")
            st.status = "BLOCKED"
            continue
        stop = max(st.n_trans or 0.0, (st.p_trans or st.spot) * 0.90)
        ideas[st.symbol] = [asdict(i) for i in candidate_calls(snaps[st.symbol], st.t1, stop)]

    order = {"CONFIRMED": 0, "PENDING": 1, "BLOCKED": 2}
    setups.sort(key=lambda s: (order[s.status], -s.grade, -(s.rr or 0)))
    return ScanResult(asof, setups, regime, bulls, bears, ideas)


def _fmt(v, nd=2):
    if v is None:
        return "-"
    if isinstance(v, float):
        return f"{v:.{nd}f}"
    return str(v)


def render_markdown(res: ScanResult, show_blocked: int = 15) -> str:
    L = [f"# Vol Desk scan for {res.asof.isoformat()}", "", f"> {DISCLAIMER}", "",
         f"## Regime: {res.regime.passed}/3 gates", ""]
    for k, v in res.regime.gates.items():
        L.append(f"- {'PASS' if v else ('FAIL' if v is False else 'NO DATA')}: {k}")
    for n in res.regime.notes:
        L.append(f"- note: {n}")
    L += ["", f"Universe: {len(res.setups)} names, {res.bulls} bullish, {res.bears} bearish "
              "(bull = spot above zero-gamma and call-side delta balance).", ""]
    live = [s for s in res.setups if s.status != "BLOCKED"]
    L += ["## Candidates (entry trigger: first 5-minute candle close above pTrans)", ""]
    if not live:
        L.append("None today. That is a normal outcome for a strict screen.")
    else:
        L.append("| Symbol | Status | Track | Grade | Spot | pTrans | nTrans | T1 (+GEX) | T2 | db | db chg | COTMP cushion | R/R (post) | R/R (real stop) |")
        L.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
        for s in live:
            L.append(f"| {s.symbol} | {s.status} | {s.track} | {s.grade}{' DEEP' if s.deep else ''} | {_fmt(s.spot)} | "
                     f"{_fmt(s.p_trans)} | {_fmt(s.n_trans)} | {_fmt(s.t1)} | {_fmt(s.t2)} | {_fmt(s.delta_balance)} | "
                     f"{_fmt(s.db_change)} | {_fmt(s.cotmp_cushion and s.cotmp_cushion * 100, 1)}% | "
                     f"{_fmt(s.rr, 1)} | {_fmt(s.rr_structural, 1)} |")
        for s in live:
            ideas = res.ideas.get(s.symbol) or []
            if not ideas:
                continue
            L += ["", f"### {s.symbol}: call contracts re-priced at T1 and at the stop (IV held flat)", "",
                  "| Expiry | Strike | Mid | Spread | Delta | Value @T1 | Value @stop | Option R/R |",
                  "|---|---|---|---|---|---|---|---|"]
            for i in ideas:
                L.append(f"| {i['expiry']} | {i['strike']:g} | {i['mid']} | {i['spread_pct']:.0%} | {i['delta']} | "
                         f"{i['value_at_t1']} | {i['value_at_stop']} | {i['option_rr']} |")
    blocked = [s for s in res.setups if s.status == "BLOCKED"][:show_blocked]
    if blocked:
        L += ["", f"## Blocked (top {len(blocked)} by grade)", ""]
        for s in blocked:
            L.append(f"- **{s.symbol}** grade {s.grade}: {'; '.join(s.reasons)}")
    return "\n".join(L) + "\n"


JOURNAL_FIELDS = ["asof", "symbol", "status", "track", "grade", "spot", "p_trans", "n_trans", "t1", "t2",
                  "delta_balance", "db_change", "cotmp_cushion", "rr", "rr_structural", "reasons"]


def append_journal(res: ScanResult, path: str | Path) -> int:
    """Record every non-blocked pick *before* the session it applies to.

    A dated, append-only log is the cheapest defence against the cherry-picking
    the Reddit commenters called out.
    """
    p = Path(path)
    new = not p.exists()
    p.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with p.open("a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=JOURNAL_FIELDS, extrasaction="ignore")
        if new:
            w.writeheader()
        for s in res.setups:
            if s.status == "BLOCKED":
                continue
            row = s.to_row()
            row["asof"] = res.asof.isoformat()
            w.writerow(row)
            n += 1
    return n
