"""Live / paper trading loop.

Paper trading is the default and never sends an order to Coinbase. Live trading
needs ALL of: ``--live`` on the command line, ``GAPBOT_LIVE_TRADING=true`` (or
``"live_trading": true`` in the config file), the confirmation variable
``GAPBOT_I_UNDERSTAND_LIVE_RISK=yes-trade-real-money``, and API keys in
``COINBASE_API_KEY`` / ``COINBASE_API_SECRET``.

    python -m btc_gap_bot.bot                 # paper trading, runs until Ctrl-C
    python -m btc_gap_bot.bot --once          # one cycle, prints the decision JSON
    python -m btc_gap_bot.bot --live          # real orders (see README first)
"""
from __future__ import annotations

import argparse
import json
import os
import time
from dataclasses import replace
from typing import Optional

from .config import BotConfig
from .data import (CoinbaseMarketData, DataError, candle_staleness_bars, closed_candles,
                   validate_candles)
from .decision import decide
from .events import log_event, setup_logging
from .execution import CoinbaseBroker, OrderLedger, OrderRecord, PaperBroker, make_client_order_id
from .gaps import detect_at, detect_cross_exchange
from .indicators import add_features
from .risk import RiskManager
from .sizing import position_size
from .strategy import best_signal


class GapBot:
    def __init__(self, cfg: BotConfig, market: Optional[CoinbaseMarketData] = None, broker=None,
                 reference_price_fn=None):
        self.cfg = cfg
        os.makedirs(cfg.state_dir, exist_ok=True)
        self.market = market or CoinbaseMarketData()
        self.ledger = OrderLedger(os.path.join(cfg.state_dir, "orders.jsonl"))
        self.risk = RiskManager(cfg, os.path.join(cfg.state_dir, "risk.json"))
        if broker is None:
            broker = CoinbaseBroker(cfg, self.ledger) if cfg.live_trading else PaperBroker(cfg, self.ledger)
        self.broker = broker
        self.reference_price_fn = reference_price_fn
        self.pos_path = os.path.join(cfg.state_dir, "position.json")
        self.position = self._load_position()
        log_event("startup", mode="LIVE" if cfg.live_trading else "PAPER", config=cfg.to_dict())

    # ---- position persistence ----------------------------------------
    def _load_position(self) -> Optional[dict]:
        if os.path.exists(self.pos_path):
            with open(self.pos_path) as fh:
                return json.load(fh) or None
        return None

    def _save_position(self) -> None:
        with open(self.pos_path, "w") as fh:
            json.dump(self.position, fh)

    # ---- one cycle -----------------------------------------------------
    def cycle(self, now: Optional[float] = None) -> dict:
        now = time.time() if now is None else now
        cfg = self.cfg
        try:
            raw = self.market.recent_candles(cfg.product_id, cfg.granularity, cfg.history_bars)
            tick = self.market.ticker(cfg.product_id)
        except DataError as exc:
            self.risk.record_api_error(now, str(exc))
            d = {"action": "hold", "confidence": 0.0, "entry_zone": None, "invalidation_price": None,
                 "take_profit": None, "rationale": f"market data unavailable: {exc}"[:280]}
            log_event("decision", decision=d)
            return d

        bars = closed_candles(raw, cfg.bar_seconds, now)
        issues = validate_candles(bars, cfg.bar_seconds)
        if issues:
            log_event("data_quality", issues=issues)
        df = add_features(bars, cfg.atr_period, cfg.volume_lookback, cfg.trend_ema_period)
        staleness = candle_staleness_bars(bars, cfg.bar_seconds, now)
        if isinstance(self.broker, PaperBroker):
            self.broker.mark(tick.price)
        try:
            self._sync_orders(now, tick.price, len(df) - 1)
            equity = self.broker.equity_usd(tick.price)
        except Exception as exc:  # API failure while reconciling -> count toward kill switch
            self.risk.record_api_error(now, f"reconcile: {exc}")
            equity = None

        i = len(df) - 1
        gaps = detect_at(df, i, cfg) if i >= 2 else []
        atr_v = float(df["atr"].iat[i]) if i >= 0 and df["atr"].notna().iat[i] else None
        if cfg.cross_exchange_enabled and self.reference_price_fn and atr_v:
            try:
                g = detect_cross_exchange(tick.price, float(self.reference_price_fn()), atr_v, cfg, str(df.index[i]))
                if g:
                    gaps.append(g)
            except Exception as exc:
                log_event("rejection", stage="cross_exchange", reason=str(exc))
        for g in gaps:
            log_event("signal_candidate", gap=g.to_dict())

        open_orders = [o for o in self.ledger.open_orders() if o.purpose == "entry"]
        blocking = self.risk.blocking_reasons(now, equity or 0.0, (1 if self.position else 0) + len(open_orders),
                                              ticker_time=tick.time, candle_staleness_bars=staleness)
        if equity is None:
            blocking.append("could not read account equity")
        snapshot = {
            "timestamp": now, "product_id": cfg.product_id, "price": tick.price, "bid": tick.bid,
            "ask": tick.ask, "quote_time": tick.time, "candle_staleness_bars": staleness,
            "volatility": {"atr": atr_v, "realized_vol": float(df["rvol"].iat[i]) if i >= 0 else None},
            "gaps": [g.to_dict() for g in gaps],
            "open_positions": [self.position] if self.position else [],
            "risk": {"blocking_reasons": blocking},
        }
        decision = decide(snapshot, cfg, now)
        log_event("decision", decision=decision, equity=equity, price=tick.price)

        if decision["action"] == "close" and self.position:
            self._exit_position(now, tick.price, "decision_close")
        elif decision["action"] in ("open_long", "open_short"):
            self._enter(decision, gaps, atr_v, equity, tick.price, i)
        return decision

    # ---- order handling ----------------------------------------------
    def _enter(self, decision, gaps, atr_v, equity, price, bar_index) -> None:
        cfg = self.cfg
        sig, _ = best_signal(gaps, atr_v, cfg)
        if sig is None:
            return
        if sig.side == "short" and cfg.live_trading and not cfg.allow_short_live:
            log_event("rejection", stage="execution", reason="short signals are not executable on Coinbase spot",
                      signal=sig.to_dict())
            return
        qty = position_size(equity, sig.entry_price, sig.stop, cfg, entry_is_maker=sig.entry_type == "limit")
        if qty <= 0:
            log_event("rejection", stage="sizing", reason="size below exchange minimum", equity=equity)
            return
        side = "BUY" if sig.side == "long" else "SELL"
        coid = make_client_order_id(cfg.product_id, sig.gap.bar_time, side, "entry")
        rec = OrderRecord(coid, cfg.product_id, side, "entry", sig.entry_type, qty,
                          limit_price=sig.entry_price if sig.entry_type == "limit" else None)
        log_event("signal", signal=sig.to_dict(), qty=qty, client_order_id=coid)
        rec = self.broker.submit(rec)
        pend_path = os.path.join(cfg.state_dir, "pending_entry.json")
        if rec.status in ("OPEN", "FILLED") and not os.path.exists(pend_path):
            with open(pend_path, "w") as fh:
                json.dump(dict(coid=coid, side=sig.side, stop=sig.stop, take_profit=sig.take_profit,
                               bar=bar_index, signal_time=sig.gap.bar_time, mode=sig.mode), fh)
        if isinstance(self.broker, PaperBroker):
            self._sync_orders(time.time(), price, bar_index)

    def _sync_orders(self, now: float, price: float, bar_index: int) -> None:
        cfg = self.cfg
        for rec in list(self.ledger.open_orders()):
            self.broker.refresh(rec)
        pend_path = os.path.join(cfg.state_dir, "pending_entry.json")
        pending = json.load(open(pend_path)) if os.path.exists(pend_path) else None
        if pending:
            rec = self.ledger.get(pending["coid"])
            if rec and rec.status == "FILLED":
                self.position = dict(side=pending["side"], entry=rec.avg_fill_price, qty=rec.filled_size,
                                     stop=pending["stop"], take_profit=pending["take_profit"],
                                     opened=now, signal_time=pending["signal_time"], mode=pending["mode"])
                bside = "SELL" if pending["side"] == "long" else "BUY"
                bracket = OrderRecord(make_client_order_id(cfg.product_id, pending["signal_time"], bside, "bracket"),
                                      cfg.product_id, bside, "bracket", "bracket", rec.filled_size,
                                      limit_price=pending["take_profit"], stop_price=pending["stop"])
                self.position["bracket_coid"] = self.broker.submit(bracket).client_order_id
                self._save_position()
                os.remove(pend_path)
            elif rec and rec.status in ("CANCELLED", "REJECTED"):
                os.remove(pend_path)
            elif rec and rec.status == "OPEN" and now - rec.created > cfg.entry_ttl_bars * cfg.bar_seconds:
                self.broker.cancel(rec)
                log_event("rejection", stage="execution", reason="entry limit expired", client_order_id=rec.client_order_id)
                os.remove(pend_path)
        if self.position:
            br = self.ledger.get(self.position.get("bracket_coid", ""))
            if br and br.status == "FILLED":
                self._book_close(now, br.avg_fill_price, br.filled_size, "bracket")
            elif now - self.position["opened"] > cfg.max_hold_bars * cfg.bar_seconds:
                self._exit_position(now, price, "max_hold")

    def _exit_position(self, now: float, price: float, reason: str) -> None:
        pos = self.position
        br = self.ledger.get(pos.get("bracket_coid", ""))
        if br and br.status == "OPEN":
            self.broker.cancel(br)
        side = "SELL" if pos["side"] == "long" else "BUY"
        rec = OrderRecord(make_client_order_id(self.cfg.product_id, pos["signal_time"], side, f"exit-{reason}"),
                          self.cfg.product_id, side, "exit", "market", pos["qty"])
        rec = self.broker.submit(rec)
        if isinstance(self.broker, PaperBroker):
            self.broker.mark(price)
            rec = self.ledger.get(rec.client_order_id)
        if rec.status == "FILLED":
            self._book_close(now, rec.avg_fill_price, rec.filled_size, reason)

    def _book_close(self, now: float, exit_price: float, qty: float, reason: str) -> None:
        pos = self.position
        sgn = 1 if pos["side"] == "long" else -1
        fees = (pos["entry"] + exit_price) * qty * self.cfg.taker_fee  # conservative estimate
        pnl = (exit_price - pos["entry"]) * qty * sgn - fees
        log_event("position_closed", reason=reason, entry=pos["entry"], exit=exit_price, qty=qty, pnl_est=pnl)
        self.risk.record_trade_close(pnl, now)
        self.position = None
        self._save_position()

    def run(self) -> None:
        while True:
            try:
                self.cycle()
            except Exception as exc:  # never die silently; count it and keep the kill switch honest
                self.risk.record_api_error(time.time(), f"cycle crashed: {type(exc).__name__}: {exc}")
            time.sleep(self.cfg.poll_seconds)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config")
    ap.add_argument("--live", action="store_true", help="send real orders (also needs env opt-ins)")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--reset-kill-switch", action="store_true")
    args = ap.parse_args(argv)
    cfg = BotConfig.load(args.config)
    if args.live != cfg.live_trading:
        # both the flag and the config/env must agree before real money moves
        cfg = replace(cfg, live_trading=False)
        if args.live:
            raise SystemExit("--live given but GAPBOT_LIVE_TRADING is not true; refusing")
    setup_logging(cfg.log_file)
    bot = GapBot(cfg)
    if args.reset_kill_switch:
        bot.risk.reset_kill()
    if args.once:
        print(json.dumps(bot.cycle()))
    else:
        bot.run()


if __name__ == "__main__":
    main()
