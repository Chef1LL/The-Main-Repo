"""Live order placement through the Questrade REST API.

Only reachable through ``brokers.make_broker`` after every live gate passes.
Questrade allows API order placement for partner developers only; with a
personal token these calls are expected to fail with an HTTP error, and the bot
then records a rejection and places nothing.

The strategy-order body follows Questrade's published sample
(``POST v1/accounts/{id}/orders/strategy``). The leg quantity field and the
strategy enum were not verified against a live partner account, so the
order impact endpoint is called first and any error aborts the order.
"""
from __future__ import annotations

from ..config import TraderConfig
from ..models import Fill, SpreadOrder
from ..questrade_rest import QuestradeClient, QuestradeError


class QuestradeLiveBroker:
    name = "questrade-live"
    real = True

    def __init__(self, cfg: TraderConfig, client: QuestradeClient):
        self.cfg = cfg
        self.client = client
        self.account = cfg.questrade.account_number
        self._underlying_id: int | None = None

    def _body(self, order: SpreadOrder) -> dict:
        if self._underlying_id is None:
            self._underlying_id = self.client.symbol_id(self.cfg.strategy.underlying)
        if order.qty > self.cfg.live.max_contracts:
            raise QuestradeError(f"qty {order.qty} above live max_contracts {self.cfg.live.max_contracts}")
        opening = order.intent == "open"
        return {
            "symbolId": self._underlying_id, "quantity": order.qty, "limitPrice": round(order.limit, 2),
            "orderType": "Limit", "timeInForce": "Day", "primaryRoute": "AUTO", "secondaryRoute": "AUTO",
            "strategy": "Custom",
            "legs": [
                {"symbolId": int(order.short.contract_id), "action": "Sell" if opening else "Buy", "legRatioQty": 1},
                {"symbolId": int(order.long.contract_id), "action": "Buy" if opening else "Sell", "legRatioQty": 1},
            ],
        }

    def submit(self, order: SpreadOrder) -> Fill:
        try:
            body = self._body(order)
            impact = self.client.request("POST", f"accounts/{self.account}/orders/strategy/impact", body=body)
            res = self.client.request("POST", f"accounts/{self.account}/orders/strategy", body=body)
        except (QuestradeError, TypeError, ValueError) as e:
            return Fill("rejected", detail=str(e))
        ref = None
        orders = res.get("orders") or []
        if orders:
            ref = str(orders[0].get("id"))
        # Submitted is not filled: the engine keeps the position pending until you
        # confirm the fill with `spy-trader confirm <ref> --price ...`.
        return Fill("submitted", price=order.limit, fees=float(impact.get("estimatedCommissions") or 0),
                    broker_ref=ref, detail="strategy order submitted")
