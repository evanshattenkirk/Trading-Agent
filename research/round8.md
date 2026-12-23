# Round 8: slow, low-cost strategies on ETFs (results, 2026-12-23)

Rules and pass bar: `round8_prereg.md`, frozen before any return was computed; amendment 1 was frozen after the first run
and before any foreign price was downloaded. Script `round8.py`, numbers `round8_results.json`. Data to 2026-12-21.

## Verdict

| Test | Verdict | Before the paper ended | Fresh years | Full |
|---|---|---|---|---|
| **M1**, long TLT for the last five sessions of the month | **PAPER** (worth a paper book, not proven) | +41.9 bp a month, t 4.00 | **+21.6 bp, t 1.12** (84 months from 2019-12) | +36.1 bp, t 3.88 |
| **R1**, trading ahead of 60/40 rebalancing, SPY vs IEF | **FAIL** | Sharpe 1.20, t 4.99 | Sharpe 0.30, t 0.59 (from 2023-03-18) | Sharpe 1.10, t 5.01 |
| **T1**, 12-month trend on nine ETFs, alpha over no switch | **FAIL** | +2.4%/yr, t 1.14 | +1.0%/yr, t 1.12 (from 2013) | +1.4%/yr, t 1.70 |

All after costs of 1 bp a side (T1: 2 bp). M1 is the return over cash.

## M1: what holds it up

- **It replicates on data the paper never used** (amendment 1). Government bond funds in four other countries, last five sessions
  minus the month's other sessions, bp a day:

| | Full | t | From 2019-12 | t |
|---|---|---|---|---|
| UK, IGLT | +2.7 | 1.75 | +0.9 | 0.32 |
| Germany 10.5+ years, EXX6 | +8.1 | 3.68 | +5.5 | 1.47 |
| Canada, XGB | +5.3 | 4.98 | +7.8 | 3.38 |
| Australia, VGB | +4.0 | 3.61 | +2.7 | 1.37 |
| **Average of the four** | **+5.1** | **4.21** | **+4.2** | **1.89** |

- **It isn't bond drift.** Since 2019-12 TLT lost 4.8 bp on an ordinary day and made 4.8 bp on a window day (Welch t 1.83). Alpha over
  SPY and IEF is +3.7% a year (t 1.52 fresh, 3.11 full).
- **There's a reason for it.** Bond index funds and insurers have to buy longer bonds when indexes reset at month-end.
- **Before 1990 there is nothing** (par 10-year note, 1962-1989: −2.0 bp a day, t −1.5), which fits index-fund flows as the
  cause. It also means the effect depends on those flows continuing.
- Full-sample t of 3.88 clears a Bonferroni bar for all of this repo's roughly 30 tests (about 3.1).

## M1: what counts against it

- **The fresh period alone doesn't prove it** (t 1.12). It cleared the PAPER line barely: 21.6 bp against the 20.9 needed.
- **It has halved** since the paper, and win rate fell from 64% to 49% of months.
- **The last 12 months lost 3.0%** (sum of monthly returns); September 2026 alone lost 3.4%. 2022, 2023 and 2026 are down years.
- **It is small.** $10,000 in TLT for five sessions a month has averaged about $36 a month since 2002 and $22 since 2019-12, on top
  of cash interest. The five worst months lost $350 to $410.
- **Waiting for the next open costs a third** (fresh +14.1 bp, t 0.78). Orders belong near the 16:00 ET close.
- **Paper trading can't settle the statistics.** At the fresh Sharpe of 0.42 it would take about 26 years to reach t 2.13. Paper
  shows whether the fills and the plumbing work; the case for the edge is the history and the other countries.
- IEF did better than TLT in the fresh period (+19.0 bp, Sharpe 0.82, t 2.08), as did the full window over 3 or 4 days. These
  are sensitivities, seen after the fact, so they don't change the rule. IEF is worth logging beside TLT.

## R1: a real edge that faded after publication

The rebuild matches the paper (gross Sharpe 1.31 to 2023-03-17; the paper's futures version has 1.11; nothing in 1988-1997, as the paper
says). It kept working to early 2025 (Sharpe 1.13 in the first fresh half), then lost: Sharpe −0.34 from 2025-02-05. The paper
came out in January-February 2025. 2025 −1.4%, 2026 −3.0%. Costs of 3 bp take the whole fresh result. A crowded trade is one
explanation and bad luck is another; the bar was fixed beforehand, so it fails either way.

## T1: a smoother ride, not an edge

The switch cut the worst drawdown from −20.5% to −10.4% and raised Sharpe from 0.52 to 0.65, but it earned less (3.7% against 4.7% a year
over cash) and its alpha is not significant in any period. The 6-month version is the same.

## Could the FVG signal be saved with shares?

No. From `mb_fvg.md` (PR #79): the pullback made +0.49 bp a trade on QQQ/IWM before costs. That is about 50 cents on $10,000, and
one 1c spread on IWM or QQQ takes most or all of it.

## Checks

- Tests in `tests/test_round8.py`: no look-ahead, the paper's worked example, a planted effect found, noise giving nothing.
- TLT closes against Robinhood's: 84 of 85 month-ends since 2019-11 are identical; 2024-05-31 differs by 8 bp. All 21 daily closes from 2026-11-20
  match for TLT and IEF.
- Changed after the freeze: the reported foreign and pre-1990 rows (amendment 1), and the five-day window slid through the month (in
  the JSON). No rule, period or bar changed.
- From PR #80's review: the next-open rows now deduct cash over the shifted holding days (fresh was +14.4 bp); no verdict changed.
- Not modelled: taxes (short-term gains) and the gap between a 15:55 ET order and the closing price.
