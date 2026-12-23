# Research scripts

Every script here, with the command that reruns it and what it writes. "Mac" means it needs keys or data that only
Evan's Mac has (Alpaca, ThetaData, CBOE, EDGAR); the rest run anywhere once research/data exists.

**Committed results predate the 2026-10-07 data fixes.** research_results.json, strategies_bcd_results.json,
strategies_new_results.json / _report.md, vrp_spreads.py's printed tables and the book D quiet-filter numbers quoted in
CLAUDE.md and HANDOFF.md were produced before research.py kept only forward-filled minutes, dropped sessions with no
09:30 bar and took prevC only from the prior NYSE session, and before strategies_bcd.py / vrp_spreads.py skipped days
whose last VIX close is more than 5 days old. f2c_drift.py now uses F2's 34 names with the section 3 floors (it had
no committed results). Rerun a script before quoting its numbers as current; small differences are expected.

## Data

    cd research && bash fetch_data.sh   # ~200 MB of public data into research/data; each GitHub source pinned to a commit
    cd research && python load_oanda.py    # -> data/spx_rth_1m.pkl (2,870 sessions, 2005-01..2020-05)

Data: S&P 500 CFD 1-minute bars (Oanda, via github.com/FutureSharks/financial-data), VIX daily
(github.com/datasets/finance-vix), SPY 5-minute bars 2025-04..2026-03 (github.com/vivek-v-rao/Intraday-Vol).
fetch_data.sh pins each to a commit SHA; change a SHA on purpose and say so next to any results it changes.
nyse_calendar.py (no command) holds NYSE closures and early closes for the scripts below.

## Intraday SPX studies (Black-Scholes from VIX, a model, not quotes)

research.py, vrp_spreads.py and vrp2.py read `data/...` relative to the current directory, so run them from research/.

    cd research && python research.py      # 11 pre-registered intraday strategies -> research_results.json
    cd research && python vrp_spreads.py   # variance risk premium + naked call vs debit spreads on the MACD entries (prints)
    cd research && python vrp2.py          # straddle / iron fly under two premium assumptions (prints)
    python research/strategies_bcd.py      # books B, C (both directions), D, cost/IV sensitivity -> strategies_bcd_results.json
    python research/d_quiet_check.py       # book D quiet filter, look-ahead vs known at entry -> d_quiet_check_results.json
    python research/strategies_new.py      # candidates F1-F4 (book G is F3) -> strategies_new_results.json, strategies_new_report.md

## Book A (Evan's MACD calls)

    python research/book_a_variants.py     # 2005-2020 variants -> book_a_variants_out/summary.json (+ trades/daily CSVs,
                                           # not committed); prices on the calendar clock on purpose (book_a_variants.md)
    python research/book_a_recenter_check.py --days 250   # synthetic check of the holdout's quote re-centring
                                           # -> book_a_recenter_check.json (reconstructed; see its docstring)
    .venv/bin/python research/book_a_holdout.py quotes --variants baseline,v4_slow_exits     # Mac: real ThetaData quotes
    .venv/bin/python research/book_a_holdout.py ticks --variants baseline,v5_swing_only      # Mac: SIP ticks
                                           # both -> book_a_holdout_out/<mode>/{summary.json, daily.csv, trades.csv}
    .venv/bin/python research/iex_vs_sip.py --days 10 --end 2026-09-25    # Mac (Alpaca keys): IEX vs SIP signals
                                           # -> iex_vs_sip_out/{summary.json, per_day.json, trades.csv}; --clock trading
                                           # (default) or calendar; the committed iex_vs_sip_out* folders (10 and 60
                                           # sessions) were run before --clock existed, on the calendar clock

## Momentum break and FVG (2026-12-22, all five tests FAIL; mb_fvg.md)

    python research/mb_fvg.py extract --src <dir with qqq_0dte/ and iwm_0dte/>   # round 5's quotes -> data/mb_fvg_cache
    python research/mb_fvg.py stage1 ; python research/mb_fvg.py stage2          # stand-alone entries, under a minute each
    python research/mb_fvg.py filters --stage 1 ; python research/mb_fvg.py filters --stage 2 [--next-row]   # book A, about 10 min each
    python research/mb_fvg_posthoc.py ; python research/mb_fvg.py report         # -> mb_fvg_out/, mb_fvg_results.json

## Real SPY 0DTE quotes (ThetaData, Mac)

    .venv/bin/python research/fetch_thetadata_spy0dte.py --smoke     # one recent Friday, printed, writes nothing
    .venv/bin/python research/fetch_thetadata_spy0dte.py             # resumable pull -> data/thetadata/spy_0dte/YYYY-MM-DD.parquet
    .venv/bin/python research/fetch_thetadata_spy_next.py            # next-expiry quotes -> data/thetadata/spy_next (G, H4)
    .venv/bin/python research/bd_real_quotes.py fetch-spy --start 2018-09-01 --end 2026-09-25 --out data/spy_1m
    .venv/bin/python research/bd_real_quotes.py run --quotes data/thetadata/spy_0dte --out data/thetadata/bd_results \
        [--spy data/spy_1m] [--vix research/data/vix.csv]           # books B and D -> bd_results/{report.md, results.json, trades.parquet}
    .venv/bin/python research/strategies_new_quotes.py --quotes data/thetadata/spy_0dte --out data/thetadata/new_results \
        [--spy data/spy_1m] [--next-quotes data/thetadata/spy_next]   # F1, F2 (+ F3 with --next-quotes)
                                           # -> new_results/{report.md, results.json, trades.parquet};
                                           # strategies_new_quotes_report.md is a committed copy of report.md

## Book F (shares) and F2 (single-name spreads)

Book F replication (docs/BOOK_F_HANDOFF.md section 5; Alpaca SIP 1-minute bars, 2016-2026, resumable, a few hours the
first time):

    python research/strategy_f_intraday.py                    # strategy_f_intraday.md / _results.json / strategy_f_equity.png
    python research/strategy_f_intraday.py --universe broad   # F1 v2 (strategy_f1_prereg.md) -> strategy_f1.md / _results.json

Book F daily study (HANDOFF v3.1 section 7F), rebuilt because the original strategy_f.py isn't in the repo; checked
against 7F's 2013-2018 table in strategy_f_daily.md. Any folder of per-symbol daily CSVs:

    python research/strategy_f_daily.py <folder> <out.json>
    python research/strategy_f_daily.py research/data/f_intraday/daily research/strategy_f_daily_results_2016_2026.json

Book F2 (rules in strategy_f2_prereg.md). The C premise on the cached shares data, then the real-quote replay once
ThetaData's equity options history is bought (resumable; only signal days are pulled):

    python research/f2c_drift.py                                 # f2c_drift.md / f2c_drift_results.json (f2c_drift_prereg.md)
    python research/f2_real_quotes.py pull                       # SIP 1-minute bars for F2's 34 names (Alpaca keys)
    python research/f2_real_quotes.py signals                    # research/data/f2/signals.csv
    python research/fetch_thetadata_equity.py --smoke            # one signal, printed; then without --smoke for all
                                                                 # -> data/thetadata/f2/{SYMBOL}_{day}_{setup}.parquet
    python research/f2_real_quotes.py run --earnings reports.csv # f2_real_quotes.md / .json

Other single-name candidates for the purchased data are drafted in strategies_equity_prereg.md, for Evan's approval
before any script is written.

## Book H candidates and later rounds

Book H (rules in book_h_candidates_prereg.md, frozen before any run). H1-H3 (shares) on the 2005-2020 data above, then
the 2020-2026 SIP holdout on the Mac for any stage-1 survivor; H4 (overnight 1DTE iron fly) on ThetaData quotes only:

    python research/book_h_candidates.py                                      # book_h_candidates.md / _results.json
    python research/book_h_candidates.py --coverage-min-minutes 300           # coverage check, not judged
    .venv/bin/python research/book_h_candidates.py --spy-1m data/spy_1m --holdout       # Mac: book_h_holdout.md
    .venv/bin/python research/h4_overnight_fly.py --quotes data/thetadata/spy_0dte \
        --next-quotes data/thetadata/spy_next --out data/thetadata/h4_results         # h4_overnight_fly.md / _results.json

Round 2, V1 short VIX futures carry (rules in vix_carry_prereg.md, frozen before any data). Mac only, since CBOE's
site isn't reachable from the cloud sessions; public CBOE data plus SVXY closes from Alpaca for the validation check:

    .venv/bin/python research/fetch_cboe_vx.py --smoke                        # one contract + VIX3M, printed
    .venv/bin/python research/fetch_cboe_vx.py --svxy                         # data/cboe
    .venv/bin/python research/vix_carry.py --data data/cboe --out research    # vix_carry.md / _results.json

Round 3, X1 short iron fly through earnings (rules in x1_earnings_fly_prereg.md, frozen before any data). Mac only:
SEC EDGAR for report times, ThetaData single-name option quotes, Alpaca daily bars for the date sanity check:

    .venv/bin/python research/fetch_earnings_edgar.py                         # research/data/x1/earnings.csv
    .venv/bin/python research/fetch_thetadata_x1.py --coverage                # does the plan reach 2018? printed
    .venv/bin/python research/fetch_thetadata_x1.py --daily                   # research/data/x1/daily.csv
    .venv/bin/python research/fetch_thetadata_x1.py                           # data/thetadata/x1
    .venv/bin/python research/x1_earnings_fly.py                              # x1_earnings_fly.md / _results.json

Round 4, N1/N2 1DTE credit structures sold at 15:50 ET and closed 15:40 ET on expiry day (rules in
n1_n2_1dte_close_prereg.md, frozen before any data). Mac only, on the existing spy_0dte and spy_next pulls:

    .venv/bin/python research/n1_n2_1dte_close.py --quotes data/thetadata/spy_0dte \
        --next-quotes data/thetadata/spy_next --out data/thetadata/n1_n2_results  # n1_n2_1dte_close.md / _results.json

N3 weekly put credit spread (rules in n3_weekly_put_spread_prereg.md, frozen before any data). Mac only: a small
ThetaData pull of next week's expiry at 15:30-16:00 ET on each week's last session, plus the existing spy_0dte pull:

    .venv/bin/python research/fetch_thetadata_spy_weekly.py --smoke           # the latest week, printed
    .venv/bin/python research/fetch_thetadata_spy_weekly.py                   # data/thetadata/spy_weekly
    .venv/bin/python research/n3_weekly_put_spread.py --quotes data/thetadata/spy_0dte \
        --weekly-quotes data/thetadata/spy_weekly --out data/thetadata/n3_results   # n3_weekly_put_spread.md (FAIL)

Round 5, W / E1 / E2 / X3 / K1 (rules in round5_prereg.md, frozen before any data; results in round5.md). Cloud
sessions: THETADATA_API_KEY as an environment variable, DoltHub's free stock tables, Kalshi's public API.

    .venv/bin/python research/fetch_thetadata_spy0dte.py --symbol QQQ         # data/thetadata/qqq_0dte (and IWM)
    .venv/bin/python research/fetch_thetadata_e.py --earnings research/data/x1/earnings.csv   # data/thetadata/e
    .venv/bin/python research/round5_e.py                                     # E1/E2 replay (book E as built)
    .venv/bin/python research/round5_x3.py                                    # research/data/round5/x3/x3_results.json
    .venv/bin/python research/round5_w.py --und SPY=data/thetadata/spy_0dte --und QQQ=data/thetadata/qqq_0dte \
        --und IWM=data/thetadata/iwm_0dte --vix research/data/vix.csv      # research/data/round5/w/w_results.json
    .venv/bin/python research/round5_k1.py --fetch && .venv/bin/python research/round5_k1.py --report   # Kalshi

WX, a sixth round 5 test (rules in round5_wx_prereg.md, frozen before any XSP quote): W's chosen cell on XSP held
to cash settlement. XSP quotes from the ThetaData session; the SPX close from FRED (series SP500):

    .venv/bin/python research/fetch_thetadata_spy0dte.py --symbol XSP         # data/thetadata/xsp_0dte
    curl -sSL 'https://fred.stlouisfed.org/graph/fredgraph.csv?id=SP500' -o research/data/sp500_fred.csv
    .venv/bin/python research/round5_wx.py --xsp data/thetadata/xsp_0dte --fred research/data/sp500_fred.csv \
        --w-trades research/data/round5/w/trades.parquet --spy data/thetadata/spy_0dte \
        --vix research/data/vix_cboe.csv                                  # research/data/round5/wx/wx_results.json

Round 6, prediction markets PM1-PM5 (rules in round6_prereg.md, frozen before any script; results in round6.md).
Kalshi's public API, Coinbase's public BTC-USD candles, the Cleveland Fed nowcast file and round 5's XSP quotes
(`ROUND6_XSP` overrides their folder):

    for s in events nowcast; do .venv/bin/python research/round6_fetch.py $s; done
    for s in KXCPI KXINX KXNASDAQ100 KXBTCD KXBTC; do .venv/bin/python research/round6_fetch.py markets $s; done
    .venv/bin/python research/round6_fetch.py coinbase && .venv/bin/python research/round6.py btc-wanted
    for s in KXCPI KXBTCD KXBTC KXINX KXNASDAQ100; do .venv/bin/python research/round6_fetch.py candles $s; done
    .venv/bin/python research/round6.py report                                # research/round6_results.json
    .venv/bin/python research/round6_posthoc.py                               # research/round6_posthoc.json
    .venv/bin/python research/round6_maker.py fetch && .venv/bin/python research/round6_maker.py report   # PM6

R1, retailer search interest before earnings (rules in r1_retail_search_prereg.md, frozen before any data): a free
test of the consumer-demand idea behind satellite parking-lot counts. SEC report times and Alpaca daily closes come
from the Mac; Google Trends from any session with `pytrends`:

    .venv/bin/python research/fetch_retail_mac.py     # Mac: research/data/x1/retail_earnings.csv, retail_daily.csv
    python research/fetch_retail_trends.py            # research/data/retail/trends.csv
    python research/r1_retail_search.py               # r1_retail_search.md / r1_retail_search_results.json

KP1, KPI binaries on numbers public before the report (rules in kp1_kpi_prereg.md, frozen before any data; spec
docs/superpowers/specs/2026-11-16-kpi-binaries-public-data-design.md): how closely public data pins seven Cboe KPI
binary KPIs (HOOD, MARA, COIN) before each report, against a naive baseline. Reported values and Robinhood's monthly
figures are typed into research/kp1_inputs/ with a source URL per row; on-chain and exchange data are fetched:

    python research/kp1_inputs.py                     # validates research/kp1_inputs/*.csv
    python research/kp1_fetch.py                      # research/data/kp1/mara_blocks.csv, network_heights.csv, coinbase_daily.csv
    python research/kp1_kpi_nowcast.py                # kp1_kpi_nowcast.md / kp1_kpi_nowcast_results.json

KX1, Cboe KPI binaries priced against Kalshi's markets on the same reported figure (rules in kx1_prereg.md, frozen
2026-12-14 before any Cboe KPI price was read): locks across the two venues and Cboe legs cheap against Kalshi's
fair value, for HOOD funded customers, HOOD Gold subscribers and Meta DAP (pairs in kx1_pairs.json). Quotes are
recorded on the Mac by launchd com.agentdesk.kpi (Cboe refuses cloud servers; KP1 Stage 2 reads the same
snapshots for all 109 roots in kpi_roots.json); settlement figures go in kx1_settlements.json:

    python research/kx1_quotes.py --check             # one read of KCHOD and one Kalshi event, writes nothing
    python research/kx1_quotes.py --slot full         # one snapshot into ~/.agentdesk/kpi/quotes.db (+ raw/)
    python research/kx1_score.py                      # ~/.agentdesk/kpi/kx1_report.md / kx1_report.json

Book D fill-quality study (spec docs/superpowers/specs/2026-11-09-d-fill-quality-design.md, pass rule fixed
before any run): each D leg's resting-then-walking limit order replayed on ThetaData tick trades with the NBBO,
then D re-scored at the measured cost per leg:

    .venv/bin/python research/fetch_thetadata_spy0dte.py --start 2016-01-08 --end 2026-09-25   # 1-minute quotes
    curl -sSL https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv -o data/vix.csv
    .venv/bin/python research/d_fill_quality.py pull-ticks --quotes data/thetadata/spy_0dte --vix data/vix.csv \
        --out data/thetadata/d_ticks
    .venv/bin/python research/d_fill_quality.py measure --ticks data/thetadata/d_ticks --out data/thetadata/d_fill \
        --quotes data/thetadata/spy_0dte
    .venv/bin/python research/d_fill_quality.py score --quotes data/thetadata/spy_0dte --vix data/vix.csv \
        --events data/thetadata/d_fill/events.parquet --out research   # d_fill_quality.md + _results.json

Result (2026-11-10): **FAIL**. Legs fill about half the spread from mid; D at the measured cost is −1.72% a trade (t −5.91).

G1/G2, the gotobi effect in USD/JPY (rules in gotobi_prereg.md, frozen before any price was downloaded): long 03:00 ->
09:55 Tokyo on the 5th, 10th, ... 30th, and the published fade to 12:00. HistData's free 1-minute bars and sampled
ticks; the clock check found the stamps are New York time, not the EST the site documents (amendment 1):

    python research/fetch_histdata_usdjpy.py m1 && python research/fetch_histdata_usdjpy.py holidays
    python research/fetch_histdata_usdjpy.py spreads  # 48 months of ticks, measured and not kept (about 4 min)
    python research/gotobi.py                         # gotobi.md / gotobi_results.json

Result (2026-12-21): **G1 passes its bar on 2015-2022 and has stopped working since.** Out-of-sample +2.64 bp a trade
after 6J costs (t +3.14), but 2021 on is +0.42 bp (t +0.40) and 2023 on is -1.64 bp (post hoc). **G2 fails** (M6J mean
-0.02 bp). The agent can't trade yen futures or spot, and FXY is shut at the exit.

## Tests

    python -m pytest -q research/tests      # pyarrow is needed for the parquet tests (requirements.lock has it)

## Round 8: slow strategies on ETFs

    python research/round8.py --fetch      # Yahoo daily bars (free, no key), then the run below
    python research/round8.py              # R1, M1, T1 and the foreign-bond replication -> round8_results.json (round8.md)
