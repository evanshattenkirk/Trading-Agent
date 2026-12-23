# Book M (month-end Treasuries): design

Date: 2026-12-23. **Status: approved by Evan, 2026-12-23** ("Build it, fill in missed trades"). Evan chose "Build it, $5,000 in paper" on 2026-12-23.
Evidence: `research/round8.md`, test M1 (graded PAPER: worth paper
trading, not proven).

**Why build it:** to see whether the month-end effect still pays, and how close a real order near the close gets to the
closing price the backtest assumed. A live version would depend on both.

## 1. The rule (what M1 tested, nothing added)

- **Buy** TLT near the close five sessions before the month's last session. **Sell** near the close of the last session.
- No stop, no profit target, no filter, no crew vote. One trade a month, long shares only.
- $5,000 of whole shares (about 62 at $80). The size doesn't grow or shrink with results.
- Example: December 2026 buys at the close on Wednesday Dec 23 and sells at the close on Thursday Dec 31.

## 2. How it trades

- **Time:** 15:58 ET (14:58 CT), or 12:58 ET on a half-day. The research used the closing price; this is as near as the
  engine gets while leaving a minute to retry.
- **Fill:** buys pay the ask + 0.01%, sells get the bid − 0.01%, from a quote under 5 seconds old. This is F1's paper
  broker, unchanged. Failed quotes are retried until the close.
- **Fill check:** the next session, the book saves the official closing price next to each fill. That gap is the cost
  figure this book exists to measure.
- **If the Mac was asleep or the engine was off** at the buy or the sell: the book fills in that side from the official
  closing price plus 0.01% cost, marked "booked from the close". The dates are fixed in advance, so this uses no
  hindsight. Those sides count for "does the effect pay" and never for "how good are the fills". Without this, the
  Mac's sleep (the engine ran 27% of session minutes on Dec 9-21) would lose many of the 12 trades a year.
- **First trade:** December 2026. The engine can't be updated before today's close, so its buy is booked from the
  official close on Dec 23. This was fixed before that close was known.
- An entry that a halt, a pause or the risk cap blocked stays skipped. It is never filled in later.

## 3. Limits

| Limit | Value | Why |
|---|---|---|
| Counts toward the $2,500 open-risk cap | $250 while open | 5% of the stake; the worst month since 2002 lost 4.1%. Counting all $5,000 would mean it could never trade. For about six sessions a month the other books have $250 less room. |
| Pauses itself | Down $500 in total since its start | 10% of the stake. The worst losing stretch since December 2019 was 8.4%, and 12.0% since 2002. It takes no new trade until Evan says so. An open trade still sells on its date. |
| Daily loss limit | None | It trades once a month; a daily limit would add a stop the research didn't test. |

`paper_only: true` is enforced as for the other books. The kill switch, an account-wide halt and the dashboard's Flatten
button sell it. Book A's own halt and a stale SPY quote don't touch it. It is kept overnight and at shutdown, as E and F2
are. Three errors in a row halt and sell this book only, as for F2, but a failed quote or price
read never counts as one, even when an order is due: it is retried until the close, and a trade it blocks is booked from
the official close. (Clarified while building: otherwise three failed quotes at the sale would halt the book and close
it at an old price.)

## 4. Approaches considered

1. **Its own small book beside E and F2 (chosen).** Same saved positions, dashboard row and halts as the other books
   that hold for days, so a later live version starts from tested parts. Most code of the three.
2. **Inside F1, which already trades shares.** Less code, but F1 sells everything by 15:55 ET, sizes from a stop and has
   a $75 day limit. All three would need exceptions.
3. **A separate monthly script.** Smallest, but no dashboard, no halts and no path to live. It is close to the "Log it
   only" option Evan passed on.

## 5. Parts

- `agentdesk/books/month_end.py`: the rules as pure functions (the month's buy and sell dates from `calendar.holidays`,
  share count, what is due now). A year missing from the calendar means no entry, with a warning.
- `agentdesk/books/m_host.py` and `m_journal.py`: the book, joined through `HostGroup`. Table `m_positions` keeps every
  trade, including skipped months and the reason. Closed trades also go to `trades` with book `M`.
- Config: `books.M_month_end`, with every number above.
- Dashboard: a row on the book strip and in the positions list with the sell date. TLT gets no markers on the SPY chart.
- `python -m agentdesk m-report`: each month's result before and after the interest the cash would have earned (the
  backtest is measured after it), the fill gap to the close, and which sides were booked from the close.
- The weekly Quant report picks book M up from `trades`. `CLAUDE.md` gets an entry.
- Idle in the simulator, as F2 is.

TLT's monthly distribution goes ex on the first session of the month, outside the trade. None has fallen inside the
window since 2015. If one does, the report flags the month (ex-dates come from Alpaca when `m-report` runs; without an
answer it says they weren't checked).

## 6. Tests written first

Dates (half-days, holidays, a month ending on a weekend, a year boundary); one trade a month across restarts; a missed
buy, a missed sell and a wholly missed month; a blocked entry staying skipped; the cap, the pause line and each halt;
shutdown keeping the position; the other books behaving exactly as before.

## 7. What decides its future

A review after 12 trades (November 2027), or at the pause line. Twelve months can't prove an edge this small: at the
average since December 2019 a year makes about 2.6% of the stake, while a normal year's swing is about 6% either way.
The review asks whether fills cost what the backtest assumed and whether results sit inside its range. Going live
stays Evan's decision, under the same promotion rules as every other book.
