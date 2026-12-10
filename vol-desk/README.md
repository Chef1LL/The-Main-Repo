# Vol Desk: a GEX / dealer-positioning options screen

This rebuilds the system described in a popular r/optionstrading post as working,
tested Python, with the gaps the post left filled in.
**[ANALYSIS.md](ANALYSIS.md)** covers how the original works, which parts are
credible, which are hype, and what commenters criticized.

> **Research only. This is not financial advice and it never places orders.**
> GEX levels are model outputs that rest on an assumed dealer position. The
> post's "100% win rate" came from roughly two weeks of trades in a rising market.
> Options can lose their entire premium. Paper-trade and use the journal before
> you risk money.

## What it does

```
evening:  chains ─► GEX levels ─► 11-rule grade ─► 5 entry filters ─► regime gates ─► report + journal
                    (gex.py)      (screen.py)      (screen.py)        (regime.py)     (pipeline.py)
                                                                       └► candidate calls, re-priced at T1 and at the stop (contracts.py)
next day: Claude review (prompts/claude_review.md) ─► you decide ─► trigger: first 5-min close above pTrans
holding:  exits.py applies Stop 1-4 and the T1/T2 lock
later:    `score` forward-tests every journaled pick against what price actually did
```

## Quick start

```bash
cd vol-desk
python -m pip install -e ".[dev]"      # or: just run with python -m from this folder
python -m vol_desk demo                # end-to-end on synthetic data
python -m pytest -q
```

## Daily use

```bash
# 1. data (after the close). Other sources: prompts/data_via_connectors.md
python -m vol_desk fetch --tickers NVDA,AMD,PLTR,APP,RCAT --out data

# 2. scan. db_change needs at least two evenings of history in data/history
python -m vol_desk scan --chains data/chains --bars data/bars --asof 2026-12-10 \
    --store data/history --regime examples/regime.json --out reports

# 3. paste reports/scan-<date>.md into Claude with prompts/claude_review.md

# 4. manage what you hold
python -m vol_desk exits --positions examples/positions.json --bars data/bars

# 5. after a few weeks: did the picks actually work?
python -m vol_desk score --journal reports/journal.csv --bars data/bars
```

`examples/regime.json` holds the inputs the code can't compute from single-name
chains: the SPY/QQQ session move, the VIX dealer delta balance and the HYG
overlay. If you leave out bull/bear counts, they are computed from your scanned
universe. With a small watchlist that ratio means little, so supply it from a
broad scan if you have one.

## Reconstructed vs. faithful

The post does not publish its 11 grading rules or the vendor formulas for
pTrans/nTrans. Those are reconstructed and labeled in the code. The thresholds
for every other filter, the regime gates and the stops follow the post. The
table at the end of [ANALYSIS.md](ANALYSIS.md#6-post-vs-this-repo) has the full mapping.
All thresholds are in `ScreenConfig` and `ExitConfig`.

## Layout

| File | Purpose |
|---|---|
| `vol_desk/gex.py` | GEX profile, zero-gamma, pTrans/nTrans, +GEX, COTMP/COTMC, delta balance |
| `vol_desk/screen.py` | 11-rule grade, 5 filters, CONFIRMED/PENDING/BLOCKED, B-continuation track |
| `vol_desk/regime.py` | basket, bull:bear and VIX gates |
| `vol_desk/exits.py` | the four stops and the T1/T2 lock |
| `vol_desk/contracts.py` | call candidates with option-level R/R |
| `vol_desk/price_tools.py` | Minervini trend template, spike-crash detector |
| `vol_desk/pipeline.py` | evening scan, markdown report, append-only journal |
| `vol_desk/forward_test.py` | scores journaled picks against later bars |
| `vol_desk/io.py` | chain/bar loaders, Questrade adapter, IV back-out |
| `vol_desk/fetch_yf.py` | optional Yahoo downloader |
| `prompts/` | Claude review prompt and data-sourcing instructions |
