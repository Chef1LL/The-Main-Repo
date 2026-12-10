"""Simulated fills against the current quotes. Never contacts a broker.

A limit order fills, at its limit, when it is at least as good for the market as
mid minus ``paper_slippage_frac`` of each leg's half-spread. Filling at the limit
rather than at the better simulated price keeps paper results conservative.
"""
from __future__ import annotations

from ..config import TraderConfig
from ..models import Fill, SpreadOrder


class PaperBroker:
    name = "paper"
    real = False

    def __init__(self, cfg: TraderConfig):
        self.cfg = cfg

    def submit(self, order: SpreadOrder) -> Fill:
        s, l = order.short, order.long
        if s.mid is None or l.mid is None:
            return Fill("rejected", detail="missing quote")
        slip = self.cfg.costs.paper_slippage_frac
        # each leg gives up ``slip`` of its half-spread
        s_half = (s.ask - s.bid) / 2
        l_half = (l.ask - l.bid) / 2
        if order.intent == "open":
            fair = (s.mid - slip * s_half) - (l.mid + slip * l_half)
            if fair + 1e-9 < order.limit:
                return Fill("rejected", detail=f"limit credit {order.limit:.2f} better than simulated {fair:.2f}")
            price = order.limit
        else:
            fair = (s.mid + slip * s_half) - (l.mid - slip * l_half)
            if fair - 1e-9 > order.limit:
                return Fill("rejected", detail=f"limit debit {order.limit:.2f} below simulated {fair:.2f}")
            price = order.limit
        fees = 2 * order.qty * self.cfg.costs.commission_per_contract
        return Fill("filled", price=round(price, 4), fees=fees, broker_ref="paper")
