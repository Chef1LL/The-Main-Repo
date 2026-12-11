# BTC gap strategy backtest

Product BTC-USD, ONE_HOUR candles, maker 0.25% / taker 0.50%, slippage 2.0 bps + 0.02 ATR, risk 0.50%/trade.

Chosen (train-tuned) parameters: gap_pct_threshold=0.008, fade_min_atr=3.0, reward_risk=2.5

| Split | Window | Trades | Win rate | Profit factor | Gross PF (pre-fee) | Net return | Max DD | Sharpe | Fees | Buy & hold return | B&H max DD |
|---|---|---|---|---|---|---|---|---|---|---|---|
| train | 2023-01-06 → 2025-05-15 | 65 | 23.1% | 0.35 | 0.72 | -14.46% | -14.46% | -2.65 | $1,060 | 506.96% | -32.35% |
| validation | 2025-05-15 → 2026-02-27 | 18 | 22.2% | 0.35 | 0.85 | -3.81% | -4.17% | -2.24 | $331 | -35.58% | -50.21% |
| out_of_sample | 2026-02-27 → 2026-12-11 | 12 | 33.3% | 0.77 | 1.47 | -0.86% | -2.21% | -0.58 | $191 | -30.32% | -52.67% |

## Edge cases

| Split | signals | risk_blocked | size_zero | missed_limit_entries | partial_fills | entry_cancel_gap_through | stop_gap_through | same_bar_stop_and_target | fade_gap_not_filled | fade_gap_filled | timeouts |
|---|---|---|---|---|---|---|---|---|---|---|---|
| train | 149 | 4 | 0 | 80 | 1 | 0 | 0 | 0 | 9 | 1 | 5 |
| validation | 33 | 0 | 0 | 15 | 0 | 0 | 0 | 0 | 4 | 0 | 2 |
| out_of_sample | 27 | 0 | 0 | 15 | 0 | 0 | 0 | 0 | 3 | 0 | 0 |

## Flags

- data quality: 3 missing-bar holes in history
- LOW SAMPLE: only 18 trades in validation; win rate/PF are not statistically meaningful
- LOW SAMPLE: only 12 trades in out_of_sample; win rate/PF are not statistically meaningful
- PARAMETER FRAGILITY: only 0% of the train grid had PF > 1; the chosen set is likely luck
- FEES EAT THE EDGE in out_of_sample: gross PF 1.47 -> net PF 0.77
- GAP-FILL ASSUMPTION FAILS in train: 9/10 fades never reached the fill level
- train: 80 continuation limit entries never filled (pullback did not come)
- GAP-FILL ASSUMPTION FAILS in validation: 4/4 fades never reached the fill level
- validation: 15 continuation limit entries never filled (pullback did not come)
- GAP-FILL ASSUMPTION FAILS in out_of_sample: 3/3 fades never reached the fill level
- out_of_sample: 15 continuation limit entries never filled (pullback did not come)

## Train grid (top 10 of 18)

| params | trades | PF | net return |
|---|---|---|---|
| {'gap_pct_threshold': 0.008, 'fade_min_atr': 3.0, 'reward_risk': 2.5} | 65 | 0.35 | -14.46% |
| {'gap_pct_threshold': 0.012, 'fade_min_atr': 3.0, 'reward_risk': 2.5} | 65 | 0.35 | -14.46% |
| {'gap_pct_threshold': 0.02, 'fade_min_atr': 3.0, 'reward_risk': 2.5} | 55 | 0.34 | -12.67% |
| {'gap_pct_threshold': 0.008, 'fade_min_atr': 2.0, 'reward_risk': 2.5} | 75 | 0.33 | -16.86% |
| {'gap_pct_threshold': 0.012, 'fade_min_atr': 2.0, 'reward_risk': 2.5} | 75 | 0.33 | -16.86% |
| {'gap_pct_threshold': 0.02, 'fade_min_atr': 2.0, 'reward_risk': 2.5} | 65 | 0.32 | -15.12% |
| {'gap_pct_threshold': 0.008, 'fade_min_atr': 1.5, 'reward_risk': 2.5} | 81 | 0.29 | -19.48% |
| {'gap_pct_threshold': 0.012, 'fade_min_atr': 1.5, 'reward_risk': 2.5} | 81 | 0.29 | -19.48% |
| {'gap_pct_threshold': 0.02, 'fade_min_atr': 1.5, 'reward_risk': 2.5} | 71 | 0.28 | -17.79% |
| {'gap_pct_threshold': 0.008, 'fade_min_atr': 2.0, 'reward_risk': 1.5} | 23 | 0.21 | -6.18% |
