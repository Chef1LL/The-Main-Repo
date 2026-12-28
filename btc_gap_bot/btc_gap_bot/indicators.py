from __future__ import annotations

import pandas as pd


def atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    prev_close = df["close"].shift(1)
    tr = pd.concat(
        [df["high"] - df["low"], (df["high"] - prev_close).abs(), (df["low"] - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()


def ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False, min_periods=period).mean()


def volume_ratio(df: pd.DataFrame, lookback: int) -> pd.Series:
    avg = df["volume"].shift(1).rolling(lookback, min_periods=lookback // 2).mean()
    return df["volume"] / avg


def realized_vol(df: pd.DataFrame, lookback: int = 48) -> pd.Series:
    """Per-bar standard deviation of log returns."""
    import numpy as np

    return np.log(df["close"]).diff().rolling(lookback, min_periods=lookback // 2).std()


def add_features(df: pd.DataFrame, atr_period: int, volume_lookback: int, trend_period: int) -> pd.DataFrame:
    out = df.copy()
    out["atr"] = atr(out, atr_period)
    out["ema"] = ema(out["close"], trend_period)
    out["ema_slope"] = out["ema"].diff(5)
    out["vol_ratio"] = volume_ratio(out, volume_lookback)
    out["rvol"] = realized_vol(out, volume_lookback)
    return out
