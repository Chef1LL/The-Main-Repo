import os
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def synthetic_candles(n=3000, seed=7, start="2024-01-01", bar_seconds=3600, jump_prob=0.01):
    """Random-walk candles with occasional jumps. FOR UNIT TESTS ONLY - not market data."""
    rng = np.random.default_rng(seed)
    rets = rng.normal(0, 0.006, n)
    jumps = rng.random(n) < jump_prob
    rets[jumps] += rng.choice([-1, 1], jumps.sum()) * rng.uniform(0.015, 0.04, jumps.sum())
    close = 40000 * np.exp(np.cumsum(rets))
    open_ = np.r_[close[0], close[:-1]]
    wick = np.abs(rng.normal(0, 0.003, n)) * close
    high = np.maximum(open_, close) + wick
    low = np.minimum(open_, close) - wick
    vol = rng.lognormal(6, 0.5, n) * (1 + 3 * jumps)
    idx = pd.date_range(start, periods=n, freq=f"{bar_seconds}s", tz="UTC")
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "volume": vol}, index=idx)


@pytest.fixture
def candles():
    return synthetic_candles()
