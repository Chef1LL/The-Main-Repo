"""Writes order tickets for a human to submit through Questrade's push-to-approve flow.

The Questrade connector (``create_option_instruction``) and the Questrade app accept
single-leg option orders that the account holder approves on their phone. This
broker never contacts Questrade: it writes one JSON ticket per spread with the two
leg orders in a safe sequence, and the position stays ``pending`` until you run
``spy-trader confirm`` with the actual fill.

Leg order matters because each leg is a separate order:
- opening: BUY the long put first, then SELL the short put, so you are never short a naked put;
- closing: BUY back the short put first, then SELL the long put.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from ..config import TraderConfig
from ..models import Fill, SpreadOrder


class ApprovalQueueBroker:
    name = "approval"
    real = False

    def __init__(self, cfg: TraderConfig, queue_dir: Path):
        self.cfg = cfg
        self.dir = Path(queue_dir)
        self.dir.mkdir(parents=True, exist_ok=True)

    def _leg(self, q, side: str, qty: int, limit: float) -> dict:
        return {
            "side": side, "qty": qty, "type": "limit", "limitPrice": round(limit, 2), "duration": "day",
            "strike": q.strike, "right": q.right, "expiry": q.expiry.isoformat(),
            "optionContractId": q.contract_id, "bid": q.bid, "ask": q.ask,
        }

    def submit(self, order: SpreadOrder) -> Fill:
        s, l = order.short, order.long
        if order.intent == "open":
            legs = [self._leg(l, "buy", order.qty, l.ask), self._leg(s, "sell", order.qty, s.bid)]
        else:
            legs = [self._leg(s, "buy", order.qty, s.ask), self._leg(l, "sell", order.qty, l.bid)]
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        ticket_id = f"T{ts}-{order.intent}-{s.strike:g}-{l.strike:g}"
        ticket = {
            "ticket_id": ticket_id, "intent": order.intent, "position_id": order.position_id,
            "reason": order.reason, "net_limit": order.limit, "qty": order.qty,
            "leg_sequence": legs,
            "note": ("Submit leg 1, wait for its fill, then leg 2. Leg limits shown are the natural "
                     "price at ticket time; you may work them toward mid. Then run: "
                     f"spy-trader confirm {ticket_id} --price <net per-share price>"),
        }
        (self.dir / f"{ticket_id}.json").write_text(json.dumps(ticket, indent=2))
        return Fill("pending_approval", price=order.limit, broker_ref=ticket_id,
                    detail=f"ticket written to {self.dir / (ticket_id + '.json')}")
