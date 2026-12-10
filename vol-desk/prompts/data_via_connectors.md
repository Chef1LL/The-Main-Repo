# Getting chain data

The screen needs, for each name and each evening, a chain JSON with open
interest and either IV or bid/ask, so IV can be backed out. There are three ways to get it.

## 1. Yahoo Finance (free, fastest to set up)

```bash
pip install yfinance
python -m vol_desk fetch --tickers NVDA,AMD,PLTR,APP --out data
```

This writes `data/chains/<today>/<SYM>.json` and `data/bars/<SYM>.csv`. Open
interest updates once a day, so run it after the close.

## 2. Questrade connector, via Claude (read-only)

Ask Claude:

> For each of NVDA, AMD and APP: get a quote, then call `get_option_chain` with
> `strikeRange` of spot ±15%, expiries from tomorrow to +60 days, and
> `includeQuotes: true`, paging with `nextOffset` until `hasMore` is false.
> Save the raw pages to `data/questrade/<date>/<SYM>.json` as a list, then
> convert them with `vol_desk.io.from_questrade(pages, SYM, date, spot)` and
> `save_chain(...)` into `data/chains/<date>/<SYM>.json`. Read-only: do not
> create any order instruction, option instruction or flow.

Things to know, from testing on 2026-12-10:
- Each enriched page holds at most 50 contracts. A liquid name with ±12% strikes
  and 5 weeks of expiries is about 600 contracts, or **about 13 calls per name**.
  That suits a 5 to 20 name watchlist, not the post's 700-name universe.
- Outside market hours `greeks` comes back `null`. `from_questrade` backs IV out
  of the mid price automatically.

## 3. IBKR connector

`get_option_parameters` → `get_option_data` (structure only) → `get_price_snapshot`
for prices, OI and IV. This is workable, but it takes even more calls per name than Questrade.

## 4. Paid GEX feeds (what the post used)

GammaEdge and Tanuki Trades publish ready-made levels, including the real
pTrans/nTrans, across the whole universe. If you subscribe, you can skip
`gex.py`: build `GexLevels` objects from their export and call
`screen.evaluate()` directly.
