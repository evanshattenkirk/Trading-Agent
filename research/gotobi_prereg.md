# G1/G2: the gotobi effect in USD/JPY (pre-registration)

Status: **FROZEN 2026-12-21**, committed before any USD/JPY price file was downloaded or any script written. Evan asked
about it on 2026-12-21 ("Wb the gotobi principle"). Research only: no book, rule or engine change. Any later change is
an amendment with its own date; anything added after a result is seen is a new, separately labelled variant.

## 1. The idea, and what is already known

Gotobi days are the 5th, 10th, 15th, 20th, 25th and 30th, when Japanese companies settle bills. Importers buy dollars
from their banks at the bank's daily rate, set from the market at 09:55 Tokyo time (JST). The claim: USD/JPY drifts up
into 09:55 on those days and gives some of it back afterwards.

Published evidence, read before freezing this file:
- arXiv 2301.13204 (EBS data, 2018-2020): long 03:00 -> 09:55 JST on gotobi days, Tuesday-Friday, had
  profit factor 1.46 over 185 trades net of an unstated spread. Short 09:55 -> 12:00, taken only when the trade was
  ahead at 09:00, had 2.09 over 113. No t-stats and no out-of-sample test.
- Ito & Yamada, NBER w22820 (1999-2013): price rises into the fix and reverses; returns are larger on gotobi days. The
  five-minutes-each-side trade averages about 1.8 bp, "slightly above" the bid-ask cost.
- Krohn, Mueller & Whelan, Bank of Canada SWP 2021-48 (1999-2019): the dollar rises before the Tokyo fix and falls
  after it on all days. Negative after the full quoted spread for most windows; weaker since 2013.

So the years to 2020 are not fresh evidence. **2021 onward is**, and it has its own line in the bar.

## 2. Rules

All times are JST (UTC+9, no daylight saving).

- **Gotobi day:** calendar days 5, 10, 15, 20, 25 and 30 of each month, plus the last day of February. If that date
  is a weekend, a Japanese national holiday, or a bank holiday (31 December, 1-3 January), it moves to the
  **previous** business day (the published rule). Duplicates count once.
- **Trading days:** Tuesday-Friday Tokyo business days. At 03:00 JST on a Monday the market is shut.
- **G1 (primary):** buy USD/JPY at 03:00, sell at 09:55.
- **G2 (secondary, the published fade):** on the same days, only if the 09:00 price is above the 03:00 price, sell at
  09:55 and buy back at 12:00.
- No stop, target, trend filter or sizing rule. Everything the rules use is known at entry.
- **Price at a time:** the open of that minute's bar, or of the first bar within the next 5 minutes. If there is none,
  the day is skipped and counted.
- **Return:** in bp of the entry price, signed by direction. No overnight interest is credited or charged.

## 3. Data

- **HistData.com USD/JPY 1-minute bars** (bid prices), 2001 to the latest month posted. Stamps are documented as EST
  without daylight saving, so JST = stamp + 14 h.
- **HistData.com USD/JPY ticks** (bid and ask), for February, May, August and November of each year from 2015: the
  median quoted spread within 5 minutes either side of 03:00, 09:55 and 12:00 JST.
- **Japanese holidays:** the Cabinet Office's official CSV.
- **Clock check (run validity, not part of the bar):** US payrolls come out at 08:30 New York time on most first
  Fridays. For each year, separately for US winter and summer time, the minute from 06:00 to 10:59 (stamp) with the
  largest mean absolute 1-minute move on first Fridays must be 08:30 in winter and 07:30 in summer, give or take one
  minute. A year-season that fails is shifted by the whole number of hours the check shows, and reported. If the check
  doesn't point to a whole hour, that year-season is dropped and reported.

## 4. Costs (round trip)

Evan's agent can't trade any of these today: Robinhood's agent tools cover shares, options and crypto. By hand, he can
trade the standard yen future (6J) in the Robinhood app.

- **6J future:** one tick of spread ($6.25) plus 2 x ($0.75 commission + $1.60 exchange + $0.02 NFA) = **$10.99** per
  12.5 million yen contract, about 1.4 bp at 162. Converted to bp at each trade's own price. Today's costs are applied to every year.
- **M6J micro future** ($10,000; not on Robinhood, available at IBKR and others): one 0.01 yen tick plus
  2 x ($0.75 + $0.24 + $0.02) = $2.02. About 2.6 bp.
- **Spot:** half the median quoted spread at entry plus half at exit, for the trade's year. Out-of-sample only.
- **FXY shares** (the only yen product the agent can trade in shares) are judged on hours: the G1 window is
  13:00-19:55 New York time in winter and 14:00-20:55 in summer, so the exit falls after the 16:00 close.

## 5. Periods and pass bar

- **In-sample:** 2001-2014. **Out-of-sample:** 2015 to the end of the data. **Fresh:** 2021 to the end of the data.
- **t** is the smaller of the plain t and the Newey-West t with 1 lag, on trades.
- **G1 passes only if all five hold:**
  1. In-sample mean > 0 after 6J costs.
  2. Out-of-sample t >= 2.33 after 6J costs.
  3. Out-of-sample mean > 0 after M6J costs (the size that fits the account).
  4. Fresh-period mean > 0 after 6J costs.
  5. It is a gotobi effect: out-of-sample, gotobi days beat the other Tuesday-Friday Tokyo business days in the same
     window with Welch t >= 1.65. Otherwise it is only the yen's trend or the ordinary fix pattern.
- **G2** has the same bar with t >= 2.58 in line 2, because it is the second test. Its comparison days are non-gotobi
  days that meet the same 09:00 condition.

## 6. Sensitivities (reported, never selected from)

Next-business-day roll instead of previous; no roll (only dates that are themselves business days); month-end business
day added; Mondays included with entry at 07:00 JST; other G1 entries (00:00, 05:00, 07:00, 08:00, 09:00, 09:30); G2
without the 09:00 condition; G2 exits at 10:30 and 11:00; the same rules on non-gotobi days; by calendar date (5th,
10th, ...); by year; zero cost.

## 7. What follows

- **Pass:** Evan decides whether to go further. It would need a venue the agent doesn't have, so nothing is built on a pass.
- **Fail:** dropped, with the result committed.

## Amendment 1 (2026-12-21, after the clock check, before any return, average or trade was computed)

The clock check shows HistData's documentation is wrong: the stamps are **New York time with daylight saving**, not
fixed EST. All 26 summers put payrolls at 08:30 on the stamp, and so do 22 of the 26 winters. Section 3's shift rule
already corrects the summers by one hour.

Four winters were inconclusive (2001 08:50, 2002 09:22, 2023 10:00, 2025 08:33): two to five first Fridays each, where
one large move elsewhere wins. Dropping them would throw away two recent winters for no data reason, so a second check
decides them: the currency week opens on Sunday and closes on Friday at 17:00 New York. If the year-season's median
first bar after a weekend and median last bar before one are both within 2 minutes of 17:00 on the stamp, it is on the
New York clock and is kept. Otherwise it is dropped as before. 2023 and 2025 pass (17:00 and 16:59); 2001 and 2002
fail and their winters are dropped (in-sample only).

The spread sample converts stamps the same way.
