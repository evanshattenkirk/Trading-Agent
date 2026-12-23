"""Momentum breaks and FVGs, show and log only (Evan, 2026-12-23): the tracker, the tag on book A's entries, and proof
that neither can change a trade. The rules' match with the research is in research/tests/test_setups_parity.py."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agentdesk.bars import Bar
from agentdesk.setups import SetupTracker

from test_engine_journal_bars import FRI, MON, ct_ts


def feed(tr, day, closes5, start=(8, 30), skip=()):
    """1-minute bars from 5-minute closes (closes5[0] is the first open): straight lines, no wicks."""
    t, k = ct_ts(day, *start), 0
    for a, b in zip(closes5, closes5[1:]):
        for i in range(5):
            o, c = a + (b - a) * i / 5, a + (b - a) * (i + 1) / 5
            if k not in skip:
                tr.on_1m(Bar("1m", t, o, max(o, c), min(o, c), c, 1.0, 1, t + 60))
            t, k = t + 60, k + 1
    return t


QUIET = [100, 100.5] * 8                # 15 bars, each 0.5 wide
UP = QUIET + [100, 103, 103.4]          # a flat step down, a break to 103 and a gap 100.5..103


def test_a_break_and_the_gap_it_leaves():
    tr = SetupTracker()
    now = feed(tr, MON, UP)
    st = tr.state()
    assert [(m["lvl"], m["px"]) for m in st["mb"]] == [(100.5, 103)]
    z, = st["fvg"]
    assert (z["bot"], z["top"], z["mb"], z["broken"], z["tap"]) == (100.5, 103, True, False, None)
    assert z["from"] == now and z["end"] == now + 3600 and z["t"] == now - 600
    g = tr.tag(now, 104.0)
    assert g == {"mb": True, "mb_age_min": 5, "fvg": True, "zone": [100.5, 103], "fvg_age_min": 0, "in_zone": False,
                 "tapped": False}
    assert tr.tag(now, 102.0)["in_zone"]
    assert not tr.tag(now + 3600, 104.0)["fvg"] and not tr.tag(now + 1501, 104.0)["mb"] and tr.tag(now + 1500, 104.0)["mb"]


def test_a_close_below_the_gap_ends_it():
    tr = SetupTracker()
    now = feed(tr, MON, UP)
    tr.on_1m(Bar("1m", now, 104, 104, 100, 100.4, 1.0, 1, now + 60))
    z, = tr.state()["fvg"]
    assert z["broken"] and z["end"] == now + 60 and z["tap"] is None
    assert not tr.tag(now + 60, 100.4)["fvg"]


def test_a_missing_minute_never_makes_a_signal():
    for hole in (76, 81, 87):                          # in each of the gap's three bars
        tr = SetupTracker()
        feed(tr, MON, UP, skip={hole})
        assert tr.state()["fvg"] == [], hole
    tr = SetupTracker()
    feed(tr, MON, UP, skip={81})                       # the breakout bar itself
    assert tr.state()["mb"] == []


def test_a_new_day_clears_the_signals_and_keeps_the_atr():
    tr = SetupTracker()
    feed(tr, FRI, UP)
    now = feed(tr, MON, [104, 104.5])
    assert tr.state() == {"mb": [], "fvg": []}
    assert tr.tag(now, 104.5) == {"mb": False, "mb_age_min": None, "fvg": False, "zone": None, "fvg_age_min": None,
                                  "in_zone": False, "tapped": False}
    tr.new_session()
    assert tr.tag(now, 104.5) is not None


def test_no_tag_before_the_atr_is_known():
    tr = SetupTracker()
    now = feed(tr, MON, QUIET[:14])                    # 13 bars
    assert tr.tag(now, 100.0) is None


def test_the_zone_holding_the_price_is_named_before_a_newer_one():
    tr = SetupTracker()
    now = feed(tr, MON, UP + [107, 108])               # gaps 100.5..103 (older) and further ones above
    zones = tr.state()["fvg"]
    assert len(zones) >= 2
    assert tr.tag(now, 102.0)["zone"] == [100.5, 103] and tr.tag(now, 102.0)["in_zone"]
    assert tr.tag(now, 108.5)["zone"] == [zones[-1]["bot"], zones[-1]["top"]]


def test_a_pullback_after_the_entry_is_not_in_its_tag():
    tr = SetupTracker()                                # the order took a minute to fill; the tag is as of the signal
    now = feed(tr, MON, UP)
    tr.on_1m(Bar("1m", now, 103.4, 103.4, 102.5, 103.2, 1.0, 1, now + 60))
    assert tr.tag(now, 103.4)["tapped"] is False and tr.tag(now + 60, 103.2)["tapped"] is True


def test_prints_after_an_early_close_are_ignored():
    a, b = SetupTracker(early_close=[str(FRI)]), SetupTracker()
    feed(a, FRI, QUIET, start=(10, 30)); feed(b, FRI, QUIET, start=(10, 30))       # up to 11:45
    want = list(b._ranges)
    feed(a, FRI, [100, 100.01] * 10, start=(12, 0))
    assert list(a._ranges) == want


def test_a_minute_only_partly_seen_never_makes_a_signal():
    tr = SetupTracker()
    tr.partial_minute(ct_ts(MON, 8, 30) + 60 * 87 + 50)                              # started 50 s into it
    feed(tr, MON, UP)
    assert tr.state()["fvg"] == [] and len(tr.state()["mb"]) == 1


# ---------------------------------------------------------------- the engine: tag, payloads, restart, never a trade
import asyncio
import copy
import json
import logging
import sqlite3

from agentdesk.__main__ import build
from agentdesk.config import load_config
from agentdesk.exits import ExitIntent
from agentdesk.journal import Journal
from agentdesk.strategy import EntrySignal

from test_engine_journal_bars import bar1m, history, restarted, taps
from test_safety import engine, open_pos, run
from test_sleep import beat_and_finish, slept

NOTHING = {"mb": [], "fvg": []}


def jumpy(until=(10, 24)):
    """history() with two hard pushes on Monday, so there is something to rebuild."""
    out, off = [], 0.0
    for b in history(today_until=until):
        if b.t in (ct_ts(MON, 9, 36), ct_ts(MON, 10, 11)):
            out.append(bar1m(b.t, b.o + off, b.c + off + 2.5))
            off += 2.5
        else:
            out.append(bar1m(b.t, b.o + off, b.c + off))
    return out


def enter(e, now=ct_ts(MON, 10, 24)):
    e.feed.t = now
    run(e.enter(EntrySignal("call", "SWING", now, e.price, "1m", ("1m", 1))))


def test_an_entry_carries_the_tag_to_the_page_and_the_journal():
    e, _, _ = restarted(ct_ts(MON, 10, 24), jumpy())
    seen = taps(e)
    want = e.setups.tag(ct_ts(MON, 10, 24), e.price)
    assert want["mb"] and want["fvg"]
    enter(e)
    pos = e.open[0][0]
    assert pos.setups == want and next(x for x in seen if x["type"] == "position")["pos"]["setups"] == want
    run(e.exit(pos, e.open[0][1], ExitIntent(pos.qty, "test", urgent=True), ct_ts(MON, 10, 25)))
    assert json.loads(e.journal.trades()[0]["setups"]) == want
    assert e.snapshot()["setups"] == e.setups.state() != NOTHING


def test_an_old_journal_gains_the_column(tmp_path):
    p = tmp_path / "j.db"
    Journal(p).db.close()
    db = sqlite3.connect(p)
    db.execute("ALTER TABLE trades DROP COLUMN setups")
    db.commit(); db.close()
    e = engine()
    e.journal = Journal(p)
    pos = open_pos(e)
    run(e.exit(pos, e.open[0][1], ExitIntent(pos.qty, "test", urgent=True), e.feed.t))
    assert e.journal.trades()[0]["setups"] is None                 # opened without the tracker: no tag


def test_a_restart_and_a_refill_rebuild_the_same_signals():
    whole, _, _ = restarted(ct_ts(MON, 10, 24), jumpy())
    assert len(whole.setups.state()["fvg"]) >= 2
    e, _, _ = restarted(ct_ts(MON, 10, 2, 20), jumpy(until=(10, 2)))
    assert e.setups.state() != whole.setups.state()
    slept(e, ct_ts(MON, 10, 2, 50), ct_ts(MON, 10, 21, 30), jumpy())
    e.inline = False
    e._second_at = ct_ts(MON, 10, 2, 50)
    from test_engine_journal_bars import beat
    beat(e, ct_ts(MON, 10, 23, 30))
    beat_and_finish(e, ct_ts(MON, 10, 24, 25))
    assert e.setups.state() == whole.setups.state()


def test_the_minute_the_engine_starts_in_counts_as_partly_seen():
    e, _, _ = restarted(ct_ts(MON, 10, 2, 50), jumpy(until=(10, 2)))
    assert e.setups._partial == {ct_ts(MON, 10, 2)}


class Broken:
    def __getattr__(self, name):
        raise RuntimeError("boom")


def test_a_broken_tracker_never_blocks_an_entry(caplog):
    e, _, _ = restarted(ct_ts(MON, 10, 24), jumpy())
    e.setups = Broken()
    with caplog.at_level(logging.WARNING, logger="agentdesk.engine"):
        run(e._on_bar(bar1m(ct_ts(MON, 10, 24), e.price, e.price)))
        enter(e, ct_ts(MON, 10, 25))
    assert e.open and e.open[0][0].setups is None and e.snapshot()["setups"] == NOTHING
    assert len([r for r in caplog.records if "boom" in r.getMessage()]) == 1
    assert not e._streaks and not e.risk.st.halted


def sim_trades(broken):
    engine, bus = build(copy.deepcopy(load_config()), "sim", 0, 3, "2026-09-28")
    engine.inline = True
    if broken:
        engine.setups = Broken()
    asyncio.run(engine.run())
    ts = engine.journal.trades()
    rows = [{k: v for k, v in t.items() if k != "setups"} for t in ts]
    return rows, [t["setups"] for t in ts if t["book"] == "A"], engine.risk.st.day_pnl


@pytest.mark.slow
def test_a_simulated_day_trades_the_same_with_and_without_the_signals():
    (a, tags, pa), (b, none, pb) = sim_trades(False), sim_trades(True)
    assert a and a == b and pa == pb
    assert len(tags) >= 10 and all(tags) and not any(none)
