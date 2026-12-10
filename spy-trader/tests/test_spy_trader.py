import json
import os
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from spy_trader import bs, engine, strategy
from spy_trader.backtest import ModelParams, calibrate, model_chain, run_backtest
from spy_trader.brokers import LiveNotArmed, live_gate_problems, make_broker
from spy_trader.brokers.approval import ApprovalQueueBroker
from spy_trader.brokers.paper import PaperBroker
from spy_trader.config import LIVE_CONFIRM_ENV, LIVE_CONFIRM_VALUE, TraderConfig, load_config
from spy_trader.models import Chain, MarketContext, OptionQuote, Position
from spy_trader.questrade_rest import _strike_from_symbol, load_chain_file
from spy_trader.risk import ET, check_entry, in_window
from spy_trader.state import State

FIX = Path(__file__).parent / "fixtures" / "questrade_connector_chain.json"
NOW = datetime(2026, 12, 10, 17, 38, 30, tzinfo=timezone.utc)   # 12:38 ET, Thursday
TODAY = date(2026, 12, 10)


@pytest.fixture
def chain():
    return load_chain_file(FIX)


@pytest.fixture
def state(tmp_path):
    return State.load(tmp_path)


def cfg(**risk):
    c = TraderConfig()
    if risk:
        c = replace(c, risk=replace(c.risk, **risk))
    return c


# ---- pricing / parsing ----------------------------------------------------
def test_put_call_parity():
    s, k, t, iv, r, q = 700, 680, 0.1, 0.2, 0.04, 0.01
    c, p = bs.price(s, k, t, iv, "C", r, q), bs.price(s, k, t, iv, "P", r, q)
    import math
    assert c - p == pytest.approx(s * math.exp(-q * t) - k * math.exp(-r * t), abs=1e-9)


def test_implied_vol_roundtrip():
    px = bs.price(700, 650, 36 / 365, 0.27, "P")
    assert bs.implied_vol(px, 700, 650, 36 / 365, "P") == pytest.approx(0.27, abs=1e-4)


def test_rest_symbol_parsing():
    assert _strike_from_symbol("SPY17Jan27P655.00") == (655.0, "P")
    assert _strike_from_symbol("SPY") is None



def test_connector_chain_loads(chain):
    assert chain.spot == 709.17
    assert len(chain.quotes) == 15
    q = chain.find(date(2027, 1, 15), 655, "P")
    assert q.contract_id == "4236002f-2194-4232-0488-8d9d24441839" and q.mid == pytest.approx(5.545)


def test_model_calibration_matches_fixture(chain):
    vta, skew = calibrate(chain, 24.6)
    m = ModelParams()
    assert vta == pytest.approx(m.vix_to_atm, abs=0.01)
    assert skew == pytest.approx(m.skew, abs=0.1)


# ---- strategy ------------------------------------------------------------
def test_select_entry_on_real_chain(chain):
    d = strategy.select_entry(chain, TODAY, MarketContext(vix=24.6), TraderConfig().strategy)
    assert d.ok, d.reason
    o = d.order
    assert (o.short.strike, o.long.strike) == (655, 650)
    # credit between natural (5.51-5.05=0.46) and mid (0.53)
    assert 0.46 <= o.limit <= 0.53


def test_vix_filter_blocks(chain):
    s = replace(TraderConfig().strategy, vix_max=20)
    d = strategy.select_entry(chain, TODAY, MarketContext(vix=24.6), s)
    assert not d.ok and "VIX" in d.reason


def test_trend_filter_blocks(chain):
    s = replace(TraderConfig().strategy, trend_sma_days=200)
    d = strategy.select_entry(chain, TODAY, MarketContext(vix=24.6, sma=720.0), s)
    assert not d.ok and "SMA" in d.reason


def _pos(**kw):
    base = dict(id="P1", expiry=date(2027, 1, 15), short_strike=655, long_strike=650, qty=1,
                entry_credit=0.50, entry_date=TODAY)
    base.update(kw)
    return Position(**base)


@pytest.mark.parametrize("mark,today,expect", [
    (0.12, TODAY, "take profit"),
    (1.50, TODAY, "stop loss"),
    (0.40, date(2027, 1, 1), "time exit"),
    (0.40, TODAY, None),
])
def test_exit_rules(mark, today, expect):
    r = strategy.exit_reason(_pos(), mark, today, TraderConfig().strategy)
    assert (r is None) if expect is None else r.startswith(expect)


# ---- risk ----------------------------------------------------------------
def _order(chain):
    return strategy.select_entry(chain, TODAY, MarketContext(vix=24.6), TraderConfig().strategy).order


def test_sizing_respects_per_trade_budget(chain, state):
    o = _order(chain)
    per = (o.width - o.limit) * 100
    r = check_entry(o, state, cfg(max_risk_per_trade_usd=per * 1.5), NOW, check_age=False)
    assert r.ok and r.qty == 1
    r = check_entry(o, state, cfg(max_risk_per_trade_usd=per * 10, max_risk_per_trade_pct=0.2, max_total_risk_pct=0.5, max_contracts_per_order=3), NOW, check_age=False)
    assert r.qty == 3


def test_kill_switch_blocks_entry(chain, state):
    state.kill("test")
    r = check_entry(_order(chain), state, cfg(), NOW, check_age=False)
    assert not r.ok and any("kill" in x for x in r.reasons)


def test_daily_loss_blocks_entry(chain, state):
    state.roll_day(TODAY)
    state.positions.append(_pos(last_mark=4.0))     # unrealized -350
    r = check_entry(_order(chain), state, cfg(daily_loss_limit_usd=300), NOW, check_age=False)
    assert not r.ok and any("down" in x for x in r.reasons)


def test_total_risk_and_position_caps(chain, state):
    for i in range(3):
        state.positions.append(_pos(id=f"P{i}"))
    r = check_entry(_order(chain), state, cfg(), NOW, check_age=False)
    assert not r.ok and any("positions open" in x for x in r.reasons)


def test_stale_and_wide_quotes_block(chain, state):
    o = _order(chain)
    r = check_entry(o, state, cfg(), NOW + timedelta(minutes=10))
    assert any("old" in x for x in r.reasons)
    wide = replace(o, short=replace(o.short, bid=4.0, ask=7.0))
    r = check_entry(wide, state, cfg(), NOW, check_age=False)
    assert any("too wide" in x for x in r.reasons)


def test_market_hours_window():
    assert in_window(NOW, ("10:00", "15:30"))
    assert not in_window(datetime(2026, 12, 12, 17, 0, tzinfo=timezone.utc), ("10:00", "15:30"))  # Saturday
    assert not in_window(datetime(2026, 12, 10, 14, 0, tzinfo=timezone.utc), ("10:00", "15:30"))  # 9:00 ET


# ---- live gate -----------------------------------------------------------
def test_default_mode_is_paper(state):
    c = load_config(None)
    assert c.mode == "paper"
    assert isinstance(make_broker(c, state), PaperBroker)


def test_live_refused_without_every_gate(state, monkeypatch):
    monkeypatch.delenv(LIVE_CONFIRM_ENV, raising=False)
    c = replace(TraderConfig(), mode="live")
    with pytest.raises(LiveNotArmed):
        make_broker(c, state, client=object())
    c = replace(c, live=replace(c.live, enabled=True), questrade=replace(c.questrade, account_number="123"))
    assert any(LIVE_CONFIRM_ENV in p for p in live_gate_problems(c, state))
    monkeypatch.setenv(LIVE_CONFIRM_ENV, LIVE_CONFIRM_VALUE)
    assert live_gate_problems(c, state) == []
    state.kill("stop")
    assert live_gate_problems(c, state) == ["kill switch is on"]


def test_live_caps_contracts(chain, state):
    c = replace(TraderConfig(), mode="live")
    c = replace(c, risk=replace(c.risk, max_risk_per_trade_usd=10_000, max_risk_per_trade_pct=0.5,
                                max_total_risk_pct=0.5, max_contracts_per_order=5))
    assert check_entry(_order(chain), state, c, NOW, check_age=False).qty == 1


def test_config_rejects_unknown_keys(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text('mode = "paper"\n[risk]\nmax_lots = 3\n')
    with pytest.raises(ValueError, match="unknown"):
        load_config(p)


def test_example_config_loads():
    c = load_config(Path(__file__).parents[1] / "config.example.toml")
    assert c.mode == "paper" and not c.live.enabled


# ---- engine / brokers ----------------------------------------------------
def test_paper_cycle_opens_then_takes_profit(chain, state):
    c = cfg()
    rep = engine.run_cycle(c, state, PaperBroker(c), chain, MarketContext(vix=24.6), NOW, check_age=False)
    assert any(l.startswith("OPEN") for l in rep.lines)
    pos = state.open_positions()[0]
    # next day the spread has decayed to almost nothing
    cheap = Chain("SPY", 730, NOW + timedelta(days=1), [
        replace(q, bid=0.10 if q.strike == 655 else 0.05, ask=0.12 if q.strike == 655 else 0.07)
        for q in chain.quotes])
    rep = engine.run_cycle(c, state, PaperBroker(c), cheap, MarketContext(vix=15), NOW + timedelta(days=1),
                           check_age=False)
    assert pos.status == "closed" and pos.realized() > 0
    assert any("take profit" in l for l in rep.lines)
    journal = (state.dir / "journal.jsonl").read_text().splitlines()
    assert [json.loads(l)["event"] for l in journal] == ["open", "close"]


def test_flatten_closes_everything(chain, state):
    c = cfg()
    engine.run_cycle(c, state, PaperBroker(c), chain, MarketContext(vix=24.6), NOW, check_age=False)
    state.kill("flatten test")
    rep = engine.run_cycle(c, state, PaperBroker(c), chain, MarketContext(vix=24.6), NOW, check_age=False)
    assert not state.open_positions()
    assert any("kill switch flatten" in l for l in rep.lines)


def test_approval_queue_writes_safe_leg_order(chain, state):
    c = replace(cfg(), mode="approval")
    broker = make_broker(c, state)
    assert isinstance(broker, ApprovalQueueBroker)
    engine.run_cycle(c, state, broker, chain, MarketContext(vix=24.6), NOW, check_age=False)
    pos = state.positions[0]
    assert pos.status == "pending_open"
    ticket = json.loads(next((state.dir / "approval_queue").glob("*.json")).read_text())
    legs = ticket["leg_sequence"]
    assert [l["side"] for l in legs] == ["buy", "sell"]          # long put first: never naked short
    assert legs[0]["strike"] == 650 and legs[1]["strike"] == 655
    assert legs[1]["optionContractId"] == "4236002f-2194-4232-0488-8d9d24441839"
    engine.confirm(state, ticket["ticket_id"], price=0.49, fees=0.0, today=TODAY)
    assert pos.status == "open" and pos.entry_credit == 0.49


def test_cancel_pending_open_removes_it(chain, state):
    c = replace(cfg(), mode="approval")
    engine.run_cycle(c, state, make_broker(c, state), chain, MarketContext(vix=24.6), NOW, check_age=False)
    ref = state.positions[0].pending_ref
    engine.cancel(state, ref)
    assert state.positions == []


def test_state_roundtrip(tmp_path):
    s = State.load(tmp_path)
    s.positions.append(_pos(last_mark=0.3))
    s.save()
    s2 = State.load(tmp_path)
    assert s2.positions[0] == s.positions[0]


# ---- backtest --------------------------------------------------------------
def test_model_chain_deltas_sensible():
    ch = model_chain(TODAY, 709.17, 24.6, [date(2027, 1, 15)], set(), ModelParams())
    q = ch.find(date(2027, 1, 15), 655, "P")
    assert -0.22 < q.delta < -0.12      # real chain: -0.165
    assert q.bid < q.ask


def test_backtest_runs_on_synthetic_series():
    import math
    start = date(2020, 1, 1)
    series = [(start + timedelta(days=i), 3000 * math.exp(0.0003 * i), 18.0) for i in range(400)
              if (start + timedelta(days=i)).weekday() < 5]
    res = run_backtest(series, TraderConfig())
    st = res.stats()
    assert st["trades"] > 5
    assert st["win_rate"] > 0.5        # steady uptrend at VIX 18: puts expire worthless
