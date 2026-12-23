# Round 8: slow, low-cost strategies on ETFs (pre-registration)

Status: **FROZEN 2026-12-23**, committed before any return was computed. Evan asked on 2026-12-23: "find me a strat".
Research only: no book, rule or engine change. The Yahoo price files were already downloaded; only their first and last
dates and row counts had been looked at. Later changes are dated amendments; anything added after a result is seen is a
new, separately labelled variant.

## 1. Why these

About 25 tests so far failed for the same reason: an edge of 0.5 to 5 bp a trade against 1 to 5% of premium in option
costs, or no edge at all. The arithmetic says where to look instead:

- **Cost:** SPY, IEF and TLT shares cost about 1 bp a side and no commission. An edge of 10 to 30 bp a trade survives.
- **Someone must be forced to trade.** Two of the three below rest on pension and index funds that have to rebalance
  on known dates. That is a reason for the edge to exist, not only a pattern.
- **Statistics:** t is about Sharpe x sqrt(years). A Sharpe of 1 needs over four years of unseen data for t = 2.

None of the three has been tested in this repo. (Turn-of-month on SPY alone, G1 in `strategies_new.py`, failed; it
has no bond leg and no signal.) The agent can only go long shares, so each must work without shorting.

## 2. Published evidence read before freezing

- **R1:** Harvey, Mazzoleni & Melone, "The Unintended Consequences of Rebalancing" (NBER w33554, 2025; the 2026
  version was read). S&P and 10-year note futures, 1997-09-10 to 2023-03-17: Sharpe 1.11, t above 4, "close to 1" after
  costs; nothing before 1997. A July 2025 blog replication (quantreturns.substack.com) says SPY/TLT has Sharpe 1.17
  over an unstated sample and that the recent period "is still alive". So the fresh period isn't fully unseen by me.
- **M1:** Hartley & Schwarz, "Predictable End-of-Month Treasury Returns" (2019), 1990-2018: long Treasuries for the last
  3-5 days of the month, Sharpe about 1. A 2025 blog has TLT, 2002-2025, still positive, with a flat stretch 2023-24.
- **T1:** Moskowitz, Ooi & Pedersen, "Time Series Momentum" (JFE, May 2012).

## 3. Data

Yahoo daily bars with dividend-adjusted closes: SPY, IEF, TLT, IWM, EFA, EEM, VNQ, GLD, DBC, BIL; `^IRX` (13-week bill)
for cash; `^SP500TR` and `^TNX` for the pre-ETF placebo. Returns are close to close, total return. Data ends 2026-12-22.
Checks: no missing SPY/IEF/TLT session against each other; closes for the fresh period compared with Robinhood's.

## 4. Rules

**R1, rebalancing pressure (primary).** Everything is known at the close of day t; the position earns day t+1.
1. Track a 60/40 SPY/IEF portfolio. `dev` is its SPY weight minus 60%.
2. *Threshold:* for each d in 0.0, 0.1, ..., 2.5%, reset to 60% after any day with |dev| >= d. `thr` is the average `dev`
   over the 26 versions, measured before the reset.
3. *Calendar:* reset only after the month's last session (D). `cal` is that version's `dev`.
4. Position `w = 0.5 x (-thr / 1.5%) + 0.5 x c`, where `c = -sign(cal)` at the closes of D-4 to D-1, `c = +sign(cal at D-4)`
   at the close of D (the reversal on the first day of the new month), else 0. Capped to [-1, 1].
5. Return: `w x (SPY - IEF)`. Cost 1 bp per leg on every change in w.

The paper's text on the reversal day can also be read one day later; that reading is a sensitivity.

*Long-only form:* hold 50% SPY + 50% IEF and tilt SPY by +w/2, IEF by -w/2. Nothing goes short, and the difference
from an untouched 50/50 is exactly half of R1.

**M1, Treasury month-end.** Buy TLT at the close of D-5, sell at the close of D (five sessions). Return over cash, 1 bp a side.

**T1, trend on nine ETFs** (SPY, IWM, EFA, EEM, VNQ, TLT, IEF, GLD, DBC). At each month's last close, weights are
1 / (60-day volatility), scaled to 100% over all nine; an ETF whose 12-month return is below cash's goes to cash. 2 bp
a side. Judged by its alpha against the same portfolio with no switch, since holding rising assets is not an edge.

## 5. Periods and bar

"Fresh" is after the paper's sample or publication: **R1 from 2023-03-18; M1 from 2019-12; T1 from 2013-01.** "Full" is
everything from the first usable ETF date. t is the smaller of the plain and the Newey-West t (5 lags on daily, 1 on
monthly data). For T1 it's the t of alpha.

**PASS** needs all of:
1. Fresh net t >= 2.13 (one-sided 5%, Bonferroni for three tests).
2. Full net t >= 3.0 (Harvey, Liu & Zhu's bar for a published effect, since the field has tried hundreds).
3. Both halves of the fresh period positive.
4. Still positive in the full and the fresh period when each trade is filled at the **next open** (R1 and M1).
5. R1 and M1: alpha over SPY and IEF positive in the fresh period, so it isn't stock or bond drift.

**PAPER** (worth a paper book, not proven): fails line 1 only, with a fresh mean at least half of the earlier period's.
Fixed now because R1's fresh period is 3.8 years: even at the paper's Sharpe of 1.11, line 1 passes only about half
the time. **FAIL** is anything else.

**Validity:** R1 on 2002-07 to 2023-03-17 must have a gross Sharpe of at least 0.7, or the rebuild is not the paper's
strategy and is debugged before the fresh period is read.

## 6. Reported, never selected from

R1: threshold and calendar parts alone; TLT for IEF; IWM for SPY; uncapped; the later reversal day; cost 0 and 3 bp;
without Sep 2008-Mar 2009, Mar 2020 and Apr 2025; 1988-1997 placebo (expected: nothing); by year. M1: IEF; 3 and 4 days; the
other days of the month. T1: 6-month signal; against SPY. All: Sharpe, worst drawdown, $10,000 account results, correlations.

## Amendment 1 (2026-12-23, after the first run, before any foreign price was downloaded)

The first run gave R1 FAIL, T1 FAIL and M1 PAPER. M1 cleared the PAPER line narrowly (fresh mean 21.6 bp against 20.9
needed), so it gets a replication on data neither the paper nor I have looked at. **This can only take M1 down.**

- **M1-X, other countries' government bonds, local currency:** UK `IGLT.L`, Germany 10.5+ years `EXX6.DE`, Canada
  `XGB.TO`, Australia `VGB.AX`; Yahoo adjusted closes, each fund's whole history. Bond index funds there extend duration
  at month-end too, so a flow effect should show up; a quirk of TLT should not.
- **Statistic:** each month and fund, the mean daily return of the last five sessions minus the mean of the month's
  other sessions; averaged over the funds available; t on the monthly series (smaller of plain and Newey-West, 1 lag).
  Days with a move above 5% are treated as data errors and dropped.
- **Line:** M1 keeps PAPER only if this average is positive with t >= 2.0 over the full history and positive from 2019-12.
- **Also reported:** the same statistic on a par 10-year note repriced from `^TNX` for 1962-1989, before the paper's
  sample; and Robinhood's closes against Yahoo's for SPY, IEF and TLT.
