"""Minimal Questrade REST client for market data (works with a personal API token).

Questrade's docs: personal apps get read access to accounts and market data;
"Executing trades using the API is available to Questrade partner developers only."
So this client is used for quotes and chains; order calls live in
``brokers/questrade_live.py`` and only work if your app has partner approval.

Auth: generate a refresh token at Questrade > API centre > personal apps, then
``spy-trader auth --refresh-token <token>``. Refresh tokens are single use, so the
new one from every refresh is saved back to ``token_file`` (mode 0600).
"""
from __future__ import annotations

import json
import os
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .models import Chain, OptionQuote

LOGIN = {False: "https://login.questrade.com", True: "https://practicelogin.questrade.com"}


class QuestradeError(RuntimeError):
    pass


class QuestradeClient:
    def __init__(self, token_file: str, practice: bool = False, opener=None):
        self.token_file = Path(os.path.expanduser(token_file))
        self.practice = practice
        self._open = opener or urllib.request.urlopen
        self._tok: dict[str, Any] = {}
        if self.token_file.exists():
            self._tok = json.loads(self.token_file.read_text())

    # ---- auth ---------------------------------------------------------
    def _save(self) -> None:
        self.token_file.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.token_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump(self._tok, fh)

    def refresh(self, refresh_token: str | None = None) -> None:
        rt = refresh_token or self._tok.get("refresh_token")
        if not rt:
            raise QuestradeError("no refresh token: run `spy-trader auth --refresh-token ...` first")
        url = (f"{LOGIN[self.practice]}/oauth2/token?grant_type=refresh_token&refresh_token="
               f"{urllib.parse.quote(rt)}")
        with self._open(urllib.request.Request(url, method="POST"), timeout=20) as resp:
            data = json.loads(resp.read())
        data["expires_at"] = time.time() + float(data.get("expires_in", 300)) - 30
        self._tok = data
        self._save()

    def _ensure(self) -> None:
        if not self._tok.get("access_token") or time.time() >= self._tok.get("expires_at", 0):
            self.refresh()

    def request(self, method: str, path: str, body: dict | None = None, query: dict | None = None) -> Any:
        self._ensure()
        url = self._tok["api_server"].rstrip("/") + "/v1/" + path.lstrip("/")
        if query:
            url += "?" + urllib.parse.urlencode(query)
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": f"Bearer {self._tok['access_token']}", "Content-Type": "application/json"})
        try:
            with self._open(req, timeout=20) as resp:
                return json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as e:   # pragma: no cover - network path
            raise QuestradeError(f"{method} {path} -> HTTP {e.code}: {e.read()[:300]!r}") from e

    # ---- market data -----------------------------------------------------
    def symbol_id(self, symbol: str) -> int:
        res = self.request("GET", "symbols/search", query={"prefix": symbol})
        for s in res.get("symbol", []):
            if s.get("symbol") == symbol:
                return int(s["symbolId"])
        raise QuestradeError(f"symbol {symbol} not found")

    def spot(self, symbol_id: int) -> float:
        q = self.request("GET", f"markets/quotes/{symbol_id}")["quotes"][0]
        bid, ask = q.get("bidPrice"), q.get("askPrice")
        if bid and ask:
            return (bid + ask) / 2
        return float(q["lastTradePrice"])

    def daily_closes(self, symbol_id: int, days: int) -> list[float]:
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=int(days * 1.6) + 10)
        res = self.request("GET", f"markets/candles/{symbol_id}", query={
            "startTime": start.isoformat(timespec="seconds"), "endTime": end.isoformat(timespec="seconds"),
            "interval": "OneDay"})
        return [float(c["close"]) for c in res.get("candles", [])]

    def chain(self, symbol: str, today: date, min_dte: int, max_dte: int,
              strike_lo: float, strike_hi: float) -> Chain:
        sid = self.symbol_id(symbol)
        spot = self.spot(sid)
        structure = self.request("GET", f"symbols/{sid}/options").get("options", [])
        expiries = []
        for e in structure:
            exp = date.fromisoformat(e["expiryDate"][:10])
            if min_dte <= (exp - today).days <= max_dte:
                expiries.append(e["expiryDate"])
        quotes: list[OptionQuote] = []
        for exp in expiries:
            res = self.request("POST", "markets/quotes/options", body={"filters": [{
                "optionType": "Put", "underlyingId": sid, "expiryDate": exp,
                "minstrikePrice": strike_lo, "maxstrikePrice": strike_hi}]})
            quotes += [quote_from_rest(q, date.fromisoformat(exp[:10])) for q in res.get("optionQuotes", [])]
        return Chain(symbol, spot, datetime.now(timezone.utc), [q for q in quotes if q is not None])


def _strike_from_symbol(sym: str) -> tuple[float, str] | None:
    """Questrade option symbols look like ``SPY17Jan27P655.00``: the last C or P
    is followed by the strike."""
    i = max(sym.rfind("C"), sym.rfind("P"))
    if i <= 0:
        return None
    try:
        return float(sym[i + 1:]), sym[i]
    except ValueError:
        return None


def quote_from_rest(q: dict, expiry: date) -> OptionQuote | None:
    parsed = _strike_from_symbol(q.get("symbol", ""))
    if parsed is None:
        return None
    strike, right = parsed
    iv = q.get("volatility")
    if iv is not None and iv > 5:
        iv /= 100
    return OptionQuote(strike=strike, right=right, expiry=expiry, bid=q.get("bidPrice"), ask=q.get("askPrice"),
                       delta=q.get("delta"), iv=iv, contract_id=str(q.get("symbolId")),
                       quote_time=datetime.now(timezone.utc))


def chain_from_connector(pages: list[dict], underlying: str, spot: float, asof: datetime) -> Chain:
    """Convert pages from the Questrade connector's ``get_option_chain`` (with
    includeQuotes and includeGreeks) into a Chain."""
    quotes = []
    for page in pages:
        for o in page.get("options", []):
            q = o.get("quote") or {}
            g = o.get("greeks") or {}
            qt = q.get("quoteTime")
            quotes.append(OptionQuote(
                strike=float(o["strikePrice"]), right="C" if o["type"].upper().startswith("C") else "P",
                expiry=date.fromisoformat(o["expiryDateTime"][:10]),
                bid=q.get("bidPrice"), ask=q.get("askPrice"), delta=g.get("delta"),
                iv=g.get("impliedVolatility"), contract_id=o.get("securityUuid"),
                quote_time=datetime.fromisoformat(qt.replace("Z", "+00:00")) if qt else None,
            ))
    return Chain(underlying, spot, asof, quotes)


def load_chain_file(path: str | Path) -> Chain:
    """A JSON file holding connector pages: {"underlying", "spot", "asof", "pages": [...]}."""
    raw = json.loads(Path(path).read_text())
    asof = datetime.fromisoformat(raw["asof"].replace("Z", "+00:00"))
    return chain_from_connector(raw["pages"], raw.get("underlying", "SPY"), float(raw["spot"]), asof)
