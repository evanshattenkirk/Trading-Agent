# Momentum break and fair value gap (FVG): results

Rules frozen in `mb_fvg_prereg.md` (commit f3f5df4) before any result. Scripts `mb_fvg.py`, `mb_fvg_posthoc.py`;
numbers in `mb_fvg_results.json` and `mb_fvg_out/`. Run 2026-12-22 in the cloud.

## Verdict (2026-12-22): all five tests FAIL

Real same-day QQQ and IWM quotes, calls, 2016-01 to 2026-10 (1,505 dates; filters 2020-06 on, 1,269 dates):

| Stand-alone entry | Trades | Per trade, mid ± 1c | t | Per trade, taker | Random entries, mid ± 1c | Better than random by (t) |
|---|---|---|---|---|---|---|
| S-MB, momentum break | 4,548 | −4.09% of premium | −4.70 | −4.83% | −4.30% | +0.20% (0.22) |
| S-FVG, first pullback into the gap | 11,402 | −3.13% | −7.87 | −3.73% | −4.24% | +1.11% (2.63) |
| S-BOTH, break that leaves a gap | 3,246 | −2.19% | −2.48 | −2.92% | −4.78% | +2.60% (2.82) |

| Book A | Trades | Per trade, mid ± 1c | Per day (both symbols) | t | Per day, taker |
|---|---|---|---|---|---|
| unfiltered | 5,107 | −$9.76 | −$39.27 | −6.59 | −$46.66 |
| A+MB | 1,528 | −$11.59 | −$13.95 | −5.25 | −$16.56 |
| A+FVG | 3,552 | −$9.94 | −$27.81 | −6.27 | −$33.38 |

- **Neither filter picks better trades.** Both lose less per day only because they trade less: the loss per trade is the
  same or worse. The paired gain over unfiltered A (+$25.32 and +$11.46 a day) is what skipping losing trades buys.
- **The momentum break is no better than a random entry**, on the index (2005-14 −0.63 bp, 2015-20 −0.11 bp) or in
  options. It agrees with HANDOFF's opening-range and noise-boundary rows.
- **The FVG pullback has a small real effect, too small for options.** It beats random entries in options (t 2.63) and
  on the QQQ/IWM price itself it makes +0.48 bp a trade (t 2.17), +1.05 bp for BOTH (t 2.27). At mid with no
  cost at all the option makes −0.06% (t −0.15), and +1.00% (t 1.11) for BOTH; paying 1c each way costs about 3%.
- **Every FVG year is negative** at mid ± 1c, and so is every momentum-break year. BOTH had one positive year (2017,
  +0.75%).
- **Puts** (reported only) lose too: −1.52% (t −1.44), −3.08% (t −6.61), −1.97% (t −2.00).

## Pass bar

| Test | Index > 0 in both periods | t >= 2.33 at mid ± 1c | Taker > 0 | Both halves > 0 |
|---|---|---|---|---|
| S-MB | no | no | no | no |
| S-FVG | yes (+0.23, +0.93 bp) | no | no | no |
| S-BOTH | no (−0.73, +1.24 bp) | no | no | no |
| A+MB | no | no | no | no |
| A+FVG | no (+$1.97, −$1.74 a day) | no | no | no |

## Limits

- **QQQ and IWM, not SPY.** SPY's quotes are on Evan's Mac and its 2020-26 history is spent for book A. SPY's spread is
  smaller against its premium, so its losses would likely be smaller; the no-cost rows above say there is nothing
  significant left to earn even at zero spread.
- **Minute snapshots.** QQQ and IWM bars are built from one price a minute, so highs and lows are understated and more
  bars qualify. Rerunning the index test on closes only raises the signal count (S-FVG 4,532 -> 9,512 in 2005-14)
  and gives the same picture.
- **One definition.** 5-minute bars and the thresholds in the pre-registration. Another timeframe or threshold is a new
  test; with real quotes this negative, a tuned version found on the same data would not be evidence.
- **Book A's modelled 2005-14 result is positive here** (+$7.85 a day, t 2.18; 2015-20 −$5.12) because the
  model now uses the trading-day clock and A's stop is −35%. The real quotes disagree (t −6.59), so it is not a pass.

## Changes after the freeze

- The closes-only index check first filled stops at the stop price, which flattered every entry (random ones made
  +0.5 to +1.3 bp). It now fills at the minute's close. Reported-only; no primary number used it.
- An FVG must be larger than zero (matters only when ATR is zero).
- `mb_fvg_posthoc.py` (underlying move, option at mid) was written after the results. It explains and selects nothing.
- Data: 36 of 2,866 quote files not used (half-days, one session without a parity price in each symbol, and each symbol's
  first session, which has no earlier ATR).
