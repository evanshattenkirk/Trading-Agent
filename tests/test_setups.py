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
