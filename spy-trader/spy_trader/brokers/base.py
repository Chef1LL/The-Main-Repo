from __future__ import annotations

from typing import Protocol

from ..models import Fill, SpreadOrder


class Broker(Protocol):
    name: str
    #: True when a returned "filled" status means the market actually filled the order.
    real: bool

    def submit(self, order: SpreadOrder) -> Fill: ...
