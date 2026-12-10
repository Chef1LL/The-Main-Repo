"""Day-over-day history of per-name delta balance (needed for db_change)."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path


class HistoryStore:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _file(self, day: date) -> Path:
        return self.root / f"{day.isoformat()}.json"

    def save(self, day: date, rows: dict[str, dict]) -> None:
        self._file(day).write_text(json.dumps(rows, indent=1, sort_keys=True))

    def prior_delta_balance(self, symbol: str, before: date, sessions: int = 2) -> list[float]:
        """Delta balance from earlier sessions, newest first."""
        out: list[float] = []
        for f in sorted(self.root.glob("*.json"), reverse=True):
            if date.fromisoformat(f.stem) >= before:
                continue
            row = json.loads(f.read_text()).get(symbol)
            if row and "delta_balance" in row:
                out.append(row["delta_balance"])
            if len(out) >= sessions:
                break
        return out
