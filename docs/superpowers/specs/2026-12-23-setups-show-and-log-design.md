# Momentum breaks and FVGs: show and log only

Status: approved by Evan on 2026-12-23. Evan picked "Show and log only" on 2026-12-23, after all five tests of these
signals failed on real option quotes (`research/mb_fvg.md`).

## Why
Evan wants to see momentum breaks and fair value gaps while the desk trades. The tests used QQQ and IWM quotes, not SPY,
so tagging book A's SPY paper entries also builds the evidence that is missing.

## Goals
- Both signals on the live SPY chart and on the after-hours page.
- Every book A entry stores whether a break or a gap was active at that moment.
- The weekly Quant report compares book A's trades with and without each one.

## Never
- Neither signal affects a trade: not entries, strikes, size, exits, crew votes or crew tweaks. They stay out of
  `Levels`, because strike selection reads it.
- An error in this code is logged and never blocks an entry.

## The signals (as tested, `research/mb_fvg_prereg.md`)
5-minute regular-hours bars. ATR = the mean high-to-low range of the 14 bars before.
- **Momentum break:** a close above the high of the last hour (12 bars, at least 6 in the session), a body of at least
  1 ATR, and a close in the top quarter of the bar. Active for 30 minutes.
- **FVG:** the third bar's low is above the first bar's high by at least 0.25 ATR. The zone is that gap. It ends when a
  1-minute bar closes below its bottom, or after 60 minutes.
- Bullish only, because book A buys calls only.

## What Evan sees
- **FVG:** a shaded box from the gap's middle bar to where the zone ended (or now), labelled `FVG`. An active zone is
  brighter; an ended one is faded.
- **Momentum break:** a small dot labelled `MB` above the bar, in a neutral colour so it can't be read as a trade arrow.
- Both on the 1m, 5m, 15m and 144t views. The legend names both.
- **Activity line and position card** of a book A entry: for example `momentum break 12 min ago · FVG 688.10-688.42 active`.
- **Weekly report:** book A's trades, win rate and average P&L for break / no break and gap / no gap, with a note that
  under 50 trades is anecdote.

## How it's built
- `agentdesk/setups.py`, `SetupTracker`: takes closed 1-minute bars, builds its own 5-minute bars from them and holds
  today's breaks and zones. The engine feeds it where bars close, at warm-up and after a sleep refill, so a restart
  rebuilds the day.
- A 5-minute bar with a missing minute, or the minute the engine started in, makes no signal, so a restart can't fake a gap.
  A price-feed drop of a few seconds can still move a bar's edge, as it does for the engine's own bars.
- The snapshot and the once-a-minute `signal` event carry the list. The chart draws the boxes with the chart library's
  own drawing hook.
- Entry tag: `trades.setups` (JSON, new column): break yes/no and its age, gap yes/no with its zone and age, whether the
  price was inside the zone. Empty for trades from before this and for other books.

## Limits
- The free IEX feed sees about 4% of SPY prints, so highs, lows and gaps can differ by a few cents from another chart.
- Tags describe trades; they don't change the verdict. A filter would need its own pre-registered test.

## Tests
- The tracker gives the same breaks, zones and active minutes as `research/mb_fvg.py` on the same bars.
- Book A's trades in a simulated day are identical with the tracker on, off and raising errors.
- Restart mid-day, a sleep, a data hole, a new day; the journal's new column on an old file; the page's drawing helpers.
- The simulated dashboard, checked by eye on all four views and on the after-hours page.

## Approaches
1. **A small tracker inside the engine (recommended):** one copy of the rules serves the chart, the tag and the report.
2. In the browser: quicker to draw, but entries couldn't be tagged and the rules would exist twice.
3. A nightly job that tags the day's trades: no engine change, but nothing on the live chart.

## Delivery
Its own pull request after #79 (the test results) is merged. Then Evan's usual Mac install, outside market hours.
