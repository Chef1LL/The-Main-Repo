import json
import math
import time

import pandas as pd
import pytest

from btc_gap_bot.config import BotConfig
from btc_gap_bot.decision import KEYS, decide, decide_json, validate_decision
from btc_gap_bot.execution import OrderLedger, OrderRecord, PaperBroker, make_client_order_id
from btc_gap_bot.gaps import Gap, detect_at, passes_threshold
from btc_gap_bot.indicators import add_features
from btc_gap_bot.risk import RiskManager
from btc_gap_bot.sizing import net_reward_risk, position_size, risk_per_unit
from btc_gap_bot.strategy import Rejection, Signal, evaluate_gap


def cfg(**kw):
    return BotConfig(kill_switch_file="", log_file=None, **kw)


def mkgap(**kw):
    base = dict(kind="impulse", direction="up", bar_index=10, bar_time="2025-01-01 10:00:00+00:00",
                zone_low=100000.0, zone_high=102000.0, fill_level=100000.0, extreme=102300.0,
                close=102000.0, size_abs=2000.0, size_pct=0.02, size_atr=2.5, vol_ratio=0.8,
                trend_aligned=False, close_location=0.4)
    base.update(kw)
    return Gap(**base)


# ---------- thresholds & detection ---------------------------------------
def test_threshold_modes():
    c = cfg(gap_pct_threshold=0.01, gap_abs_threshold=1000)
    assert passes_threshold(500, 0.012, c)                 # either: pct passes
    assert not passes_threshold(500, 0.005, c)
    assert passes_threshold(500, 0.012, cfg(gap_threshold_mode="pct"))
    assert not passes_threshold(500, 0.012, cfg(gap_threshold_mode="both", gap_pct_threshold=0.01, gap_abs_threshold=1000))


def test_detects_fvg_and_impulse():
    idx = pd.date_range("2025-01-01", periods=60, freq="h", tz="UTC")
    rows = [(100.0, 101.0, 99.0, 100.0, 10.0)] * 57 + [
        (100.0, 101.0, 99.5, 100.5, 10.0),   # i-2: high 101
        (100.5, 106.0, 100.4, 105.5, 50.0),  # impulse
        (105.5, 107.0, 104.0, 106.5, 20.0),  # i: low 104 > 101 -> up FVG
    ]
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close", "volume"], index=idx)
    f = add_features(df, 14, 20, 20)
    c = cfg(gap_pct_threshold=0.02, gap_abs_threshold=1e9)
    kinds = {g.kind for g in detect_at(f, 59, c)}
    assert "fvg" in kinds
    assert any(g.kind == "impulse" for g in detect_at(f, 58, c))
    fvg = [g for g in detect_at(f, 59, c) if g.kind == "fvg"][0]
    assert fvg.zone_low == 101.0 and fvg.zone_high == 104.0 and fvg.direction == "up"


# ---------- strategy ------------------------------------------------------
def test_fade_signal_has_stop_above_and_target_at_fill():
    s = evaluate_gap(mkgap(), atr_value=800, cfg=cfg(maker_fee=0.0, taker_fee=0.0))
    assert isinstance(s, Signal) and s.mode == "fade" and s.side == "short"
    assert s.stop > s.gap.extreme and s.take_profit == 100000.0 and s.entry_type == "market"


def test_continuation_signal_uses_limit_pullback():
    g = mkgap(trend_aligned=True, vol_ratio=2.5, close_location=0.9, size_atr=1.5)
    s = evaluate_gap(g, atr_value=1300, cfg=cfg(maker_fee=0.0, taker_fee=0.0))
    assert isinstance(s, Signal) and s.mode == "continuation" and s.side == "long"
    assert s.entry_type == "limit" and s.entry_price == 101000.0 and s.stop < g.zone_low


def test_fees_can_reject_a_signal():
    s = evaluate_gap(mkgap(), atr_value=800, cfg=cfg(maker_fee=0.006, taker_fee=0.012))
    assert isinstance(s, Rejection) and "after fees" in s.reason


# ---------- sizing ----------------------------------------------------------
def test_position_size_risks_exactly_risk_pct():
    c = cfg(risk_per_trade=0.01, max_position_pct=10, maker_fee=0.0025, taker_fee=0.005)
    q = position_size(10000, 100000, 99000, c, entry_is_maker=True)
    loss = q * risk_per_unit(100000, 99000, 0.0025, 0.005)
    assert loss == pytest.approx(100, rel=1e-3)


def test_position_size_caps_and_minimum():
    c = cfg(risk_per_trade=0.05, max_position_pct=0.1)
    assert position_size(10000, 100000, 99990, c, True) * 100000 <= 1000 + 1e-6
    assert position_size(1, 100000, 99000, c, True) == 0.0


def test_net_rr_decreases_with_fees():
    lo = net_reward_risk(100, 98, 104, cfg(maker_fee=0, taker_fee=0), True)
    hi = net_reward_risk(100, 98, 104, cfg(maker_fee=0.0025, taker_fee=0.005), True)
    assert lo == pytest.approx(2.0) and hi < lo


# ---------- risk layer ------------------------------------------------------
def test_daily_loss_limit_and_day_roll():
    r = RiskManager(cfg(max_daily_loss_pct=0.02), quiet=True)
    t = pd.Timestamp("2025-03-01 10:00", tz="UTC").timestamp()
    assert r.blocking_reasons(t, 10000, 0) == []
    r.record_trade_close(-250, t)
    assert any("daily loss" in x for x in r.blocking_reasons(t + 60, 9750, 0))
    assert not any("daily loss" in x for x in r.blocking_reasons(t + 86400, 9750, 0))


def test_cooldown_after_consecutive_losses():
    r = RiskManager(cfg(max_consecutive_losses=2, cooldown_minutes=60, max_daily_loss_pct=0.5), quiet=True)
    t = 1_700_000_000
    r.roll_day(t, 10000)
    r.record_trade_close(-1, t)
    r.record_trade_close(-1, t)
    assert any("cooldown" in x for x in r.blocking_reasons(t + 10, 10000, 0))
    assert not any("cooldown" in x for x in r.blocking_reasons(t + 3601, 10000, 0))


def test_api_error_kill_switch_latches(tmp_path):
    path = str(tmp_path / "risk.json")
    r = RiskManager(cfg(max_api_errors=3, api_error_window_seconds=60), path, quiet=True)
    for k in range(3):
        r.record_api_error(1000 + k)
    assert any("kill switch" in x for x in r.blocking_reasons(2000, 10000, 0))
    r2 = RiskManager(cfg(), path, quiet=True)          # survives restart
    assert r2.state.killed
    r2.reset_kill()
    assert not r2.state.killed


def test_stale_data_blocks():
    r = RiskManager(cfg(stale_data_seconds=30), quiet=True)
    reasons = r.blocking_reasons(1000, 10000, 0, ticker_time=900, candle_staleness_bars=3)
    assert any("stale ticker" in x for x in reasons) and any("stale candles" in x for x in reasons)


def test_manual_kill_file(tmp_path):
    kf = tmp_path / "KILL"
    kf.write_text("")
    r = RiskManager(BotConfig(kill_switch_file=str(kf)), quiet=True)
    assert any("kill file" in x for x in r.blocking_reasons(1000, 10000, 0))


# ---------- execution / idempotency --------------------------------------
def test_client_order_id_deterministic():
    a = make_client_order_id("BTC-USD", "t1", "BUY", "entry")
    assert a == make_client_order_id("BTC-USD", "t1", "BUY", "entry")
    assert a != make_client_order_id("BTC-USD", "t2", "BUY", "entry")


def test_duplicate_submit_is_ignored(tmp_path):
    c = cfg()
    ledger = OrderLedger(str(tmp_path / "orders.jsonl"))
    b = PaperBroker(c, ledger)
    rec = OrderRecord("abc", "BTC-USD", "BUY", "entry", "limit", 0.01, limit_price=90000)
    b.submit(rec)
    b.submit(OrderRecord("abc", "BTC-USD", "BUY", "entry", "limit", 0.5, limit_price=1))
    assert len(ledger.orders) == 1 and ledger.get("abc").base_size == 0.01
    # ledger reloads from disk with the same state
    assert OrderLedger(str(tmp_path / "orders.jsonl")).get("abc").status == "OPEN"


def test_paper_limit_fill_and_fees(tmp_path):
    c = cfg(maker_fee=0.001)
    b = PaperBroker(c, OrderLedger(str(tmp_path / "o.jsonl")), cash=10000)
    b.submit(OrderRecord("x", "BTC-USD", "BUY", "entry", "limit", 0.01, limit_price=90000))
    b.mark(90500)
    assert b.ledger.get("x").status == "OPEN"
    b.mark(89900)
    assert b.ledger.get("x").status == "FILLED"
    assert b.cash == pytest.approx(10000 - 900 - 0.9)


def test_live_broker_refuses_without_opt_in(tmp_path, monkeypatch):
    from btc_gap_bot.execution import CoinbaseBroker
    monkeypatch.delenv("GAPBOT_I_UNDERSTAND_LIVE_RISK", raising=False)
    with pytest.raises(PermissionError):
        CoinbaseBroker(cfg(), OrderLedger(str(tmp_path / "o.jsonl")), client=object())
    with pytest.raises(PermissionError):
        CoinbaseBroker(cfg(live_trading=True), OrderLedger(str(tmp_path / "o.jsonl")), client=object())


# ---------- decision function ---------------------------------------------
NOW = 1_765_450_000.0


def snap(**kw):
    s = {"timestamp": NOW, "price": 102000.0, "quote_time": NOW - 2, "candle_staleness_bars": 0.2,
         "volatility": {"atr": 800.0}, "gaps": [mkgap().to_dict()], "open_positions": [],
         "risk": {"blocking_reasons": []}}
    s.update(kw)
    return s


def zero_fee():
    return cfg(maker_fee=0.0, taker_fee=0.0)


def test_decision_open_short_is_strict_json():
    out = json.loads(decide_json(snap(), zero_fee(), NOW))
    assert list(out) == list(KEYS)
    assert out["action"] == "open_short"
    assert out["invalidation_price"] > out["entry_zone"][1] > out["entry_zone"][0] > out["take_profit"]
    assert 0 < out["confidence"] <= 1


@pytest.mark.parametrize("mut,word", [
    ({"price": None}, "price"),
    ({"quote_time": NOW - 3600}, "stale"),
    ({"volatility": {}}, "ATR"),
    ({"risk": {"blocking_reasons": ["daily loss limit hit"]}}, "risk"),
    ({"risk": None}, "risk"),
    ({"gaps": None}, "gap"),
    ({"gaps": []}, "no qualifying gap"),
    ({"gaps": [{"bogus": 1}]}, "malformed"),
    ({"open_positions": None}, "open_positions"),
    ({"candle_staleness_bars": 5}, "stale candles"),
])
def test_decision_defaults_to_hold(mut, word):
    out = decide(snap(**mut), zero_fee(), NOW)
    assert out["action"] == "hold" and word.lower() in out["rationale"].lower()
    validate_decision(out)


def test_decision_hold_on_bad_json():
    assert decide("{not json", zero_fee(), NOW)["action"] == "hold"


def test_decision_closes_invalidated_position():
    pos = {"side": "long", "entry": 103000, "qty": 0.01, "stop": 102500, "take_profit": 105000}
    out = decide(snap(open_positions=[pos]), zero_fee(), NOW)
    assert out["action"] == "close"


def test_decision_close_allowed_even_when_risk_blocked():
    pos = {"side": "short", "entry": 101000, "qty": 0.01, "stop": 101500, "take_profit": 100000}
    out = decide(snap(open_positions=[pos], risk={"blocking_reasons": ["kill"]}), zero_fee(), NOW)
    assert out["action"] == "close"


def test_coinbase_broker_with_mock_client(tmp_path, monkeypatch):
    from btc_gap_bot.execution import CoinbaseBroker, LIVE_CONFIRM_ENV, LIVE_CONFIRM_VALUE

    class Resp(dict):
        def to_dict(self):
            return dict(self)

    calls = []

    class Client:
        def limit_order_gtc_buy(self, **kw):
            calls.append(("limit_buy", kw))
            return Resp(success=True, success_response={"order_id": "ex-1"})

        def trigger_bracket_order_gtc_sell(self, **kw):
            calls.append(("bracket_sell", kw))
            raise TimeoutError("network")

    monkeypatch.setenv(LIVE_CONFIRM_ENV, LIVE_CONFIRM_VALUE)
    b = CoinbaseBroker(cfg(live_trading=True), OrderLedger(str(tmp_path / "o.jsonl")), client=Client())
    r = b.submit(OrderRecord("c1", "BTC-USD", "BUY", "entry", "limit", 0.0123456789, limit_price=90000.123))
    assert r.status == "OPEN" and r.exchange_order_id == "ex-1"
    assert calls[0][1]["post_only"] is True and calls[0][1]["base_size"] == "0.01234567"
    assert calls[0][1]["limit_price"] == "90000.12"
    r2 = b.submit(OrderRecord("c2", "BTC-USD", "SELL", "bracket", "bracket", 0.01, limit_price=95000, stop_price=88000))
    assert r2.status == "UNKNOWN"                       # timeout -> never blindly resubmitted
    b.submit(OrderRecord("c2", "BTC-USD", "SELL", "bracket", "bracket", 0.01, limit_price=95000, stop_price=88000))
    assert len(calls) == 2


def test_csv_round_trip_keeps_timestamps(tmp_path):
    import pandas as pd
    from btc_gap_bot.data import save_csv, load_csv, validate_candles

    idx = pd.date_range("2024-01-01", periods=5, freq="h", tz="UTC").as_unit("us")
    df = pd.DataFrame({"open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "volume": 10.0}, index=idx)
    path = tmp_path / "c.csv"
    save_csv(df, str(path))
    back = load_csv(str(path))
    assert len(back) == 5
    assert back.index[0] == pd.Timestamp("2024-01-01", tz="UTC")
    assert validate_candles(back, 3600) == []
