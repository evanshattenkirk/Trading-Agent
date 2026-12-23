# Momentum breaks and FVGs (show and log only) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Draw momentum breaks and FVG zones on the SPY chart, tag every book A entry with them and compare the tags in the weekly report, without changing a trade.

**Architecture:** One `SetupTracker` in the engine is fed closed 1-minute bars, builds its own 5-minute bars and holds today's breaks and zones. The snapshot and `signal` events carry its state to the page; `Engine.enter` stores its tag on the position; the journal and weekly report read the tag.

**Tech Stack:** Python 3.12, SQLite, vanilla JS, Lightweight Charts 5.2.1 (series primitives and markers), pytest, node's test runner.

**Spec:** `docs/superpowers/specs/2026-12-23-setups-show-and-log-design.md` (Evan approved 2026-12-23, native build)

## Global Constraints
- Neither signal may reach entries, strikes, size, exits, the crew or `Levels`. An error here is logged once and never blocks an entry.
- Rules as in `research/mb_fvg_prereg.md`: lookback 12 bars, at least 6 in the session, ATR 14, body >= 1.0 ATR, close in the top 25%, gap >= 0.25 ATR; break active 30 minutes, zone 60 minutes; bullish only.
- A 5-minute bar with a missing minute makes no signal.
- The `Levels`, strategy and config files stay unchanged.

## Review Focus
- Restart mid-day: today's breaks and zones come back from history, once each (Task 1, 2).
- The first minutes of a day: yesterday's zones are gone, and the ATR carries over (Task 1).
- A saved session or journal from before this change: the page and the report show nothing extra and don't fail (Task 3, 4).
- A zone older than the first bar kept, or ending after the last bar: the box is clipped, not dropped or drawn off the bars (Task 3).
- Two active zones at once: the tag names the one holding the price, else the newest (Task 1).

### Task 1: SetupTracker
**Files:** Create `agentdesk/setups.py`; test `research/tests/test_setups_parity.py`, `tests/test_setups.py`.

**Produces:**
- `SetupTracker.on_1m(b: Bar) -> None`, `.new_session() -> None`
- `.state() -> dict`: `{"mb": [{"t", "from", "end", "px", "lvl"}], "fvg": [{"t", "from", "end", "bot", "top", "tap", "broken", "mb"}]}`. `t` = start of the breakout or middle bar, `from` = when it became known, `end` = when it stops counting, all epoch seconds.
- `.tag(now: float, px: float) -> dict | None`: `{"mb": bool, "mb_age_min", "fvg": bool, "zone": [bot, top] | None, "fvg_age_min", "in_zone": bool, "tapped": bool}`; None before 14 ranges are known.

- [ ] Parity test: on 200 random sessions (with a prior session for the ATR) the tracker's breaks, zones, first pullbacks and per-minute `mb`/`fvg` flags equal `mb_fvg.momentum_breaks`, `fvgs`, `signals` and `allowed`.
- [ ] Unit tests: a hole makes no signal; the new day clears zones and keeps the ATR; no tag before 14 ranges; the zone holding the price wins.
- [ ] Run both, see them fail; implement; see them pass; commit.

### Task 2: Engine, position and journal
**Files:** Modify `agentdesk/engine.py`, `agentdesk/exits.py` (`Position.setups: dict | None`, in `to_dict`), `agentdesk/journal.py` (`trades.setups TEXT`); test `tests/test_setups.py`.

**Consumes:** Task 1. **Produces:** `snapshot()["setups"]`, `signal` event key `setups`, `pos["setups"]`, `trades.setups`.

- [ ] Tests: an entry carries the tag and the journal row stores it; an old journal file gains the column; a restart and a sleep refill rebuild the same state as an unbroken run; a tracker that raises on every call changes no trade and logs one warning; a simulated day has identical trades with the tracker working and raising.
- [ ] Run, see them fail; implement through one guarded helper `Engine._observe(method, *args)`; pass; commit.

### Task 3: Chart, position card and Activity
**Files:** Modify `agentdesk/web/panel.js` (`zoneSpan(bars, start, end) -> [first, last] | null`, `setupNote(tag) -> string`), `app.js`, `index.html` (legend), `styles.css` (`--fvg`, both themes); test `tests/web/panel.test.js`.

- [ ] Tests: `zoneSpan` clips to the bars kept and works on 144t bars; `setupNote` for both, one, none and a missing tag (empty string).
- [ ] Implement: a series primitive draws the boxes from times worked out once per update; `MB` is a neutral circle marker on the bar that closed the break. `session` clears both.
- [ ] Pass; commit.

### Task 4: Weekly report and docs
**Files:** Modify `reporting/weekly_quant.py` (`setups_split(trades) -> dict`, one line in book A's section), `CLAUDE.md`; test `tests/test_weekly_quant.py`.

- [ ] Tests: counts, win rate and mean per group; untagged trades are left out; a journal without the column still reports.
- [ ] Implement; pass; commit.

### Task 5: Check and ship
- [ ] Run the simulator and look at 1m, 5m, 15m and 144t, a trade card and the review page, in both themes.
- [ ] `python -m pytest -q tests research/tests`; one fresh review of the branch; pull request.
