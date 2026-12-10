import base64
import io
import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from coinbase_trader import backtest, engine
from coinbase_trader.brokers import CoinbaseBroker, LiveNotArmed, PaperBroker, make_broker
from coinbase_trader.coinbase import (Candle, CoinbaseClient, CoinbaseError, build_jwt, fmt_inc,
                                      load_private_key, round_down)
from coinbase_trader.config import LIVE_CONFIRM_ENV, LIVE_CONFIRM_VALUE, StrategyConfig, TraderConfig, load_config
from coinbase_trader.state import State
from coinbase_trader.strategy import needs_trade, target_weight

NOW = datetime(2026, 12, 10, 0, 10, tzinfo=timezone.utc)


def b64d(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def ec_pem():
    k = ec.generate_private_key(ec.SECP256R1())
    pem = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                          serialization.NoEncryption()).decode()
    return k, pem


def candles(closes, end=NOW):
    start = (end - timedelta(days=len(closes))).replace(hour=0, minute=0, second=0, microsecond=0)
    return [Candle(start + timedelta(days=i), c) for i, c in enumerate(closes)]


def uptrend(n=80, start=100.0, step=0.01, wiggle=0.02):
    out, p = [], start
    for i in range(n):
        p *= 1 + step + (wiggle if i % 2 else -wiggle)
        out.append(p)
    return out


def cfg(tmp_path, **kw):
    c = TraderConfig(state_dir=str(tmp_path / "state"))
    c.strategy = replace(c.strategy, products=("BTC-USD",))
    for k, v in kw.items():
        setattr(c, k, v)
    c.validate()
    return c


# ---------------------------------------------------------------- auth
def test_jwt_is_es256_with_cdp_claims_and_verifies():
    key, pem = ec_pem()
    tok = build_jwt("organizations/o/apiKeys/k", load_private_key(pem.replace("\n", "\\n")), "get",
                    "api.coinbase.com", "/api/v3/brokerage/accounts", now=1_000)
    h, c, sig = tok.split(".")
    header, claims = json.loads(b64d(h)), json.loads(b64d(c))
    assert header["alg"] == "ES256" and header["kid"] == "organizations/o/apiKeys/k" and len(header["nonce"]) == 32
    assert claims == {"sub": "organizations/o/apiKeys/k", "iss": "cdp", "nbf": 1000, "exp": 1120,
                      "uri": "GET api.coinbase.com/api/v3/brokerage/accounts"}
    raw = b64d(sig)
    der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
    key.public_key().verify(der, f"{h}.{c}".encode(), ec.ECDSA(hashes.SHA256()))   # raises if bad


def test_ed25519_key_is_refused_with_a_clear_message():
    k = ed25519.Ed25519PrivateKey.generate()
    pem = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                          serialization.NoEncryption()).decode()
    with pytest.raises(CoinbaseError, match="ECDSA"):
        load_private_key(pem)
    with pytest.raises(CoinbaseError, match="Ed25519"):
        load_private_key("c2hvcnRiYXNlNjRrZXk=")


class FakeHTTP:
    def __init__(self, responses):
        self.responses, self.requests = responses, []

    def __call__(self, req, timeout=None):
        self.requests.append(req)
        for frag, body in self.responses:
            if frag in req.full_url:
                return io.BytesIO(json.dumps(body).encode())
        raise AssertionError(f"unexpected {req.full_url}")


def test_live_order_request_is_signed_and_shaped():
    _, pem = ec_pem()
    http = FakeHTTP([("/orders/historical/abc", {"order": {"order_id": "abc", "status": "FILLED",
                                                           "filled_size": "0.001", "average_filled_price": "50000",
                                                           "total_fees": "0.3"}}),
                     ("/orders", {"success": True, "success_response": {"order_id": "abc"}})])
    cl = CoinbaseClient(key_name="organizations/o/apiKeys/k", private_key_pem=pem, opener=http)
    cl.create_limit_order("BTC-USD", "buy", "0.00100000", "50250.00", "cid-1")
    req = http.requests[0]
    assert req.full_url == "https://api.coinbase.com/api/v3/brokerage/orders"
    assert req.headers["Authorization"].startswith("Bearer ")
    body = json.loads(req.data)
    assert body == {"client_order_id": "cid-1", "product_id": "BTC-USD", "side": "BUY", "order_configuration": {
        "limit_limit_gtc": {"base_size": "0.00100000", "limit_price": "50250.00", "post_only": False}}}


def test_sandbox_needs_no_key_and_sends_none():
    http = FakeHTTP([("/accounts", {"accounts": [{"currency": "USD", "available_balance": {"value": "12.5",
                                                                                           "currency": "USD"}}],
                                    "has_next": False})])
    cl = CoinbaseClient(sandbox=True, key_name="", private_key_pem="", opener=http)
    assert cl.balances() == {"USD": 12.5}
    req = http.requests[0]
    assert req.full_url.startswith("https://api-sandbox.coinbase.com/api/v3/brokerage/accounts")
    assert "Authorization" not in req.headers


def test_private_call_without_key_fails_before_sending():
    http = FakeHTTP([])
    with pytest.raises(CoinbaseError, match="must be set"):
        CoinbaseClient(key_name="", private_key_pem="", opener=http).balances()
    assert http.requests == []


def test_increments():
    assert round_down(0.123456789, 1e-8) == pytest.approx(0.12345678)
    assert fmt_inc(0.12345678, 1e-8) == "0.12345678"
    assert fmt_inc(50250.456, 0.01) == "50250.46"


# ---------------------------------------------------------------- strategy
def test_signal_flat_below_average_and_sized_by_vol_above():
    s = StrategyConfig()
    down = list(reversed(uptrend()))
    assert target_weight(down, s)[0] == 0.0
    w, why = target_weight(uptrend(), s)
    assert 0 < w <= 1 and "hold" in why
    assert target_weight(uptrend(wiggle=0.08), s)[0] < w          # more volatile -> smaller
    assert target_weight(uptrend()[:20], s)[0] == 0.0             # not enough history


def test_signal_uses_only_past_closes():
    s = StrategyConfig()
    a = uptrend(100)
    assert target_weight(a[:70], s) == target_weight(a[:70] + [], s)
    shocked = a[:70] + [1.0]
    assert target_weight(a[:70], s)[0] > 0 and target_weight(shocked, s)[0] == 0


def test_band():
    assert not needs_trade(0.5, 0.45, 0.1)
    assert needs_trade(0.5, 0.3, 0.1)
    assert needs_trade(0.0, 0.05, 0.1)          # flat target always exits


# ---------------------------------------------------------------- engine
def paper(c, closes):
    st = State.load(c.state_dir)
    return st, PaperBroker(c, st, {p: cs[-1].close for p, cs in closes.items()})


def test_paper_cycle_buys_in_uptrend_within_limits(tmp_path):
    c = cfg(tmp_path)
    closes = {"BTC-USD": candles(uptrend())}
    st, br = paper(c, closes)
    c.risk.max_order = 300.0
    rep = engine.run_cycle(c, st, br, closes, NOW)
    assert len(rep.orders) == 1 and rep.orders[0]["side"] == "BUY"
    spent = c.paper.starting_cash - st.cash
    assert 0 < spent <= 300.0 * 1.01            # clipped by max_order
    assert st.holdings["BTC"] > 0
    while engine.run_cycle(c, st, br, closes, NOW).orders:   # scales in over runs, then stops
        assert c.paper.starting_cash - st.cash <= c.paper.starting_cash
    assert engine.run_cycle(c, st, br, closes, NOW).orders == []


def test_paper_cycle_sells_when_trend_breaks(tmp_path):
    c = cfg(tmp_path)
    up = uptrend()
    closes = {"BTC-USD": candles(up)}
    st, br = paper(c, closes)
    engine.run_cycle(c, st, br, closes, NOW)
    crash = {"BTC-USD": candles(up[:-1] + [up[-1] * 0.5])}
    st2, br2 = paper(c, crash)
    rep = engine.run_cycle(c, st2, br2, crash, NOW)
    assert [o["side"] for o in rep.orders] == ["SELL"]
    assert st2.holdings["BTC"] == 0


def test_stale_data_blocks_trading(tmp_path):
    c = cfg(tmp_path)
    closes = {"BTC-USD": candles(uptrend(), end=NOW - timedelta(days=3))}
    st, br = paper(c, closes)
    rep = engine.run_cycle(c, st, br, closes, NOW)
    assert rep.orders == [] and any("old" in l for l in rep.lines)


def test_kill_switch_blocks_buys_and_flatten_sells(tmp_path):
    c = cfg(tmp_path)
    closes = {"BTC-USD": candles(uptrend())}
    st, br = paper(c, closes)
    st.kill("test")
    rep = engine.run_cycle(c, st, br, closes, NOW)
    assert rep.orders == [] and any("kill switch" in l for l in rep.lines)
    st.unkill()
    engine.run_cycle(c, st, br, closes, NOW)
    assert st.holdings["BTC"] > 0
    st.kill("stop", flatten=True)
    rep = engine.run_cycle(c, st, br, closes, NOW)
    assert [o["side"] for o in rep.orders] == ["SELL"] and st.holdings["BTC"] == 0


def test_drawdown_trips_kill_and_flattens(tmp_path):
    c = cfg(tmp_path)
    closes = {"BTC-USD": candles(uptrend())}
    st, br = paper(c, closes)
    engine.run_cycle(c, st, br, closes, NOW)
    st.peak_equity = 10_000.0                    # pretend we were far higher
    rep = engine.run_cycle(c, st, br, closes, NOW + timedelta(days=1, minutes=1))
    assert st.killed and st.flatten_requested
    assert [o["side"] for o in rep.orders] == ["SELL"]


def test_daily_loss_limit_blocks_new_buys(tmp_path):
    c = cfg(tmp_path)
    closes = {"BTC-USD": candles(uptrend())}
    st, br = paper(c, closes)
    st.day, st.day_start_equity = NOW.date().isoformat(), 2_000.0
    rep = engine.run_cycle(c, st, br, closes, NOW)
    assert rep.orders == [] and any("daily loss" in l for l in rep.lines)


def test_orders_per_day_cap(tmp_path):
    c = cfg(tmp_path)
    c.risk.max_orders_per_day = 0
    closes = {"BTC-USD": candles(uptrend())}
    st, br = paper(c, closes)
    rep = engine.run_cycle(c, st, br, closes, NOW)
    assert rep.orders == [] and any("max 0" in l for l in rep.lines)


class FakeCoinbase:
    """Stands in for CoinbaseClient: the account holds 5 BTC the bot never bought."""
    sandbox = False

    def __init__(self, price=50_000.0):
        self.price, self.orders, self.cancelled = price, [], []

    def balances(self):
        return {"USD": 1_000.0, "BTC": 5.0}

    def best_bid_ask(self, ids):
        return {i: (self.price - 5, self.price + 5) for i in ids}

    def product(self, pid):
        from coinbase_trader.coinbase import ProductInfo
        return ProductInfo(pid, self.price, 1e-8, 0.01, 1e-8, False)

    def create_limit_order(self, pid, side, size, price, cid):
        from coinbase_trader.coinbase import OrderResult
        self.orders.append((pid, side, size, price))
        return OrderResult("oid-1", cid, "SUBMITTED")

    def get_order(self, oid):
        from coinbase_trader.coinbase import OrderResult
        pid, side, size, price = self.orders[-1]
        return OrderResult(oid, "", "OPEN", float(size) / 2, self.price, 0.1)

    def cancel(self, ids):
        self.cancelled += ids


def test_real_broker_never_sells_coins_it_did_not_buy(tmp_path):
    c = cfg(tmp_path, mode="sandbox")
    fake = FakeCoinbase()
    st = State.load(c.state_dir)
    st.kill("stop", flatten=True)
    rep = engine.run_cycle(c, st, CoinbaseBroker(c, fake), {"BTC-USD": candles(uptrend())}, NOW)
    assert rep.orders == [] and fake.orders == []
    assert rep.equity == pytest.approx(1_000.0)          # the 5 BTC are not the bot's


def test_partial_fill_is_booked_and_rest_cancelled_next_run(tmp_path):
    c = cfg(tmp_path, mode="sandbox")
    fake = FakeCoinbase()
    st = State.load(c.state_dir)
    closes = {"BTC-USD": candles(uptrend(), end=NOW)}
    rep = engine.run_cycle(c, st, CoinbaseBroker(c, fake), closes, NOW)
    assert rep.orders[0]["side"] == "BUY" and rep.orders[0]["status"] == "OPEN"
    half = st.holdings["BTC"]
    assert half > 0 and "oid-1" in st.open_orders
    engine.reconcile(st, CoinbaseBroker(c, fake))
    assert fake.cancelled == ["oid-1"] and st.holdings["BTC"] == half   # no double booking


def test_live_mode_needs_all_three_gates(tmp_path, monkeypatch):
    c = cfg(tmp_path, mode="live")
    st = State.load(c.state_dir)
    monkeypatch.delenv(LIVE_CONFIRM_ENV, raising=False)
    monkeypatch.delenv("COINBASE_API_KEY_NAME", raising=False)
    with pytest.raises(LiveNotArmed, match="enabled is false"):
        make_broker(c, st, {}, FakeCoinbase())
    c.live.enabled = True
    monkeypatch.setenv(LIVE_CONFIRM_ENV, LIVE_CONFIRM_VALUE)
    with pytest.raises(LiveNotArmed, match="COINBASE_API_KEY_NAME"):
        make_broker(c, st, {}, FakeCoinbase())
    monkeypatch.setenv("COINBASE_API_KEY_NAME", "k")
    monkeypatch.setenv("COINBASE_API_PRIVATE_KEY", "p")
    assert make_broker(c, st, {}, FakeCoinbase()).real


def test_live_order_cap(tmp_path, monkeypatch):
    c = cfg(tmp_path, mode="live")
    c.live.enabled, c.live.max_order = True, 50.0
    fake = FakeCoinbase()
    st = State.load(c.state_dir)
    rep = engine.run_cycle(c, st, CoinbaseBroker(c, fake), {"BTC-USD": candles(uptrend())}, NOW)
    assert fake.orders == []                                   # live never sends without approval
    engine.approve(c, st, CoinbaseBroker(c, fake), rep.orders[0]["id"], NOW)
    size, price = float(fake.orders[0][2]), float(fake.orders[0][3])
    assert size * price <= 50.0 + 1e-6


# ---------------------------------------------------------------- approvals
def live_setup(tmp_path, price=50_000.0):
    c = cfg(tmp_path, mode="live")
    c.live.enabled = True
    fake = FakeCoinbase(price)
    st = State.load(c.state_dir)
    rep = engine.run_cycle(c, st, CoinbaseBroker(c, fake), {"BTC-USD": candles(uptrend())}, NOW)
    return c, fake, st, rep


def test_live_cycle_only_proposes_with_reasoning_and_sizing(tmp_path):
    c, fake, st, rep = live_setup(tmp_path)
    assert fake.orders == [] and st.orders_today == 0
    (prop,) = st.proposals.values()
    assert prop["side"] == "BUY" and prop["size"] > 0 and prop["notional"] <= c.live.max_order + 1e-6
    assert "50d avg" in prop["reason"] and prop["target_pct_of_sleeve"] > prop["current_pct_of_sleeve"]
    assert rep.orders[0]["status"] == "PROPOSED"
    assert State.load(c.state_dir).proposals                     # survives to the approve command


def test_approve_sends_once_and_reject_sends_nothing(tmp_path):
    c, fake, st, rep = live_setup(tmp_path)
    pid = rep.orders[0]["id"]
    out = engine.approve(c, st, CoinbaseBroker(c, fake), pid, NOW + timedelta(minutes=5), who="Ryan")
    assert len(fake.orders) == 1 and out.orders[0]["approved_by"] == "Ryan"
    again = engine.approve(c, st, CoinbaseBroker(c, fake), pid, NOW + timedelta(minutes=6))
    assert len(fake.orders) == 1 and again.orders == []           # one approval, one order
    c2, fake2, st2, rep2 = live_setup(tmp_path / "b")
    assert "nothing sent" in engine.reject(st2, rep2.orders[0]["id"])
    assert st2.proposals == {} and fake2.orders == []


def test_approval_refused_when_expired_or_price_moved(tmp_path):
    c, fake, st, rep = live_setup(tmp_path)
    pid = rep.orders[0]["id"]
    out = engine.approve(c, st, CoinbaseBroker(c, fake), pid, NOW + timedelta(hours=7))
    assert fake.orders == [] and "expired" in out.lines[-1]
    c, fake, st, rep = live_setup(tmp_path / "b")
    fake.price *= 1.05
    out = engine.approve(c, st, CoinbaseBroker(c, fake), rep.orders[0]["id"], NOW)
    assert fake.orders == [] and "price moved" in out.lines[-1]


def test_approval_rechecks_kill_switch_and_caps(tmp_path):
    c, fake, st, rep = live_setup(tmp_path)
    st.kill("stop")
    out = engine.approve(c, st, CoinbaseBroker(c, fake), rep.orders[0]["id"], NOW)
    assert fake.orders == [] and "kill switch" in out.lines[-1]
    c, fake, st, rep = live_setup(tmp_path / "b")
    c.live.max_order = 20.0                                       # caps tightened after the proposal
    engine.approve(c, st, CoinbaseBroker(c, fake), rep.orders[0]["id"], NOW)
    size, price = float(fake.orders[0][2]), float(fake.orders[0][3])
    assert size * price <= 20.0 + 1e-6 and size <= rep.orders[0]["size"]


def test_new_cycle_replaces_old_proposals_and_paper_can_rehearse(tmp_path):
    c, fake, st, rep = live_setup(tmp_path)
    old = rep.orders[0]["id"]
    engine.run_cycle(c, st, CoinbaseBroker(c, fake), {"BTC-USD": candles(uptrend())}, NOW + timedelta(days=1))
    assert old not in st.proposals and len(st.proposals) == 1
    p = cfg(tmp_path / "p")
    p.approval.required = True
    closes = {"BTC-USD": candles(uptrend())}
    pst, br = paper(p, closes)
    prep = engine.run_cycle(p, pst, br, closes, NOW)
    assert pst.holdings == {} and prep.orders[0]["status"] == "PROPOSED"
    engine.approve(p, pst, br, prep.orders[0]["id"], NOW)
    assert pst.holdings["BTC"] > 0


# ---------------------------------------------------------------- config & backtest
def test_config_rejects_mixed_quotes_and_unknown_keys(tmp_path):
    f = tmp_path / "c.toml"
    f.write_text('[strategy]\nproducts = ["BTC-USD", "ETH-CAD"]\n')
    with pytest.raises(ValueError, match="quote"):
        load_config(f)
    f.write_text('[risk]\nmax_ordr = 5\n')
    with pytest.raises(ValueError, match="unknown"):
        load_config(f)
    assert load_config(None).mode == "paper"


def test_example_config_loads():
    from pathlib import Path
    assert load_config(Path(__file__).parent.parent / "config.example.toml").mode == "paper"


def test_backtest_charges_fees_and_buy_and_hold_matches_price():
    dates = [f"2020-01-{i:02d}" for i in range(1, 31)] + [f"2020-02-{i:02d}" for i in range(1, 29)]
    closes = [100 * 1.01 ** i for i in range(len(dates))]
    s = StrategyConfig(sma_days=10, vol_days=5)
    from coinbase_trader.config import CostConfig
    free = CostConfig(taker_fee=0.0, slippage=0.0)
    bh = backtest.run({"X-USD": (dates, closes)}, s, free, buy_and_hold=True)
    assert bh.equity[-1] == pytest.approx(closes[-1] / closes[0])
    costly = backtest.run({"X-USD": (dates, closes)}, s, CostConfig(taker_fee=0.01, slippage=0.0))
    cheap = backtest.run({"X-USD": (dates, closes)}, s, free)
    assert costly.equity[-1] < cheap.equity[-1]
