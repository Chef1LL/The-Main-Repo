# BTC gap strategy backtest

Product BTC-USD, ONE_HOUR candles, maker 0.25% / taker 0.50%, slippage 2.0 bps + 0.02 ATR, risk 0.50%/trade.

Chosen (train-tuned) parameters: gap_pct_threshold=0.012, fade_min_atr=2.0, reward_risk=1.5

| Split | Window | Trades | Win rate | Profit factor | Gross PF (pre-fee) | Net return | Max DD | Sharpe | Fees | Buy & hold return | B&H max DD |
|---|---|---|---|---|---|---|---|---|---|---|---|
| train | 2023-01-06 → 2025-05-15 | 23 | 17.4% | 0.21 | 0.72 | -6.18% | -7.10% | -1.57 | $522 | 506.96% | -32.35% |
| validation | 2025-05-15 → 2026-02-27 | 5 | 20.0% | 0.03 | 0.65 | -1.39% | -1.39% | -1.95 | $124 | -35.58% | -50.21% |
| out_of_sample | 2026-02-27 → 2026-12-11 | 7 | 0.0% | 0.00 | 0.00 | -2.93% | -2.93% | -3.27 | $167 | -30.32% | -52.67% |

## Edge cases

| Split | signals | risk_blocked | size_zero | missed_limit_entries | partial_fills | entry_cancel_gap_through | stop_gap_through | same_bar_stop_and_target | fade_gap_not_filled | fade_gap_filled | timeouts |
|---|---|---|---|---|---|---|---|---|---|---|---|
| train | 23 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 2 | 3 |
| validation | 5 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 5 | 0 | 1 |
| out_of_sample | 7 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 7 | 0 | 0 |

## Flags

- data quality: 3 missing-bar holes in history
- LOW SAMPLE: only 23 trades in train; win rate/PF are not statistically meaningful
- LOW SAMPLE: only 5 trades in validation; win rate/PF are not statistically meaningful
- LOW SAMPLE: only 7 trades in out_of_sample; win rate/PF are not statistically meaningful
- DEGRADATION: out-of-sample PF 0.00 is <60% of train PF 0.21
- GAP-FILL ASSUMPTION FAILS in train: 21/23 fades never reached the fill level
- GAP-FILL ASSUMPTION FAILS in validation: 5/5 fades never reached the fill level
- GAP-FILL ASSUMPTION FAILS in out_of_sample: 7/7 fades never reached the fill level
