"""Command line entry point: ``python -m spy_trader <command>``."""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import time
import urllib.request
from dataclasses import replace
from datetime import date, datetime, timezone
from pathlib import Path

from . import engine
from .brokers import LiveNotArmed, live_gate_problems, make_broker
from .config import load_config, resolved_data_source
from .models import MarketContext
from .alpaca import AlpacaClient, keys_present as alpaca_keys_present
from .questrade_rest import QuestradeClient, load_chain_file
from .risk import ET, in_window, utcnow
from .state import State

FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=SP500,VIXCLS"


def _state(cfg) -> State:
    return State.load(cfg.state_dir)


def _gather(cfg, args, client):
    """Return (chain, context) from a chain file, Alpaca market data or the Questrade REST API."""
    s = cfg.strategy
    if args.chain_file:
        chain = load_chain_file(args.chain_file)
        return chain, MarketContext(vix=args.vix, sma=args.sma)
    if isinstance(client, AlpacaClient):
        today = utcnow().astimezone(ET).date()
        spot = client.spot(s.underlying)
        chain = client.chain(s.underlying, today, s.min_dte, s.max_dte, spot * 0.80, spot * 1.0)
        sma = args.sma
        if sma is None and s.trend_sma_days:
            closes = client.daily_closes(s.underlying, s.trend_sma_days)
            if len(closes) >= s.trend_sma_days:
                sma = sum(closes[-s.trend_sma_days:]) / s.trend_sma_days
        return chain, MarketContext(vix=args.vix, sma=sma)
    if client is None:
        raise SystemExit("no market data: pass --chain-file, or run `auth` to set up the Questrade REST API")
    today = utcnow().astimezone(ET).date()
    sid = client.symbol_id(s.underlying)
    spot = client.spot(sid)
    chain = client.chain(s.underlying, today, s.min_dte, s.max_dte, spot * 0.80, spot * 1.0)
    sma = args.sma
    if sma is None and s.trend_sma_days:
        closes = client.daily_closes(sid, s.trend_sma_days)
        if len(closes) >= s.trend_sma_days:
            sma = sum(closes[-s.trend_sma_days:]) / s.trend_sma_days
    return chain, MarketContext(vix=args.vix, sma=sma)


def _client(cfg):
    if resolved_data_source(cfg) == "alpaca":
        if not alpaca_keys_present():
            raise SystemExit("Alpaca data needs APCA_API_KEY_ID and APCA_API_SECRET_KEY in the environment")
        live = cfg.mode == "live" and cfg.live.broker == "alpaca"
        return AlpacaClient(paper=not live, data_feed=cfg.alpaca.data_feed, stock_feed=cfg.alpaca.stock_feed)
    c = QuestradeClient(cfg.questrade.token_file, cfg.questrade.practice)
    return c if c.token_file.exists() else None


def cmd_run(cfg, args) -> int:
    state = _state(cfg)
    if cfg.mode in ("live", "alpaca-paper") and args.chain_file:
        print(f"{cfg.mode} mode needs broker quotes (contract ids differ from the connector's); drop --chain-file",
              file=sys.stderr)
        return 2
    client = _client(cfg) if not args.chain_file else None
    try:
        broker = make_broker(cfg, state, client)
    except LiveNotArmed as e:
        print(e, file=sys.stderr)
        return 2
    now = utcnow() if args.now is None else datetime.fromisoformat(args.now)
    equity = None
    if isinstance(client, AlpacaClient):
        acct_equity = client.equity()          # also checks the keys and that the account can trade
        if broker.real:
            equity = acct_equity               # live: size from the real account
    for line in engine.reconcile(state, broker, cfg, now.astimezone(ET).date()):
        print("  " + line)
    chain, ctx = _gather(cfg, args, client)
    if ctx.vix is None:
        print("note: no --vix given, VIX filter skipped")
    rep = engine.run_cycle(cfg, state, broker, chain, ctx, now, equity=equity, check_hours=not args.ignore_hours,
                           check_age=not args.chain_file)
    print(f"[{cfg.mode}] {now.astimezone(ET):%Y-%m-%d %H:%M} ET  SPY {chain.spot:.2f}")
    for line in rep.lines:
        print("  " + line)
    return 0


def cmd_loop(cfg, args) -> int:
    """Run a cycle every ``--interval`` seconds while the exit window is open."""
    errors = 0
    while True:
        state = _state(cfg)
        if state.killed and "flatten" not in (state.dir / "KILL").read_text() and not state.open_positions():
            print("kill switch on and nothing open: stopping")
            return 0
        if in_window(utcnow(), cfg.risk.exit_window_et):
            try:
                cmd_run(cfg, args)
                errors = 0
            except Exception as e:  # keep the loop alive, but stop trading after repeated failures
                errors += 1
                print(f"cycle failed ({errors}): {e}", file=sys.stderr)
                state.journal("error", detail=str(e))
                if errors >= 3:
                    state.kill(f"3 consecutive errors, last: {e}")
                    print("kill switch engaged after 3 consecutive errors", file=sys.stderr)
                    return 1
        time.sleep(args.interval)


def cmd_status(cfg, args) -> int:
    state = _state(cfg)
    print(f"mode {cfg.mode}, kill switch {'ON' if state.killed else 'off'}, state dir {state.dir}")
    if cfg.mode == "live":
        problems = live_gate_problems(cfg, state)
        print("live gate: " + ("armed" if not problems else "NOT armed: " + "; ".join(problems)))
    for p in state.positions:
        if p.status == "closed":
            continue
        print(f"  {p.id} {p.status:13} {p.expiry} {p.short_strike:g}/{p.long_strike:g}P x{p.qty} "
              f"credit {p.entry_credit:.2f} mark {p.last_mark if p.last_mark is not None else '-'}"
              f"{' ref ' + p.pending_ref if p.pending_ref else ''}")
    print(f"realized {state.realized_total():+.2f}, unrealized {state.unrealized_total():+.2f}")
    return 0


def cmd_kill(cfg, args) -> int:
    state = _state(cfg)
    state.kill(("flatten " if args.flatten else "") + (args.reason or "manual"))
    print("kill switch ON" + (": the next run closes every open position" if args.flatten else ": no new entries"))
    return 0


def cmd_resume(cfg, args) -> int:
    _state(cfg).unkill()
    print("kill switch off")
    return 0


def cmd_confirm(cfg, args) -> int:
    pos = engine.confirm(_state(cfg), args.ref, args.price, args.fees, utcnow().astimezone(ET).date())
    print(f"{pos.id} is now {pos.status}")
    return 0


def cmd_cancel(cfg, args) -> int:
    pos = engine.cancel(_state(cfg), args.ref)
    print(f"{pos.id} cancelled ({pos.status})")
    return 0


def cmd_auth(cfg, args) -> int:
    c = QuestradeClient(cfg.questrade.token_file, cfg.questrade.practice)
    c.refresh(args.refresh_token)
    print(f"token saved to {c.token_file} (keep it private; refresh tokens are single use)")
    return 0


def cmd_fetch_data(cfg, args) -> int:
    with urllib.request.urlopen(FRED_CSV, timeout=30) as resp:
        text = resp.read().decode()
    rows = list(csv.reader(io.StringIO(text)))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with out.open("w") as fh:
        fh.write("date,close,vix\n")
        for r in rows[1:]:
            if len(r) == 3 and r[1] not in ("", ".") and r[2] not in ("", "."):
                fh.write(f"{r[0]},{r[1]},{r[2]}\n")
                n += 1
    print(f"wrote {n} rows to {out} (source: FRED series SP500 and VIXCLS)")
    return 0


def cmd_backtest(cfg, args) -> int:
    from .backtest import ModelParams, buy_and_hold, load_series, run_backtest
    series = load_series(args.data)
    start = date.fromisoformat(args.start) if args.start else None
    end = date.fromisoformat(args.end) if args.end else None
    m = ModelParams(vix_to_atm=args.vix_to_atm, skew=args.skew)
    res = run_backtest(series, cfg, m, start, end)
    if not res.days:
        print("no data in range")
        return 1
    out = {"strategy": res.stats(), "by_year": res.by_year(),
           "buy_and_hold_spx": buy_and_hold(series, cfg.risk.account_equity, res.days[0], res.days[-1])}
    if args.trades:
        with open(args.trades, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(res.trades[0]) if res.trades else ["id"])
            w.writeheader()
            w.writerows(res.trades)
    print(json.dumps(out, indent=2, default=str))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="spy-trader", description=__doc__)
    ap.add_argument("--config", default=None, help="TOML config (default: built-in paper defaults)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def data_args(p):
        p.add_argument("--chain-file", help="JSON of Questrade connector get_option_chain pages (see prompts/)")
        p.add_argument("--vix", type=float, help="current VIX level for the VIX filter")
        p.add_argument("--sma", type=float, help="trend-filter SMA, if not fetched from Questrade")
        p.add_argument("--ignore-hours", action="store_true", help="skip the entry/exit time windows (testing)")
        p.add_argument("--now", help="ISO timestamp to treat as now (testing)")

    data_args(sub.add_parser("run", help="one decision cycle"))
    p = sub.add_parser("loop", help="run a cycle every --interval seconds during market hours")
    data_args(p)
    p.add_argument("--interval", type=int, default=300)
    sub.add_parser("status")
    p = sub.add_parser("kill", help="kill switch: block new entries (--flatten also closes everything)")
    p.add_argument("--flatten", action="store_true")
    p.add_argument("--reason")
    sub.add_parser("resume", help="turn the kill switch off")
    for name in ("confirm", "cancel"):
        p = sub.add_parser(name, help=f"{name} a pending approval ticket or live order")
        p.add_argument("ref")
        if name == "confirm":
            p.add_argument("--price", type=float, required=True, help="net per-share fill price")
            p.add_argument("--fees", type=float, default=0.0)
    p = sub.add_parser("auth", help="store a Questrade personal-app refresh token")
    p.add_argument("--refresh-token", required=True)
    p = sub.add_parser("fetch-data", help="download S&P 500 and VIX daily closes from FRED")
    p.add_argument("--out", default="data/spx_vix_daily.csv")
    p = sub.add_parser("backtest")
    p.add_argument("--data", default="data/spx_vix_daily.csv")
    p.add_argument("--start")
    p.add_argument("--end")
    p.add_argument("--vix-to-atm", type=float, default=0.81)
    p.add_argument("--skew", type=float, default=4.5)
    p.add_argument("--trades", help="write closed trades to this CSV")

    args = ap.parse_args(argv)
    cfg = load_config(args.config)
    return {"run": cmd_run, "loop": cmd_loop, "status": cmd_status, "kill": cmd_kill, "resume": cmd_resume,
            "confirm": cmd_confirm, "cancel": cmd_cancel, "auth": cmd_auth, "fetch-data": cmd_fetch_data,
            "backtest": cmd_backtest}[args.cmd](cfg, args)
