# spy-trader: an automated SPY put credit spread trader for Questrade

> **Read [BACKTEST.md](BACKTEST.md) before you use this with money.** Over ten years of
> modelled data the strategy roughly broke even after trading costs (+0.4% a year on
> the account, against +12.4% a year for just holding the S&P 500). This is a
> disciplined, risk-limited framework, not a money machine. Not financial advice.

## What it does

Every cycle (default every 5 minutes during market hours) the bot:

1. loads the SPY put chain for 30-45 days out (Questrade REST API, or a chain file from the Questrade connector);
2. marks every open spread and closes it at **75% of max profit**, a **loss of 2x the credit**, or **14 days to expiry**;
3. if the filters and every risk limit allow, sells **one new put credit spread**: short the ~16-delta put, long the put ~$5 lower.

The logic is in pure functions (`strategy.py`, `risk.py`) that the live loop and the backtest share.

## Safety: three execution modes

| mode | what happens | default |
|---|---|---|
| `paper` | simulated fills at the live quotes, conservatively priced; nothing leaves your machine | **yes** |
| `approval` | writes an order ticket per spread to `state/approval_queue/`; you place it through Questrade's push-to-approve flow (app, or a Claude session with the Questrade connector) and record the fill with `confirm` | |
| `live` | sends spread orders through the Questrade REST API | refused unless every gate passes |

`live` requires **all** of: `mode = "live"`, `[live] enabled = true`, an `account_number`, the env var
`SPY_TRADER_LIVE_CONFIRM="I accept that this can lose real money"`, and the kill switch off.
It also caps orders at `[live] max_contracts` (default 1).

**Important Questrade limitation.** Questrade's API docs say order placement is
"available to Questrade partner developers only". A personal API token can read quotes,
chains and balances but cannot place orders, so for most people `live` mode will be
rejected by Questrade itself. The realistic way to trade this is `approval` mode:
the bot decides, you approve each order on your phone. The Questrade connector's order
tool works the same way: every order is a push notification you must approve.

### Hard risk limits (`[risk]` in the config)

- risk per trade: min of 2% of equity and $500, where risk = (width - credit) x 100 x contracts
- total open risk: 6% of equity; at most 3 open spreads, 1 new spread a day, 2 contracts an order
- daily loss limit: $500 (realized + unrealized since the day's first run) blocks new entries for the day
- quote sanity: legs wider than $0.25 or 15% of mid, or quotes older than 120 s, are refused
- time windows: entries 10:00-15:30 ET, exits 09:45-15:55 ET, weekdays only (no holiday calendar: stale quotes block trading on holidays)
- **kill switch**: `spy-trader kill` blocks all entries; `spy-trader kill --flatten` also closes everything on the next cycle; `spy-trader resume` turns it off. It is a file (`state/KILL`), so `touch state/KILL` works too. Three failed cycles in a row trip it automatically.

### Things the bot cannot protect you from

- **Gap risk.** A stop is a decision at the next cycle, not a resting order. If SPY gaps through both strikes overnight you lose the full width minus the credit. Size for that number, not for the stop.
- **Legging risk in approval mode.** Questrade push-to-approve takes single-leg orders, so a spread is two orders. Tickets always buy the long put first when opening and buy back the short put first when closing, so you are never naked short, but the price can move between legs.
- **Assignment.** SPY options are American style. Early assignment on the short put is rare while it has time value, but it happens, mostly near ex-dividend dates or deep in the money. The 14-DTE exit keeps you away from expiry week.
- Account permissions: spreads need a margin account approved for that options level.

## Quick start

```bash
cd spy-trader
python -m pip install -e ".[dev]"      # stdlib only; pytest for tests
python -m pytest -q

# backtest (downloads S&P 500 + VIX from FRED; data/ is git-ignored)
python -m spy_trader fetch-data
python -m spy_trader backtest --trades trades.csv

# one paper cycle on the bundled real chain snapshot
python -m spy_trader run --chain-file tests/fixtures/questrade_connector_chain.json --vix 24.6 --ignore-hours
python -m spy_trader status
```

### Running it for real (paper or approval)

```bash
cp config.example.toml config.toml        # edit equity, limits, mode
# Questrade > App Hub / API centre > personal app > generate a refresh token, then:
python -m spy_trader --config config.toml auth --refresh-token <token>
python -m spy_trader --config config.toml loop --interval 300 --vix <today's VIX>
```

The token is stored at `~/.spy_trader/questrade_token.json` with 0600 permissions, outside the repo.
Questrade refresh tokens are single use; the bot saves the new one after every refresh.
If you'd rather not create an API token, a Claude session with the Questrade connector can
build the chain file: see [prompts/connector_workflow.md](prompts/connector_workflow.md).

In `approval` mode, after you place a ticket's two legs:

```bash
python -m spy_trader --config config.toml confirm <ticket_id> --price 0.49   # net per-share credit/debit
python -m spy_trader --config config.toml cancel <ticket_id>                 # if it didn't fill
```

## Layout

| file | purpose |
|---|---|
| `spy_trader/strategy.py` | entry selection, filters, exit rules (shared by live and backtest) |
| `spy_trader/risk.py` | hard limits, sizing, time windows, quote checks |
| `spy_trader/engine.py` | one cycle: mark, exit, enter; `confirm` / `cancel` for pending orders |
| `spy_trader/brokers/` | `paper`, `approval` (ticket queue), `questrade_live` (gated) |
| `spy_trader/questrade_rest.py` | REST client for quotes/chains/candles; connector chain loader |
| `spy_trader/state.py` | `state/state.json`, append-only `state/journal.jsonl`, kill switch |
| `spy_trader/backtest.py` | daily simulation with a modelled chain calibrated to a real Questrade chain |
| `spy_trader/bs.py` | Black-Scholes helpers (same maths as `vol-desk/greeks.py`) |

## Not verified

- Live order placement: the strategy-order request body follows Questrade's published sample, but the
  leg quantity field name and the strategy enum could not be checked without a partner account.
  The bot calls the order-impact endpoint first and aborts on any error. Live orders stay `pending`
  until you `confirm` the fill; there is no automatic fill reconciliation yet.
- REST market-data field names follow Questrade's docs; the connector path was tested on real data.
