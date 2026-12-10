"""Black-Scholes-Merton helpers (no scipy dependency)."""
from __future__ import annotations

import math


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def _d1_d2(s: float, k: float, t: float, r: float, q: float, iv: float) -> tuple[float, float]:
    vs = iv * math.sqrt(t)
    d1 = (math.log(s / k) + (r - q + 0.5 * iv * iv) * t) / vs
    return d1, d1 - vs


def _valid(s: float, k: float, t: float, iv: float) -> bool:
    return s > 0 and k > 0 and t > 0 and iv is not None and iv > 0


def gamma(s: float, k: float, t: float, iv: float, r: float = 0.04, q: float = 0.0) -> float:
    if not _valid(s, k, t, iv):
        return 0.0
    d1, _ = _d1_d2(s, k, t, r, q, iv)
    return math.exp(-q * t) * _norm_pdf(d1) / (s * iv * math.sqrt(t))


def delta(s: float, k: float, t: float, iv: float, right: str, r: float = 0.04, q: float = 0.0) -> float:
    if not _valid(s, k, t, iv):
        # Expired / degenerate: intrinsic delta
        if right == "C":
            return 1.0 if s > k else 0.0
        return -1.0 if s < k else 0.0
    d1, _ = _d1_d2(s, k, t, r, q, iv)
    if right == "C":
        return math.exp(-q * t) * _norm_cdf(d1)
    return math.exp(-q * t) * (_norm_cdf(d1) - 1.0)


def price(s: float, k: float, t: float, iv: float, right: str, r: float = 0.04, q: float = 0.0) -> float:
    if not _valid(s, k, t, iv):
        return max(0.0, s - k) if right == "C" else max(0.0, k - s)
    d1, d2 = _d1_d2(s, k, t, r, q, iv)
    if right == "C":
        return s * math.exp(-q * t) * _norm_cdf(d1) - k * math.exp(-r * t) * _norm_cdf(d2)
    return k * math.exp(-r * t) * _norm_cdf(-d2) - s * math.exp(-q * t) * _norm_cdf(-d1)


def implied_vol(target: float, s: float, k: float, t: float, right: str, r: float = 0.04, q: float = 0.0,
                lo: float = 0.01, hi: float = 5.0, tol: float = 1e-5) -> float | None:
    """Bisection IV solver. Returns None when the price is outside no-arbitrage bounds."""
    if target is None or target <= 0 or t <= 0 or s <= 0:
        return None
    if target < price(s, k, t, lo, right, r, q) - 1e-9 or target > price(s, k, t, hi, right, r, q):
        return None
    for _ in range(100):
        mid = (lo + hi) / 2
        if price(s, k, t, mid, right, r, q) > target:
            hi = mid
        else:
            lo = mid
        if hi - lo < tol:
            break
    return (lo + hi) / 2
