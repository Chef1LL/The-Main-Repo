import json

import pandas as pd

from btc_gap_bot.bot import GapBot
from btc_gap_bot.config import BotConfig
from btc_gap_bot.data import DataError, Ticker
from btc_gap_bot.execution import PaperBroker
from btc_gap_bot.decision import KEYS

from conftest import synthetic_candles


class FakeMarket:
    def __init__(self, df, price=None, tick_age=1.0, fail=False):
        self.df, self.price, self.tick_age, self.fail = df, price, tick_age, fail
        self.now = df.index[-1].timestamp() + 3600 + 5

    def recent_candles(self, *a):
        if self.fail:
            raise DataError("boom")
        return self.df

    def ticker(self, *a):
        p = self.price or float(self.df["close"].iat[-1])
        return Ticker(p, p - 1, p + 1, self.now - self.tick_age)


def mkbot(tmp_path, market, **kw):
    cfg = BotConfig(state_dir=str(tmp_path / "state"), log_file=None, kill_switch_file="", **kw)
    return GapBot(cfg, market=market)


def test_paper_cycle_returns_valid_decision(tmp_path):
    m = FakeMarket(synthetic_candles(400))
    bot = mkbot(tmp_path, m)
    assert isinstance(bot.broker, PaperBroker)
    d = bot.cycle(now=m.now)
    assert list(d) == list(KEYS)


def test_stale_ticker_holds(tmp_path):
    m = FakeMarket(synthetic_candles(400), tick_age=600)
    d = mkbot(tmp_path, m).cycle(now=m.now)
    assert d["action"] == "hold" and "stale" in d["rationale"]


def test_api_errors_trip_kill_switch(tmp_path):
    m = FakeMarket(synthetic_candles(400), fail=True)
    bot = mkbot(tmp_path, m, max_api_errors=3)
    for _ in range(3):
        assert bot.cycle(now=m.now)["action"] == "hold"
    assert bot.risk.state.killed
    m.fail = False
    d = bot.cycle(now=m.now)
    assert d["action"] == "hold" and "kill switch" in d["rationale"]


def test_forced_gap_opens_paper_trade(tmp_path):
    df = synthetic_candles(400, jump_prob=0.0)
    # inject a large counter-trend spike on the last bar to force a fade signal
    last = df.index[-1]
    pc = df["close"].iat[-2]
    df.loc[last, ["open", "high", "low", "close", "volume"]] = [pc, pc * 1.05, pc * 0.999, pc * 1.03, df["volume"].mean() * 0.5]
    m = FakeMarket(df)
    bot = mkbot(tmp_path, m, gap_pct_threshold=0.01, maker_fee=0.0, taker_fee=0.0)
    d = bot.cycle(now=m.now)
    assert d["action"] == "open_short", d
    assert bot.position is not None and bot.position["side"] == "short"
    purposes = sorted(o.purpose for o in bot.ledger.orders.values())
    assert purposes == ["bracket", "entry"]          # exchange-side stop/target placed after fill
    # same bar again -> blocked by open position, no second entry order
    assert bot.cycle(now=m.now)["action"] == "hold"
    assert sum(o.purpose == "entry" for o in bot.ledger.orders.values()) == 1


def test_same_signal_rejected_by_fees_at_intro_tier(tmp_path):
    df = synthetic_candles(400, jump_prob=0.0)
    last = df.index[-1]
    pc = df["close"].iat[-2]
    df.loc[last, ["open", "high", "low", "close", "volume"]] = [pc, pc * 1.05, pc * 0.999, pc * 1.03, df["volume"].mean() * 0.5]
    m = FakeMarket(df)
    d = mkbot(tmp_path, m, gap_pct_threshold=0.01).cycle(now=m.now)
    assert d["action"] == "hold" and "after fees" in d["rationale"]
