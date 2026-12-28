"""Order execution with idempotency, a persisted order ledger, paper and live brokers.

* ``client_order_id`` is derived deterministically from (product, signal bar, side,
  purpose), so a crash/restart or a retried HTTP call can never place the same
  order twice: the ledger is checked first, and Coinbase also rejects duplicate
  client_order_ids.
* Every state change (PENDING_SUBMIT -> OPEN -> FILLED / CANCELLED / REJECTED,
  or UNKNOWN when a submit times out) is written to the ledger and logged as an ``order_state`` event.
* :class:`CoinbaseBroker` refuses to construct unless live trading was explicitly
  enabled (``--live`` flag, ``GAPBOT_LIVE_TRADING=true`` and the confirmation env var).
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Dict, Optional

from .config import BotConfig
from .events import log_event
from .sizing import round_down, round_price

LIVE_CONFIRM_ENV = "GAPBOT_I_UNDERSTAND_LIVE_RISK"
LIVE_CONFIRM_VALUE = "yes-trade-real-money"


def make_client_order_id(product_id: str, signal_time: str, side: str, purpose: str) -> str:
    digest = hashlib.sha256(f"{product_id}|{signal_time}|{side}|{purpose}".encode()).hexdigest()
    return str(uuid.UUID(digest[:32]))


@dataclass
class OrderRecord:
    client_order_id: str
    product_id: str
    side: str               # BUY | SELL
    purpose: str            # entry | exit | bracket
    order_type: str         # limit | market | bracket
    base_size: float
    limit_price: Optional[float] = None
    stop_price: Optional[float] = None
    status: str = "PENDING_SUBMIT"
    exchange_order_id: Optional[str] = None
    filled_size: float = 0.0
    avg_fill_price: Optional[float] = None
    created: float = field(default_factory=time.time)
    updated: float = field(default_factory=time.time)
    detail: str = ""


class OrderLedger:
    """Append-only JSONL ledger; latest line per client_order_id wins."""

    def __init__(self, path: str):
        self.path = path
        self.orders: Dict[str, OrderRecord] = {}
        if os.path.exists(path):
            with open(path) as fh:
                for line in fh:
                    if line.strip():
                        rec = OrderRecord(**json.loads(line))
                        self.orders[rec.client_order_id] = rec

    def get(self, coid: str) -> Optional[OrderRecord]:
        return self.orders.get(coid)

    def upsert(self, rec: OrderRecord, **changes) -> OrderRecord:
        for k, v in changes.items():
            setattr(rec, k, v)
        rec.updated = time.time()
        self.orders[rec.client_order_id] = rec
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open(self.path, "a") as fh:
            fh.write(json.dumps(asdict(rec)) + "\n")
        log_event("order_state", **asdict(rec))
        return rec

    def open_orders(self):
        return [o for o in self.orders.values() if o.status in ("PENDING_SUBMIT", "OPEN", "UNKNOWN")]


class Broker:
    """Interface shared by paper and live brokers."""

    def __init__(self, cfg: BotConfig, ledger: OrderLedger):
        self.cfg = cfg
        self.ledger = ledger

    def submit(self, rec: OrderRecord) -> OrderRecord:
        existing = self.ledger.get(rec.client_order_id)
        if existing is not None:
            log_event("rejection", stage="idempotency", client_order_id=rec.client_order_id,
                      reason=f"order already exists with status {existing.status}")
            return existing
        rec.base_size = round_down(rec.base_size, self.cfg.base_increment)
        if rec.limit_price is not None:
            rec.limit_price = round_price(rec.limit_price, self.cfg.quote_increment)
        if rec.stop_price is not None:
            rec.stop_price = round_price(rec.stop_price, self.cfg.quote_increment)
        if rec.base_size < self.cfg.min_base_size:
            return self.ledger.upsert(rec, status="REJECTED", detail="below min size")
        self.ledger.upsert(rec)  # PENDING_SUBMIT written before any network call
        return self._submit(rec)

    def _submit(self, rec: OrderRecord) -> OrderRecord:
        raise NotImplementedError

    def refresh(self, rec: OrderRecord) -> OrderRecord:
        return rec

    def cancel(self, rec: OrderRecord) -> OrderRecord:
        raise NotImplementedError

    def equity_usd(self, mark_price: float) -> float:
        raise NotImplementedError


class PaperBroker(Broker):
    """Simulated fills against the live ticker. Default mode; never touches the account."""

    def __init__(self, cfg: BotConfig, ledger: OrderLedger, cash: Optional[float] = None):
        super().__init__(cfg, ledger)
        self.cash = cfg.starting_equity if cash is None else cash
        self.btc = 0.0
        self.last_price: Optional[float] = None

    def mark(self, price: float) -> None:
        self.last_price = price
        for rec in list(self.ledger.open_orders()):
            self._try_fill(rec, price)

    def _try_fill(self, rec: OrderRecord, price: float) -> None:
        if rec.order_type == "market":
            fill, maker = price * (1 + (1 if rec.side == "BUY" else -1) * self.cfg.slippage_bps / 1e4), False
        elif rec.order_type == "limit":
            crosses = price <= rec.limit_price if rec.side == "BUY" else price >= rec.limit_price
            if not crosses:
                return
            fill, maker = rec.limit_price, True
        else:  # bracket: take-profit limit + stop trigger
            if (rec.side == "SELL" and price >= rec.limit_price) or (rec.side == "BUY" and price <= rec.limit_price):
                fill, maker = rec.limit_price, True
            elif (rec.side == "SELL" and price <= rec.stop_price) or (rec.side == "BUY" and price >= rec.stop_price):
                fill, maker = price, False
            else:
                return
        fee = fill * rec.base_size * (self.cfg.maker_fee if maker else self.cfg.taker_fee)
        if rec.side == "BUY":
            self.cash -= fill * rec.base_size + fee
            self.btc += rec.base_size
        else:
            self.cash += fill * rec.base_size - fee
            self.btc -= rec.base_size
        self.ledger.upsert(rec, status="FILLED", filled_size=rec.base_size, avg_fill_price=fill,
                           detail=f"paper fill fee={fee:.4f}")

    def _submit(self, rec: OrderRecord) -> OrderRecord:
        rec = self.ledger.upsert(rec, status="OPEN", exchange_order_id=f"paper-{rec.client_order_id[:8]}")
        if self.last_price is not None:
            self._try_fill(rec, self.last_price)
        return self.ledger.get(rec.client_order_id)

    def cancel(self, rec: OrderRecord) -> OrderRecord:
        if rec.status == "OPEN":
            return self.ledger.upsert(rec, status="CANCELLED")
        return rec

    def equity_usd(self, mark_price: float) -> float:
        return self.cash + self.btc * mark_price


class CoinbaseBroker(Broker):
    """Live Coinbase Advanced Trade execution via the official ``coinbase-advanced-py`` SDK.

    Keys are read only from the environment (``COINBASE_API_KEY`` /
    ``COINBASE_API_SECRET``); they are never logged or written to disk.
    Entries are post-only GTC limits (maker fee). After an entry fills, a
    GTC trigger-bracket SELL (take-profit limit + stop trigger) is placed so the
    stop lives on the exchange even if this process dies.
    """

    def __init__(self, cfg: BotConfig, ledger: OrderLedger, client=None):
        super().__init__(cfg, ledger)
        if not cfg.live_trading:
            raise PermissionError("live trading disabled (set live_trading / pass --live)")
        if os.environ.get(LIVE_CONFIRM_ENV) != LIVE_CONFIRM_VALUE:
            raise PermissionError(f"set {LIVE_CONFIRM_ENV}={LIVE_CONFIRM_VALUE} to confirm live trading")
        if client is None:
            key, secret = os.environ.get("COINBASE_API_KEY"), os.environ.get("COINBASE_API_SECRET")
            if not key or not secret:
                raise PermissionError("COINBASE_API_KEY and COINBASE_API_SECRET must be set in the environment")
            from coinbase.rest import RESTClient  # imported lazily: paper mode needs no SDK
            client = RESTClient(api_key=key, api_secret=secret.replace("\\n", "\n"), timeout=10)
        self.client = client

    @staticmethod
    def _d(resp) -> dict:
        return resp.to_dict() if hasattr(resp, "to_dict") else dict(resp)

    def _submit(self, rec: OrderRecord) -> OrderRecord:
        size = f"{rec.base_size:.8f}"
        try:
            if rec.order_type == "limit":
                fn = self.client.limit_order_gtc_buy if rec.side == "BUY" else self.client.limit_order_gtc_sell
                resp = fn(client_order_id=rec.client_order_id, product_id=rec.product_id, base_size=size,
                          limit_price=f"{rec.limit_price:.2f}", post_only=True)
            elif rec.order_type == "market":
                fn = self.client.market_order_buy if rec.side == "BUY" else self.client.market_order_sell
                resp = fn(client_order_id=rec.client_order_id, product_id=rec.product_id, base_size=size)
            elif rec.order_type == "bracket":
                fn = self.client.trigger_bracket_order_gtc_sell if rec.side == "SELL" else self.client.trigger_bracket_order_gtc_buy
                resp = fn(client_order_id=rec.client_order_id, product_id=rec.product_id, base_size=size,
                          limit_price=f"{rec.limit_price:.2f}", stop_trigger_price=f"{rec.stop_price:.2f}")
            else:
                raise ValueError(rec.order_type)
        except Exception as exc:
            # The request may or may not have reached Coinbase. Mark UNKNOWN: it counts as an
            # open order (blocking new entries) and is never resubmitted under a new id.
            # Check the Coinbase UI / list_orders, then fix the ledger line by hand.
            return self.ledger.upsert(rec, status="UNKNOWN", detail=f"submit error: {type(exc).__name__}: {exc}")
        d = self._d(resp)
        if d.get("success"):
            oid = (d.get("success_response") or {}).get("order_id")
            return self.ledger.upsert(rec, status="OPEN", exchange_order_id=oid)
        err = d.get("error_response") or d.get("failure_reason") or d
        return self.ledger.upsert(rec, status="REJECTED", detail=json.dumps(err, default=str)[:500])

    def refresh(self, rec: OrderRecord) -> OrderRecord:
        if not rec.exchange_order_id or rec.status not in ("OPEN", "PENDING_SUBMIT"):
            return rec
        o = self._d(self.client.get_order(order_id=rec.exchange_order_id)).get("order", {})
        status = {"FILLED": "FILLED", "CANCELLED": "CANCELLED", "EXPIRED": "CANCELLED",
                  "FAILED": "REJECTED"}.get(o.get("status"), "OPEN")
        filled = float(o.get("filled_size") or 0)
        avg = float(o.get("average_filled_price") or 0) or None
        if status != rec.status or filled != rec.filled_size:
            return self.ledger.upsert(rec, status=status, filled_size=filled, avg_fill_price=avg)
        return rec

    def cancel(self, rec: OrderRecord) -> OrderRecord:
        if rec.exchange_order_id and rec.status == "OPEN":
            self.client.cancel_orders(order_ids=[rec.exchange_order_id])
            return self.ledger.upsert(rec, status="CANCELLED")
        return rec

    def equity_usd(self, mark_price: float) -> float:
        accts = self._d(self.client.get_accounts(limit=250)).get("accounts", [])
        total = 0.0
        for a in accts:
            bal = float((a.get("available_balance") or {}).get("value") or 0) + float((a.get("hold") or {}).get("value") or 0)
            if a.get("currency") in ("USD", "USDC"):
                total += bal
            elif a.get("currency") == "BTC":
                total += bal * mark_price
        return total
