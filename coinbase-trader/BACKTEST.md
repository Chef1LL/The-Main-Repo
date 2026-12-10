# Backtest: daily trend following on Coinbase BTC and ETH

Run it yourself: `python -m coinbase_trader backtest` (about 3 seconds, no network).

## Data

Daily Coinbase closing prices from FRED, series `CBBTCUSD` (from 2016-01-01) and `CBETHUSD`
(from 2016-05-18), through 2026-12-09, saved in `data/`. These are Coinbase's own USD prices, so they
match what the bot would trade. Pulled on 2026-12-10.

## Rule

Each coin gets half the capital. Once a day, after the 00:00 UTC daily close:

* if the close is **above its 50-day average**, hold `min(100%, 40% / realized 30-day volatility)` of the
  sleeve in the coin, the rest in cash;
* otherwise hold none of it;
* trade only when the holding is more than 10 points away from that target (or when the target is zero).

Costs: every trade pays a **0.60% taker fee plus 0.10% slippage**. No leverage, no shorting.

## How the setting was chosen

The parameters (SMA 50, 40% vol target) were picked by looking **only at 2016-2021**, where SMA 50 with
vol targeting had the best risk-adjusted result for BTC and a good one for ETH. Everything from
2022-01-01 on is out-of-sample: the rule was not tuned on it. The out-of-sample table is the one to
believe; the in-sample one is flattered by selection and by crypto's 2017 and 2020-21 bull runs.

## Results

### in-sample 2016-2021

| strategy | CAGR | max drawdown | Sharpe | vol | end / start | avg in coins | turnover/yr |
|---|---|---|---|---|---|---|---|
| buy and hold, 50/50 | +155.9% | -90% | 1.52 | 88% | 196.69x | 100% | 0.2x |
| trend: SMA50, 40% vol target | +83.0% | -29% | 2.09 | 31% | 29.87x | 34% | 10.5x |
| BTC-USD only, buy and hold | +118.9% | -84% | 1.41 | 77% | 110.37x | 100% | 0.2x |
| BTC-USD only, trend | +84.4% | -36% | 1.92 | 35% | 39.41x | 41% | 10.9x |
| ETH-USD only, buy and hold | +173.8% | -94% | 1.47 | 109% | 287.84x | 100% | 0.2x |
| ETH-USD only, trend | +70.7% | -37% | 1.65 | 37% | 20.19x | 26% | 11.1x |

### out-of-sample 2022-now

| strategy | CAGR | max drawdown | Sharpe | vol | end / start | avg in coins | turnover/yr |
|---|---|---|---|---|---|---|---|
| buy and hold, 50/50 | -6.5% | -69% | 0.16 | 56% | 0.72x | 101% | 0.2x |
| trend: SMA50, 40% vol target | +10.2% | -35% | 0.50 | 27% | 1.62x | 39% | 16.0x |
| BTC-USD only, buy and hold | +0.8% | -67% | 0.28 | 52% | 1.04x | 101% | 0.2x |
| BTC-USD only, trend | +8.1% | -47% | 0.41 | 29% | 1.47x | 44% | 19.0x |
| ETH-USD only, buy and hold | -17.2% | -74% | 0.07 | 69% | 0.39x | 101% | 0.2x |
| ETH-USD only, trend | +12.2% | -38% | 0.53 | 30% | 1.76x | 33% | 13.2x |

### full history

| strategy | CAGR | max drawdown | Sharpe | vol | end / start | avg in coins | turnover/yr |
|---|---|---|---|---|---|---|---|
| buy and hold, 50/50 | +56.3% | -90% | 0.97 | 76% | 112.03x | 100% | 0.1x |
| trend: SMA50, 40% vol target | +44.0% | -48% | 1.39 | 29% | 46.88x | 37% | 13.5x |
| BTC-USD only, buy and hold | +54.3% | -84% | 0.99 | 67% | 114.89x | 100% | 0.1x |
| BTC-USD only, trend | +44.9% | -53% | 1.31 | 32% | 57.92x | 42% | 14.6x |
| ETH-USD only, buy and hold | +56.6% | -94% | 0.95 | 92% | 114.19x | 100% | 0.1x |
| ETH-USD only, trend | +40.3% | -44% | 1.17 | 34% | 35.63x | 29% | 12.1x |

### fee stress (out-of-sample)

| strategy | CAGR | max drawdown | Sharpe | vol | end / start | avg in coins | turnover/yr |
|---|---|---|---|---|---|---|---|
| trend, fee 0.25% + slippage 0.10% | +16.3% | -32% | 0.70 | 27% | 2.11x | 39% | 16.1x |
| trend, fee 0.60% + slippage 0.10% | +10.2% | -35% | 0.50 | 27% | 1.62x | 39% | 16.0x |
| trend, fee 1.20% + slippage 0.10% | +0.3% | -40% | 0.15 | 27% | 1.02x | 39% | 15.9x |

### neighbouring parameters (out-of-sample), to show the result is not one lucky setting

| strategy | CAGR | max drawdown | Sharpe | vol | end / start | avg in coins | turnover/yr |
|---|---|---|---|---|---|---|---|
| SMA30, 30% vol target | -0.6% | -32% | 0.08 | 22% | 0.97x | 29% | 19.8x |
| SMA30, 40% vol target | -2.2% | -39% | 0.05 | 27% | 0.90x | 37% | 24.2x |
| SMA30, 60% vol target | -5.8% | -48% | -0.02 | 33% | 0.75x | 44% | 28.4x |
| SMA50, 30% vol target | +8.6% | -28% | 0.49 | 22% | 1.50x | 31% | 13.4x |
| SMA50, 40% vol target | +10.2% | -35% | 0.50 | 27% | 1.62x | 39% | 16.0x |
| SMA50, 60% vol target | +9.1% | -45% | 0.43 | 33% | 1.54x | 47% | 18.2x |
| SMA100, 30% vol target | +1.9% | -31% | 0.19 | 21% | 1.10x | 32% | 11.7x |
| SMA100, 40% vol target | +2.3% | -37% | 0.22 | 26% | 1.12x | 40% | 13.9x |
| SMA100, 60% vol target | +2.5% | -43% | 0.24 | 31% | 1.13x | 48% | 14.7x |
| SMA200, 30% vol target | +9.6% | -24% | 0.54 | 21% | 1.57x | 32% | 5.3x |
| SMA200, 40% vol target | +13.3% | -28% | 0.60 | 27% | 1.86x | 40% | 6.1x |
| SMA200, 60% vol target | +14.9% | -32% | 0.59 | 32% | 1.98x | 48% | 6.5x |


## What this says, honestly

* **This is a drawdown-control strategy, not a get-rich one.** Out of sample it made about +10% a year
  while buy-and-hold lost about 6.5% a year, and its worst fall was -35% against -69%. It spends about
  60% of the time in cash, so in a strong bull market it will lag holding.
* **Fees decide it.** It trades about 16 times its capital a year. At 0.25% taker it made +16%/yr; at
  1.20% it made nothing. I could not confirm Coinbase's current tier table from here, so the 0.60% default
  is an assumption: run `coinbase-trader check` to see your real rate before trusting these numbers.
* **The edge is fragile across settings.** Out of sample, SMA 50 and SMA 200 worked; SMA 30 lost money
  and SMA 100 barely beat cash. The 50-day choice was made in-sample and held up, but the neighbours show
  how much luck is in any single trend rule.
* **Not modelled:** the CAD/USD exchange rate if you fund in CAD, Canadian tax (each sell is a
  disposition), exchange outages, gaps between the 00:00 UTC close and the fill, and interest on idle cash.
* Today (2026-12-10) both coins close below their 50-day averages (BTC 49,704 vs 67,138; ETH 1,495 vs
  1,932), so the bot would hold cash.

Past results do not predict future ones, and a backtest is not a promise.
