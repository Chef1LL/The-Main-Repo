from btc_gap_bot.backtest import compute_metrics, run_full, simulate, split_bounds
from btc_gap_bot.config import BotConfig
from btc_gap_bot.indicators import add_features


def test_splits_are_chronological_and_disjoint():
    (a, b), (b2, c), (c2, d) = split_bounds(3000)
    assert a < b == b2 < c == c2 < d == 3000


def test_simulation_runs_and_accounts_fees(candles):
    cfg = BotConfig(kill_switch_file="", log_file=None, gap_pct_threshold=0.01)
    df = add_features(candles, cfg.atr_period, cfg.volume_lookback, cfg.trend_ema_period)
    trades, curve, ec = simulate(df, cfg, 120, len(df))
    assert len(curve) == len(df) - 120
    assert trades, "synthetic jumps should trigger some trades"
    for t in trades:
        assert t.fees > 0
        assert abs(t.pnl - (t.gross_pnl - t.fees)) < 1e-6
        assert t.qty <= t.requested_qty + 1e-12
    m = compute_metrics(trades, curve, cfg)
    assert 0 <= m["win_rate"] <= 1 and m["max_drawdown"] <= 0
    # final equity equals starting equity plus summed trade pnl
    assert abs(curve.iloc[-1] - (cfg.starting_equity + sum(t.pnl for t in trades))) < 1e-6


def test_zero_fee_run_is_at_least_as_good(candles):
    base = BotConfig(kill_switch_file="", log_file=None, gap_pct_threshold=0.01)
    free = BotConfig(kill_switch_file="", log_file=None, gap_pct_threshold=0.01, maker_fee=0, taker_fee=0)
    df = add_features(candles, 14, 48, 50)
    _, c1, _ = simulate(df, base, 120, len(df))
    _, c2, _ = simulate(df, free, 120, len(df))
    assert c2.iloc[-1] >= c1.iloc[-1]


def test_full_run_produces_flags(candles):
    cfg = BotConfig(kill_switch_file="", log_file=None)
    out = run_full(candles, cfg, {"gap_pct_threshold": [0.01, 0.02]})
    assert set(out["results"]) == {"train", "validation", "out_of_sample"}
    assert isinstance(out["flags"], list) and out["flags"]
