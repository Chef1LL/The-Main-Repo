"""Execution back ends: a local paper simulator and Coinbase (sandbox or live).

The bot keeps its own book of what it bought (``State.holdings``), so it never sells
coins it did not buy, even when the API key can see the whole account.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

from .coinbase import CoinbaseClient, OrderResult, ProductInfo, keys_present
from .config import LIVE_CONFIRM_ENV, LIVE_CONFIRM_VALUE, TraderConfig
from .state import State


class LiveNotArmed(RuntimeError):
    pass


def live_gate_problems(cfg: TraderConfig) -> list[str]:
    problems = []
    if not cfg.live.enabled:
        problems.append("[live] enabled is false in the config")
    if os.environ.get(LIVE_CONFIRM_ENV) != LIVE_CONFIRM_VALUE:
        problems.append(f'env {LIVE_CONFIRM_ENV} is not set to "{LIVE_CONFIRM_VALUE}"')
    if not keys_present():
        problems.append("COINBASE_API_KEY_NAME / COINBASE_API_PRIVATE_KEY are not set")
    return problems


@dataclass
class Quote:
    bid: float
    ask: float

    @property
    def mid(self) -> float:
        return (self.bid + self.ask) / 2

    @property
    def spread_pct(self) -> float:
        return (self.ask - self.bid) / self.mid if self.mid > 0 else 1.0


class PaperBroker:
    """Fills immediately at the quote plus ``slippage``, charging ``taker_fee``. Cash lives in state."""
    name = "paper"
    real = False

    def __init__(self, cfg: TraderConfig, state: State, last_prices: dict[str, float]):
        self.cfg, self.state, self.prices = cfg, state, last_prices
        if state.cash is None:
            state.cash = cfg.paper.starting_cash

    def quote_balance(self) -> float:
        return self.state.cash or 0.0

    def base_balance(self, currency: str) -> float:
        return self.state.holdings.get(currency, 0.0)

    def quote(self, product_id: str) -> Quote:
        p = self.prices[product_id]
        return Quote(p * 0.9998, p * 1.0002)

    def info(self, product_id: str) -> ProductInfo:
        return ProductInfo(product_id, self.prices[product_id], 1e-8, 0.01, 0.0, False)

    def submit(self, product_id: str, side: str, base_size: float, limit_price: float, client_id: str) -> OrderResult:
        q = self.quote(product_id)
        c = self.cfg.costs
        px = q.ask * (1 + c.slippage) if side == "BUY" else q.bid * (1 - c.slippage)
        if (side == "BUY" and px > limit_price) or (side == "SELL" and px < limit_price):
            return OrderResult(client_id, client_id, "CANCELLED")
        fee = base_size * px * c.taker_fee
        if side == "BUY":
            self.state.cash -= base_size * px + fee
        else:
            self.state.cash += base_size * px - fee
        return OrderResult(client_id, client_id, "FILLED", base_size, px, fee)

    def refresh(self, order_id: str) -> OrderResult:
        raise KeyError(order_id)          # paper orders never stay open

    def cancel(self, order_ids: list[str]) -> None:
        pass


class CoinbaseBroker:
    def __init__(self, cfg: TraderConfig, client: CoinbaseClient):
        self.cfg, self.client = cfg, client
        self.real = cfg.mode == "live"
        self.name = "coinbase-live" if self.real else "coinbase-sandbox"
        self._balances: dict[str, float] | None = None
        self._quotes: dict[str, tuple[float, float]] | None = None

    def _bal(self) -> dict[str, float]:
        if self._balances is None:
            self._balances = self.client.balances()
        return self._balances

    def quote_balance(self) -> float:
        return self._bal().get(self.cfg.quote_currency, 0.0)

    def base_balance(self, currency: str) -> float:
        return self._bal().get(currency, 0.0)

    def quote(self, product_id: str) -> Quote:
        if self.client.sandbox:            # the sandbox has no market data; use the public price
            p = self.client.product(product_id).price
            return Quote(p, p)
        if self._quotes is None:
            self._quotes = self.client.best_bid_ask(list(self.cfg.strategy.products))
        bid, ask = self._quotes[product_id]
        return Quote(bid, ask)

    def info(self, product_id: str) -> ProductInfo:
        return self.client.product(product_id)

    def submit(self, product_id: str, side: str, base_size: float, limit_price: float, client_id: str) -> OrderResult:
        from .coinbase import fmt_inc
        inf = self.info(product_id)
        res = self.client.create_limit_order(product_id, side, fmt_inc(base_size, inf.base_increment),
                                             fmt_inc(limit_price, inf.quote_increment), client_id)
        try:
            return self.client.get_order(res.order_id)
        except Exception:
            return res

    def refresh(self, order_id: str) -> OrderResult:
        return self.client.get_order(order_id)

    def cancel(self, order_ids: list[str]) -> None:
        if order_ids:
            self.client.cancel(order_ids)


def make_broker(cfg: TraderConfig, state: State, last_prices: dict[str, float], client: CoinbaseClient | None):
    if cfg.mode == "paper":
        return PaperBroker(cfg, state, last_prices)
    if cfg.mode == "live":
        problems = live_gate_problems(cfg)
        if problems:
            raise LiveNotArmed("live mode is not armed: " + "; ".join(problems))
    if client is None:
        raise RuntimeError(f"{cfg.mode} mode needs a Coinbase client")
    return CoinbaseBroker(cfg, client)
