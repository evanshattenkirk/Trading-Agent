"""The Mac sleeping through market hours (full review 2026-12-22, finding 1). The engine process is frozen while it
sleeps, so on waking: the time asleep never counts toward a quote's age (12 of 24 halts followed a sleep), the
missed 1m/5m/15m bars are fetched before book A trades again, and the minutes the engine really ran are saved."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agentdesk.clock import is_rth
from agentdesk.feeds.base import Heartbeat, Quote
from agentdesk.indicators import MACDValue

from test_engine_journal_bars import FRI, MON, beat, bar1m, ct_ts, engine, history, live as _live
from test_engine_journal_bars import restarted as _restarted
from test_safety import open_pos, run


def seconds(e, start, end):
    async def go():
        t = start
        while t < end and not e.risk.st.halted:
            t += 1
            e.feed.t = t
            e._watchdog(t)
        return t
    return run(go())


# ---------------------------------------------------------------- the stale-quote watchdog
def test_time_asleep_does_not_count_toward_a_quotes_age():
    e = engine()
    pos = open_pos(e)
    t0 = e.feed.t
    seconds(e, t0, t0 + 3)
    pos.last_quote_ts = t0 + 3.5                 # a quote after the last check, then 15 minutes asleep
    e.feed.t = t0 + 900
    e._watchdog(t0 + 900)
    assert not e.risk.st.halted
    e.quotes.q = Quote(1.00, 1.04, t0 + 905)
    run(e.manage(t0 + 905))                      # the first quote after waking
    seconds(e, t0 + 905, t0 + 914)
    assert not e.risk.st.halted and e.open


def test_no_quote_after_waking_still_halts_ten_seconds_later():
    e = engine()
    open_pos(e)
    t0 = e.feed.t
    seconds(e, t0, t0 + 2)
    e._watchdog(t0 + 900)
    end = seconds(e, t0 + 900, t0 + 930)
    assert e.risk.st.halted and t0 + 909 <= end <= t0 + 911


def test_a_quote_from_after_the_wake_gets_no_credit_for_the_sleep():               # Codex review of PR #78
    for fresh in (True, False):                  # a fill that lands on waking, or an open position quoted on waking
        e = engine()
        t0 = e.feed.t
        if not fresh:
            open_pos(e)
        seconds(e, t0, t0 + 2)
        pos = open_pos(e) if fresh else e.open[0][0]
        pos.last_quote_ts = t0 + 899             # before the first watchdog check after the sleep
        e._watchdog(t0 + 900)
        end = seconds(e, t0 + 900, t0 + 930)
        assert e.risk.st.halted and end == t0 + 910


def test_a_position_opened_after_a_quiet_hour_is_not_mistaken_for_a_sleep():
    e = engine()
    t0 = e.feed.t
    seconds(e, t0, t0 + 60)                      # nothing open: the watchdog's clock keeps running
    e.feed.t = t0 + 60
    open_pos(e).last_quote_ts = t0 + 60
    end = seconds(e, t0 + 60, t0 + 90)
    assert e.risk.st.halted and end == t0 + 71


# ---------------------------------------------------------------- the bars the sleep left out
def restarted(now, hist):
    e, fed, seen = _restarted(now, hist)
    e.inline = False                                              # a real session, not the simulator
    return e, fed, seen


def live(e, ts, px):
    e._second_at = ts - 1                                         # awake since the last item: the heartbeats in between
    _live(e, ts, px)


def awake(e, ts):
    e._second_at = ts - 1
    beat(e, ts)


def slept(e, asleep_at, awake_at, hist_after):
    """Runs to `asleep_at`, then the next item is a heartbeat at `awake_at` with the full history on offer."""
    beat(e, asleep_at)
    e.feed.hist = hist_after
    beat(e, awake_at)


def beat_and_finish(e, ts):
    """A heartbeat, then whatever background task it started, in one event loop."""
    import asyncio

    async def go():
        e.feed.t, e._second_at = ts, ts - 1
        await e.on_item(Heartbeat(ts))
        rest = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        await asyncio.gather(*rest)
    run(go())


def test_waking_refills_the_missed_bars_and_holds_book_a_until_then():
    e, _, seen = restarted(ct_ts(MON, 10, 2, 20), history(today_until=(10, 2)))
    asked = []
    e.sig.ready = lambda: True
    e.sig.evaluate = lambda *a: asked.append(a)
    live(e, ct_ts(MON, 10, 2, 40), 660.0)
    full = history(today_until=(10, 24))
    slept(e, ct_ts(MON, 10, 2, 50), ct_ts(MON, 10, 21, 30), full)
    live(e, ct_ts(MON, 10, 21, 40), 660.5)
    awake(e, ct_ts(MON, 10, 22, 0.5))                             # the half-slept minute closes: no entry on it
    assert asked == [] and any("asleep" in x.get("msg", "") for x in seen)
    live(e, ct_ts(MON, 10, 22, 10), 661.0)
    beat_and_finish(e, ct_ts(MON, 10, 22, 25))
    h = {b.t: b for b in full}
    ones = [x["t"] for x in e.bars["1m"]]
    assert ones == [ct_ts(MON, 8, 30) + 60 * i for i in range(112)]     # 08:30..10:21, each once, none missing
    assert next(x for x in e.bars["1m"] if x["t"] == ct_ts(MON, 10, 21))["c"] == h[ct_ts(MON, 10, 21)].c
    assert e.tb["1m"].cur.t == ct_ts(MON, 10, 22) and e.tb["1m"].cur.c == 661.0      # the live minute carries on
    assert e.tb["5m"].cur.t == ct_ts(MON, 10, 20) and e.tb["5m"].cur.c == 661.0
    assert e.tb["15m"].cur.t == ct_ts(MON, 10, 15)
    e.sig.ready = lambda: True
    e.sig.evaluate = lambda *a: asked.append(a)
    awake(e, ct_ts(MON, 10, 23, 0.5))
    assert asked                                                  # book A looks for entries again


def test_the_144t_series_and_its_used_crosses_survive_the_refill():
    e, _, _ = restarted(ct_ts(MON, 10, 2, 20), history(today_until=(10, 2)))
    tick = e.sig.tf[e.tick_tf]
    e.sig.used_crosses.add((e.tick_tf, "up", 3))
    slept(e, ct_ts(MON, 10, 2, 50), ct_ts(MON, 10, 21, 30), history(today_until=(10, 24)))
    beat_and_finish(e, ct_ts(MON, 10, 22, 25))
    assert e.sig.tf[e.tick_tf] is tick and (e.tick_tf, "up", 3) in e.sig.used_crosses
    assert ("1m", "up", e.sig.tf["1m"].cross_up_id) in e.sig.used_crosses     # a cross it slept through isn't traded


def test_a_failed_refill_is_retried_and_book_a_keeps_waiting():
    e, _, seen = restarted(ct_ts(MON, 10, 2, 20), history(today_until=(10, 2)))
    good = e.feed.history_1m

    async def down(days):
        raise OSError("no route to host")
    slept(e, ct_ts(MON, 10, 2, 50), ct_ts(MON, 10, 21, 30), history(today_until=(10, 26)))
    e.feed.history_1m = down
    beat_and_finish(e, ct_ts(MON, 10, 22, 25))
    assert e._refill_from is not None and not e.risk.st.halted and e._errors == 0
    assert any("no route to host" in x.get("msg", "") for x in seen)
    e.feed.history_1m = good
    beat_and_finish(e, ct_ts(MON, 10, 22, 40))                    # not hammered: once a minute
    assert e._refill_from is not None
    beat_and_finish(e, ct_ts(MON, 10, 23, 26))
    assert e._refill_from is None
    ones = [x["t"] for x in e.bars["1m"]]
    assert ones == [ct_ts(MON, 8, 30) + 60 * i for i in range(113)]


def test_a_short_stall_or_a_sleep_outside_market_hours_refills_nothing():
    e, _, _ = restarted(ct_ts(MON, 10, 2, 20), history(today_until=(10, 2)))
    beat(e, ct_ts(MON, 10, 2, 30))
    beat(e, ct_ts(MON, 10, 2, 42))
    assert e._refill_from is None
    e, _, _ = restarted(ct_ts(MON, 7, 10), history(today_until=(7, 10)))
    beat(e, ct_ts(MON, 7, 11))
    beat(e, ct_ts(MON, 8, 5))
    assert e._refill_from is None


def test_waking_the_next_morning_after_the_open_starts_the_new_day():
    e, _, _ = restarted(ct_ts(FRI, 14, 0), [b for b in history() if b.t < ct_ts(FRI, 14, 0)])
    beat(e, ct_ts(FRI, 14, 0, 30))
    assert is_rth(ct_ts(MON, 10, 2))
    beat(e, ct_ts(MON, 10, 2))
    assert str(e.day) == str(MON)


def test_an_exit_cross_that_happened_asleep_still_reaches_the_open_position():
    e, _, _ = restarted(ct_ts(MON, 10, 2, 20), history(today_until=(10, 2)))
    calls = []

    class Plan:
        exit_tf = "1m"

        def on_cross_down(self, tf, ripping):
            calls.append(tf)
    pos = open_pos(e)
    e.open[0] = (pos, Plan())
    e.manage = lambda now: _none()
    e._watchdog = lambda now: None
    beat(e, ct_ts(MON, 10, 2, 50))
    full = [b if b.t < ct_ts(MON, 10, 10) else bar1m(b.t, b.o, b.o - 0.4 * (b.t - ct_ts(MON, 10, 9)) / 60)
            for b in history(today_until=(10, 24))]               # price falls while the Mac sleeps
    slept(e, ct_ts(MON, 10, 2, 51), ct_ts(MON, 10, 21, 30), full)
    calls.clear()
    e.sig.tf["1m"].last = MACDValue(1.0, 0.0)                     # still bullish as far as the engine knew
    beat_and_finish(e, ct_ts(MON, 10, 22, 25))
    assert not e.sig.tf["1m"].last.bull
    assert "1m" in calls


async def _none():
    return None


# ---------------------------------------------------------------- minutes the engine really ran
def test_the_engine_saves_each_session_minute_it_ran():
    e, _, _ = restarted(ct_ts(MON, 10, 2, 20), history(today_until=(10, 2)))
    for s in range(0, 150):
        e._cover(ct_ts(MON, 10, 2) + s)
    e._cover(ct_ts(MON, 10, 30))                                  # 10:04 had 30 s, then asleep
    e._cover(ct_ts(MON, 10, 31))                                  # 10:30 had 1 s: not a minute it ran
    e._cover(ct_ts(MON, 15, 0))
    for s in range(0, 90):
        e._cover(ct_ts(MON, 15, 0) + s)                           # after the close
    assert e.journal.engine_minutes(str(MON)) == [ct_ts(MON, 10, m) for m in (2, 3, 4)]
