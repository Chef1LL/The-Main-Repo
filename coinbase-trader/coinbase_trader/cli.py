"""Command line entry point: ``python -m coinbase_trader <command>``."""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import backtest, engine
from .brokers import LiveNotArmed, live_gate_problems, make_broker
from .coinbase import Candle, CoinbaseClient, CoinbaseError, keys_present
from .config import load_config
from .state import State

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def _now(args) -> datetime:
    return datetime.fromisoformat(args.now).astimezone(timezone.utc) if getattr(args, "now", None) \
        else datetime.now(timezone.utc)


def _csv_candles(path: Path) -> list[Candle]:
    rows = list(csv.DictReader(path.open()))
    return [Candle(datetime.fromisoformat(r["date"]).replace(tzinfo=timezone.utc), float(r["close"])) for r in rows]


def _closes(cfg, args, client: CoinbaseClient, now: datetime) -> dict[str, list[Candle]]:
    need = max(cfg.strategy.sma_days, cfg.strategy.vol_days + 1) + 5
    out = {}
    for p in cfg.strategy.products:
        if args.candles_dir:
            out[p] = _csv_candles(Path(args.candles_dir) / f"{p}.csv")
        else:
            out[p] = client.daily_closes(p, need, now)
    return out


def cmd_run(cfg, args) -> int:
    state = State.load(cfg.state_dir)
    now = _now(args)
    if cfg.mode != "paper" and args.candles_dir:
        print("--candles-dir is for paper mode only", file=sys.stderr)
        return 2
    try:
        client = CoinbaseClient(sandbox=cfg.mode == "sandbox")
    except CoinbaseError as e:
        print(e, file=sys.stderr)
        return 2
    closes = _closes(cfg, args, client, now)
    last = {p: c[-1].close for p, c in closes.items() if c}
    try:
        broker = make_broker(cfg, state, last, client)
    except LiveNotArmed as e:
        print(e, file=sys.stderr)
        return 2
    rep = engine.run_cycle(cfg, state, broker, closes, now)
    print(f"[{cfg.mode}] {now:%Y-%m-%d %H:%M} UTC")
    for line in rep.lines:
        print("  " + line)
    return 0


def _broker_for_approval(cfg, state):
    client = CoinbaseClient(sandbox=cfg.mode == "sandbox")
    last = {}
    if cfg.mode == "paper":
        pub = CoinbaseClient()
        last = {p: pub.product(p).price for p in cfg.strategy.products}
    return make_broker(cfg, state, last, client)


def cmd_pending(cfg, args) -> int:
    state = State.load(cfg.state_dir)
    props = list(state.proposals.values())
    if args.json:
        print(json.dumps(props, indent=2))
        return 0
    if not props:
        print("no proposals waiting for approval")
    for pr in props:
        print(f"{pr['id']}: {pr['side']} {pr['size']:g} {pr['product']} (~{pr['notional']:,.2f} {pr['quote_currency']}, "
              f"limit {pr['limit']:,.2f}) [{pr['mode']}], expires {pr['expires']}\n    why: {pr['reason']}; "
              f"{pr['current_pct_of_sleeve']:.0%} -> {pr['target_pct_of_sleeve']:.0%} of a {pr['sleeve']:,.2f} sleeve")
    return 0


def cmd_approve(cfg, args) -> int:
    state = State.load(cfg.state_dir)
    if args.id not in state.proposals:
        print(f"no pending proposal {args.id}; run `pending` to see what is waiting", file=sys.stderr)
        return 2
    try:
        broker = _broker_for_approval(cfg, state)
    except (LiveNotArmed, CoinbaseError) as e:
        print(e, file=sys.stderr)
        return 2
    rep = engine.approve(cfg, state, broker, args.id, _now(args), who=args.by or "")
    print(f"[{cfg.mode}] approve {args.id}")
    for line in rep.lines:
        print("  " + line)
    return 0 if rep.orders else 1


def cmd_reject(cfg, args) -> int:
    print(engine.reject(State.load(cfg.state_dir), args.id, who=args.by or ""))
    return 0


def cmd_status(cfg, args) -> int:
    state = State.load(cfg.state_dir)
    print(f"mode {cfg.mode}, kill switch {'ON' if state.killed else 'off'}"
          f"{' (flatten)' if state.flatten_requested else ''}, state dir {state.dir}")
    if cfg.mode == "live":
        problems = live_gate_problems(cfg)
        print("live gate: " + ("armed" if not problems else "NOT armed: " + "; ".join(problems)))
    print(f"keys in environment: {'yes' if keys_present() else 'no'}")
    print(f"bot holdings: {state.holdings or '{}'}" + (f", paper cash {state.cash:,.2f}" if state.cash is not None else ""))
    print(f"day {state.day}, start equity {state.day_start_equity}, peak {state.peak_equity}, "
          f"orders today {state.orders_today}, open orders {len(state.open_orders)}, "
          f"proposals waiting {len(state.proposals)}")
    print("approval: " + ("required for every order" if cfg.needs_approval else "off (orders go straight out)"))
    return 0


def cmd_kill(cfg, args) -> int:
    State.load(cfg.state_dir).kill(args.reason or "manual", flatten=args.flatten)
    print("kill switch ON" + (": the next run sells everything the bot bought" if args.flatten else ": no new buys"))
    return 0


def cmd_resume(cfg, args) -> int:
    State.load(cfg.state_dir).unkill()
    print("kill switch off")
    return 0


def cmd_check(cfg, args) -> int:
    """Read-only: confirm the key signs, list balance currencies and the account's fee tier."""
    client = CoinbaseClient(sandbox=args.sandbox)
    if not client.authenticated and not args.sandbox:
        print("no key in the environment (COINBASE_API_KEY_NAME / COINBASE_API_PRIVATE_KEY)", file=sys.stderr)
        return 2
    bal = client.balances()
    nonzero = {k: v for k, v in bal.items() if v > 0}
    print(f"key works ({'sandbox' if args.sandbox else 'live'}): {len(bal)} accounts, non-zero: {sorted(nonzero)}")
    q = cfg.quote_currency
    print(f"{q} available: {bal.get(q, 0):,.2f}")
    if not args.sandbox:
        fees = client.fee_rates()
        if fees:
            print(f"fee tier: maker {fees[0]:.2%}, taker {fees[1]:.2%} (config assumes taker {cfg.costs.taker_fee:.2%})")
    return 0


def cmd_products(cfg, args) -> int:
    client = CoinbaseClient()
    quote = args.quote or cfg.quote_currency
    rows = [p for p in client.list_products() if p.get("quote_currency_id") == quote and not p.get("trading_disabled")]
    rows.sort(key=lambda p: -float(p.get("approximate_quote_24h_volume") or 0))
    for p in rows[: args.limit]:
        print(f"{p['product_id']:14} price {p.get('price')}  24h vol {float(p.get('approximate_quote_24h_volume') or 0):,.0f} {quote}")
    return 0


def cmd_backtest(cfg, args) -> int:
    series = {}
    for p in cfg.strategy.products:
        f = Path(args.data_dir) / f"{p}_daily_fred.csv"
        if not f.exists():
            f = Path(args.data_dir) / f"{p}.csv"
        series[p] = backtest.load_csv(f)
    print(backtest.report(series, cfg.strategy, cfg.costs, args.split))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="coinbase-trader")
    ap.add_argument("-c", "--config", default=None, help="TOML config (default: built-in paper settings)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run one daily cycle")
    r.add_argument("--candles-dir", help="paper only: read <product>.csv (date,close) instead of the API")
    r.add_argument("--now", help="ISO time to pretend it is (testing)")
    sub.add_parser("status")
    pe = sub.add_parser("pending", help="list proposed orders waiting for approval")
    pe.add_argument("--json", action="store_true")
    for name, hlp in (("approve", "send one proposed order, after re-checking every limit"),
                      ("reject", "drop one proposed order; nothing is sent")):
        a = sub.add_parser(name, help=hlp)
        a.add_argument("id")
        a.add_argument("--by", help="who approved, for the journal")
        a.add_argument("--now", help="ISO time to pretend it is (testing)")
    k = sub.add_parser("kill", help="stop new buys; --flatten also sells the bot's coins next run")
    k.add_argument("--flatten", action="store_true")
    k.add_argument("--reason")
    sub.add_parser("resume", help="turn the kill switch off")
    c = sub.add_parser("check", help="read-only key check: balances and fee tier")
    c.add_argument("--sandbox", action="store_true")
    pr = sub.add_parser("products", help="list tradable spot pairs for a quote currency")
    pr.add_argument("--quote")
    pr.add_argument("--limit", type=int, default=25)
    b = sub.add_parser("backtest")
    b.add_argument("--data-dir", default=str(DATA_DIR))
    b.add_argument("--split", default="2022-01-01")
    args = ap.parse_args(argv)
    cfg = load_config(args.config)
    return {"run": cmd_run, "status": cmd_status, "kill": cmd_kill, "resume": cmd_resume, "check": cmd_check,
            "products": cmd_products, "pending": cmd_pending,
            "approve": cmd_approve, "reject": cmd_reject, "backtest": cmd_backtest}[args.cmd](cfg, args)
