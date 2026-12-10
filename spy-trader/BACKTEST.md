# Backtest: does this make money?

**Short answer: barely, and not reliably.** Across Dec 2016 to Dec 2026 the default
configuration made **+$1,045 on a $25,000 account (+0.4% a year)** with a 7.1% max drawdown.
Holding the S&P 500 over the same period made **+$55,397 (+12.4% a year)** with a 33.9% drawdown.
The strategy's gross edge is real but small, and bid/ask costs eat most of it.

Reproduce with `python -m spy_trader fetch-data && python -m spy_trader backtest`.

## Method

- **Data:** daily S&P 500 closes and VIX closes from FRED (series `SP500`, `VIXCLS`), 2,512 trading days.
  SPY is modelled as S&P 500 / 10 (ignores dividends' effect on the index and SPY's tracking difference).
- **Option prices are modelled, not historical.** Free historical SPY chains do not exist. Each day
  the backtest prices puts with Black-Scholes using ATM IV = 0.81 x VIX and a linear skew
  `iv(K) = atm x (1 - 4.5 x ln(K/S))`. Both numbers were fit to a real Questrade SPY chain
  (2026-12-10, 36 DTE, VIX 24.6, bundled in `tests/fixtures`); the fit's 16-delta put was the 655 strike,
  matching the real chain. Bid/ask widths match that chain (about $0.07 on a $5 put) and are
  assumed to widen in proportion to VIX above 20.
- **Same code as live.** Each day runs `engine.run_cycle` with the paper broker at the close:
  same strategy, same risk limits, same sizing. Entries give up 30% of the mid-to-natural gap;
  exits give up 50%; fills are booked at the limit. $0.05 a contract in fees (Questrade's US
  option commission has been $0 since July 2026; this covers pass-through fees).
- **What the variance risk premium comes from:** real history. VIX (what options cost) and the
  S&P 500's actual moves are both real data, so the gap between implied and realized volatility
  in the test is genuine, even though the exact option prices are a model.

## Results ($25,000 start, default limits: 2% / $500 risk per trade, 6% total)

| variant | trades | win rate | P&L | CAGR | max DD | Sharpe | worst trade |
|---|---|---|---|---|---|---|---|
| **Default** (16Δ, TP 75%, exit 14 DTE, stop 2x) | 597 | 77% | +1,045 | +0.4% | -7.1% | 0.17 | -206 |
| Classic: TP 50%, exit 21 DTE | 863 | 77% | -106 | -0.0% | -9.6% | -0.00 | -205 |
| No stop loss | 545 | 80% | +1,114 | +0.4% | -7.3% | 0.15 | -366 |
| 25Δ short put | 554 | 73% | +2,460 | +0.9% | -14.4% | 0.24 | -332 |
| Trend filter: SPY above 200-day SMA | 457 | 77% | +145 | +0.1% | -8.0% | 0.04 | -206 |
| Skip VIX above 25 | 533 | 77% | +719 | +0.3% | -6.8% | 0.12 | -215 |
| Model: ATM IV = 0.74 x VIX (cheaper options) | 631 | 76% | -1,059 | -0.4% | -12.8% | -0.12 | -230 |
| Model: ATM IV = 0.88 x VIX (richer options) | 569 | 78% | +2,284 | +0.9% | -5.1% | 0.38 | -201 |
| Default, Dec 2016 to Jun 2021 only | 273 | 80% | +565 | +0.5% | -6.3% | 0.20 | -206 |
| Default, Jul 2021 to Dec 2026 only | 322 | 74% | +399 | +0.3% | -5.0% | 0.12 | -160 |
| 3x position size (6%/trade, 18% total) | 586 | 78% | +5,465 | +2.0% | -21.1% | 0.25 | -826 |
| Frictionless: fills at mid, no fees | 633 | 79% | +4,654 | +1.7% | -4.1% | 0.68 | -194 |
| *Buy and hold S&P 500* | | | +55,397 | +12.4% | -33.9% | | |

Default P&L by year: 2017 +1,259 · 2018 -1,166 · 2019 +541 · 2020 -499 · 2021 +759 ·
2022 -1,044 · 2023 +205 · 2024 +514 · 2025 -32 · 2026 +610.
Exits: 399 take-profit, 105 time, 93 stop-loss.

## What this says

1. **The edge exists but is thin.** Frictionless, the same rules earn 1.7% a year with a Sharpe of 0.68.
   Realistic fills cut that to 0.4%. Trading less often helps, which is why the defaults hold to
   75% profit and 14 DTE instead of the popular 50% / 21 DTE (which lost money here).
2. **I picked those defaults after seeing these results**, so the default row is in-sample and flattered.
   Expect worse live.
3. **The result depends on how rich options are,** a number this test has to assume. If SPY puts
   have been 9% cheaper relative to VIX than on the calibration day, the strategy lost money; 9% richer
   and it roughly doubled. Calibrate again on a few more days (`backtest.calibrate`) before trusting it.
4. **Bigger size is not free money.** 3x the risk gave 2% a year with a 21% drawdown. Selling puts
   has a long, flat gain and sudden losses (Feb 2018, March 2020, 2022); higher leverage makes the
   losses account-threatening.
5. **"Large profits" is not what this is.** If that is the goal, this backtest says don't expect it
   from SPY put spreads. The honest uses are: a small, uncorrelated-ish income sleeve; a disciplined
   way to learn options with capped risk; or a framework to test other rules.

## Known biases

- **Optimistic:** daily closes only (intraday stops and gaps are worse than shown); no early assignment;
  constant skew (real skew steepens in sell-offs, making stops worse); defaults chosen in-sample.
- **Pessimistic:** fills are booked at the limit even when the simulated market was better; spreads
  widen with VIX by assumption.
- **Missing:** dividends in the SPY price, rates history (constant 3%), holidays (Fridays assumed to be expiries).
