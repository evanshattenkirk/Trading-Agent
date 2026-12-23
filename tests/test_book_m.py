"""Book M (docs/superpowers/specs/2026-12-23-book-m-design.md): TLT held for each month's last five sessions. The
date rules, the monthly journal, MHost end to end with fake quotes and official closes, and the report."""
from __future__ import annotations

import asyncio
import copy
from datetime import date, time

import pytest

from books_fakes import FakeEngine, FakeQuotes
from agentdesk.books import f_stocks_in_play as F
from agentdesk.books import month_end as M
from agentdesk.config import load_config
from agentdesk.desks import holidays

BASE = load_config()
CM = BASE["books"]["M_month_end"]
HOL = holidays(BASE)


def et(d, h, m, s=0):
    return F.at_et(d, time(h, m, s))


# ------------------------------------------------------------------ rules
@pytest.mark.parametrize("month,buy,sell", [
    ("2026-12", date(2026, 12, 23), date(2026, 12, 31)),       # Dec 24 is a half-day, Dec 25 closed
    ("2027-01", date(2027, 1, 22), date(2027, 1, 29)),         # ends on a weekend
    ("2027-03", date(2027, 3, 23), date(2027, 3, 31)),         # Good Friday inside the window
    ("2027-05", date(2027, 5, 21), date(2027, 5, 28)),         # May 31 is Memorial Day
    ("2027-11", date(2027, 11, 22), date(2027, 11, 30)),       # Thanksgiving and its half-day
])
def test_the_months_buy_and_sell_dates(month, buy, sell):
    w = M.window(month, HOL)
    assert (w.month, w.buy, w.sell) == (month, buy, sell)


def test_every_window_holds_exactly_the_last_five_sessions():
    for month in M.months("2026-12", "2028-12"):
        w = M.window(month, HOL)
        held = [d for d in M.sessions(month, HOL) if d > w.buy]
        assert len(held) == 5 and held[-1] == w.sell


def test_a_year_missing_from_the_calendar_has_no_window():
    assert M.window("2029-01", HOL) is None


def test_months_run_across_a_year_end():
    assert M.months("2026-11", "2027-02") == ["2026-11", "2026-12", "2027-01", "2027-02"]
    assert M.months("2027-02", "2026-11") == []


def test_configured_numbers_evan_approved_2026_12_23():
    assert CM["enabled"] and CM["paper_only"] is True
    assert (CM["symbol"], CM["stake"], CM["window_days"], CM["first_month"]) == ("TLT", 5000, 5, "2026-12")
    assert (CM["cap_risk"], CM["pause_loss"], CM["slip_bp"]) == (250, 500, 1.0)
    assert "daily_loss" not in CM


def test_order_times_sizes_and_booked_prices():
    assert M.order_time(CM, False) == time(15, 58) and M.order_time(CM, True) == time(12, 58)
    assert M.close_time(False) == time(16, 0) and M.close_time(True) == time(13, 0)
    assert M.shares_for(5000, 80.0) == 62 and M.shares_for(50, 80.0) == 0
    assert M.booked_px(80.0, "buy", 1.0) == pytest.approx(80.008) and M.booked_px(80.0, "sell", 1.0) == pytest.approx(79.992)


def test_a_share_position_counts_dollars_not_option_contracts():
    p = M.SharePosition("TLT", 62, 80.0, et(date(2026, 12, 23), 15, 58), risk=250.0)
    p.mark = 81.0
    assert p.unrealized == pytest.approx(62.0) and p.risk_basis == pytest.approx(4960.0)
    d = p.to_dict()
    assert d["book"] == "M" and d["contract"] == "TLT shares" and d["pnl_pct"] == pytest.approx(1.2, abs=0.06)
    assert p.start_day(date(2026, 12, 24)) and not p.start_day(date(2026, 12, 24))
    p.mark = 82.0
    assert p.carried == pytest.approx(62.0) and p.total_pnl == pytest.approx(124.0)


# ------------------------------------------------------------------ journal and data
def _journal():
    import sqlite3
    from agentdesk.books.m_journal import MJournal
    return MJournal(sqlite3.connect(":memory:"))


def _pos(entry=80.0, qty=62, **kw):
    return M.SharePosition("TLT", qty, entry, et(date(2026, 12, 23), 15, 58), risk=250.0, **kw)


def test_the_journal_keeps_one_row_a_month_and_restores_the_open_one():
    j, p = _journal(), _pos()
    p.meta["month"], p.mark = "2026-12", 80.5
    j.save("2026-12", "open", p, 1.0)
    j.save("2026-12", "open", p, 2.0)
    [back], bad = j.open_positions()
    assert back == p and bad == [] and len(j.rows()) == 1
    assert j.get("2026-12")["status"] == "open" and j.get("2027-01") is None


def test_an_unreadable_open_row_is_reported_not_dropped():
    j = _journal()
    j.db.execute("INSERT INTO m_positions VALUES ('2026-12','open','',1.0,'{broken')")
    assert j.open_positions() == ([], ["2026-12"])


def test_total_counts_closed_months_from_the_given_one():
    j = _journal()
    for month, pnl, status in (("2026-12", -300.0, "closed"), ("2027-01", -250.0, "closed"), ("2027-02", 40.0, "open")):
        p = _pos()
        p.realized, p.status = pnl, status
        j.save(month, status, p, 1.0)
    j.save("2027-03", "skipped", None, 1.0, "paused")
    assert j.total("2026-12") == -550.0 and j.total("2027-01") == -250.0


def test_official_closes_come_from_one_uncached_daily_read(tmp_path):
    from agentdesk.feeds.f_data import RobinhoodEquityData

    class RH:
        calls = []

        async def call(self, tool, args):
            self.calls.append((tool, args))
            bar = {"open_price": "80", "high_price": "81", "low_price": "79", "volume": 1}
            return {"results": [{"symbol": "TLT", "bars": [
                {**bar, "begins_at": "2026-12-23T00:00:00Z", "close_price": "80.10"},
                {**bar, "begins_at": "2026-12-24T00:00:00Z", "close_price": "80.10", "interpolated": True},
                {**bar, "begins_at": "2026-12-31T00:00:00Z", "close_price": "80.90"}]}]}
    d = RobinhoodEquityData(RH(), {"cache_dir": str(tmp_path)})
    got = asyncio.run(d.closes("TLT", date(2026, 12, 23), date(2026, 12, 31)))
    assert got == {date(2026, 12, 23): 80.10, date(2026, 12, 31): 80.90}
    [(tool, args)] = RH.calls
    assert tool == "get_equity_historicals" and args["interval"] == "day" and args["symbols"] == ["TLT"]
    assert not list(tmp_path.rglob("*.json"))


# ------------------------------------------------------------------ host
from agentdesk.books.group import HostGroup          # noqa: E402
from agentdesk.books.m_host import MHost, build_m    # noqa: E402

BUY, EVE, MON28, SELL, JAN4 = (date(2026, 12, 23), date(2026, 12, 24), date(2026, 12, 28), date(2026, 12, 31),
                               date(2027, 1, 4))
FEB1 = date(2027, 2, 1)


class FakeTLT:
    """TLT quotes and official closes, set by hand. down: every read raises, as when Robinhood is signed out."""

    def __init__(self):
        self.q, self.px, self.down, self.reads, self.close_reads = None, {}, False, 0, 0

    def set(self, bid, ask, ts):
        self.q = F.Q(bid, ask, round((bid + ask) / 2, 4), ts)

    async def quotes(self, syms):
        self.reads += 1
        if self.down:
            raise RuntimeError("quotes down (test)")
        return {"TLT": self.q} if self.q else {}

    async def closes(self, sym, start, end):
        self.close_reads += 1
        if self.down:
            raise RuntimeError("bars down (test)")
        return {d: c for d, c in self.px.items() if start <= d <= end}


def make(day=BUY, db=None, data=None, start=True, **over):
    cfg = copy.deepcopy(BASE)
    cfg["books"]["M_month_end"].update(over)
    eng = FakeEngine(FakeQuotes(), cfg)
    if db is not None:
        eng.journal = db
    h = MHost(eng, cfg, data or FakeTLT())
    eng.feed.t = et(day, 9, 10)
    if start:
        asyncio.run(h.start())
    return h, eng, h.data


def tick(h, t, bid=None, ask=None):
    if bid is not None:
        h.data.set(bid, ask, t)
    h.e.feed.t = t
    asyncio.run(h.run(h.on_second(t), True))


def held(**kw):
    h, eng, d = make(**kw)
    tick(h, et(BUY, 15, 58), 80.00, 80.01)
    assert len(h.book.open) == 1
    return h, eng, d


def restart(h, day, data=None, **over):
    return make(day, db=h.e.journal, data=data or h.data, **over)


def test_buys_near_the_close_five_sessions_before_month_end():
    h, eng, d = make()
    tick(h, et(BUY, 15, 57, 59), 80.00, 80.01)
    assert not h.book.open
    tick(h, et(BUY, 15, 58), 80.00, 80.01)
    [p] = h.book.open
    assert p.qty == 62 and p.entry == pytest.approx(80.018) and p.meta["sell"] == str(SELL)
    assert h.open_risk() == 250 and p.watchdog_exempt
    tick(h, et(BUY, 15, 58, 30), 80.00, 80.01)
    assert len(h.book.open) == 1 and [e["event"] for e in eng.bus.of("book_position")].count("open") == 1


def test_nothing_trades_on_other_days():
    h, eng, d = make(date(2026, 12, 22))
    tick(h, et(date(2026, 12, 22), 15, 58), 80.00, 80.01)
    assert not h.book.open and h.j.rows() == [] and d.reads == 0


def test_holds_past_a_big_loss_and_sells_near_the_last_close():
    h, eng, d = held()
    d.px = {BUY: 80.03}
    tick(h, et(MON28, 11, 0), 72.00, 72.01)                          # -10%: no stop in the tested rule
    assert h.book.open and h.book.open[0].mark == pytest.approx(72.005)
    tick(h, et(SELL, 15, 57), 80.90, 80.91)
    assert h.book.open
    tick(h, et(SELL, 15, 58), 80.90, 80.91)
    assert not h.book.open
    [t] = eng.journal.trades(session=str(SELL))
    assert t["book"] == "M" and t["pnl"] == pytest.approx((80.8919 - 80.018) * 62, abs=0.02)
    assert t["exit_reason"] == "month end" and h.j.get("2026-12")["status"] == "closed"
    assert h.book.day_pnl == pytest.approx(t["pnl"]) and h.account.realized == pytest.approx(t["pnl"])


def test_half_day_orders_go_out_before_the_early_close():
    day = date(2026, 11, 27)
    h, eng, d = make(day, first_month="2026-11")
    tick(h, et(day, 9, 31))                                          # Nov 20's missed buy has no bar yet
    assert not h.book.open
    d.px = {date(2026, 11, 20): 79.0}
    cfg = h.cfg
    cfg["calendar"]["early_close"] = [*cfg["calendar"]["early_close"], date(2026, 11, 30)]
    tick(h, et(day, 9, 40), 79.5, 79.51)
    assert h.book.open and h.book.open[0].meta["buy_booked"]
    tick(h, et(date(2026, 11, 30), 12, 57), 79.5, 79.51)
    assert h.book.open
    tick(h, et(date(2026, 11, 30), 12, 58), 79.5, 79.51)
    assert not h.book.open


def test_a_bad_quote_is_retried_and_buys_nothing_until_a_fresh_one():
    h, eng, d = make()
    tick(h, et(BUY, 15, 58))                                         # none
    d.set(80.00, 80.01, et(BUY, 15, 57, 50))
    tick(h, et(BUY, 15, 58, 5))                                      # 15 s old
    assert not h.book.open and h.j.rows() == [] and not h.book.halted
    tick(h, et(BUY, 15, 58, 10), 80.00, 80.01)
    assert h.book.open


def test_the_official_close_is_saved_next_to_each_fill():
    h, eng, d = held()
    d.px = {BUY: 80.05}
    tick(h, et(EVE, 9, 31), 80.0, 80.01)
    assert h.book.open[0].meta["close_buy"] == 80.05
    tick(h, et(SELL, 15, 58), 80.90, 80.91)
    d.px[SELL] = 80.95
    tick(h, et(JAN4, 9, 31), 80.0, 80.01)
    m = h.j.get("2026-12")["pos"].meta
    assert (m["close_buy"], m["close_sell"]) == (80.05, 80.95) and "buy_booked" not in m
    reads = d.close_reads
    tick(h, et(JAN4, 11, 0), 80.0, 80.01)
    assert d.close_reads == reads                                    # one read a day once everything is in


# ---- missed trades
def test_a_missed_buy_is_booked_from_the_official_close():
    d = FakeTLT()
    d.px = {BUY: 80.00, EVE: 80.40}
    h, eng, _ = make(MON28, data=d)
    tick(h, et(MON28, 8, 0))
    [p] = h.book.open
    assert p.entry == pytest.approx(80.008) and p.qty == 62 and p.meta["buy_booked"]
    assert p.opened_ts == et(BUY, 16, 0) and h.book.trades == 0
    assert p.mark == 80.40 and p.carried == pytest.approx((80.40 - 80.008) * 62, abs=0.01)    # today starts from the last close


def test_a_missed_sell_is_booked_on_its_own_day():
    h, eng, d = held()
    d.px = {BUY: 80.05, SELL: 81.00}
    h2, eng2, _ = restart(h, JAN4)
    assert len(h2.book.open) == 1
    tick(h2, et(JAN4, 8, 0))
    assert not h2.book.open and h2.book.day_pnl == 0.0
    [t] = eng.journal.trades(session=str(SELL))
    assert t["pnl"] == pytest.approx((80.9919 - 80.018) * 62, abs=0.02) and "booked from the close" in t["exit_reason"]
    assert t["closed_ts"] == et(SELL, 16, 0)
    assert [x["pos"]["id"] for x in eng2.bus.of("book_closed")]


def test_whole_missed_months_are_booked_once_each():
    d = FakeTLT()
    d.px = {BUY: 80.0, SELL: 81.0, date(2027, 1, 22): 82.0, date(2027, 1, 29): 81.5}
    h, eng, _ = make(FEB1, data=d)
    tick(h, et(FEB1, 8, 0))
    assert [(r["month"], r["status"]) for r in h.j.rows()] == [("2026-12", "closed"), ("2027-01", "closed")]
    assert len(eng.journal.trades()) == 2 and not h.book.open
    h2, eng2, _ = restart(h, FEB1)
    tick(h2, et(FEB1, 9, 0))
    assert len(eng.journal.trades()) == 2


def test_no_decision_until_the_needed_close_is_out():
    h, eng, d = make(MON28)
    tick(h, et(MON28, 8, 0))
    tick(h, et(MON28, 8, 1))
    assert h.j.rows() == [] and d.close_reads == 1                   # retried every 5 minutes, not every second
    d.px = {BUY: 80.0}
    tick(h, et(MON28, 8, 5, 1))
    assert h.book.open


def test_quotes_down_for_the_whole_window_never_halt_and_the_next_day_books_it():
    h, eng, d = make()
    d.down = True
    for s in range(0, 120, 5):
        tick(h, et(BUY, 15, 58) + s)
    assert not h.book.halted and h.j.rows() == []
    d.down, d.px = False, {BUY: 80.0}
    tick(h, et(EVE, 8, 0))
    assert h.book.open and h.book.open[0].meta["buy_booked"]
    d.down = True
    for s in range(0, 120, 5):
        tick(h, et(SELL, 15, 58) + s)
    assert h.book.open and not h.book.halted
    d.down, d.px = False, {BUY: 80.0, SELL: 81.0}
    tick(h, et(JAN4, 8, 0))
    assert h.j.get("2026-12")["status"] == "closed"


# ---- one trade a month, limits, halts
def test_a_restart_never_buys_twice():
    h, eng, d = held()
    h2, eng2, _ = restart(h, BUY)
    tick(h2, et(BUY, 15, 58, 40), 80.0, 80.01)
    assert len(h2.book.open) == 1 and len(h2.j.rows()) == 1 and h2.book.open[0].id == h.book.open[0].id


def _halt_account(h):
    h.account.halt("safety: test")


def _pause(h):
    h.e.risk.st.paused = True


def _fill_cap(h):
    h.other_risk = lambda: 2300.0


@pytest.mark.parametrize("block,word", [(_halt_account, "halted"), (_pause, "paused"), (_fill_cap, "open-risk cap")])
def test_a_blocked_month_is_skipped_and_never_filled_in(block, word):
    h, eng, d = make()
    block(h)
    tick(h, et(BUY, 15, 58), 80.0, 80.01)
    row = h.j.get("2026-12")
    assert not h.book.open and row["status"] == "skipped" and word in row["reason"]
    d.px = {BUY: 80.0, SELL: 81.0}
    for day in (EVE, JAN4):
        h2, _, _ = restart(h, day)
        tick(h2, et(day, 9, 31), 80.0, 80.01)
        assert not h2.book.open and not h2.e.journal.trades()


def test_a_block_counts_even_while_quotes_are_down():
    h, eng, d = make()
    d.down = True
    _pause(h)
    tick(h, et(BUY, 15, 58))
    assert h.j.get("2026-12")["status"] == "skipped"


def test_a_robinhood_sign_out_is_an_outage_not_a_block():
    h, eng, d = make()
    d.down, eng.rh_signed_out = True, "Robinhood sign-in expired"
    eng.risk.halt(eng.rh_signed_out, sticky=False)
    tick(h, et(BUY, 15, 58))
    assert h.j.rows() == []                                          # filled in once Evan has signed in and restarted
    d.down, d.px = False, {BUY: 80.0}
    h2, _, _ = restart(h, EVE)
    tick(h2, et(EVE, 8, 0))
    assert h2.book.open and h2.book.open[0].meta["buy_booked"]


def _lost(h, month, pnl):
    p = M.SharePosition("TLT", 62, 80.0, et(BUY, 15, 58), risk=250.0, status="closed")
    p.realized = pnl
    h.j.save(month, "closed", p, 0.0)


def test_down_500_in_total_pauses_new_trades_until_evan_resumes():
    h, eng, d = make(date(2027, 1, 22), start=False)
    _lost(h, "2026-12", -500.0)
    asyncio.run(h.start())
    assert "$500" in h.book.blocked
    tick(h, et(date(2027, 1, 22), 15, 58), 80.0, 80.01)
    assert not h.book.open and "$500" in h.j.get("2027-01")["reason"]
    feb = date(2027, 2, 19)
    h2, _, _ = restart(h, feb, loss_from="2027-02")
    tick(h2, et(feb, 15, 58), 80.0, 80.01)
    assert h2.book.open


def test_the_pause_line_also_stops_booked_trades():
    d = FakeTLT()
    d.px = {BUY: 92.0, SELL: 81.0, date(2027, 1, 22): 82.0, date(2027, 1, 29): 83.0}     # December loses $595
    h, eng, _ = make(FEB1, data=d)
    tick(h, et(FEB1, 8, 0))
    assert [r["status"] for r in h.j.rows()] == ["closed", "skipped"] and h.book.blocked


def test_shutdown_keeps_it_and_book_as_own_halt_leaves_it():
    h, eng, d = held()
    asyncio.run(h.flatten("shutdown", et(BUY, 15, 59)))
    eng.risk.halt("book A daily loss", flatten=True, scope="A")
    tick(h, et(EVE, 10, 0), 80.0, 80.01)
    assert h.book.open


@pytest.mark.parametrize("quotes", [True, False])
def test_kill_sells_it_and_the_month_is_over(quotes):
    h, eng, d = held()
    h.book.open[0].mark = 79.5
    t = et(EVE, 10, 0)
    eng.feed.t = t
    if quotes:
        d.set(79.0, 79.01, t)
    else:
        d.down = True
    asyncio.run(h.kill(t))
    [tr] = eng.journal.trades()
    assert not h.book.open and tr["exit_reason"].startswith("KILL switch")
    assert ("last mark 79.50" in tr["exit_reason"]) is (not quotes)
    d.down, d.px = False, {BUY: 80.0, SELL: 81.0}
    h2, _, _ = restart(h, JAN4)
    tick(h2, et(JAN4, 9, 31), 80.0, 80.01)
    assert len(eng.journal.trades()) == 1


def test_an_account_wide_halt_sells_it():
    h, eng, d = held()
    eng.risk.halt("safety: broker mismatch", flatten=True, scope="account")
    tick(h, et(EVE, 10, 0), 79.0, 79.01)
    assert not h.book.open and "safety" in eng.journal.trades()[0]["exit_reason"]


def test_a_failed_trade_write_keeps_the_position_and_three_halt_book_m_only():
    h, eng, d = held()
    real = eng.journal.record_trade

    def broken(*a, **k):
        raise RuntimeError("disk full (test)")
    eng.journal.record_trade = broken
    for s in (0, 5, 10):
        assert h.book.open and h.book.open[0].status == "open" and h.book.open[0].qty == 62
        tick(h, et(SELL, 15, 58, s), 81.0, 81.01)
    assert h.book.halted and not eng.risk.st.halted and h.book.open
    eng.journal.record_trade = real
    tick(h, et(SELL, 15, 58, 20), 81.0, 81.01)
    assert not h.book.open and len(eng.journal.trades()) == 1


def test_a_failed_row_write_never_records_the_trade_twice():
    h, eng, d = held()
    eng.journal.db.execute("CREATE TRIGGER no_close BEFORE INSERT ON m_positions WHEN NEW.status='closed' "
                           "BEGIN SELECT RAISE(ABORT, 'disk full (test)'); END")
    tick(h, et(SELL, 15, 58), 81.0, 81.01)
    assert h.book.open and eng.journal.trades() == []
    eng.journal.db.execute("DROP TRIGGER no_close")
    tick(h, et(SELL, 15, 58, 5), 81.0, 81.01)
    assert not h.book.open and len(eng.journal.trades()) == 1 and h.j.get("2026-12")["status"] == "closed"


def test_an_unreadable_row_halts_the_book():
    h, eng, d = make(start=False)
    h.j.db.execute("INSERT INTO m_positions VALUES ('2026-12','open','',1.0,'{broken')")
    asyncio.run(h.start())
    assert h.book.halted and "2026-12" in h.book.halt_reason
    tick(h, et(BUY, 15, 58), 80.0, 80.01)
    assert not h.book.open


def test_a_year_missing_from_the_calendar_warns_and_trades_nothing():
    day = date(2029, 1, 24)
    h, eng, d = make(day, first_month="2029-01")
    tick(h, et(day, 15, 58), 80.0, 80.01)
    assert not h.book.open and any("calendar.holidays" in e["msg"] for e in eng.bus.of("log"))


# ---- wiring
def test_group_shows_m_on_the_strip_and_shares_its_risk():
    h, eng, d = make()
    g = HostGroup(None, None, None, None, h)
    tick(h, et(BUY, 15, 58), 80.0, 80.01)
    assert [b["book"] for b in g.snapshot()["books"]] == ["A", "M"] and g.open_risk() == 250
    assert eng.bus.of("books")[-1]["books"][1]["trades"] == 1


def test_build_is_paper_only_idle_in_sim_and_only_reviews_in_shadow():
    from f_fakes import FakeRH
    cfg = copy.deepcopy(BASE)
    eng = FakeEngine(FakeQuotes(), cfg)
    assert build_m(eng, cfg, provider="sim") is None and build_m(eng, cfg, provider="alpaca") is None
    rh = FakeRH()
    h = build_m(eng, cfg, rh=rh, mode="shadow", provider="alpaca", data=FakeTLT())
    eng.feed.t = et(BUY, 9, 10)
    asyncio.run(h.start())
    tick(h, et(BUY, 15, 58), 80.0, 80.01)
    assert h.book.open and [t for t, _ in rh.calls] == ["review_equity_order"]
    cfg["books"]["M_month_end"]["paper_only"] = False
    with pytest.raises(SystemExit):
        build_m(eng, cfg, rh=rh, provider="alpaca")
    cfg["books"]["M_month_end"]["enabled"] = False
    assert build_m(eng, cfg, rh=rh, provider="alpaca") is None


# ------------------------------------------------------------------ report
from agentdesk.books.m_report import build_m_report, dividends_inside, format_m_report    # noqa: E402


def _month(j, month, buy, sell, entry, exit_, close_buy, close_sell, **meta):
    p = M.SharePosition("TLT", 62, entry, et(buy, 15, 58), risk=250.0, status="closed", closed_ts=et(sell, 15, 58),
                        meta={"month": month, "buy": str(buy), "sell": str(sell), "close_buy": close_buy,
                              "close_sell": close_sell, **meta})
    p.realized, p.mark, p.exit_reason = (exit_ - entry) * 62, exit_, "month end"
    p.fills = [{"ts": 1, "side": "buy", "qty": 62, "px": entry, "why": "month end"},
               {"ts": 2, "side": "sell", "qty": 62, "px": exit_, "why": "month end"}]
    j.save(month, "closed", p, 0.0)


def _report_journal():
    h, _, _ = make(start=False)
    _month(h.j, "2026-12", BUY, SELL, 80.00, 81.00, 79.98, 81.03)
    _month(h.j, "2027-01", date(2027, 1, 22), date(2027, 1, 29), 82.00, 81.00, 82.00, 81.01, buy_booked=True)
    h.j.save("2027-02", "skipped", None, 0.0, "paused")
    return h.j


def test_report_subtracts_cash_interest_and_scores_live_fills_only():
    r = build_m_report(_report_journal(), 0.0433)
    dec, jan = r["months"]
    assert dec["pnl"] == pytest.approx(62) and dec["interest"] == pytest.approx(80 * 62 * 0.0433 * 8 / 365)
    assert dec["after_cash"] == pytest.approx(dec["pnl"] - dec["interest"])
    assert r["pnl"] == pytest.approx(0) and r["wins"] == 1
    # Dec bought 2 cents above the close and sold 3 below; January's buy was booked, so only its sell counts
    want = [0.02 / 79.98 * 1e4, 0.03 / 81.03 * 1e4, 0.01 / 81.01 * 1e4]
    assert r["gap_bp"] == pytest.approx(sum(want) / 3) and r["live_fills"] == 3 and r["booked"] == 1
    text = format_m_report(r)
    assert "buy booked" in text and "2027-02  no trade: paused" in text and "2 months" in text


def test_report_charges_an_early_exit_only_for_the_days_it_was_held():
    h, eng, d = held()
    eng.feed.t = et(EVE, 10, 0)
    d.set(79.0, 79.01, eng.feed.t)
    asyncio.run(h.kill(eng.feed.t))
    [m] = build_m_report(h.j, 0.0433, [date(2026, 12, 28)])["months"]
    assert m["interest"] == pytest.approx(80.018 * 62 * 0.0433 / 365) and m["ex_dividend"] is None


def test_report_on_an_empty_journal_says_so():
    h, _, _ = make(start=False)
    assert "no closed months yet" in format_m_report(build_m_report(h.j, 0.0433)).lower()


def test_report_shows_an_open_month():
    h, eng, d = held()
    assert "2026-12  open" in format_m_report(build_m_report(h.j, 0.0433))


def test_a_distribution_inside_the_window_is_flagged():
    # the buyer at the close of an ex-date doesn't get it; a holder over the ex-date does
    r = build_m_report(_report_journal(), 0.0433, [date(2026, 12, 28), date(2027, 1, 22), date(2027, 2, 1)])
    assert [m["ex_dividend"] for m in r["months"]] == ["2026-12-28", None]
    assert "distribution on 2026-12-28 not counted" in format_m_report(r)
    assert dividends_inside([date(2026, 12, 31)], BUY, SELL) == date(2026, 12, 31)
    assert "not checked" in format_m_report(build_m_report(_report_journal(), 0.0433, None))


def test_ex_dates_come_from_alpaca_by_symbol(monkeypatch):
    from agentdesk.books.m_report import fetch_ex_dates
    monkeypatch.setenv("ALPACA_API_KEY_ID", "k")
    monkeypatch.setenv("ALPACA_API_SECRET_KEY", "s")
    seen = {}

    class Http:
        def get(self, url, **kw):
            seen.update(kw["params"], url=url)

            class R:
                raise_for_status = staticmethod(lambda: None)
                json = staticmethod(lambda: {"corporate_actions": {"cash_dividends": [
                    {"symbol": "TLT", "rate": 0.3, "ex_date": "2027-01-04", "process_date": "2027-01-08"}]}})
            return R()
    assert fetch_ex_dates("TLT", date(2026, 12, 1), date(2027, 1, 5), Http()) == [date(2027, 1, 4)]
    assert seen["types"] == "cash_dividend" and seen["end"] == "2027-02-19"


def test_the_crew_is_told_about_book_m():
    from agentdesk import crew
    assert "M " in crew.books_text(BASE) and "Treasury" in crew.books_text(BASE) and "M" in crew.BOOK_LETTERS
