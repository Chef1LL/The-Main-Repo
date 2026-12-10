# coinbase-trader

A once-a-day, long-only crypto trend follower for **Coinbase Advanced Trade**. It holds BTC and ETH
while each trades above its 50-day average, sized to about 40% annualized volatility, and holds cash
otherwise. **Paper mode is the default**; real orders need three separate switches.

Read [BACKTEST.md](BACKTEST.md) before anything else. In short: out of sample (2022-2026) it made
about +10% a year with a -35% worst drawdown, against -6.5% a year and -69% for holding, and its
result depends heavily on the fee rate. It is a way to stay out of crypto crashes, not a way to
multiply money.

## Modes

| mode | market data | orders | needs |
|---|---|---|---|
| `paper` (default) | real Coinbase public candles and prices | simulated locally, fees and slippage charged | network access to `api.coinbase.com`; no key |
| `sandbox` | real public prices | `api-sandbox.coinbase.com`, which returns **static fake** responses | network access to both hosts; no key |
| `live` | real | real orders on your account, **each one only after you approve it** | `[live] enabled = true`, `COINBASE_TRADER_LIVE_CONFIRM="I accept that this can lose real money"`, and an API key in the environment |

`paper` can also run fully offline with `--candles-dir` (files named `BTC-USD.csv` with `date,close`).

## Commands

```bash
pip install -e '.[dev]'                 # cryptography is only needed for keys
python -m coinbase_trader backtest      # reproduce BACKTEST.md, offline
python -m coinbase_trader -c config.toml run       # one daily cycle (run a few minutes after 00:00 UTC)
python -m coinbase_trader -c config.toml status
python -m coinbase_trader -c config.toml kill [--flatten]   # stop buys; --flatten sells the bot's coins next run
python -m coinbase_trader -c config.toml resume
python -m coinbase_trader products --quote CAD      # which pairs exist for a quote currency (public)
python -m coinbase_trader check                     # read-only: key works? balances? real fee tier?
```

## Approval-based live trading

In `live` mode the bot never sends an order on its own. Each daily `run` works out what it would trade
and saves it as a **proposal**: pair, side, size, approximate value, the signal that caused it (close vs
50-day average, vol sizing) and the move it makes (e.g. 0% -> 47% of the sleeve). Nothing reaches
Coinbase until you approve that proposal by its id:

```bash
python -m coinbase_trader -c config.toml run                  # proposes; prints each proposal id
python -m coinbase_trader -c config.toml pending [--json]     # what is waiting, with the reasoning
python -m coinbase_trader -c config.toml approve 20261211-BTC-buy --by Ryan   # sends that one order
python -m coinbase_trader -c config.toml reject  20261211-ETH-buy             # drops it, sends nothing
```

What `approve` does, in order: refuses if the proposal expired (`expires_hours`, default 6 h) or was
replaced by a newer run; refuses if the price moved more than `max_price_move_pct` (2%) since the
proposal; re-checks the kill switch, the daily loss halt, orders per day, the spread, `max_order`,
`[live] max_order`, `capital_cap` and the cash actually available; then sends **one** marketable limit
order at the current price. The order can come out smaller than proposed, never larger. Each proposal
can be used once. Every step (`proposal`, `proposal_approved`, `approval_refused`, `proposal_rejected`,
`order`) is written to `state/journal.jsonl` with who approved it.

Set `[approval] required = true` to rehearse exactly this flow in `paper` mode first.

**Approval channel in this project:** a scheduled daily session runs `run` a few minutes after
00:00 UTC, posts one decision card per proposal in the project thread (Approve / Reject, with the
reasoning and size), and runs `approve` or `reject` for the card you tap. The draft is in
[prompts/scheduled_daily.md](prompts/scheduled_daily.md); it is not created until you say so.

## Risk limits (all in `[risk]`, enforced in `engine.py`)

* `capital_cap`: the bot never treats more than this as its money, whatever the account holds.
* The bot keeps its own book of coins it bought and **never sells coins it did not buy**.
* `max_order` per order (and `[live] max_order`, default 100, in live mode); `max_orders_per_day`.
* `daily_loss_limit_pct`: down 5% since the day's first run, no more buys that UTC day.
* `max_drawdown_pct`: 25% below the equity peak turns the kill switch on and sells the bot's coins.
* Stale data (newest daily candle over 36 h old), wide spreads and disabled products block buys.
* Orders are marketable limits (ask + 0.5% for buys, bid - 0.5% for sells), never unbounded market
  orders. Anything left resting is booked and cancelled at the next run.
* Kill switch: a `KILL` file in the state directory. Sells (risk reduction) are never blocked by limits.

## Setting up Coinbase (when you are ready)

1. **Account**: Coinbase serves Canadian spot customers. Check which pairs you can trade with
   `products --quote CAD` and `--quote USDC`, then set `[strategy] products` to pairs that share one
   quote currency. As of Dec 2026 the public product list has no `BTC-CAD` or `ETH-CAD`: the only CAD
   pair is `USDC-CAD`. A Canadian account converts CAD to USDC and trades `BTC-USDC`/`ETH-USDC`, so set
   `products = ["BTC-USDC", "ETH-USDC"]` and read `capital_cap` and the order limits as USDC. Coinbase's Canadian futures launch (Sept 2026) is limited
   to very large accounts; this bot only trades spot.
2. **A separate portfolio**: in Coinbase, create a portfolio just for the bot, move the money it may use
   into it, and scope the API key to that portfolio. That caps the damage of any bug at that balance.
3. **API key** at the Coinbase Developer Platform (portal.cdp.coinbase.com): signature algorithm
   **ECDSA** (Ed25519 keys don't work for this API), permissions **View** first. Add **Trade** only
   when going live (approved orders need it), and **never Transfer/Withdraw**. Restrict it to your IP if you run it from a fixed host.
4. Put the key in the environment, never in a file in this repo:
   `COINBASE_API_KEY_NAME` (`organizations/.../apiKeys/...`) and `COINBASE_API_PRIVATE_KEY` (the PEM;
   `\n` escapes are fine).
   For live, also set `COINBASE_TRADER_LIVE_CONFIRM` to `I accept that this can lose real money`.
   In a Claude cloud environment these three go in the environment's variables (Project settings,
   Cloud environment, gear icon); a new session picks them up.
5. Run `check`, then a few weeks of `paper` (with `[approval] required = true`), then `live` with a
   small `capital_cap`: `mode = "live"`, `[live] enabled = true`, products `BTC-USDC`/`ETH-USDC`.

## Files

`strategy.py` the rule · `engine.py` one cycle and every risk check · `brokers.py` paper and Coinbase
execution, live gate · `coinbase.py` REST client and ES256 JWT signing · `backtest.py` the backtest ·
`state.py` state, journal (`state/journal.jsonl`) and kill switch · `prompts/scheduled_daily.md` the
draft for a daily scheduled run (not created).
