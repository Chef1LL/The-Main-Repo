"""Market data: candles + ticker from Coinbase public endpoints, CSV cache, staleness checks.

Public market-data endpoints need no API key:
  GET https://api.coinbase.com/api/v3/brokerage/market/products/{id}/candles
  GET https://api.coinbase.com/api/v3/brokerage/market/products/{id}/ticker
Each candle request returns at most 350 bars, so history is fetched in pages.
"""
from __future__ import annotations

import csv
import os
import time
from dataclasses import dataclass
from typing import Iterable, List, Optional

import numpy as np
import pandas as pd
import requests

from .config import GRANULARITY_SECONDS

PUBLIC_BASE = "https://api.coinbase.com/api/v3/brokerage/market"
MAX_CANDLES_PER_REQUEST = 350


class DataError(RuntimeError):
    pass


@dataclass
class Ticker:
    price: float
    bid: Optional[float]
    ask: Optional[float]
    time: float  # unix seconds of the quote


def candles_to_frame(rows: Iterable[dict]) -> pd.DataFrame:
    """Normalise Coinbase candle dicts to a time-indexed, ascending OHLCV frame."""
    df = pd.DataFrame(list(rows))
    if df.empty:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
    df["start"] = df["start"].astype(np.int64)
    for c in ("open", "high", "low", "close", "volume"):
        df[c] = df[c].astype(float)
    df = df.drop_duplicates("start").sort_values("start")
    df.index = pd.to_datetime(df["start"], unit="s", utc=True)
    df.index.name = "time"
    return df[["open", "high", "low", "close", "volume"]]


class CoinbaseMarketData:
    def __init__(self, session: Optional[requests.Session] = None, timeout: float = 10.0):
        self.session = session or requests.Session()
        self.timeout = timeout

    def _get(self, path: str, params: Optional[dict] = None) -> dict:
        try:
            r = self.session.get(f"{PUBLIC_BASE}{path}", params=params, timeout=self.timeout)
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError) as exc:
            raise DataError(f"market data request failed: {exc}") from exc

    def candles(self, product_id: str, granularity: str, start: int, end: int) -> pd.DataFrame:
        step = GRANULARITY_SECONDS[granularity]
        rows: list = []
        cursor = start
        while cursor < end:
            chunk_end = min(end, cursor + step * MAX_CANDLES_PER_REQUEST)
            data = self._get(
                f"/products/{product_id}/candles",
                {"start": str(cursor), "end": str(chunk_end), "granularity": granularity},
            )
            rows.extend(data.get("candles", []))
            cursor = chunk_end
            time.sleep(0.12)  # stay well under public rate limits
        return candles_to_frame(rows)

    def recent_candles(self, product_id: str, granularity: str, bars: int) -> pd.DataFrame:
        end = int(time.time())
        start = end - GRANULARITY_SECONDS[granularity] * (bars + 1)
        return self.candles(product_id, granularity, start, end)

    def ticker(self, product_id: str) -> Ticker:
        data = self._get(f"/products/{product_id}/ticker", {"limit": "1"})
        trades = data.get("trades") or []
        if not trades:
            raise DataError("empty ticker")
        t = trades[0]
        ts = pd.Timestamp(t["time"]).timestamp()
        bid = float(data["best_bid"]) if data.get("best_bid") else None
        ask = float(data["best_ask"]) if data.get("best_ask") else None
        return Ticker(price=float(t["price"]), bid=bid, ask=ask, time=ts)


def closed_candles(df: pd.DataFrame, bar_seconds: int, now: Optional[float] = None) -> pd.DataFrame:
    """Drop the still-forming last bar so signals only use completed candles."""
    if df.empty:
        return df
    now = time.time() if now is None else now
    bar_end = _epoch_seconds(df.index) + bar_seconds
    return df[bar_end <= now]


def candle_staleness_bars(df: pd.DataFrame, bar_seconds: int, now: Optional[float] = None) -> float:
    """How many bar-lengths have passed since the last closed candle ended."""
    if df.empty:
        return float("inf")
    now = time.time() if now is None else now
    last_end = df.index[-1].timestamp() + bar_seconds
    return max(0.0, (now - last_end) / bar_seconds)


def _epoch_seconds(index: pd.DatetimeIndex) -> np.ndarray:
    """Unix seconds for a DatetimeIndex whatever its unit.

    pandas 2+/3 may store the index as datetime64[s]/[ms]/[us] instead of [ns], so
    ``index.view("int64") // 10**9`` is wrong (it returned 1 for every 2023-26 bar
    on pandas 3, breaking CSV round trips, the staleness check and hole detection).
    """
    epoch = pd.Timestamp(0, tz=index.tz) if index.tz is not None else pd.Timestamp(0)
    return np.asarray((index - epoch) // pd.Timedelta(seconds=1), dtype="int64")


def save_csv(df: pd.DataFrame, path: str) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    out = df.copy()
    out.insert(0, "start", _epoch_seconds(out.index))
    out.to_csv(path, index=False)


def load_csv(path: str) -> pd.DataFrame:
    with open(path) as fh:
        rows = list(csv.DictReader(fh))
    return candles_to_frame(rows)


def validate_candles(df: pd.DataFrame, bar_seconds: int) -> List[str]:
    """Return data-quality problems (missing bars, bad OHLC) instead of silently trading on them."""
    issues = []
    if df.empty:
        return ["no candles"]
    bad = (df["high"] < df[["open", "close"]].max(axis=1)) | (df["low"] > df[["open", "close"]].min(axis=1))
    if bad.any():
        issues.append(f"{int(bad.sum())} candles with inconsistent OHLC")
    gaps = np.diff(_epoch_seconds(df.index))
    missing = int((gaps > bar_seconds).sum())
    if missing:
        issues.append(f"{missing} missing-bar holes in history")
    return issues
