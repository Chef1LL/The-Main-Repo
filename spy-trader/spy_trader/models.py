"""Plain data types shared by the strategy, risk manager, brokers and backtest."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from typing import Any

MULTIPLIER = 100


@dataclass(frozen=True)
class OptionQuote:
    strike: float
    right: str                    # "C" or "P"
    expiry: date
    bid: float | None
    ask: float | None
    delta: float | None = None
    iv: float | None = None
    contract_id: str | None = None   # Questrade connector securityUuid, or REST symbolId as a string
    quote_time: datetime | None = None

    @property
    def mid(self) -> float | None:
        if self.bid is None or self.ask is None or self.bid < 0 or self.ask <= 0 or self.ask < self.bid:
            return None
        return (self.bid + self.ask) / 2

    @property
    def width(self) -> float | None:
        if self.bid is None or self.ask is None:
            return None
        return self.ask - self.bid


@dataclass
class Chain:
    underlying: str
    spot: float
    asof: datetime
    quotes: list[OptionQuote]

    def expiries(self) -> list[date]:
        return sorted({q.expiry for q in self.quotes})

    def puts(self, expiry: date) -> list[OptionQuote]:
        return sorted((q for q in self.quotes if q.right == "P" and q.expiry == expiry), key=lambda q: q.strike)

    def find(self, expiry: date, strike: float, right: str) -> OptionQuote | None:
        for q in self.quotes:
            if q.expiry == expiry and q.right == right and abs(q.strike - strike) < 1e-6:
                return q
        return None


@dataclass
class SpreadOrder:
    """A put credit spread: sell ``short``, buy ``long`` (lower strike), same expiry.

    ``intent`` is "open" or "close". ``limit`` is the net price per share: a credit
    received when opening, a debit paid when closing.
    """
    intent: str
    short: OptionQuote
    long: OptionQuote
    qty: int
    limit: float
    reason: str = ""
    position_id: str | None = None

    @property
    def width(self) -> float:
        return self.short.strike - self.long.strike

    @property
    def max_loss(self) -> float:
        """Dollar risk of an opening order: (width - credit) x 100 x qty."""
        return max(self.width - self.limit, 0.0) * MULTIPLIER * self.qty


@dataclass
class Fill:
    status: str                    # "filled", "pending_approval", "rejected", "submitted"
    price: float | None = None     # net per-share price
    fees: float = 0.0
    broker_ref: str | None = None
    detail: str = ""


@dataclass
class Position:
    id: str
    expiry: date
    short_strike: float
    long_strike: float
    qty: int
    entry_credit: float            # per share, after slippage
    entry_date: date
    entry_fees: float = 0.0
    short_id: str | None = None
    long_id: str | None = None
    status: str = "open"           # "open", "pending_open", "pending_close", "closed"
    exit_debit: float | None = None
    exit_date: date | None = None
    exit_reason: str = ""
    exit_fees: float = 0.0
    last_mark: float | None = None
    pending_ref: str | None = None   # approval ticket or broker order id awaiting confirmation

    @property
    def width(self) -> float:
        return self.short_strike - self.long_strike

    @property
    def max_loss(self) -> float:
        return max(self.width - self.entry_credit, 0.0) * MULTIPLIER * self.qty

    def unrealized(self, mark: float | None = None) -> float:
        m = self.last_mark if mark is None else mark
        if m is None:
            return 0.0
        return (self.entry_credit - m) * MULTIPLIER * self.qty

    def realized(self) -> float:
        if self.exit_debit is None:
            return 0.0
        return (self.entry_credit - self.exit_debit) * MULTIPLIER * self.qty - self.entry_fees - self.exit_fees

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["expiry"] = self.expiry.isoformat()
        d["entry_date"] = self.entry_date.isoformat()
        d["exit_date"] = self.exit_date.isoformat() if self.exit_date else None
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Position":
        d = dict(d)
        d["expiry"] = date.fromisoformat(d["expiry"])
        d["entry_date"] = date.fromisoformat(d["entry_date"])
        d["exit_date"] = date.fromisoformat(d["exit_date"]) if d.get("exit_date") else None
        return cls(**d)


@dataclass
class MarketContext:
    """Inputs the entry filters need beyond the chain itself."""
    vix: float | None = None
    sma: float | None = None          # trend-filter moving average of the underlying
    extra: dict[str, Any] = field(default_factory=dict)
