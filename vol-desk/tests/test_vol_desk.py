from datetime import date, timedelta

import pytest

from vol_desk import greeks
from vol_desk.exits import Position, evaluate_exit
from vol_desk.gex import compute_levels
from vol_desk.models import Bar
from vol_desk.price_tools import minervini_score, spike_crash
from vol_desk.regime import RegimeInputs, evaluate_regime
from vol_desk.screen import ScreenConfig, evaluate
from vol_desk.synthetic import make_bars, make_chain

D = date(2026, 12, 9)


def test_put_call_parity():
    s, k, t, iv, r = 100, 105, 0.25, 0.3, 0.04
    c = greeks.price(s, k, t, iv, "C", r)
    p = greeks.price(s, k, t, iv, "P", r)
    assert c - p == pytest.approx(s - k * pytest.importorskip("math").exp(-r * t), abs=1e-6)


def test_gamma_peaks_near_the_money():
    g_atm = greeks.gamma(100, 100, 0.1, 0.3)
    assert g_atm > greeks.gamma(100, 120, 0.1, 0.3)
    assert g_atm > greeks.gamma(100, 80, 0.1, 0.3)


def test_levels_bullish_structure():
    lv = compute_levels(make_chain("X", D, 100, call_wall=112, put_wall=88, call_oi=60_000, put_oi=20_000))
    assert lv.plus_gex == pytest.approx(111, abs=2)
    assert lv.cotmp < lv.spot < lv.cotmc
    assert lv.total_gex > 0 and lv.delta_balance > 0
    assert lv.n_trans < lv.zero_gex < lv.p_trans < lv.spot


def test_levels_bearish_structure():
    lv = compute_levels(make_chain("Y", D, 80, call_wall=70, put_wall=90, call_oi=8_000, put_oi=50_000))
    assert lv.total_gex < 0
    assert lv.delta_balance < 0


def test_db_change_filter_blocks_without_history():
    lv = compute_levels(make_chain("X", D, 100, 112, 88, call_oi=60_000, put_oi=20_000))
    st = evaluate("X", lv, prior_db=[])
    assert st.status == "BLOCKED"
    assert any("prior-session" in r for r in st.reasons)


def test_confirmed_when_dealer_delta_recovers():
    lv = compute_levels(make_chain("X", D, 100, 112, 88, call_oi=60_000, put_oi=20_000))
    st = evaluate("X", lv, prior_db=[lv.delta_balance - 0.6])
    assert st.grade >= 9
    assert st.status == "CONFIRMED", st.reasons
    assert st.rr >= 2.0
    # the honest R/R against the real stop is always worse than the post's R/R
    assert st.rr_structural < st.rr


def test_pegged_delta_is_exempt_from_db_change():
    lv = compute_levels(make_chain("X", D, 100, 112, 88, call_oi=60_000, put_oi=20_000))
    lv.delta_balance = 1.0
    st = evaluate("X", lv, prior_db=[1.0, 1.0])
    assert not any(r.startswith("db_change") for r in st.reasons)


def test_rr_gate():
    lv = compute_levels(make_chain("X", D, 100, 112, 88, call_oi=60_000, put_oi=20_000))
    st = evaluate("X", lv, prior_db=[-0.5], cfg=ScreenConfig(rr_min=50))
    assert st.status == "BLOCKED" and any(r.startswith("R/R") for r in st.reasons)


def _bars(closes, start=D):
    return [Bar(start + timedelta(days=i), c, c * 1.01, c * 0.99, c) for i, c in enumerate(closes)]


def test_spike_crash_detected_only_at_target():
    closes = [100] * 20 + [130] + [120, 110, 105, 104, 103] + [100] * 20
    bars = _bars(closes)
    assert spike_crash(bars, 131.3).hit
    assert not spike_crash(bars, 150).hit


def test_minervini_uptrend_scores_100():
    bars = make_bars(D, 50, 100, n=260, vol=0.005)
    assert minervini_score(bars).score == 100
    assert minervini_score(make_bars(D, 100, 50, n=260, vol=0.005)).score < 50


POS = Position("X", D, entry_price=100, p_trans=98, n_trans=94, t1=110, t2=115)


def test_exit_rules():
    assert evaluate_exit(POS, _bars([111])).action == "T1_HIT"
    assert evaluate_exit(POS, _bars([93])).action == "EXIT_NEXT_OPEN"  # Stop 1
    assert evaluate_exit(POS, _bars([96.5])).action == "WATCH"
    assert evaluate_exit(POS, _bars([103])).action == "HOLD"
    # Stop 4: three flat sessions
    assert evaluate_exit(POS, _bars([100.5, 100.6, 100.7])).action == "EXIT"
    # Stop 3: day 7 with < 50% progress, despite steady drift
    steady = [101.1, 102.2, 103.3, 103.4, 103.5, 103.6, 103.7]
    d = evaluate_exit(POS, _bars(steady))
    assert d.action == "EXIT"


def test_hard_stop_requires_below_ptrans():
    pos = Position("X", D, entry_price=100, p_trans=98, n_trans=80, t1=130)
    assert "Stop 2" in evaluate_exit(pos, _bars([89])).reason


def test_locked_position_rides_to_t2():
    pos = Position("X", D, 100, 98, 94, 110, t2=115, locked=True)
    assert evaluate_exit(pos, _bars([112])).action == "HOLD"
    assert evaluate_exit(pos, _bars([116])).action == "T2_HIT"
    assert evaluate_exit(pos, _bars([99])).action == "EXIT"


def test_regime_gates():
    r = evaluate_regime(RegimeInputs(0.7, 0.2, 400, 100, -0.2))
    assert r.passed == 3 and r.allows("B-CONT", strong=False)
    r = evaluate_regime(RegimeInputs(0.1, 0.2, 400, 100, -0.2))
    assert r.passed == 2
    assert r.allows("P2P", strong=True) and not r.allows("P2P", strong=False)
    assert not r.allows("B-CONT", strong=True)


def test_demo_runs(tmp_path, capsys):
    from vol_desk.cli import main
    main(["demo", "--out", str(tmp_path)])
    out = capsys.readouterr().out
    assert "AAA | CONFIRMED" in out
    assert "spike high" in out


def test_forward_test_scores_a_win(tmp_path):
    from vol_desk.forward_test import score_journal
    from vol_desk.io import save_bars
    (tmp_path / "journal.csv").write_text(
        "asof,symbol,status,track,grade,spot,p_trans,n_trans,t1,t2\n"
        f"{D.isoformat()},X,CONFIRMED,P2P,11,100,98,94,110,115\n")
    save_bars(_bars([100, 99, 101, 104, 107, 111], start=D), tmp_path / "bars" / "X.csv")
    [o] = score_journal(tmp_path / "journal.csv", tmp_path / "bars")
    assert o.result == "WIN_T1" and o.ret > 0


def test_implied_vol_round_trip():
    p = greeks.price(100, 105, 0.2, 0.37, "C")
    assert greeks.implied_vol(p, 100, 105, 0.2, "C") == pytest.approx(0.37, abs=1e-4)


def test_questrade_adapter():
    from vol_desk.io import from_questrade
    page = {"options": [{"strikePrice": 720, "type": "Call", "expiryDateTime": "2026-12-24T05:00:00Z",
                         "greeks": None, "quote": {"bidPrice": 10.1, "askPrice": 10.4, "openInterest": 133}}]}
    snap = from_questrade([page], "spy", D, 722.0)
    c = snap.contracts[0]
    assert snap.underlying == "SPY" and c.right == "C" and c.open_interest == 133
    assert c.iv is not None and 0.05 < c.iv < 1.0
