# Momentum break and fair value gap (FVG): pre-registration

Status: **FROZEN 2026-12-22, before any result.** Evan, 2026-12-22: "Can we add momentum break and FVG logic?" The
definitions are Claude's reading (posted in the thread the same day); a correction from Evan is a dated amendment.
Research only: no engine, config or strategy change. Script: `research/mb_fvg.py`. A pass is a proposal for Evan.

## 1. Prior evidence

- HANDOFF section 8: opening range breakout t 1.94 / 0.94 / −0.17 and noise-boundary momentum 4.07 / 1.34 / −0.99
  (2005-14 / 2015-20 / 2025-26): breakout-type momentum faded.
- FVG: nothing in this repo. Two public tests with a placebo found gaps no better than random zones
  (mql5.com/en/blogs/post/783036: 60.4% v 59.1% held, z 1.2; tradingview.com/script/Kbq3WncE: pooled −0.04 points).
- Book A has no edge on real SPY quotes and its SPY holdout (2020-06..2026-09) is spent (`book_a_variants.md`).
So the prior is a fail, and every signal is compared with random entries.

## 2. Signals (5-minute RTH bars; long side; the short side is the exact mirror)

ATR = mean high−low of the 14 completed 5-minute bars before the bar being judged (the first bars of a day use the
prior session's last bars). A signal is known only when its last bar has closed.

- **MB, momentum break:** close > the highest high of the previous 12 bars of the same session (at least 6 needed, so
  from 10:05 ET); body (close − open) ≥ 1.0 × ATR; close in the top quarter of the bar's range.
- **FVG:** three bars of one session with low[3] − high[1] ≥ 0.25 × ATR. Zone = high[1]..low[3]. It dies when a
  1-minute close is below high[1], or 60 minutes after bar 3 closed.
- **BOTH:** an FVG whose middle bar is an MB.

## 3. Five primary tests

**As filters on book A** (engine unchanged at main 0b7e92e: MACD, RSI, strikes, −35% stop, scale-outs, risk limits;
crew off; 1m trigger only, as in every 1-minute replay):
1. **A+MB:** A may enter only within 30 minutes after a long MB.
2. **A+FVG:** A may enter only while a long FVG is alive.

**As stand-alone entries**, one position at a time per test, entries 10:05-15:00 ET, one trade per signal:

3. **S-MB:** buy after the MB bar closes. Stop: the MB bar's low.
4. **S-FVG:** buy at the first 1-minute bar after bar 3 that trades down to low[3] or lower and closes at or above
   high[1]. Stop: the middle bar's low.
5. **S-BOTH:** S-FVG's entry and stop on BOTH gaps.

Stop distance is at least 0.5 × ATR. Target 2 × the stop distance. Time exit after 60 minutes, and at 15:40 ET. All
are measured on the underlying. The instrument is one 0DTE call at the listed strike nearest spot.

## 4. Data

- **Stage 1, underlying:** S&P 500 CFD 1-minute bars 2005-01..2020-05 (`fetch_data.sh`, `load_oanda.py`).
  Stand-alone tests in basis points of the index, no option, no cost. Entry at the next minute's open, stop and target
  on 1-minute highs and lows (both in one minute counts as the stop). Filters run through the engine with modelled
  options (prior VIX × 0.80, trading-day clock).
- **Stage 2, real quotes, the judge:** ThetaData 1-minute NBBO, same-day expiry, QQQ (1,523 sessions) and IWM (1,343),
  2016-01..2026-10. Used once before, for round 5's 13:00 iron fly; never for book A or any directional rule.
  The 1-minute path is the put-call-parity spot of each minute's quote row, so a bar's high and low come from six
  minute snapshots and miss the extremes between them. Stage 1 is rerun on closes only to show how much that matters.
  A decision made at minute m fills on the quotes of minute m+1, entry and exit. Sessions whose quotes stop before
  15:55 ET (half-days) are dropped. A trade is skipped when the call has no bid or its spread is above 12% of mid.
  Filters: `book_a_holdout.py`'s engine replay from 2020-06 (QQQ and IWM separately; dates pooled).
- **Fills:** mid1 = mid ± 1c, never worse than the touch; taker = ask in, bid out. Fees $0.04 per
  contract per side.
- **Not SPY:** its 2020-26 quotes are on Evan's Mac and already spent for book A.

## 5. Statistic and pass bar

Stand-alone: return on premium per trade; t clustered by date (both symbols of a date form one cluster). Filters: net
P&L per session date summed over both symbols, sessions without a trade count as 0.

A test passes only if all four hold:
1. Stage 1 mean > 0 in both 2005-14 and 2015-20 (filters: at mid1).
2. Stage 2 t ≥ 2.33 at mid1 (one-sided 0.01 = 0.05 / 5 tests).
3. Stage 2 mean > 0 at taker.
4. Stage 2 mean > 0 at mid1 before and from 2023-01-01.

## 6. Reported, never selected from

- Placebo: for every stand-alone trade, 5 random entry minutes in the same symbol, month and half-hour, same stop
  distance in ATR, same exits. Signal minus placebo, clustered by date (says whether the signal adds anything).
- Short side with puts; each symbol; each year; fills in the same minute; filters v unfiltered A (paired by date).
- Trades a day.

Any other threshold, timeframe, stop or target is a new test with its own pre-registration.
