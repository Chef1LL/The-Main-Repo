"""Execution back ends. ``make_broker`` is the only place that can return a live one."""
from __future__ import annotations

import os

from ..config import LIVE_CONFIRM_ENV, LIVE_CONFIRM_VALUE, TraderConfig
from ..state import State
from .approval import ApprovalQueueBroker
from .base import Broker
from .paper import PaperBroker


class LiveNotArmed(RuntimeError):
    pass


def live_gate_problems(cfg: TraderConfig, state: State) -> list[str]:
    out = []
    if cfg.mode != "live":
        out.append('config mode is not "live"')
    if not cfg.live.enabled:
        out.append("[live] enabled is false")
    if os.environ.get(LIVE_CONFIRM_ENV) != LIVE_CONFIRM_VALUE:
        out.append(f'environment variable {LIVE_CONFIRM_ENV} is not set to "{LIVE_CONFIRM_VALUE}"')
    if cfg.live.broker == "questrade" and not cfg.questrade.account_number:
        out.append("[questrade] account_number is empty")
    if cfg.live.broker == "alpaca":
        from ..alpaca import KEY_ENV, SECRET_ENV, keys_present
        if not keys_present():
            out.append(f"{KEY_ENV} and {SECRET_ENV} are not set")
    if state.killed:
        out.append("kill switch is on")
    return out


def make_broker(cfg: TraderConfig, state: State, client=None) -> Broker:
    if cfg.mode == "paper":
        return PaperBroker(cfg)
    if cfg.mode == "approval":
        return ApprovalQueueBroker(cfg, state.dir / "approval_queue")
    if cfg.mode == "alpaca-paper":
        from ..alpaca import AlpacaClient
        from .alpaca import AlpacaBroker
        if client is None or not getattr(client, "paper", False):
            client = AlpacaClient(paper=True, data_feed=cfg.alpaca.data_feed, stock_feed=cfg.alpaca.stock_feed)
        return AlpacaBroker(cfg, client)
    problems = live_gate_problems(cfg, state)
    if problems:
        raise LiveNotArmed("live mode refused: " + "; ".join(problems))
    if cfg.live.broker == "alpaca":
        from ..alpaca import AlpacaClient
        from .alpaca import AlpacaBroker
        return AlpacaBroker(cfg, AlpacaClient(paper=False, data_feed=cfg.alpaca.data_feed,
                                              stock_feed=cfg.alpaca.stock_feed))
    from .questrade_live import QuestradeLiveBroker
    if client is None or not hasattr(client, "symbol_id"):
        raise LiveNotArmed("Questrade live mode needs a Questrade REST client")
    return QuestradeLiveBroker(cfg, client)
