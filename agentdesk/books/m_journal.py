"""Book M's table in the engine's SQLite journal.

  m_positions   one row per month: open, closed or skipped (with the reason). The row is what makes a month trade once;
                the open one is restored at startup.
Closed M trades also go into `trades` with book = 'M'.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict

from .month_end import SharePosition

SCHEMA = """
CREATE TABLE IF NOT EXISTS m_positions (
  month TEXT PRIMARY KEY, status TEXT, reason TEXT, updated_ts REAL, data TEXT
);
"""


class MJournal:
    def __init__(self, db: sqlite3.Connection):
        self.db = db
        self.db.executescript(SCHEMA)

    def save(self, month: str, status: str, pos: SharePosition | None, now: float, reason: str = "",
             commit: bool = True) -> None:
        """commit=False leaves the row in the open transaction, for the caller to commit with another write."""
        self.db.execute("INSERT OR REPLACE INTO m_positions VALUES (?,?,?,?,?)",
                        (month, status, reason, now, json.dumps(asdict(pos)) if pos else None))
        if commit:
            self.db.commit()

    def rows(self, since: str | None = None) -> list[dict]:
        """Every month's row, oldest first; `pos` is the position, or None (skipped, or unreadable: `bad`)."""
        out = []
        for month, status, reason, ts, data in self.db.execute(
                "SELECT month, status, reason, updated_ts, data FROM m_positions WHERE month>=? ORDER BY month",
                (since or "",)).fetchall():
            pos, bad = None, False
            if data:
                try:
                    pos = SharePosition(**json.loads(data))
                except (ValueError, TypeError):
                    bad = True
            out.append({"month": month, "status": status, "reason": reason, "updated_ts": ts, "pos": pos,
                        "bad": bad or (status != "skipped" and pos is None)})
        return out

    def get(self, month: str) -> dict | None:
        return next((r for r in self.rows(month) if r["month"] == month), None)

    def open_positions(self) -> tuple[list[SharePosition], list[str]]:
        rows = [r for r in self.rows() if r["status"] == "open"]
        return [r["pos"] for r in rows if not r["bad"]], [r["month"] for r in rows if r["bad"]]

    def total(self, since: str) -> float:
        """Net P&L of the closed months from `since` on (the pause line)."""
        return round(sum(r["pos"].realized - r["pos"].fees for r in self.rows(since)
                         if r["status"] == "closed" and r["pos"]), 2)
