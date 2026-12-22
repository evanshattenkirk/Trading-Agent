"""How much of a session the engine ran (journal.engine_minutes, one row per market minute it was awake for). The Mac
freezes the engine while it sleeps, so a day it slept through looks quiet in the journal: the phone alerts text about
it and the weekly report prints it. Read-only."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date, time, timedelta
from pathlib import Path

from .clock import at_ct, ct, session_date

OPEN, CLOSE, EARLY_CLOSE = time(8, 30), time(15, 0), time(12, 0)
SETTLED_S = 10 * 60          # a session is judged from this long after its close


@dataclass
class Coverage:
    day: date
    ran: int                 # minutes the engine ran
    total: int               # market minutes in the session (so far, with `until`)
    gaps: list[tuple[float, float]]

    @property
    def share(self) -> float:
        return self.ran / self.total if self.total else 1.0

    def missing(self, most: int = 4) -> str:
        """The gaps as "09:12-09:31, 10:05-10:20", the longest `most` of them in time order."""
        top = sorted(sorted(self.gaps, key=lambda g: g[0] - g[1])[:most])
        more = len(self.gaps) - len(top)
        return ", ".join(f"{ct(a):%H:%M}-{ct(b):%H:%M}" for a, b in top) + (f" and {more} shorter" if more else "")


def _days(cfg, key: str) -> set[str]:
    return {str(d) for d in (cfg.get("calendar") or {}).get(key) or []}


def bounds(day: date, cfg) -> tuple[float, float]:
    return at_ct(day, OPEN), at_ct(day, EARLY_CLOSE if str(day) in _days(cfg, "early_close") else CLOSE)


def finished(now: float, cfg, after: date) -> list[date]:
    """Sessions after `after` whose close is SETTLED_S past."""
    out, d, holidays = [], after + timedelta(days=1), _days(cfg, "holidays")
    while d <= session_date(now):
        if d.weekday() < 5 and str(d) not in holidays and bounds(d, cfg)[1] + SETTLED_S <= now:
            out.append(d)
        d += timedelta(days=1)
    return out


def _minutes(journal: Path, day: date) -> set[float] | None:
    if not Path(journal).exists():
        return set()
    try:
        db = sqlite3.connect(f"file:{journal}?mode=ro", uri=True, timeout=5)
        try:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='engine_minutes'").fetchone():
                return set()
            return {r[0] for r in db.execute("SELECT ts FROM engine_minutes WHERE session=?", (str(day),))}
        finally:
            db.close()
    except sqlite3.Error:
        return None


def first_session(journal: Path | str) -> str | None:
    """The first day with saved minutes; days before it weren't measured (the table came with the 2026-12-22 fixes)."""
    try:
        db = sqlite3.connect(f"file:{journal}?mode=ro", uri=True, timeout=5)
        try:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='engine_minutes'").fetchone():
                return None
            return db.execute("SELECT MIN(session) FROM engine_minutes").fetchone()[0]
        finally:
            db.close()
    except sqlite3.Error:
        return None


def session(journal: Path | str, day: date, cfg, until: float | None = None) -> Coverage | None:
    """`day`'s coverage, or None when the journal can't be read right now (that isn't a missed day)."""
    got = _minutes(Path(journal), day)
    if got is None:
        return None
    start, end = bounds(day, cfg)
    if until is not None:
        end = max(start, min(end, until // 60 * 60))
    gaps, ran, t = [], 0, start
    while t < end:
        if t in got:
            ran += 1
        elif gaps and gaps[-1][1] == t:
            gaps[-1] = (gaps[-1][0], t + 60)
        else:
            gaps.append((t, t + 60))
        t += 60
    return Coverage(day, ran, int((end - start) // 60), gaps)
