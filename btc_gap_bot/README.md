# BTC price-gap trading bot (Coinbase Advanced Trade)

Detects Bitcoin price gaps, decides between a **fade** (bet the gap fills) and a
**continuation** (bet it extends), sizes by account risk with Coinbase maker/taker
fees included, and runs everything through a risk and execution-safety layer.
**Paper trading is the default.** Real orders need three separate opt-ins.

> **Real-data result (2026-12-11):** on Coinbase BTC-USD hourly candles from Jan 2023 to
> Dec 2026 the strategy loses money in every window, before and after fees. See
> `reports/backtest.md` (train-tuned) and `reports/backtest_defaults.md` (defaults).
> Read "Honest expectations" before putting money behind it.

## Layout

| Module | What it does |
|---|---|
| `config.py` | Every parameter, with defaults. Override with `GAPBOT_<NAME>` env vars or `--config file.json`. |
| `data.py` | Public Coinbase candles/ticker (no key), CSV cache, stale/missing-bar checks. |
| `gaps.py` | Gap detectors: `open_gap`, `impulse`, `fvg` (3-bar fair-value gap), `cross_exchange`. |
| `strategy.py` | Fade vs continuation rules, entry, invalidation, take-profit, fee-adjusted R:R filter. |
| `sizing.py` | Position size from risk-per-trade, fee-inclusive; exchange min size and increments. |
| `risk.py` | Daily loss limit, loss-streak cooldown, stale-data and API-error kill switches, manual `KILL` file. |
| `execution.py` | Idempotent order ledger, `PaperBroker`, `CoinbaseBroker` (official SDK), exchange-side bracket stops. |
| `decision.py` | `decide(snapshot)` -> strict JSON `{action, confidence, entry_zone, invalidation_price, take_profit, rationale}`. |
| `backtest.py` | Train/validation/out-of-sample harness with fees, slippage, partial fills, benchmark, flags. |
| `bot.py` | The live/paper loop. |
| `events.py` | Structured JSON-lines logging (`logs/gapbot.jsonl`). |

## The placeholders from the brief, and what I picked

| Placeholder | Config field | Default | Why |
|---|---|---|---|
| [X]% | `gap_pct_threshold` | 1.2 % | ~2 hourly ATRs in normal BTC conditions; smaller gaps are noise after fees. |
| $[Y] | `gap_abs_threshold` | $800 | Same scale at ~$65-90k BTC. |
| X and/or Y | `gap_threshold_mode` | `either` | `pct`, `abs`, `either` or `both`. |
| timeframe | `granularity` | `ONE_HOUR` | Any Coinbase granularity from 1m to 1d. |
| markets | `product_id`, `cross_exchange_enabled` | `BTC-USD` spot; cross-exchange off | Cross-venue spreads need a second feed (`reference_price_fn`) and have no history to backtest. |

BTC trades 24/7, so "open gaps" between sessions almost never happen on Coinbase spot.
The useful gaps are **impulse** bars (one bar that moves more than X%/$Y close to close,
leaving an untraded air pocket) and **fair-value gaps** (bar i's low above bar i-2's high).

## Strategy rules (up gap; down gaps are mirrored)

**Continuation** when the trend agrees (EMA-50 rising, close above it), volume is
at least 1.5x average, the bar closed in its top 30 %, and the gap is at most 3 ATR.
* Entry: post-only limit at the middle of the gap zone (maker fee).
* Invalidation: bottom of the gap zone minus 0.25 ATR.
* Target: 1.5 R.

**Fade** when the gap is at least 2 ATR and it is counter-trend, on weak volume, or
closed in the bottom half of its range.
* Entry: market at the next open (taker fee).
* Invalidation: the bar's high plus 0.25 ATR.
* Target: the pre-gap price (a full gap fill).

Any signal whose reward:risk **after round-trip fees** is under 1.2 is rejected and logged.

## Sizing and fees

`qty = equity * risk_per_trade / (|entry - stop| + entry*entry_fee + stop*exit_fee)`,
capped at `max_position_pct` of equity and rounded to Coinbase's increments.
Default fees are your current Coinbase **Intro tier: 0.25 % maker / 0.50 % taker**
(read from your account on 2026-12-11). A fade round trip at taker costs about 1 %,
which is why most small gaps get rejected. Update `maker_fee`/`taker_fee` if your tier changes.

## Risk and execution safety layer

* **Daily loss limit**: realised loss of 2 % of the day's starting equity halts new
  entries until 00:00 UTC.
* **Cooldown**: 3 losers in a row pause entries for 4 hours.
* **Stale data kill switch**: ticker older than 90 s or candles more than 1.5 bars
  behind -> hold.
* **API-error kill switch**: 5 errors in 5 minutes latches a halt that survives
  restarts. Clear it with `python -m btc_gap_bot.bot --reset-kill-switch`.
* **Manual kill**: create a file named `KILL` in the working directory.
* **Idempotency**: `client_order_id` is a hash of (product, signal bar, side, purpose).
  The ledger (`state/orders.jsonl`) is checked before submitting, and Coinbase also
  rejects a duplicate id, so restarts and retries can't double-order. A submit that
  times out is marked `UNKNOWN` and blocks new entries until you check it.
* **Exchange-side stops**: once an entry fills, a GTC trigger-bracket order (target
  limit + stop trigger) is placed on Coinbase, so the stop exists even if the bot dies.
* **Structured logs**: every `signal_candidate`, `signal`, `rejection` (with stage and
  reason), `decision`, `order_state`, `api_error`, `kill_switch` is one JSON line.
* Exits are still allowed when entries are blocked.

## Decision function

```python
from btc_gap_bot.decision import decide_json
print(decide_json(snapshot))   # see decision.py docstring for the snapshot schema
# {"action":"open_short","confidence":0.6,"entry_zone":[101900.0,102200.0],
#  "invalidation_price":102500.0,"take_profit":100000.0,"rationale":"fade impulse up-gap ..."}
```
Missing price, timestamp, ATR, gaps, positions or risk state; stale data; malformed
input; or any blocking risk rule -> `hold`. Output is validated before it is returned.

## Install

```bash
cd btc_gap_bot
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m pytest -q
```

## Run the backtest (no API key needed)

```bash
python -m btc_gap_bot.backtest --fetch --start 2023-01-01 --save-csv data/btc_usd_1h.csv \
    --report reports/backtest.md --json reports/backtest.json
# re-run later without downloading:
python -m btc_gap_bot.backtest --csv data/btc_usd_1h.csv
```
The report shows trades, win rate, profit factor (net and pre-fee), net return, max
drawdown, Sharpe and fees for train / validation / out-of-sample, buy-and-hold for the
same windows, an edge-case table and flags for overfitting, fragile parameters, fees
eating the edge, failed gap fills, stops gapping through, same-bar stop/target
ambiguity, missed limit entries and data holes.

## Paper trade

```bash
python -m btc_gap_bot.bot --once    # one cycle, prints the decision JSON
python -m btc_gap_bot.bot           # loop every 30 s; Ctrl-C to stop
```

## Connect your Coinbase account (only when you're ready for live)

1. Go to https://portal.cdp.coinbase.com/ -> API Keys -> **Create API key** (Secret API key).
   Give it **View** and **Trade** permissions only. Do **not** enable Transfer.
   Restrict it to your IP if you can, and pick the portfolio the bot may use.
2. Download the key. It has a name like `organizations/.../apiKeys/...` and an EC private key.
3. Put them in your shell or a `.env` file that is **never committed** (it's in `.gitignore`):
   ```bash
   export COINBASE_API_KEY="organizations/xxx/apiKeys/yyy"
   export COINBASE_API_SECRET="-----BEGIN EC PRIVATE KEY-----\n...\n-----END EC PRIVATE KEY-----\n"
   ```
4. Live trading needs all three opt-ins:
   ```bash
   export GAPBOT_LIVE_TRADING=true
   export GAPBOT_I_UNDERSTAND_LIVE_RISK=yes-trade-real-money
   python -m btc_gap_bot.bot --live
   ```
   Without any one of them the bot refuses or stays in paper mode.

Coinbase spot cannot short. In live mode `open_short` signals are logged as rejections
(`allow_short_live` stays False); shorts are only simulated in paper and backtests.

## Honest expectations

* At Intro-tier fees a fade costs ~1 % round trip, more than many BTC gaps are worth.
* The defaults are reasonable starting points, not fitted results. Trust only the
  out-of-sample row of a backtest, and only if it has 30+ trades.
* Bar-based backtests can't see the order of the high and low inside a bar; the
  harness assumes the stop came first, which is conservative but still approximate.
* Run paper mode for weeks and compare paper fills with the backtest before going live.
