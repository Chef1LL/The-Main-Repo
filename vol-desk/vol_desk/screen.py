"""Grade, filter and classify setups ("P2P": pTrans -> +GEX).

Every threshold below comes from the Reddit post unless marked RECONSTRUCTED.
The post does not list its 11 grading rules, so the 11 rules here are a
reconstruction from its description ("call/put GEX ratios, OI depth, and gamma
positioning"). Change them in ``ScreenConfig`` / ``grade`` to match your data.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Optional, Sequence

from .models import Bar, GexLevels
from .price_tools import minervini_score, spike_crash


@dataclass
class ScreenConfig:
    min_grade: int = 9
    db_change_min: float = 0.50
    db_change_min_deep: float = 0.30  # grade-11 DEEP names
    db_pegged: float = 0.99  # "pegged at 1.00 for two sessions" counts as sustained
    cotmp_cushion_min: float = 0.02
    cotmp_cushion_exception: float = 0.01  # grade-11 DEEP or high db_change
    high_db_change: float = 0.80  # RECONSTRUCTED: what counts as "high" db_change
    rr_min: float = 2.0
    pending_band: float = 0.005  # within 0.5% below pTrans
    # RECONSTRUCTED grading thresholds
    cp_ratio_min: float = 1.5
    cp_ratio_strong: float = 3.0
    min_room_to_target: float = 0.02
    oi_depth_min: float = 20_000
    oi_deep: float = 100_000
    # stop floor for R/R so a spot sitting on pTrans can't produce infinite R/R
    min_risk_pct: float = 0.0025
    minervini_continuation: int = 100


@dataclass
class Setup:
    symbol: str
    status: str  # CONFIRMED | PENDING | BLOCKED
    track: str  # P2P | B-CONT | -
    grade: int
    deep: bool
    spot: float
    p_trans: Optional[float]
    n_trans: Optional[float]
    zero_gex: Optional[float]
    t1: Optional[float]
    t2: Optional[float]
    cotmp: Optional[float]
    cotmc: Optional[float]
    delta_balance: float
    db_change: Optional[float]
    cotmp_cushion: Optional[float]
    rr: Optional[float]  # the post's R/R: (+GEX - entry) / (entry - pTrans)
    rr_structural: Optional[float]  # same upside vs. the real stop (nTrans or -10%)
    minervini: int
    spike_crash: bool
    reasons: list[str] = field(default_factory=list)
    rules: dict[str, bool] = field(default_factory=dict)

    def to_row(self) -> dict:
        d = asdict(self)
        d["reasons"] = "; ".join(self.reasons)
        d["rules"] = ",".join(k for k, v in self.rules.items() if v)
        return d


def grade(lv: GexLevels, cfg: ScreenConfig) -> dict[str, bool]:
    """Eleven boolean structure rules (RECONSTRUCTED; see module docstring)."""
    cp = lv.call_gex / lv.put_gex if lv.put_gex > 0 else float("inf")
    s = lv.spot
    return {
        "above_zero_gex": lv.zero_gex is not None and s > lv.zero_gex,
        "above_ptrans": lv.p_trans is not None and s >= lv.p_trans,
        "net_gex_positive": lv.total_gex > 0,
        "cp_gex_ratio": cp >= cfg.cp_ratio_min,
        "cp_gex_ratio_strong": cp >= cfg.cp_ratio_strong,
        "target_has_room": lv.plus_gex is not None and (lv.plus_gex - s) / s >= cfg.min_room_to_target,
        "oi_depth": lv.total_oi >= cfg.oi_depth_min,
        "oi_deep": lv.total_oi >= cfg.oi_deep,
        "put_mass_below": lv.cotmp is not None and lv.cotmp < s,
        "call_mass_above": lv.cotmc is not None and lv.cotmc > s,
        "delta_call_side": lv.delta_balance > 0,
    }


def evaluate(
    symbol: str,
    lv: GexLevels,
    prior_db: Sequence[float] = (),
    bars: Sequence[Bar] = (),
    cfg: ScreenConfig | None = None,
) -> Setup:
    """Run the post's five entry filters on one name.

    ``prior_db`` holds the delta balance from previous sessions, newest first.
    """
    cfg = cfg or ScreenConfig()
    rules = grade(lv, cfg)
    g = sum(rules.values())
    deep = g == 11 and rules["oi_deep"]
    reasons: list[str] = []
    s = lv.spot

    # 1. grade
    if g < cfg.min_grade:
        reasons.append(f"grade {g}/11 < {cfg.min_grade}")

    # 2. delta-balance change
    db_change = (lv.delta_balance - prior_db[0]) if prior_db else None
    sustained = lv.delta_balance >= cfg.db_pegged and bool(prior_db) and prior_db[0] >= cfg.db_pegged
    db_min = cfg.db_change_min_deep if deep else cfg.db_change_min
    if not sustained:
        if db_change is None:
            reasons.append("no prior-session delta balance (need 2 days of snapshots)")
        elif db_change < db_min:
            reasons.append(f"db_change {db_change:+.2f} < {db_min:.2f}")

    # 3. COTMP cushion
    cushion = (s - lv.cotmp) / s if lv.cotmp else None
    high_db = db_change is not None and db_change >= cfg.high_db_change
    cush_min = cfg.cotmp_cushion_exception if (deep or high_db) else cfg.cotmp_cushion_min
    if cushion is None or cushion < cush_min:
        reasons.append(f"COTMP cushion {0 if cushion is None else cushion:.1%} < {cush_min:.1%}")

    # 4. spike-crash at target
    sc = spike_crash(bars, lv.plus_gex) if bars else None
    if sc and sc.hit:
        reasons.append(f"+GEX {lv.plus_gex:g} sits on a {sc.spike_day} spike high that fell {sc.drawdown:.0%}")

    # 5. reward / risk
    rr = rr_struct = None
    if lv.p_trans is None or lv.plus_gex is None:
        reasons.append("missing pTrans or +GEX level")
    else:
        entry = max(s, lv.p_trans)
        floor = cfg.min_risk_pct * entry
        rr = (lv.plus_gex - entry) / max(entry - lv.p_trans, floor)
        stop = max(lv.n_trans or 0.0, entry * 0.90)
        rr_struct = (lv.plus_gex - entry) / max(entry - stop, floor)
        if rr < cfg.rr_min:
            reasons.append(f"R/R {rr:.1f} < {cfg.rr_min}")

    mv = minervini_score(bars).score if bars else 0

    # status
    if lv.p_trans is not None and s >= lv.p_trans:
        position = "above"
    elif lv.p_trans is not None and s >= lv.p_trans * (1 - cfg.pending_band):
        position = "pending"
    else:
        position = "below"
        reasons.append("spot below pTrans band")

    if not reasons:
        status = "CONFIRMED" if position == "above" else "PENDING"
        track = "P2P"
    else:
        status, track = "BLOCKED", "-"
        # Track B: established uptrend at a GEX level; db_change not required.
        only_db = all(r.startswith("db_change") or r.startswith("no prior") for r in reasons)
        if only_db and mv >= cfg.minervini_continuation and position == "above":
            status, track = "CONFIRMED", "B-CONT"
            reasons = ["continuation track: needs 3/3 regime gates"]

    return Setup(
        symbol=symbol, status=status, track=track, grade=g, deep=deep, spot=s,
        p_trans=lv.p_trans, n_trans=lv.n_trans, zero_gex=lv.zero_gex,
        t1=lv.plus_gex, t2=lv.plus_gex_next or lv.cotmc, cotmp=lv.cotmp, cotmc=lv.cotmc,
        delta_balance=lv.delta_balance, db_change=db_change, cotmp_cushion=cushion,
        rr=rr, rr_structural=rr_struct, minervini=mv, spike_crash=bool(sc and sc.hit),
        reasons=reasons, rules=rules,
    )
