"""Minimal Alpaca client: account, SPY quotes, option chain snapshots and spread orders.

Keys come from the environment only (``APCA_API_KEY_ID`` and ``APCA_API_SECRET_KEY``),
never from the config file. ``paper=True`` (the default) talks to
``paper-api.alpaca.markets``, where orders fill against simulated money.

Option chains come from the market data API (``/v1beta1/options/snapshots``). The free
"indicative" feed is a real-time derivative of OPRA quotes, not the exchange BBO, so
paper fills can be kinder than a live market. "opra" needs a paid data plan.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from typing import Any

from .models import Chain, OptionQuote

TRADING = {True: "https://paper-api.alpaca.markets", False: "https://api.alpaca.markets"}
DATA = "https://data.alpaca.markets"
KEY_ENV, SECRET_ENV = "APCA_API_KEY_ID", "APCA_API_SECRET_KEY"

_OCC = re.compile(r"^([A-Z.]{1,6})(\d{6})([CP])(\d{8})$")


class AlpacaError(RuntimeError):
    pass


def keys_present() -> bool:
    return bool(os.environ.get(KEY_ENV) and os.environ.get(SECRET_ENV))


def parse_occ(symbol: str) -> tuple[str, date, str, float]:
    """``SPY270115P00655000`` -> ("SPY", 2027-01-15, "P", 655.0)."""
    m = _OCC.match(symbol)
    if not m:
        raise ValueError(f"not an OCC option symbol: {symbol}")
    root, ymd, right, strike = m.groups()
    return root, datetime.strptime(ymd, "%y%m%d").date(), right, int(strike) / 1000


def occ_symbol(root: str, expiry: date, right: str, strike: float) -> str:
    return f"{root}{expiry:%y%m%d}{right}{round(strike * 1000):08d}"


def _ts(s: str | None) -> datetime | None:
    if not s:
        return None
    s = s.replace("Z", "+00:00")
    # Alpaca sends nanoseconds; fromisoformat takes at most microseconds
    s = re.sub(r"\.(\d{6})\d+", r".\1", s)
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


def quote_from_snapshot(symbol: str, snap: dict[str, Any]) -> OptionQuote:
    _, expiry, right, strike = parse_occ(symbol)
    q = snap.get("latestQuote") or {}
    greeks = snap.get("greeks") or {}
    bid, ask = q.get("bp"), q.get("ap")
    return OptionQuote(strike=strike, right=right, expiry=expiry,
                       bid=float(bid) if bid is not None else None, ask=float(ask) if ask is not None else None,
                       delta=greeks.get("delta"), iv=snap.get("impliedVolatility"),
                       contract_id=symbol, quote_time=_ts(q.get("t")))


class AlpacaClient:
    def __init__(self, paper: bool = True, data_feed: str = "indicative", stock_feed: str = "iex", opener=None):
        self.paper = paper
        self.base = TRADING[paper]
        self.data_feed = data_feed
        self.stock_feed = stock_feed
        self._open = opener or urllib.request.urlopen

    # ---- transport ----------------------------------------------------
    def request(self, method: str, url: str, params: dict | None = None, body: dict | None = None) -> Any:
        key, secret = os.environ.get(KEY_ENV), os.environ.get(SECRET_ENV)
        if not key or not secret:
            raise AlpacaError(f"set {KEY_ENV} and {SECRET_ENV} in the environment")
        if params:
            url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret, "Content-Type": "application/json",
            "Accept": "application/json"})
        try:
            with self._open(req, timeout=20) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            raise AlpacaError(f"{method} {url.split('?')[0]} -> HTTP {e.code}: {e.read()[:300]!r}") from None
        return json.loads(raw) if raw else {}

    def trading(self, method: str, path: str, **kw) -> Any:
        return self.request(method, f"{self.base}/v2/{path}", **kw)

    def data(self, path: str, **kw) -> Any:
        return self.request("GET", f"{DATA}/{path}", **kw)

    # ---- account and stock data ----------------------------------------
    def equity(self) -> float:
        acct = self.trading("GET", "account")
        if acct.get("trading_blocked") or acct.get("account_blocked"):
            raise AlpacaError("Alpaca account is blocked from trading")
        return float(acct["equity"])

    def clock_open(self) -> bool:
        return bool(self.trading("GET", "clock").get("is_open"))

    def spot(self, symbol: str) -> float:
        d = self.data(f"v2/stocks/{symbol}/quotes/latest", params={"feed": self.stock_feed})
        q = d.get("quote") or {}
        bid, ask = q.get("bp") or 0, q.get("ap") or 0
        if bid > 0 and ask > 0:
            return (bid + ask) / 2
        t = self.data(f"v2/stocks/{symbol}/trades/latest", params={"feed": self.stock_feed})
        return float(t["trade"]["p"])

    def daily_closes(self, symbol: str, n: int) -> list[float]:
        start = (datetime.now(timezone.utc) - timedelta(days=int(n * 1.6) + 10)).date().isoformat()
        d = self.data(f"v2/stocks/{symbol}/bars", params={"timeframe": "1Day", "start": start, "limit": 10000,
                                                         "feed": self.stock_feed, "adjustment": "all"})
        return [float(b["c"]) for b in d.get("bars") or []]

    # ---- options ---------------------------------------------------------
    def chain(self, underlying: str, today: date, min_dte: int, max_dte: int, lo: float, hi: float) -> Chain:
        params = {"feed": self.data_feed, "type": "put", "limit": 1000,
                  "expiration_date_gte": (today + timedelta(days=min_dte)).isoformat(),
                  "expiration_date_lte": (today + timedelta(days=max_dte)).isoformat(),
                  "strike_price_gte": f"{lo:.0f}", "strike_price_lte": f"{hi:.0f}"}
        quotes: list[OptionQuote] = []
        for _ in range(50):
            d = self.data(f"v1beta1/options/snapshots/{underlying}", params=params)
            for sym, snap in (d.get("snapshots") or {}).items():
                try:
                    quotes.append(quote_from_snapshot(sym, snap))
                except ValueError:
                    continue
            tok = d.get("next_page_token")
            if not tok:
                break
            params["page_token"] = tok
        spot = self.spot(underlying)
        return Chain(underlying, spot, datetime.now(timezone.utc), quotes)

    def submit_spread(self, legs: list[dict], qty: int, limit: float, client_order_id: str) -> dict:
        """Multi-leg limit order. Alpaca's mleg ``limit_price`` is negative for a net credit."""
        body = {"order_class": "mleg", "type": "limit", "time_in_force": "day", "qty": str(qty),
                "limit_price": f"{limit:.2f}", "legs": legs, "client_order_id": client_order_id}
        return self.trading("POST", "orders", body=body)

    def order(self, order_id: str) -> dict:
        return self.trading("GET", f"orders/{order_id}")

    def cancel_order(self, order_id: str) -> None:
        self.trading("DELETE", f"orders/{order_id}")
