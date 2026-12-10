"""Persistent bot state (positions, daily P&L anchor, halt flags) and an append-only journal."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from .models import Position

KILL_FILE = "KILL"


@dataclass
class State:
    dir: Path
    positions: list[Position] = field(default_factory=list)
    day: str | None = None                 # ISO date the anchor below belongs to
    day_start_pnl: float = 0.0             # total P&L (realized + unrealized) at the day's first run
    new_today: int = 0
    halted_day: str | None = None          # daily loss limit tripped on this date
    next_id: int = 1

    # ---- persistence -------------------------------------------------
    @classmethod
    def load(cls, path: str | Path) -> "State":
        d = Path(path)
        d.mkdir(parents=True, exist_ok=True)
        f = d / "state.json"
        if not f.exists():
            return cls(dir=d)
        raw = json.loads(f.read_text())
        return cls(dir=d, positions=[Position.from_dict(p) for p in raw.get("positions", [])],
                   day=raw.get("day"), day_start_pnl=raw.get("day_start_pnl", 0.0),
                   new_today=raw.get("new_today", 0), halted_day=raw.get("halted_day"),
                   next_id=raw.get("next_id", 1))

    def save(self) -> None:
        tmp = self.dir / "state.json.tmp"
        tmp.write_text(json.dumps({
            "positions": [p.to_dict() for p in self.positions], "day": self.day,
            "day_start_pnl": self.day_start_pnl, "new_today": self.new_today,
            "halted_day": self.halted_day, "next_id": self.next_id,
        }, indent=2))
        os.replace(tmp, self.dir / "state.json")

    def journal(self, event: str, **data: Any) -> None:
        rec = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "event": event, **data}
        with (self.dir / "journal.jsonl").open("a") as fh:
            fh.write(json.dumps(rec, default=str) + "\n")

    # ---- kill switch -------------------------------------------------
    @property
    def killed(self) -> bool:
        return (self.dir / KILL_FILE).exists()

    def kill(self, reason: str) -> None:
        (self.dir / KILL_FILE).write_text(f"{datetime.now(timezone.utc).isoformat()} {reason}\n")
        self.journal("kill", reason=reason)

    def unkill(self) -> None:
        (self.dir / KILL_FILE).unlink(missing_ok=True)
        self.journal("unkill")

    # ---- book --------------------------------------------------------
    def new_id(self) -> str:
        pid = f"P{self.next_id:04d}"
        self.next_id += 1
        return pid

    def open_positions(self) -> list[Position]:
        return [p for p in self.positions if p.status in ("open", "pending_open", "pending_close")]

    def realized_total(self) -> float:
        return sum(p.realized() for p in self.positions if p.status == "closed")

    def unrealized_total(self) -> float:
        return sum(p.unrealized() for p in self.positions if p.status in ("open", "pending_close"))

    def total_pnl(self) -> float:
        return self.realized_total() + self.unrealized_total()

    def roll_day(self, today: date) -> None:
        if self.day != today.isoformat():
            self.day = today.isoformat()
            self.day_start_pnl = self.total_pnl()
            self.new_today = 0
