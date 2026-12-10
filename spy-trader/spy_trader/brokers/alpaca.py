"""Spread orders through Alpaca's API, as one multi-leg (``mleg``) limit order.

With ``paper=True`` orders go to Alpaca's paper environment: simulated money, real
order handling. Live Alpaca is only reachable through ``brokers.make_broker`` after
every live gate passes.

Orders are day limit orders. ``submit`` returns "submitted"; the next cycle's
``reconcile`` reads the order back and records the real fill price, or drops the
pending position if the order was cancelled, expired or rejected.
"""
from __future__ import annotations

import uuid

from ..alpaca import AlpacaClient, AlpacaError
from ..config import TraderConfig
from ..models import Fill, SpreadOrder

FILLED = {"filled"}
DEAD = {"canceled", "expired", "rejected", "suspended", "stopped", "done_for_day"}


class AlpacaBroker:
    def __init__(self, cfg: TraderConfig, client: AlpacaClient):
        self.cfg = cfg
        self.client = client
        self.real = not client.paper
        self.name = "alpaca-paper" if client.paper else "alpaca-live"

    def legs(self, order: SpreadOrder) -> list[dict]:
        opening = order.intent == "open"
        return [
            {"symbol": order.short.contract_id, "ratio_qty": "1", "side": "sell" if opening else "buy",
             "position_intent": "sell_to_open" if opening else "buy_to_close"},
            {"symbol": order.long.contract_id, "ratio_qty": "1", "side": "buy" if opening else "sell",
             "position_intent": "buy_to_open" if opening else "sell_to_close"},
        ]

    def submit(self, order: SpreadOrder) -> Fill:
        if self.real and order.qty > self.cfg.live.max_contracts:
            return Fill("rejected", detail=f"qty {order.qty} above live max_contracts {self.cfg.live.max_contracts}")
        if not order.short.contract_id or not order.long.contract_id:
            return Fill("rejected", detail="legs have no Alpaca option symbols (use Alpaca market data)")
        # credit to open is a negative mleg price; debit to close is positive
        limit = -order.limit if order.intent == "open" else order.limit
        try:
            res = self.client.submit_spread(self.legs(order), order.qty, limit, f"spytr-{uuid.uuid4().hex[:20]}")
        except AlpacaError as e:
            return Fill("rejected", detail=str(e))
        status = res.get("status", "")
        if status in DEAD:
            return Fill("rejected", detail=f"order {status}")
        return Fill("submitted", price=order.limit, broker_ref=res.get("id"), detail=f"alpaca order {status}")

    def order_state(self, ref: str) -> tuple[str, float | None]:
        """("filled", net price per share) | ("dead", None) | ("working", None)."""
        o = self.client.order(ref)
        status = o.get("status", "")
        if status in FILLED:
            px = o.get("filled_avg_price")
            return "filled", abs(float(px)) if px is not None else None
        if status in DEAD:
            return "dead", None
        return "working", None

    def cancel(self, ref: str) -> None:
        self.client.cancel_order(ref)
