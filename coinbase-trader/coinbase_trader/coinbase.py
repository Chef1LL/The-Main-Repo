"""Minimal Coinbase Advanced Trade REST client (standard library + ``cryptography`` for signing).

* Public market data (candles, product details) needs no key.
* Private calls are signed with a CDP API key: an ES256 JWT per request, valid for
  120 seconds, whose ``uri`` claim is ``"<METHOD> api.coinbase.com<path>"``.
* The sandbox (``api-sandbox.coinbase.com``) returns static, pre-defined responses for
  the accounts and orders endpoints and needs no key. It checks the plumbing, not prices.

Keys are read from the environment only, never from config files:
``COINBASE_API_KEY_NAME`` (``organizations/{org_id}/apiKeys/{key_id}``) and
``COINBASE_API_PRIVATE_KEY`` (the ECDSA PEM; literal ``\\n`` sequences are accepted).
"""
from __future__ import annotations

import base64
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

LIVE_HOST = "api.coinbase.com"
SANDBOX_HOST = "api-sandbox.coinbase.com"
API = "/api/v3/brokerage"
KEY_NAME_ENV = "COINBASE_API_KEY_NAME"
KEY_SECRET_ENV = "COINBASE_API_PRIVATE_KEY"
JWT_TTL = 120


class CoinbaseError(RuntimeError):
    pass


def keys_present() -> bool:
    return bool(os.environ.get(KEY_NAME_ENV) and os.environ.get(KEY_SECRET_ENV))


def _b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def load_private_key(pem: str):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    pem = pem.replace("\\n", "\n").strip()
    if "BEGIN" not in pem:
        raise CoinbaseError("COINBASE_API_PRIVATE_KEY is not a PEM key. If it is a short base64 string it is an "
                            "Ed25519 key: create a new key with signature algorithm ECDSA instead.")
    key = serialization.load_pem_private_key(pem.encode(), password=None)
    if not isinstance(key, ec.EllipticCurvePrivateKey):
        raise CoinbaseError("the API key must be ECDSA (ES256); create a new key with signature algorithm ECDSA")
    return key


def build_jwt(key_name: str, private_key, method: str, host: str, path: str, now: float | None = None) -> str:
    """ES256 JWT for one REST request. ``path`` excludes the query string."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

    now = int(time.time() if now is None else now)
    header = {"alg": "ES256", "typ": "JWT", "kid": key_name, "nonce": secrets.token_hex(16)}
    claims = {"sub": key_name, "iss": "cdp", "nbf": now, "exp": now + JWT_TTL,
              "uri": f"{method.upper()} {host}{path}"}
    signing_input = f"{_b64url(json.dumps(header, separators=(',', ':')).encode())}." \
                    f"{_b64url(json.dumps(claims, separators=(',', ':')).encode())}"
    der = private_key.sign(signing_input.encode(), ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der)
    return f"{signing_input}.{_b64url(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"


@dataclass
class Candle:
    start: datetime
    close: float


@dataclass
class ProductInfo:
    product_id: str
    price: float
    base_increment: float
    quote_increment: float
    base_min_size: float
    trading_disabled: bool


@dataclass
class OrderResult:
    order_id: str
    client_order_id: str
    status: str
    filled_size: float = 0.0
    average_price: float = 0.0
    fees: float = 0.0
    raw: dict | None = None


class CoinbaseClient:
    """``sandbox=True`` sends account/order calls to the static sandbox; market data always comes
    from the public production endpoints, which need no key."""

    def __init__(self, sandbox: bool = False, key_name: str | None = None, private_key_pem: str | None = None,
                 opener=None, timeout: float = 20.0):
        self.sandbox = sandbox
        self.host = SANDBOX_HOST if sandbox else LIVE_HOST
        self.timeout = timeout
        self._open = opener or urllib.request.urlopen
        key_name = key_name if key_name is not None else os.environ.get(KEY_NAME_ENV)
        pem = private_key_pem if private_key_pem is not None else os.environ.get(KEY_SECRET_ENV)
        self.key_name = key_name or None
        self._key = load_private_key(pem) if (key_name and pem) else None

    @property
    def authenticated(self) -> bool:
        return self._key is not None

    # ---- transport -----------------------------------------------------
    def _request(self, method: str, path: str, query: dict | list | None = None, body: dict | None = None,
                 private: bool = True, host: str | None = None) -> dict:
        host = host or self.host
        url = f"https://{host}{path}"
        if query:
            url += "?" + urllib.parse.urlencode(query, doseq=True)
        headers = {"Accept": "application/json", "User-Agent": "coinbase-trader/0.1"}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if private and host == LIVE_HOST:
            if self._key is None:
                raise CoinbaseError(f"{KEY_NAME_ENV} and {KEY_SECRET_ENV} must be set for private calls")
            headers["Authorization"] = "Bearer " + build_jwt(self.key_name, self._key, method, host, path)
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with self._open(req, timeout=self.timeout) as resp:
                return json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:500]
            raise CoinbaseError(f"{method} {path} -> HTTP {e.code}: {detail}") from None

    # ---- public market data (no key) ---------------------------------------
    def daily_closes(self, product_id: str, days: int, now: datetime | None = None) -> list[Candle]:
        """Up to ``days`` completed daily candles, oldest first (350 per request max)."""
        now = now or datetime.now(timezone.utc)
        end = int(now.timestamp()) // 86400 * 86400          # exclude today's unfinished candle
        out: dict[int, Candle] = {}
        remaining = days
        while remaining > 0:
            n = min(remaining, 350)
            start = end - n * 86400
            raw = self._request("GET", f"{API}/market/products/{product_id}/candles",
                                {"start": str(start), "end": str(end - 1), "granularity": "ONE_DAY",
                                 "limit": str(n)}, private=False, host=LIVE_HOST)
            got = raw.get("candles", [])
            for c in got:
                ts = int(c["start"])
                out[ts] = Candle(datetime.fromtimestamp(ts, timezone.utc), float(c["close"]))
            if not got:
                break
            remaining -= n
            end = start
        return [out[k] for k in sorted(out)]

    def product(self, product_id: str) -> ProductInfo:
        p = self._request("GET", f"{API}/market/products/{product_id}", private=False, host=LIVE_HOST)
        return ProductInfo(product_id=p["product_id"], price=float(p.get("price") or 0),
                           base_increment=float(p["base_increment"]), quote_increment=float(p["quote_increment"]),
                           base_min_size=float(p.get("base_min_size") or 0),
                           trading_disabled=bool(p.get("trading_disabled") or p.get("is_disabled")))

    def list_products(self) -> list[dict]:
        return self._request("GET", f"{API}/market/products", {"product_type": "SPOT"},
                             private=False, host=LIVE_HOST).get("products", [])

    # ---- private ------------------------------------------------------------
    def balances(self) -> dict[str, float]:
        """Available balance per currency (holds excluded)."""
        out: dict[str, float] = {}
        cursor = None
        for _ in range(20):
            q = {"limit": "250"}
            if cursor:
                q["cursor"] = cursor
            raw = self._request("GET", f"{API}/accounts", q)
            for a in raw.get("accounts", []):
                bal = a.get("available_balance") or {}
                cur = bal.get("currency") or a.get("currency")
                out[cur] = out.get(cur, 0.0) + float(bal.get("value") or 0)
            if not raw.get("has_next"):
                break
            cursor = raw.get("cursor")
        return out

    def best_bid_ask(self, product_ids: list[str]) -> dict[str, tuple[float, float]]:
        raw = self._request("GET", f"{API}/best_bid_ask", [("product_ids", p) for p in product_ids])
        out = {}
        for book in raw.get("pricebooks", []):
            if book.get("bids") and book.get("asks"):
                out[book["product_id"]] = (float(book["bids"][0]["price"]), float(book["asks"][0]["price"]))
        return out

    def fee_rates(self) -> tuple[float, float] | None:
        raw = self._request("GET", f"{API}/transaction_summary")
        tier = raw.get("fee_tier") or {}
        if "taker_fee_rate" not in tier:
            return None
        return float(tier["maker_fee_rate"]), float(tier["taker_fee_rate"])

    def create_limit_order(self, product_id: str, side: str, base_size: str, limit_price: str,
                           client_order_id: str) -> OrderResult:
        body = {"client_order_id": client_order_id, "product_id": product_id, "side": side.upper(),
                "order_configuration": {"limit_limit_gtc": {"base_size": base_size, "limit_price": limit_price,
                                                            "post_only": False}}}
        raw = self._request("POST", f"{API}/orders", body=body)
        if not raw.get("success"):
            reason = raw.get("error_response") or raw.get("failure_reason") or raw
            raise CoinbaseError(f"order rejected: {json.dumps(reason)[:400]}")
        ok = raw.get("success_response") or {}
        return OrderResult(order_id=ok.get("order_id", raw.get("order_id", "")),
                           client_order_id=client_order_id, status="SUBMITTED", raw=raw)

    def get_order(self, order_id: str) -> OrderResult:
        o = self._request("GET", f"{API}/orders/historical/{order_id}").get("order", {})
        return OrderResult(order_id=o.get("order_id", order_id), client_order_id=o.get("client_order_id", ""),
                           status=o.get("status", "UNKNOWN"), filled_size=float(o.get("filled_size") or 0),
                           average_price=float(o.get("average_filled_price") or 0),
                           fees=float(o.get("total_fees") or 0), raw=o)

    def cancel(self, order_ids: list[str]) -> dict:
        return self._request("POST", f"{API}/orders/batch_cancel", body={"order_ids": order_ids})


def round_down(x: float, inc: float) -> float:
    if inc <= 0:
        return x
    return int(x / inc + 1e-9) * inc


def fmt_inc(x: float, inc: float) -> str:
    """Format ``x`` with exactly the decimals ``inc`` allows (Coinbase rejects extra precision)."""
    s = f"{inc:.12f}".rstrip("0")
    decimals = len(s.split(".")[1]) if "." in s else 0
    return f"{x:.{decimals}f}"
