"""Momentum breaks and fair value gaps on SPY, show and log only (Evan, 2026-12-23): drawn on the chart and tagged on
book A's entries. Both failed every test on real option quotes (research/mb_fvg.md), so nothing that trades may read
this module: not entries, strikes, size, exits or the crew.

The rules are the tested ones (research/mb_fvg_prereg.md; research/tests/test_setups_parity.py holds the two together).
5-minute bars, ATR = mean range of the 14 bars before, bullish only:
- break: close above the high of the last 12 bars (at least 6 today), body >= 1 ATR, close in the top quarter;
- gap: the third bar's low is >= 0.25 ATR above the first bar's high. It ends 60 minutes later, or when a 1-minute bar
  closes below it.
"""
from __future__ import annotations

from collections import deque
from datetime import time

from .bars import Bar
from .clock import ct_time, session_date

LOOKBACK, MIN_BARS, ATR_N = 12, 6, 14
BODY_ATR, TOP_FRAC, GAP_ATR = 1.0, 0.25, 0.25
MB_ACTIVE, FVG_LIFE = 30 * 60, 60 * 60
M5 = 300
EARLY_CLOSE = time(12, 0)                  # CT, on the days in calendar.early_close


class SetupTracker:
    """Fed closed 1-minute bars; builds its own 5-minute bars, so the live feed, a restart and a refill after the Mac
    slept all give the same result. A 5-minute bar with a missing or partly seen minute makes no signal."""

    def __init__(self, early_close=()):
        self._early = {str(d) for d in early_close or ()}
        self._partial: set[float] = set()        # minutes the engine saw only part of
        self._ranges: deque[float] = deque(maxlen=ATR_N)     # whole 5-minute bars, carried over from day to day
        self._day = None
        self.new_session()

    def new_session(self) -> None:
        self._cur: list[Bar] = []                # this 5-minute period's 1-minute bars
        self._bars: list[tuple] = []             # today's 5-minute bars: (start, open, high, low, close, whole)
        self.mb: list[dict] = []
        self.fvg: list[dict] = []

    def partial_minute(self, now: float) -> None:
        """The engine started inside this minute: its bar misses the prints from before."""
        self._partial.add(now // 60 * 60)

    def on_1m(self, b: Bar) -> None:
        if str(session_date(b.t)) in self._early and ct_time(b.t) >= EARLY_CLOSE:
            return                               # thin after-hours prints would shrink the next session's ATR
        if session_date(b.t) != self._day:
            self._day = session_date(b.t)
            self.new_session()
        for z in self.fvg:
            if z["from"] <= b.t < z["end"]:
                if b.c < z["bot"]:
                    z["end"], z["broken"] = b.t + 60, True
                elif z["tap"] is None and b.l <= z["top"]:
                    z["tap"] = b.t + 60
        start = b.t // M5 * M5
        if self._cur and self._cur[0].t // M5 * M5 != start:
            self._close()                        # its last minute never came
        self._cur.append(b)
        if b.t + 60 >= start + M5:
            self._close()

    def _close(self) -> None:
        ms, self._cur = self._cur, []
        t, whole = ms[0].t // M5 * M5, len(ms) == 5 and not any(m.t in self._partial for m in ms)
        o, h, l, c = ms[0].o, max(m.h for m in ms), min(m.l for m in ms), ms[-1].c
        prior = self._bars[-LOOKBACK:]
        self._bars.append((t, o, h, l, c, whole))
        if not whole:
            return
        if len(self._ranges) == ATR_N:
            self._signals(t, o, h, l, c, prior, sum(self._ranges) / ATR_N)
        self._ranges.append(h - l)

    def _signals(self, t, o, h, l, c, prior, atr) -> None:
        known = t + M5
        if len(prior) >= MIN_BARS:
            lvl = max(x[2] for x in prior)
            if c > lvl and c - o >= BODY_ATR * atr and h > l and h - c <= TOP_FRAC * (h - l):
                self.mb.append({"t": t, "from": known, "end": known + MB_ACTIVE, "px": c, "lvl": lvl})
        if len(prior) >= 2:
            first, mid = prior[-2:]
            if first[5] and mid[5] and first[0] == t - 2 * M5 and mid[0] == t - M5 \
                    and l > first[2] and l - first[2] >= GAP_ATR * atr:
                self.fvg.append({"t": mid[0], "from": known, "end": known + FVG_LIFE, "bot": first[2], "top": l,
                                 "tap": None, "broken": False, "mb": any(m["t"] == mid[0] for m in self.mb)})

    def state(self) -> dict:
        """Today's breaks and gaps for the chart. `t` = start of the breakout (middle) bar, `from` = when it was known,
        `end` = when it stops counting."""
        return {"mb": [dict(m) for m in self.mb], "fvg": [dict(z) for z in self.fvg]}

    def tag(self, now: float, px: float) -> dict | None:
        """What was active at `now` with SPY at `px`; None until 14 five-minute bars are known."""
        if len(self._ranges) < ATR_N:
            return None
        mb = next((m for m in reversed(self.mb) if m["from"] <= now <= m["end"]), None)
        live = [z for z in reversed(self.fvg) if z["from"] <= now < z["end"]]
        inside = [z for z in live if z["bot"] <= px <= z["top"]]
        z = (inside or live or [None])[0]
        age = lambda x: int((now - x["from"]) // 60) if x else None
        return {"mb": mb is not None, "mb_age_min": age(mb), "fvg": z is not None,
                "zone": [z["bot"], z["top"]] if z else None, "fvg_age_min": age(z), "in_zone": bool(inside),
                "tapped": bool(z and z["tap"] and z["tap"] <= now)}
