"""Persistent bot state (paper book, daily anchor, equity peak) and an append-only journal."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

KILL_FILE = "KILL"


@dataclass
class State:
    dir: Path
    day: str | None = None
    day_start_equity: float | None = None
    orders_today: int = 0
    peak_equity: float | None = None
    halted_day: str | None = None
    cash: float | None = None                                   # paper mode only
    holdings: dict[str, float] = field(default_factory=dict)    # base currency -> amount the bot bought
    open_orders: dict[str, dict] = field(default_factory=dict)  # order id -> {product, side, applied}
    proposals: dict[str, dict] = field(default_factory=dict)    # proposal id -> proposed order awaiting approval

    @classmethod
    def load(cls, path: str | Path) -> "State":
        d = Path(path)
        d.mkdir(parents=True, exist_ok=True)
        f = d / "state.json"
        if not f.exists():
            return cls(dir=d)
        raw = json.loads(f.read_text())
        return cls(dir=d, **{k: v for k, v in raw.items() if k in cls.__dataclass_fields__ and k != "dir"})

    def save(self) -> None:
        data = {k: getattr(self, k) for k in self.__dataclass_fields__ if k != "dir"}
        tmp = self.dir / "state.json.tmp"
        tmp.write_text(json.dumps(data, indent=2))
        os.replace(tmp, self.dir / "state.json")

    def journal(self, event: str, **data: Any) -> None:
        rec = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "event": event, **data}
        with (self.dir / "journal.jsonl").open("a") as fh:
            fh.write(json.dumps(rec, default=str) + "\n")

    # ---- kill switch -------------------------------------------------
    @property
    def killed(self) -> bool:
        return (self.dir / KILL_FILE).exists()

    @property
    def flatten_requested(self) -> bool:
        return self.killed and (self.dir / KILL_FILE).read_text().startswith("flatten")

    def kill(self, reason: str, flatten: bool = False) -> None:
        (self.dir / KILL_FILE).write_text(("flatten " if flatten else "") + f"{datetime.now(timezone.utc).isoformat()} {reason}\n")
        self.journal("kill", reason=reason, flatten=flatten)

    def unkill(self) -> None:
        (self.dir / KILL_FILE).unlink(missing_ok=True)
        self.journal("unkill")

    def roll_day(self, today: date, equity: float) -> None:
        if self.day != today.isoformat():
            self.day = today.isoformat()
            self.day_start_equity = equity
            self.orders_today = 0
        self.peak_equity = max(self.peak_equity or equity, equity)
