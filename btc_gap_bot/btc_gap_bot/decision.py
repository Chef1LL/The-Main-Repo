"""Strict-JSON trade decision from a market snapshot.

Input snapshot (dict or JSON string)::

    {
      "timestamp": 1765450000,            # unix seconds of the snapshot
      "product_id": "BTC-USD",
      "price": 92000.0, "bid": 91999.5, "ask": 92000.5,
      "quote_time": 1765449998,           # unix seconds of the last trade/quote
      "candle_staleness_bars": 0.2,       # optional
      "volatility": {"atr": 650.0, "realized_vol": 0.006},
      "gaps": [ {Gap fields, see gaps.Gap} ],
      "open_positions": [ {"side": "long", "entry": 91000, "qty": 0.01,
                           "stop": 90200, "take_profit": 92500} ],
      "risk": {"blocking_reasons": []}     # from RiskManager.blocking_reasons
    }

Output (always exactly these keys)::

    {"action": "open_long"|"open_short"|"close"|"hold",
     "confidence": 0..1,
     "entry_zone": [low, high] | null,
     "invalidation_price": float | null,
     "take_profit": float | null,
     "rationale": "short text"}

Anything missing, stale, malformed or risk-blocked returns ``hold``.
"""
from __future__ import annotations

import json
import math
import time
from typing import Any, Optional, Union

from .config import BotConfig
from .gaps import Gap
from .strategy import Signal, best_signal

ACTIONS = ("open_long", "open_short", "close", "hold")
KEYS = ("action", "confidence", "entry_zone", "invalidation_price", "take_profit", "rationale")


def _num(x: Any) -> Optional[float]:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) and v > 0 else None


def _out(action: str, confidence: float, rationale: str, entry_zone=None,
         invalidation=None, take_profit=None) -> dict:
    d = {
        "action": action,
        "confidence": round(float(max(0.0, min(1.0, confidence))), 3),
        "entry_zone": [round(float(entry_zone[0]), 2), round(float(entry_zone[1]), 2)] if entry_zone else None,
        "invalidation_price": round(float(invalidation), 2) if invalidation is not None else None,
        "take_profit": round(float(take_profit), 2) if take_profit is not None else None,
        "rationale": rationale[:280],
    }
    validate_decision(d)
    return d


def hold(reason: str) -> dict:
    return _out("hold", 0.0, reason)


def validate_decision(d: dict) -> None:
    """Raise ValueError if ``d`` is not a well-formed decision."""
    if set(d) != set(KEYS):
        raise ValueError(f"decision keys {sorted(d)} != {sorted(KEYS)}")
    if d["action"] not in ACTIONS:
        raise ValueError(f"bad action {d['action']}")
    if not (isinstance(d["confidence"], float) and 0 <= d["confidence"] <= 1):
        raise ValueError("confidence must be a float in [0, 1]")
    if d["action"] in ("open_long", "open_short"):
        ez, inv, tp = d["entry_zone"], d["invalidation_price"], d["take_profit"]
        if not (ez and inv and tp and ez[0] <= ez[1]):
            raise ValueError("open actions need entry_zone, invalidation_price and take_profit")
        if d["action"] == "open_long" and not (inv < ez[0] and tp > ez[1]):
            raise ValueError("long: invalidation must be below and target above the entry zone")
        if d["action"] == "open_short" and not (inv > ez[1] and tp < ez[0]):
            raise ValueError("short: invalidation must be above and target below the entry zone")
    if not isinstance(d["rationale"], str) or not d["rationale"]:
        raise ValueError("rationale required")


def decide(snapshot: Union[str, dict], cfg: Optional[BotConfig] = None, now: Optional[float] = None) -> dict:
    cfg = cfg or BotConfig()
    now = time.time() if now is None else now
    try:
        snap = json.loads(snapshot) if isinstance(snapshot, str) else dict(snapshot)
    except (TypeError, ValueError):
        return hold("snapshot is not valid JSON")

    price = _num(snap.get("price"))
    if price is None:
        return hold("missing or invalid price")
    qt = _num(snap.get("quote_time")) or _num(snap.get("timestamp"))
    if qt is None:
        return hold("missing quote timestamp")
    if now - qt > cfg.stale_data_seconds:
        return hold(f"stale price data ({now - qt:.0f}s old > {cfg.stale_data_seconds}s)")
    stale_bars = snap.get("candle_staleness_bars")
    if stale_bars is not None and (_num(stale_bars) or 0) > cfg.stale_candle_grace_bars:
        return hold(f"stale candles ({stale_bars} bars behind)")
    vol = snap.get("volatility") or {}
    atr_v = _num(vol.get("atr"))
    if atr_v is None:
        return hold("missing volatility (ATR)")

    positions = snap.get("open_positions")
    if positions is None:
        return hold("open_positions missing; cannot reason about exposure")

    # Managing an existing position takes priority; exits are allowed even when risk blocks entries.
    for p in positions:
        side = p.get("side")
        stop, tp = _num(p.get("stop")), _num(p.get("take_profit"))
        if side not in ("long", "short") or stop is None or tp is None:
            return _out("close", 0.9, "open position has no valid stop/target; flatten for safety")
        if (side == "long" and price <= stop) or (side == "short" and price >= stop):
            return _out("close", 0.95, f"{side} invalidated: price {price:.2f} through stop {stop:.2f}")
        if (side == "long" and price >= tp) or (side == "short" and price <= tp):
            return _out("close", 0.85, f"{side} target {tp:.2f} reached at {price:.2f}")

    risk = snap.get("risk")
    if risk is None:
        return hold("risk state missing")
    if risk.get("blocking_reasons"):
        return hold("risk rule breached: " + "; ".join(map(str, risk["blocking_reasons"])))
    if len(positions) >= cfg.max_open_positions:
        return hold(f"{len(positions)} open position(s); max {cfg.max_open_positions}")

    raw_gaps = snap.get("gaps")
    if raw_gaps is None:
        return hold("gap measurements missing")
    gaps = []
    for g in raw_gaps:
        try:
            gaps.append(Gap(**g))
        except TypeError:
            return hold("malformed gap measurement")
    if not gaps:
        return hold("no qualifying gap on the latest closed bar")

    sig, rejections = best_signal(gaps, atr_v, cfg)
    if sig is None:
        why = "; ".join(sorted({r.reason for r in rejections})) or "no setup"
        return hold(f"gaps present but rejected: {why}")
    return signal_to_decision(sig, price, atr_v)


def signal_to_decision(sig: Signal, price: float, atr_v: float) -> dict:
    lo, hi = sig.entry_zone
    # market entries: the zone is where we would still accept a fill
    if sig.entry_type == "market":
        lo, hi = (min(price, sig.entry_price) - 0.1 * atr_v, max(price, sig.entry_price) + 0.1 * atr_v)
        if sig.side == "long":
            lo, hi = max(lo, sig.stop + 1e-6), min(hi, sig.take_profit - 1e-6)
        else:
            lo, hi = max(lo, sig.take_profit + 1e-6), min(hi, sig.stop - 1e-6)
        if lo > hi:
            return hold("price has moved outside the tradable zone since the signal")
    action = "open_long" if sig.side == "long" else "open_short"
    g = sig.gap
    rationale = (f"{sig.mode} {g.kind} {g.direction}-gap {g.size_pct*100:.2f}% (${g.size_abs:,.0f}, "
                 f"{g.size_atr:.1f} ATR); {', '.join(sig.reasons)}; net R:R {sig.rr_net:.2f}")
    try:
        return _out(action, sig.confidence, rationale, (lo, hi), sig.stop, sig.take_profit)
    except ValueError as exc:
        return hold(f"signal failed validation: {exc}")


def decide_json(snapshot: Union[str, dict], cfg: Optional[BotConfig] = None, now: Optional[float] = None) -> str:
    return json.dumps(decide(snapshot, cfg, now), separators=(",", ":"))
