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
    if not cfg.questrade.account_number:
        out.append("[questrade] account_number is empty")
    if state.killed:
        out.append("kill switch is on")
    return out


def make_broker(cfg: TraderConfig, state: State, client=None) -> Broker:
    if cfg.mode == "paper":
        return PaperBroker(cfg)
    if cfg.mode == "approval":
        return ApprovalQueueBroker(cfg, state.dir / "approval_queue")
    problems = live_gate_problems(cfg, state)
    if problems:
        raise LiveNotArmed("live mode refused: " + "; ".join(problems))
    from .questrade_live import QuestradeLiveBroker
    if client is None:
        raise LiveNotArmed("live mode needs a Questrade REST client")
    return QuestradeLiveBroker(cfg, client)
