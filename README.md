# AgentDesk

[![tests](https://github.com/evanshattenkirk/Trading-Agent/actions/workflows/tests.yml/badge.svg)](https://github.com/evanshattenkirk/Trading-Agent/actions/workflows/tests.yml)

A multi-book options trading agent, mostly 0DTE SPY options, built on Robinhood's Agentic Trading MCP. Entries, exits and risk are fixed-rule Python. A research crew of Claude "desks" briefs the engine, argues in roundtables and votes on size, but it can only cut risk or propose changes; it never places an order and can't touch size or loss limits.

**Status (November 2026):** paper only. Nothing trades live, and live mode refuses to start until a book is promoted. **No book has shown an edge yet.** Every book that has been tested on real historical option quotes loses money at realistic fills, and the rest are untested or failed their backtests. Five research rounds have run 17 pre-registered tests on real data, including real-quote replays of books E and G, and all 17 failed (see [Evidence so far](#evidence-so-far)). Five are switched off: G (the call calendar) and E2 (book E's calendar leg) after failing on real quotes, B (the iron fly) and C (the opening-range bull put) since 2026-11-09 for having no edge, and D (the iron condor) since 2026-11-10 after a limit-order fill study failed. The books keep running on paper to collect real fills; a book reaches real money only through the promotion ladder below, one book at a time, at one contract.

![AgentDesk dashboard during a live paper session: SPY chart with MACD and RSI, per-book P&L chips, signal gate, book F1's scan, today's trades, and the pixel-art office where the research crew meets](docs/img/dashboard.png)

## Background

Before writing this bot, I spent seven years trading my own taxable Robinhood account with a discretionary value-and-options approach. From May 2019 to Sep 2026 (88 months) that account ran on a nearly fixed capital base. Later savings went to Roth accounts, so this account compounded on its own.

- **9.21x** on invested capital ($10.4k in, $95.8k withdrawn or held), **43.86%** XIRR
- Time-weighted return **52.88%** a year vs **15.15%** for the S&P 500 price index
- Sharpe **1.02**, Sortino **2.41**, information ratio **0.88**; beta **1.78**, alpha about **+28%** a year vs SPY total return
- Max drawdown **−49.75%** (Sep 2022); margin used in 68 of 88 months
- One top-up in Aug 2022, about **5%** of total capital, added a month before that trough

This is the account where I take concentrated risk on purpose; retirement accounts are funded separately at lower risk. AgentDesk is my attempt to translate that playbook into explicit rules an agent can run, under limits the discretionary account never had: a $400 daily loss limit, a $2,500 cap on open risk, and paper trading until a book earns promotion. So far the translation hasn't worked: on six years of real option quotes, the MACD rules as the engine runs them lose money (see [Evidence so far](#evidence-so-far)), which is why every book stays in paper.

*Figures are self-reported from broker statements and not audited. Nothing here is investment advice.*

## What's worth a look

- **An LLM with bounded authority.** Claude desks (Macro, Vol, Quant, Risk, Tape and others) brief before the open and during the day, then vote size 0.5–1.25×. Any vote below 1 cuts size at once. A size-up needs every item on a checklist to pass. Tweaks apply automatically only for whitelisted parameters inside hard bounds; standing changes and new strategies wait for a human to approve them. `agentdesk/crew.py`, `agentdesk/proposals.py`
- **A deterministic core.** Signals, strikes, exits and risk are plain Python rules (`strategy.py`, `strikes.py`, `exits.py`, `risk.py`). The same engine runs the simulator, backtests, paper, shadow and live; only the feed and the broker change.
- **Broker integration over MCP.** Orders are built from the tool schemas Robinhood's MCP server reports. Shadow mode sends every order to `review_option_order` without placing it. Each `place_option_order` carries an idempotency `ref_id`, and a client-side call budget keeps the engine under Robinhood's rate limit. `agentdesk/brokers/robinhood.py`
- **Safety you can test.** A daily loss limit that counts open P&L at the bid, per-book halts, a stale-quote watchdog, day risk state that survives restarts, every position sold on Ctrl-C, dashboard controls behind a per-run token with Origin and Host checks, and a read-only Manager panel that shows sign-in deadlines, Robinhood call health, the recorder, halts and the Mac jobs in one place. Unattended runs never open a Robinhood sign-in page: an expired sign-in fails closed and names the command to run. `risk.py`, `lifecycle.py`, `server.py`, `health.py`
- **Research that reports its failures.** Rules are pre-registered before any data is pulled, split in-sample and out-of-sample, and re-run at taker fills. All 17 tests across five research rounds have failed, and the write-ups say so. `research/`
- **Cost-aware model use.** Prompt-cache breakpoints on every Claude call, about 3 web-search calls a day, and a per-desk tally of tokens and estimated cost.
- **1,592 tests** (1,132 for the engine, 460 for the research scripts), including a real `run --mode sim` subprocess shut down by signal and full simulated days across every book. GitHub Actions runs them on every push and pull request. `tests/`

## Strategy books

All books run side by side on one paper account: $10,000 balance, $2,500 cap on open risk, $0.04 fee per option leg. "Real quotes" below means ThetaData 1-minute NBBO for every SPY 0DTE session since 2016, with fills at mid −1¢ per leg (the paper fill rule) and at the bid/ask.

| Book | What it trades | Status | Evidence so far |
|---|---|---|---|
| **A** | Evan's MACD 0DTE calls: 15m and 5m MACD above signal as the filter, 1m or 144-tick cross-up as the trigger, RSI 30–70 | Paper (stop −35% since 2026-10-03); the only book with a live path | **No edge.** Real quotes 2020-06 to 2026-09 (1,348 sessions): −$24 a day (t −6.4, PF 0.74), every year negative. The −35% stop is the best variant tested and still loses $14 a day (`research/book_a_variants.md`) |
| **B** | 0DTE SPY iron fly at 08:45 CT, $5 wings, take profit 50% | **Disabled in config** (`enabled: false`, 2026-11-09; code and tests kept) | **No edge.** Real quotes 2016–2026: +0.18% of risk a trade at mid (t 0.17), −3.73% at taker fills |
| **C** | Bullish 30-minute opening-range breakout → $2 bull-put spread | **Disabled in config** (`enabled: false`, 2026-11-09; code and tests kept) | Negative in backtest (−3 bp a trade, t −5.75 in-sample) |
| **D** | 10:00 ET iron condor, shorts at 0.9× the expected move, quiet-day filter | **Disabled in config** (`enabled: false`, 2026-11-10; code and tests kept) | **No edge at realistic fills.** Real quotes: +0.81% a trade at mid (t 2.87), −1.45% at mid −1¢ and −1.97% at taker. The published quiet filter used look-ahead; the tradeable one isn't significant. Working a limit order doesn't help: replayed on tick data it fills each leg about half the spread from mid, −1.72% a trade (t −5.91, `research/d_fill_quality.md`) |
| **E** | Pre-earnings IV run-up: ATM straddle at T−3 (E1), always sold before the report. The call calendar at T−10 (E2) is off | Paper; holds positions across days. **E2 off in config** (`structures: [straddle_t3]`, 2026-11-02; code and tests kept) | **No edge on real quotes** (1,070 events, 2018–2026): E1 out of sample +0.64% of the debit a trade at mid −1¢ (t 0.64), −1.36% at taker; E2 −4.62% in sample, +0.26% out of sample (t 0.15), −24.5% at taker (`research/round5.md`) |
| **F1** | Stocks in play: opening-range breakout on high relative volume, long shares, now across all liquid US stocks with a stop at the opening-range low | Paper | The large-cap version fails its 2016–2026 replication (PF 0.66, t −10.5, `research/strategy_f_intraday.md`); the v2 rules are pre-registered (`research/strategy_f1_prereg.md`) and wait for the broad-universe backtest |
| **F2** | Single-name debit spreads: call spreads on F1-style breakouts, put spreads fading high-volume up days; held up to 3 days | Paper | Puts rest on the one significant effect in F's research (high-volume up days reverse next day, t −3.9 on S&P names). On 2,900 stocks that study never saw, the same reversal is weaker and fails its bar (t 2.30, PF 1.03, test X3 in `research/round5.md`). Calls are the weaker-evidence leg. No single-name option history yet (`research/strategy_f2_prereg.md`) |
| **G** | 0DTE/1DTE SPY ATM call calendar at 09:00 CT | **Disabled in config** (`enabled: false`, PR #48, 2026-10-06; code and tests kept) | Passed on modeled prices, then **failed its real-quote kill rule**: −3.29% of the debit a trade at mid −1¢ (t −5.40, PF 0.76, 1,882 trades), every year 2022–2026 negative (`research/strategies_new_quotes_report.md`) |
| **M** | Long TLT (20+ year Treasury ETF) for each month's last five sessions, $5,000 in whole shares, no stop | Paper | **The only paper-grade result so far, and small.** +36 bp a month over cash since 2002 (t 3.88), +21.6 bp since December 2019 (t 1.12); the same effect shows in UK, German, Canadian and Australian bond funds. It lost 3% over the last 12 months (`research/round8.md`) |

A bearish-puts mirror of C is built but disabled until a pre-registered filter passes out of sample.

## Evidence so far

Each study fixed its rules and its pass bar before the run, and none were changed after seeing results. Scripts and write-ups are in `research/`. Many of the real-quote runs need data that lives on the owner's Mac (ThetaData, Alpaca SIP, CBOE); rounds 4 and 5 ran in Claude Code cloud sessions. "Patient" fills are the paper rule (mid −1¢ a leg); "taker" crosses the spread.

| Study | Data | Result |
|---|---|---|
| 11 published intraday SPY strategies | S&P 500 1-minute bars, 2005–2020, plus SPY 2025–26 | None significant out of sample (`research.py`) |
| Book A, baseline and variants (no RSI cap, puts, 15m-only filter, slower exits, wider stop, strike offsets) | 1-minute bars 2005–2020; real quotes and SIP ticks 2020–2026 | Fail. Baseline −$24 a day on real quotes; best variant −$14 a day. The 2020–26 holdout is now spent, so new A ideas can only be judged on new paper days |
| Books B and D | Real quotes 2016–2026 | No edge after costs. The variance premium is real (opening straddle priced 1.07× the realized move), but only a hold to settlement keeps it, and the rules don't allow that |
| Book F (stocks in play) original spec | Alpaca SIP 1-minute, 2016–2026 | Fail: PF 0.66, t −10.5, every year negative. F1 v2 and F2 are pre-registered, results pending |
| Book G (call calendar) | Real quotes 2016–2026 | Fail (above); disabled in config |
| Book E: E1 straddle and E2 calendar | ThetaData single-name quotes 2018–2026 | Fail (above); E2 off in config (`round5.md`) |
| H1–H3: SPY overnight hold, overnight after a down day, RSI(2) dip | 2005–2020 | Fail out of sample (t −0.51 / +0.06 / −0.33) |
| H4: overnight 1DTE SPY iron fly | Real quotes 2016–2026 | Fail: −$5.08 a lot at mid −1¢ out of sample (t −3.23), every year negative (`h4_overnight_fly.md`) |
| V1: short VIX futures carry (SVXY at −0.5× while VIX/VIX3M < 1) | CBOE VX settlements, 2009–2026 | Fail: out-of-sample t +1.09 against a bar of 2.33, max drawdown −65% (`vix_carry.md`) |
| X1: short iron fly through single-name earnings (book E's 30 names) | ThetaData single-name quotes 2018–2026, report times from SEC 8-K filings | Fail: −10.6% of max loss a trade at taker (t −5.24, 698 trades), −4.8% at patient; every exit time and wing width loses (`x1_earnings_fly.md`) |
| **Round 4:** N1 1DTE SPY iron fly and N2 1DTE bull put spread, sold 15:50 ET, closed 15:40 ET on expiry day | Real quotes 2016–2026 | Both fail out of sample: N1 −$3.16 a lot at patient (t −0.71); N2 passed in sample but was SPY's drift, −$0.31 out of sample (t −0.06) (`n1_n2_1dte_close.md`) |
| **Round 4:** N3 weekly SPY put credit spread, held to next week's expiry | Real quotes 2016–2026, 534 weeks | Fail: −$9.94 a lot at patient out of sample (t −0.73); net of SPY's move it loses (t −2.21) (`n3_weekly_put_spread.md`) |
| D fill quality: a limit order resting near mid and walked toward natural every 15 s, on each of D's four legs | ThetaData tick trades with the NBBO, 2016–2026 (15,032 leg windows) | Fail: about +0.5¢ a leg worse than mid, the same as crossing a 1¢ spread; D −1.72% a trade (t −5.91), break-even is +0.11¢ a leg (`d_fill_quality.md`) |
| **Round 5:** W 0DTE iron fly with wide wings, closed 15:40 ET, on SPY, QQQ and IWM | Real quotes 2016–2026 | Fail: pooled −0.77% of max loss at patient (t −0.74); +2.13% at mid, so the spread on four legs takes it (`round5.md`) |
| **Round 5:** WX, W's fly on XSP held to cash settlement | XSP quotes 2016–2026 | Fail: +2.91% at patient, t 1.34 against a bar of 2.64; first half negative |
| **Round 5:** X3, short the high-volume up day on stocks outside the S&P study (F2-P's premise) | Daily bars, 2,931 names, 2016–2026 | Fail: t 2.30 against 2.58, profit factor 1.03 |
| **Round 5:** K1, Kalshi favourites at 70–97¢ a day before the close (information only) | Kalshi public API, 56,069 markets | Fail: −0.68% a contract out of sample (t −0.77) |

**What the research keeps finding.** Each premium shows up at mid or at settlement value, and realistic fills remove it. The 0DTE variance premium is real: on QQQ and IWM, which no earlier test touched, a 13:00 ET iron fly earns +7.3% of max loss a trade at settlement value (t 6.0). It isn't reachable here, though. SPY, QQQ and IWM must be closed by 15:40 ET, and the closing spread takes the premium; XSP can be held to settlement, but its spreads are about 3.5 times wider. The pre-earnings IV run-up (E1) was there in 2018–2019 and has faded since. XSP since daily expiries began (November 2022) is positive (+4.9% a trade, t 2.12), but that period was chosen after seeing the results, so it is a lead for a new forward-only test, not a pass.

## Architecture

```
 SPY prints (Alpaca IEX / SIP) ──► bars: 144t · 1m · 5m · 15m ──► MACD(12,26,9) + RSI(14)
                                                                       │
 Research crew (Claude + web search) ──► size cap / blackouts ──► Risk manager ◄── daily limits, cooldowns
                                                                       │
                                   strike picker (time of day + levels) ──► order: review ─► place
                                                                       │            (Robinhood MCP)
                                             exit plan: stop / scale / trail / cross-back / flatten
```

Books B–G and M run from one-line hooks in the engine through `books/host.py` (B, C, D, G), `books/e_host.py` (E), `books/f_host.py` (F1), `books/f2_host.py` (F2) and `books/m_host.py` (M), joined by `books/group.py` and sharing one risk account. The dashboard is a FastAPI app that streams engine events over a websocket.

**Stack:** Python 3.12 (`requirements.lock` pins every package), asyncio, FastAPI, uvicorn and websockets, httpx, pandas and numpy, the `mcp` client, the Anthropic SDK (Claude Sonnet for desk briefs, Haiku for notes and roundtables, with web search), SQLite for the journal, vanilla JavaScript with TradingView Lightweight Charts and a canvas pixel office, and pytest. Data: Alpaca (IEX, or SIP on the paid plan), Robinhood MCP for option quotes and Level 2, and ThetaData for historical option quotes in research.

## Quick start (simulator, no keys)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m agentdesk run --mode sim      # opens http://127.0.0.1:8765/#token=..., synthetic day at 30x speed (config default is paper)
python -m agentdesk run --mode sim --speed 120
python -m pytest -q tests research/tests   # both suites, about 2 minutes; GitHub Actions runs them on 3.12 from requirements.lock
```

## Going live: the ladder

Each rung uses the same engine and only swaps the data feed and the broker.

1. **Simulator** – `python -m agentdesk run`. Tests the plumbing only. It says nothing about edge.
2. **Backtest on real SPY** – put Alpaca keys in `.env`:
   - `python -m agentdesk backtest --days 60` runs on 1m bars. This tests the 15m/5m filter, the 1m trigger and the SWING exits. You can't build 144t bars from 1m data.
   - `python -m agentdesk backtest --days 5 --ticks` downloads every print and runs the full spec, including 144t and SCALP. It's heavy: about 1M prints a day on SIP. Downloads are cached in `~/.agentdesk/cache`.
   - `--source robinhood` pulls SPY 1-minute bars from the Robinhood connection instead of Alpaca. No data key is needed.
   - Option P&L defaults to Black-Scholes on the replayed spot (`--iv 0.16`). `--options alpaca` uses real option bars instead. Read `backtest/summary.json`: expectancy, profit factor, max drawdown, and results by setup, hour and exit reason. **Don't go past step 3 unless expectancy is positive after the fees and slippage modeled here.**
3. **Connect Robinhood** – on a desktop, run `python -m agentdesk rh-inspect`.
   - It opens Robinhood's OAuth page. Approve it and create the Agentic account when prompted. Only `rh-inspect` and `record-quotes --once` ever open a sign-in page, one per process; the engine, the recorder daemon and every other command never do.
   - It then prints every tool's schema to `rh_tools.json`, finds the Agentic account, quotes today's first OTM SPY call, and calls `review_option_order` on it. That call is a simulation; nothing is placed.
   - If any required field isn't mapped, the error names it. Pin it in `robinhood.arg_overrides`.
4. **Paper** – `python -m agentdesk run --mode paper`. Real SPY feed and real Robinhood option quotes, simulated fills. Run it for 2 weeks.
5. **Shadow** – `--mode shadow`. Every order is fully built and sent to Robinhood's `review_option_order`, but fills are still simulated. This proves the order path end to end.
6. **Live** – set `live_enabled: true` and `sizing.max_contracts: 1`, then run `--mode live`. Raise size only after 20+ live trades that track the paper results. Only one book can be promoted, and the owner decides.

## Book A's rules, as the engine runs them

| Rule | What the engine does | Config |
|---|---|---|
| 15m + 5m are the filter | Both MACD lines above signal on the live candle | `strategy.filter_timeframes` |
| 1m + 144t are the triggers | Both above signal on the last closed bar, and one of them crossed up within 120s. A fresh 1m cross makes a **SWING**; a 144t-only cross makes a **SCALP** | `strategy.trigger_timeframes`, `confirm_window_sec` |
| RSI 14, 30 / 70 | RSI inside 30–70 on 15m, 5m, 1m. Oversold is blocked too, so it doesn't catch falling knives | `strategy.rsi` |
| 1 OTM, 2 OTM early if levels allow, ITM late | 08:30 +1 (up to +2 if the next resistance clears the +2 strike), 10:30 +1, 12:30 ATM, 13:45 1 ITM. Steps in a strike if PDH / ORH / VWAP / a 5m pivot caps the strike. A spread above 12% steps one strike toward ATM, or skips at ATM | `strikes.schedule` |
| 4–5 contracts, $300–500 | `floor($500 / ask)`, capped at 5 contracts | `sizing` |
| Stop around 20% | Hard stop at −35% of premium in paper since 2026-10-03, was −20% (on mark; exits at the bid) | `exits.stop_loss_pct` |
| Take profit, let some ride | SWING: sell 50% (rounded up) at +25% and 25% at +50%, stop to breakeven, runner trails 25% off peak. SCALP: 50% at +15%, runner trails 15% | `exits.swing`, `exits.scalp` |
| Exit on MACD cross back | Before any scale-out, a cross back on the setup's timeframe (1m SWING / 144t SCALP) exits everything. After one, it exits the runner | `exit_on_cross_back` |
| "When it's ripping" | If the 5m histogram is rising and price is above VWAP, the runner ignores the 1m cross back and waits for a 5m cross back (the trail still protects it) | `ripping_hold` |
| Not held overnight | No entries after 14:30. Everything is flattened at 14:40 CT, and 5 minutes before each contract's Robinhood sellout time (14:45 CT for SPY 0DTE). Half-days: entries stop 11:20, flatten 11:40 | `strategy.entry_window`, `exits.flatten_at`, `calendar.early_close` |

Risk limits: −$400 daily loss halts book A. After +$600, giving back 40% of the peak halts book A. Both halt and flatten book A only; the kill switch and safety halts stop every book. 12 trades a day max, one position at a time. Two straight losses start a 15-minute cooldown. No entries from 10 minutes before to 20 minutes after a high-impact event, and positions go flat 5 minutes before one on the weekly calendar or in config (events a desk's brief adds only block entries). The dashboard can also pause, flatten, or kill. The loss limit counts open positions at the bid: once realized plus open P&L reaches −$400 the engine halts and flattens.

The day's P&L, trade count, cooldown, pause and any halt (kill switch, safety halt, loss limit) are saved in `~/.agentdesk/risk_state_<mode>.json`, so restarting the engine the same day doesn't reset them. `run --clear-halt` lifts a saved halt; the P&L and limits still apply.

The dashboard controls (pause, flatten, kill, approve) need the link printed in the terminal, which carries a new token each run (or set `AGENTDESK_TOKEN` in `.env`). Ctrl-C or SIGTERM first sells every open position (book A and the paper books, up to 8 s), then stops the engine within a few seconds; anything still open after that is logged. A second Ctrl-C exits at once without selling. Book E's multi-day positions are the exception: they're saved and restored, not sold at shutdown.

## Robinhood account prerequisites

- Options must be approved **on the Agentic account itself** (options levels are per account). The Agentic account used here was approved for Level 3 on 2026-09-27, which allows spreads; `review_option_order` accepted a 2-leg credit spread. Shadow and live modes refuse to start if the level is missing.
- Live mode also requires `robinhood.account_number` in `config.yaml`. The engine never picks an account to trade on its own.

## Keys (`.env`)

```
ALPACA_API_KEY_ID=...        # data. Algo Trader Plus ($99/mo) = full SIP + OPRA. Free = IEX only (144t bars form far slower)
ALPACA_API_SECRET_KEY=...
MASSIVE_API_KEY=...          # alternative data vendor (formerly Polygon.io); set data.provider: massive
ANTHROPIC_API_KEY=...        # research crew with web search; without it, crew runs offline from config.events
```

Robinhood auth is OAuth. Tokens are cached at `~/.agentdesk/rh_oauth.json` (the recorder keeps its own) with mode 0600, along with when they were saved, so a connect refreshes a token with under a day left. No password is stored. If a sign-in is refused, the engine logs one line naming the command to run, fails every later call fast and halts all books (selling what is open mid-session); the recorder sends one notification and reconnects once the token file changes. Neither opens a browser.

## The research crew

| Desk | Huddles | Brings |
|---|---|---|
| Macro | 08:15 catch-up, 08:25 huddle, 11:30 | Econ calendar, data surprises, blackouts around CPI / NFP / ISM; also the rates and Fed read |
| Rates | 08:15 catch-up, 08:25 huddle, 11:30 | 2Y / 10Y moves, curve, auctions (from Macro's research) |
| Fed Watch | 08:15 catch-up, 08:25 huddle, 13:15 | FOMC timing, Fed speakers (from Macro's research) |
| Vol | 08:15 catch-up, 08:25 huddle, 11:30, 13:15, 15:05 | VIX from Robinhood, expected move from the recorded 0DTE straddle, one premarket web check for VIX1D |
| Quant | after 2 straight losses, 15:05 | Our own stats; per-day and standing tweaks |
| Risk | loss reviews, halts | Reports the deterministic risk manager |
| Tape | loss reviews, big walls | Level 2 book read |
| Ops | 08:15 catch-up, 08:25 huddle, halts | Pre-flight checklist: paper mode, limits and watchdog armed, data and broker up, recorder landed |
| Earnings | 08:15 catch-up, 08:25 huddle | Earnings calendar: book E's windows, SPY heavyweights reporting overnight |
| Post-mortem | 15:05 | Audits the day's trades against the rules; writes a daily file |

Rates and Fed Watch are information-only: they come from Macro's single web call and hold a fixed 1.0 vote. Ops, Earnings and Post-mortem are restrict-only: they can cut size (Ops, when signal history is short) but never raise it, pitch changes or add blackouts. Each desk's vote reaches only the books its topic affects (`crew.vote_books`).

**Roundtables.** In each huddle the desks brief, then talk to each other: Vol prices Fed risk, Risk grills Quant after losses. Only desks in that huddle can revise their votes after hearing the others. With an Anthropic key, this is one extra model call per huddle. Offline, it's templated from the briefs.

**Size votes.** Each desk votes 0.5–1.25×.
- Any vote below 1.0 cuts size right away, and the lowest vote wins.
- A size-up (up to 125%, which also lifts the contract cap from 5 to 6) only happens on a book A **SWING** entry when **every** check passes:
  - Macro and Vol each vote above 1.0 with confidence ≥ 0.6.
  - Fed isn't hawkish.
  - No desk votes down.
  - No high-impact event in the next 60 minutes.
  - SPY is above VWAP.
  - The 15m MACD histogram is rising.
  - Level 2 isn't leaning against the trade.
  - The day is green with no loss streak.
  - It's before 13:30 CT.

  The dashboard shows the checklist on every entry.

**Proposals.** Desks can pitch changes:
- *Next trade* or *today* tweaks apply automatically, but only to whitelisted parameters inside hard bounds. Examples: stop 10–25%, trail, first target, RSI ceiling, an earlier cutoff, fewer trades, skipping a setup, capping strike distance. Size and the loss limits are not on the list. Today's tweaks revert at the next session.
- *Standing changes* wait for the owner's **Approve** in the dashboard. Once approved, they're written to `overrides.yaml`.
- *New strategies* arrive as written rules plus evidence. Approving one queues it to be built and backtested; nothing new trades by itself.

Briefs, trades, Level 2 snapshots, proposals and the crew's effect on each trade are all logged under `~/.agentdesk/`.

## Level 2

The engine polls Robinhood's `get_equity_price_book` for SPY every 3 seconds. On each snapshot it computes:
- near-book imbalance
- microprice vs mid
- walls (levels at least 4× the median size and at least 10k shares)

**Default mode is `observe`.** Every entry logs the book state and whether it *would* have blocked the trade, but nothing is blocked. There's no historical Level 2 to backtest against. After a few weeks of paper or live trades, run `python -m agentdesk l2-report` to see win rate by book state. Flip `l2.mode` to `enforce` only if the numbers support it.

## Real option quotes, recorded forward

Robinhood's intraday history for past 0DTE contracts comes back gap-filled, so it can't be used for option P&L. The quote recorder (standalone, or inside the engine) therefore saves real 0DTE quotes (calls and puts, ATM−10 through ATM+10) every 10 seconds into `journal.option_quotes`. The dashboard header shows REC DOWN when it stops writing during market hours. A few weeks of that settles naked calls vs debit spreads, and the iron fly / condor credits, on real prices.

## Paper option books B, C, D and G

Books B (iron fly), C (ORB bull-put), D (iron condor) and G (call calendar, disabled in config on 2026-10-06) run next to book A in every mode, always on paper: fills are simulated at mid minus 1¢ per leg (never worse than the natural price) and each fill logs both. In shadow mode the first price of each order also goes to `review_option_order`; nothing is ever placed. Settings live under `books:` in `config.yaml` (`paper_only: true` is required).

- Account: $10,000 paper balance, $2,500 cap on the sum of open max losses (book A's open debit counts), $300 max loss per B/C/D position, C sized from a $400 budget (the lower wins).
- Each book has its own trades, P&L and halt. A book that keeps erroring halts and flattens itself; the kill switch, safety halts and the 14:40 CT flatten cover every book.
- The journal's `trades` table has a `book` column (A–G) plus `legs` and `max_loss`.
- Dashboard: the chips next to the header stats switch between ALL and each book. The Day P&L, the position card (legs, credit, mark, take profit, stop, max loss) and the trades table follow the selection.

## Book E: pre-earnings IV run-up (paper)

Book E buys the implied-volatility run-up into an earnings report and always sells before the report comes out. It is a paper experiment: fills are simulated on E's own paper broker (mid minus 1¢ per leg, never worse than natural), and `paper_only: true` is required.

- **E1 straddle:** at T−3, buy the ATM call and put in the first expiry after the report (4–10 DTE). Take profit +20%, stop −30%.
- **E2 calendar (off since 2026-11-02; add `calendar_t10` back to `structures` to re-enable):** at T−10..T−8, sell the ATM call expiring before the report and buy the same strike expiring after it. Take profit +15%, stop −30%. It also exits by 14:15 CT on the day its short leg expires.
- Entries and exits happen at 14:45 CT (11:20 on half-days). The exit is the close before the report: T−1, or T−0 for after-close reporters.
- Limits: $500 max debit for E1, $250 for E2, at most 3 positions, one per sector and one per name, prior VIX close at or below 30, every leg's spread within 5% of mid. After four earnings cycles of `iv_history`, E also skips names whose IV sits above the 80th percentile of earlier cycles.
- E holds for days, so its positions live in `e_positions`, are restored when the engine starts, and are **not** sold at shutdown. The kill switch, safety halts, an E halt and the dashboard's Flatten button still sell them.
- The IV data comes from the standalone quote recorder: from 13:30 CT it lists strikes (≤ 0.5 calls/s), and from 14:50 CT it records the ATM IV per name (≤ 1 call/s) into `journal.iv_history`. `python -m agentdesk iv-snapshot` runs that pass once by hand.
- The paper session and the recorder run as launchd jobs from pinned copies of the code; after updating, redeploy both with `tools/install_recorder.sh && tools/install_paper.sh`; each builds a new release, tests it, and switches only if the tests pass.
- After hours the same address shows the last paper session read-only (`python -m agentdesk review`, launchd `com.agentdesk.review`, installed by `tools/install_paper.sh`): chart, books, trades, activity and crew as saved at the close, with no controls and no broker calls. Each paper/shadow/live run saves `~/.agentdesk/sessions/YYYY-MM-DD.snapshot.json` (every 60 s and at shutdown) and `.events.jsonl`, and claims the port in `~/.agentdesk/claims` (pid plus start time) so the review page steps aside while the engine runs. A dashboard tab left open switches to it on its own after the close.

## Books F1 and F2: stocks in play (paper)

**F1** buys whole shares on a 5-minute opening-range breakout in stocks with high opening relative volume (the brief is `docs/BOOK_F_HANDOFF.md`; the v2 changes are in `research/strategy_f1_prereg.md`):
- The universe is every liquid US common stock (NASDAQ Trader symbol list plus Alpaca daily bars), capped at the top 400 by dollar volume while the 09:35 scan runs on Robinhood minute bars. `bars_source: alpaca_sip` lifts the cap once the SIP feed is bought.
- The stop sits at the opening-range low, clamped to 0.10–0.50 × ATR14. The published 0.10 × ATR stop is tracked on every trade as a shadow, and a name whose opening range is wider than 0.50 × ATR14 is skipped.
- Sizes are unchanged: $25 risk, $1,000 notional, 5 open, −$75 day.

**F2** buys single-name debit spreads on 34 names with liquid weekly options (`research/strategy_f2_prereg.md`):
- **C, call spreads:** on F1's scan (green first candle, RVOL5 ≥ 2), bought when the stock breaks the opening-range high before 10:30 ET; held up to 3 trading days, with a first-day stop below the opening-range low.
- **P, put spreads:** at 15:40 ET on a name up ≥ 3% on ≥ 1.8× its average volume, held to the next day's 15:40 ET.
- **Structure:** the nearest expiry 5–12 days out, long leg at the money, short leg one straddle-width out; take profit at 2× the debit, stop at 0.5×. Never held through a report. Paper fills sit 35% of the way from mid to natural.
- **Limits:** $750 max debit per spread, 3 open, 3 new a day; a −$300 day blocks new entries.
- F2 holds overnight like E: positions persist in `f2_positions` and are not sold at shutdown. Every candidate, traded or not, is logged in `f2_decisions` with each leg's IV, the skew between them and ATM IV ÷ realized vol.
- F2 is idle in the simulator (no single-name option data there).

`python -m agentdesk f-report` shows both books' paper records. `research/strategy_f_intraday.py` is the original replication backtest; `--universe broad` runs F1 v2. F2's backtest on real option quotes (`research/f2_real_quotes.py`) is ready to run once single-name option history is bought (`research/README.md`).

`python -m agentdesk m-report` shows book M month by month, before and after the interest the cash would have earned, and which trades were booked from the official close because the engine was off.

## Running it every day (macOS)

Four per-user LaunchAgents run the desk on the owner's Mac, each from a copy of the code pinned at install time, so later edits to the checkout don't change what runs:
- `com.agentdesk.paper` starts the engine in paper mode at 08:10 on weekdays in the Mac's system time zone (keep it on Central; the day log warns otherwise) and at login. It skips the NYSE holidays in config.yaml `calendar.holidays`, doesn't start at or after 15:00 CT or while another engine holds the port, waits for 08:10 CT when started earlier, restarts the engine if it dies before 15:00 CT and stops it at 15:10 CT (`tools/paper_session.sh`). It refuses to start if `live_enabled` is true.
- `com.agentdesk.recorder` records real SPY 0DTE quotes every 10 seconds from 08:25 to 15:05 CT, plus book E's end-of-day IV pass, into the journal. It keeps its own Robinhood call budget (100 a minute).
- `com.agentdesk.review` serves the last saved session read-only on the same port after hours.
- `com.agentdesk.quant` runs Fridays at 16:00 system time: book A's SIP replay, the weekly Quant report (with the Post-mortem files) into `~/.agentdesk/reports`, and `tools/prune.sh` on the first Friday of a month (old logs and sessions gzipped, journal quotes older than 90 days moved to yearly archives the report still reads).
- `com.agentdesk.watch` checks the Manager panel every 5 minutes and sends phone alerts (below).

`tools/install_paper.sh` (engine, review page, Quant job and phone alerts) and `tools/install_recorder.sh` deploy the current checkout and load the jobs. Both build a new release from `requirements.lock`, run the test suite in it and switch to it only if the tests pass, so a failing build is never deployed. They refuse uncommitted changes unless `--dirty`. `install_paper.sh` refuses while an engine runs unless `--force`, and takes `--no-quant`. Install after 15:10 CT. The dashboard is local only, at `http://127.0.0.1:8765`.

## Manager panel

The **MANAGER** button in the dashboard header (green, amber or red, with a count of amber and red rows) opens a read-only panel fed by `GET /api/health` (`agentdesk/health.py`, `web/manager.js`). It refreshes every 30 seconds on the live dashboard and on the after-hours review page, and also opens at `http://127.0.0.1:8765/#manager`. Rows:
- the engine's and the recorder's Robinhood sign-ins, with their deadlines (amber under 3 days, red under 1 or when the engine reports it signed out)
- the engine's Robinhood calls: last good call, counts for the last 15 minutes and the day, reconnects
- the recorder writing, SPY prints arriving, the engine running, any halts
- the crew's Claude calls
- the six launchd jobs

Each amber or red row says what to do and gives the exact Terminal command with a Copy button. The panel reads local files only and never shows a token or an account number; it has no buttons that change anything.

**Phone alerts** (`agentdesk/alerts.py`, `python -m agentdesk alerts`, launchd `com.agentdesk.watch`): every 5 minutes the Mac reads the panel and texts `ALERT_IMESSAGE_TO` from `.env` through the Messages app, with the same text as a Mac banner, when a row turns amber or red. Red goes at once and repeats hourly from 07:00 to 21:00 CT while it lasts, at most twice a day; amber goes once it has held for two checks in a row and "fixed" once green has held for two, both only from 07:00 to 21:00 CT, so a row that flickers (one rate limit) stays quiet; a row that only changes its wording sends nothing. Robinhood sign-ins turn amber 3 days before they expire, so that text is the heads-up. On trading days an 08:20 CT text says all green or lists what isn't. If nothing answers on port 8765 for two checks in a row, a red Dashboard alert goes out and the other rows are judged from local files; one slow answer judges nothing. Each install texts "AgentDesk alerts are on"; the first time, macOS asks once whether osascript may control Messages. `python -m agentdesk alerts --test` sends that text by hand.

## Things to know before real money

- **Stops live in this process, not at Robinhood.** If the host machine sleeps or loses its connection, open positions are unmanaged. Run it on a machine that stays awake (`caffeinate -dims python -m agentdesk run --mode live`). On startup, the engine refuses to trade if the Agentic account already holds option positions.
- **Robinhood hasn't published rate limits.** The account throttles near 240 calls a minute; the engine keeps to a budget of 120 a minute and backs off on a rate-limit reply. Entries and exits are marketable limit orders with up to 2 reprices. Each `place_option_order` carries an idempotency `ref_id`, so a retry can't double-fill; if the tool's schema doesn't take one, a failed call is never retried and is reported as order state unknown.
- **Robinhood frames Agentic Trading around AI agents.** Here, a Python process places the orders, with Claude supervising. Confirm that fits their terms before running live.
- **Tick charts depend on the feed.** 144 prints on a consolidated SIP feed form in seconds. On the free IEX feed (about 3.7% of SPY prints) the engine uses 5 IEX prints as the 144t approximation (`strategy.tick_bar_size_iex`), so SCALP is only approximate until the feed is upgraded to SIP.

## Layout

```
agentdesk/   engine.py strategy.py indicators.py bars.py strikes.py levels.py exits.py risk.py lifecycle.py
             crew.py desks.py proposals.py      research crew (Claude) and its proposal book
             server.py web/                     FastAPI + websocket dashboard, Manager panel and the pixel office
             archive.py review.py claims.py     saved sessions and the read-only after-hours dashboard
             health.py                          Manager panel checks (GET /api/health)
             earnings.py iv.py                  book E: earnings screen, single-stock option chains
             brokers/   paper, robinhood (options), paper_equity, robinhood_equity
             feeds/     sim, alpaca, massive, prints (bad-print filter), f_data
             books/     host, account, group, fills, plus one module per book (iron_fly, orb_bull_put,
                        iron_condor, call_calendar, e_host / earnings_iv, f_host / f_stocks_in_play (F1),
                        f2_host / f2_spreads (F2), m_host / month_end (M))
             recorder.py iv_recorder.py l2.py backtest.py journal.py
reporting/   weekly_quant.py: per-book weekly report and promotion gates
research/    pre-registered strategy studies, real-quote replays, IEX vs SIP comparison (research/README.md)
tests/       pytest suite
tools/       build_demo.py, launchd installers (paper session, review page, quote recorder, Friday Quant job), prune scripts
docs/        design specs and implementation plans (docs/superpowers/), the book F (now F1) brief
```

## Built with Claude Code

The design and first build happened in claude.ai sessions on 2026-09-27; every change since went through Claude Code (first commit 2026-09-28). The repo keeps the working trail:
- `CLAUDE.md` is the standing brief the coding agent reads first.
- `HANDOFF.md` is the original build record (v3, 2026-09-27) with the rules, backtests and phased plan.
- `docs/superpowers/` holds the design spec and implementation plan each larger feature went through before code: spec, approval, plan, then tests first.

## License and disclaimer

Source available for review. All rights reserved; no license is granted to copy or reuse the code. Nothing in this repository is investment advice.
