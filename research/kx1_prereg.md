# KX1: Cboe KPI binaries priced against Kalshi's markets on the same number (pre-registration)

Frozen 2026-12-14, before any Cboe KPI binary price has been read by this project. Evan picked this test on
2026-12-14 (thread "Find new arbitrage opportunities"). Paper and read-only: no order tool on any venue, no
strategy change in the engine.

## 1. Idea

Cboe's KPI binary options (listed 2026-11-24, traded on Robinhood, no Cboe or Robinhood fees through 2026-12-31)
and Kalshi's company KPI markets settle on the **same reported figure** for three KPIs. Kalshi's markets are older
and liquid (its Q3 2026 Robinhood funded-customers event traded about 204,000 contracts); the Cboe market is new.
If the Cboe prices are off Kalshi's, the gap is either a riskless lock (two legs that together pay at least $1
whatever is reported) or a cheap Cboe leg measured against a liquid reference price.

Round 6 found Kalshi's own prices fair (PM1-PM6) and its maker edge to be adverse selection, so Kalshi is used here
only as the reference and as the hedge leg, at its ask plus its fee.

## 2. Pairs (frozen)

`research/kx1_pairs.json`. u is the precision of the company's press release for that KPI.

| Pair | Cboe root (scale) | Kalshi event | u | Report |
|---|---|---|---|---|
| HOOD funded customers, Q4 2026 | KCHOD (#m) | KXHOODA-28JANFUNDED (in 2026) | 0.1m | HOOD Q4 2026 |
| HOOD Gold subscribers, Q4 2026 | KEHOD (#m) | KXHOODA-27FEBGOLDSUBS (fiscal 2026) | 0.1m | HOOD Q4 2026 |
| Meta daily active people, Q4 2026 | KCMET (b) | KXMETAA-28JANDAP (in 2026) | 0.01b | META Q4 2026 |
| HOOD funded customers, Q1 2027 | KCHOD | KXHOOD-27APRFUNDED | 0.1m | HOOD Q1 2027 |
| HOOD Gold subscribers, Q1 2027 | KEHOD | KXHOOD-27APRGOLDSUBS | 0.1m | HOOD Q1 2027 |
| Meta daily active people, Q1 2027 | KCMET | KXMETA-27APRDAP (March average) | 0.01b | META Q1 2027 |

- The Cboe expiry used for a pair is the first Cboe expiry after the quarter's end (2026-12-31 for Q4, 2027-03-31
  for Q1).
- Kalshi's two annual 2026 events (funded customers, DAP) don't say "Q4" in their rules. The year-end count and
  the December average are the figures the Q4 release prints; scoring checks this against Kalshi's settled
  result, and a pair whose Kalshi result disagrees with the reported figure is reported and dropped.
- A pair can be added only by a dated commit to this file and the pairs file made before that pair's first
  quote is logged (for example a new Kalshi event on one of these KPIs, or Kalshi listing a market on any other
  Cboe KPI for the same quarter). Nothing is removed.

## 3. Quotes

- Source: Cboe's public delayed quotes (`cdn.cboe.com/api/global/delayed_quotes/options/<ROOT>.json`) for all 109
  roots in Cboe's Day-1 listing (`research/kpi_roots.json`; KP1 Stage 2 reads the same snapshots), and Kalshi's
  public API (`/markets?event_ticker=`) for the six events. Recorder: `research/kx1_quotes.py`, run by launchd
  `com.agentdesk.kpi` on the Mac (Cboe refuses cloud servers).
- Snapshots: every weekday at 14:30 and 14:50 CT (both venues), plus hourly at :30 from 08:30 to 13:30 CT for roots
  with an expiry in the next 5 calendar days (KP1's hourly rule). The raw JSON of every reply is kept.
- Usable quote: two-sided, size >= 10 on the side bought. Delayed quotes are treated as fillable; this is why a
  trade must hold on two snapshots (section 4).

## 4. Rules

Notation: K = Cboe strike in the KPI's scale; the Cboe call pays $1 if the reported figure V >= K, the put if
V < K (Cboe specification; V is the press-release figure, truncated to 3 decimals). Kalshi "Above X" pays $1 if
Kalshi's figure is > X. Kalshi's figure may come from a data vendor with more digits than the release, so the two
venues can read V differently by up to u.

Costs per contract: Kalshi taker fee = (0.07 x 10 x P x (1 - P) dollars, rounded up to the next cent) / 10 for a
10-contract order at price P; Cboe/Robinhood fee $0 through 2026-12-31 and $0.02 from 2027-01-01 until Robinhood publishes its fee,
then the published fee. Kalshi interest on positions is ignored.

**KX1-L, locks.** A lock is a Cboe leg plus a Kalshi leg that pay at least $1 together under any V, with a
margin for the venues reading V differently:
- (a) Cboe call K + Kalshi NO on "Above X", with X >= K.
- (b) Cboe put K + Kalshi YES on "Above X", with X <= K - 2u.
Cost = Cboe ask + Kalshi ask + both fees. A lock counts if cost <= $0.99 on both the 14:30 and the 14:50 CT
snapshot of the same day, both legs usable on both; its locked profit is $1 minus the cost at the higher of each
leg's two asks. At most one counted lock per (Cboe contract, Kalshi market, day). 10 contracts.

**KX1-R, relative value.** Kalshi's fair P(V >= K) is the linear interpolation of Kalshi YES mids at
x = K - u/2 between the two Kalshi strikes that bracket it, both quoted two-sided and at most 4u apart (no
extrapolation; otherwise no fair value). Let h = half the Kalshi spread at the two bracketing strikes (the larger).
Buy the Cboe call if fair - call ask >= 0.05 + h; buy the Cboe put if (1 - fair) - put ask >= 0.05 + h. The
condition must hold on both snapshots of a day, fill at the higher ask; only the first qualifying day per
(contract, side); 10 contracts; held to settlement, no hedge.

## 5. Scoring and verdicts

Settlement: Cboe legs on the press-release figure (checked against Cboe's KPI Settlement Values page); Kalshi legs
on Kalshi's own settled result. Script: `research/kx1_score.py`.

- **KX1-L passes** (worth doing by hand) if, over the pairs above, counted locks occur on at least 3 different days
  in at least 2 of the 4 company reports, the mean locked profit is >= $0.03 per contract, and no counted lock
  loses money at settlement. A lock that loses at settlement means the venues read different figures: the result
  is then FAIL whatever else holds.
- **KX1-R** is reported, not passed, on these four reports: trades, mean P&L per contract, t clustered by company
  report, both halves, and the Brier score of the Cboe mid against the Kalshi fair value over every strike with
  both (one row per strike per report, last 14:50 CT snapshot). It earns a pre-registered follow-up only if mean
  P&L > 0 and the Kalshi Brier is lower than Cboe's; passing then needs at least 8 company reports with
  t >= 2.33 and both halves > 0.
- Also reported: Cboe spreads and sizes by root and day, and the share of snapshots in which each Cboe strike had
  a usable quote.
- **Kill:** if after both Q4 2026 reports there is no counted lock, and the median |Cboe mid - Kalshi fair| is
  below the median Cboe half-spread, stop recording for KX1 (the job stays if KP1 Stage 2 uses it).

Execution would be by hand on both venues if anything passes: neither is reachable through this project's
Robinhood MCP tools, and nothing here places an order.
