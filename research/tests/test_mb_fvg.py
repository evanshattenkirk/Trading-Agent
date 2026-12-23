"""Tests for research/mb_fvg.py: the frozen signal rules, no look-ahead, and fills after the decision."""
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "research"))
import mb_fvg as x  # noqa: E402

DAY = date(2026, 9, 1)


def sess(path5, wick=0.0, opt=None):
    """A session from 5-minute closes: each 5-minute bar moves in a straight line. Flat after the path ends."""
    p = list(path5) + [path5[-1]] * (79 - len(path5))
    snap = np.concatenate([np.linspace(p[i], p[i + 1], 6)[:-1] for i in range(78)] + [[p[78]]])
    o, c = snap[:-1], snap[1:]
    return x.Sess(DAY, "t", o, np.maximum(o, c) + wick, np.minimum(o, c) - wick, c, np.full(14, 1.0), opt)


FLAT10 = [100, 100.5] * 5            # ten quiet bars, high 100.5


def test_momentum_break_needs_close_above_the_hour_high():
    s = sess(FLAT10 + [100, 102.0])  # bar 9 = 100.5 -> 100, bar 10 = 100 -> 102
    sig = x.signals(s)["S-MB"]
    assert [e[0] for e in sig] == [55]                      # known when bar 10 closes
    assert sig[0][1] == pytest.approx(100.0)                # stop at the bar's low
    assert x.signals(sess(FLAT10 + [100, 100.4]))["S-MB"] == []


def test_momentum_break_needs_body_and_strong_close():
    a = dict(o5=np.full(8, 100.0), l5=np.full(8, 99.5), atr=np.full(9, 1.0))
    def mb(o, h, l, c):
        o5, h5, l5, c5 = a["o5"].copy(), np.full(8, 100.5), a["l5"].copy(), np.full(8, 100.0)
        o5[7], h5[7], l5[7], c5[7] = o, h, l, c
        return bool(x.momentum_breaks(o5, h5, l5, c5, a["atr"])[7])
    assert mb(100, 102, 100, 101.8)
    assert not mb(100.1, 101.0, 100, 101.0)                 # body 0.9 < 1.0 ATR
    assert not mb(100, 103, 100, 101.5)                     # closes in the middle of its range


def test_fvg_needs_a_gap_of_a_quarter_atr():
    h5, l5 = np.array([100.0, 102, 103]), np.array([99.0, 100, 100.25])
    assert x.fvgs(h5, l5, np.ones(4)) == [2]
    assert x.fvgs(h5, np.array([99.0, 100, 100.24]), np.ones(4)) == []


def test_fvg_entry_on_the_first_pullback_and_dies_below_the_gap():
    # bars 10, 11: 100 -> 103 -> 104: bar 11's low 103 v bar 9's high 100.5 = gap 100.5..103
    up = FLAT10 + [100, 103, 104]
    e = x.signals(sess(up + [102]))["S-FVG"]
    assert len(e) == 1 and 61 <= e[0][0] <= 65              # inside bar 12, after a minute that touched 103
    assert e[0][1] == pytest.approx(100.0)                  # stop at the middle bar's low
    assert x.signals(sess(up + [102]))["S-BOTH"] == e       # the middle bar is a momentum break
    later = x.signals(sess(up + [105, 106]))["S-FVG"]       # never pulls back to 103: only a later gap can trade
    assert all(q[1] > 100.0 for q in later)
    s = sess(up)
    s.o[60], s.c[60], s.l[60], s.h[60] = 104, 99, 99, 104   # straight through the gap in one minute
    assert x.signals(s)["S-FVG"] == []


def test_signals_never_use_later_bars():
    rng = np.random.default_rng(1)
    for _ in range(20):
        p = 100 + np.cumsum(rng.standard_t(3, 391)) * 0.2
        mk = lambda q: x.Sess(DAY, "t", q[:-1], np.maximum(q[:-1], q[1:]), np.minimum(q[:-1], q[1:]), q[1:], np.full(14, 0.8))
        cut = int(rng.integers(100, 300))
        q = p.copy()
        q[cut + 1:] = p[cut] + np.cumsum(rng.normal(0, 1, 390 - cut))       # another future after minute `cut`
        a, b = x.signals(mk(p)), x.signals(mk(q))
        for t in x.TESTS:
            assert [e for e in a[t] if e[0] <= cut] == [e for e in b[t] if e[0] <= cut]
        for t in ("A+MB", "A+FVG"):
            assert (x.allowed(mk(p))[t][:cut + 1] == x.allowed(mk(q))[t][:cut + 1]).all()


def test_mirror_is_the_exact_short_side():
    s = sess(FLAT10 + [100, 98.0])
    assert x.signals(s)["S-MB"] == []
    e = x.signals(sess([200 - v for v in FLAT10 + [100, 102.0]]).mirror())["S-MB"]
    assert [q[0] for q in e] == [55] and e[0][1] == pytest.approx(-100.0)


def test_spot_trade_stop_before_target_and_time_exit():
    s = sess([100] * 12)
    s.h[60], s.l[60] = 103, 98                              # one minute spans both: counts as the stop
    bp, end = x.trade_spot(s, 60, 1.0)
    assert bp == pytest.approx(-100) and end == 61
    bp, end = x.trade_spot(sess([100] * 12), 60, 1.0)
    assert bp == 0 and end == 60 + x.MAX_HOLD


def opt_for(spot):
    ks = np.arange(90.0, 111.0)
    cm = np.maximum(spot[None] - ks[:, None], 0) + 1.0
    pm = np.maximum(ks[:, None] - spot[None], 0) + 1.0
    return dict(strikes=ks, spot=spot, cb=cm - .02, ca=cm + .02, pb=pm - .02, pa=pm + .02)


def test_option_trade_fills_one_minute_after_each_decision():
    s = sess([100] * 12 + [102.6, 105])
    spot = np.concatenate([[s.o[0]], s.c])
    s.opt = opt_for(spot)
    ret, usd, out = x.trade_opt(s, 60, 1.0, "C")
    x_dec = next(m for m in range(61, 120) if spot[m] >= spot[60] + 2)
    assert out == x_dec + 1
    k = round(spot[60])
    p0, p1 = max(spot[61] - k, 0) + 1, max(spot[x_dec + 1] - k, 0) + 1
    assert usd["mid1"] == pytest.approx((p1 - .01 - p0 - .01 - .0008) * 100)
    assert usd["taker"] == pytest.approx((p1 - .02 - p0 - .02 - .0008) * 100)


def test_wide_spread_is_skipped():
    s = sess([100] * 12)
    s.opt = opt_for(np.concatenate([[s.o[0]], s.c]))
    s.opt["ca"] = s.opt["ca"] + 0.2
    assert x.trade_opt(s, 60, 1.0, "C") is None


def test_cluster_t_matches_plain_t_with_one_trade_a_day():
    v = np.random.default_rng(0).normal(0.1, 1, 200)
    m, t = x.cluster_t(v, range(200))
    assert t == pytest.approx(v.mean() / (v.std(ddof=1) / 200 ** .5))


def test_filter_gate_only_removes_entries():
    """All-open gate = unfiltered book A; all-shut gate = no trade; entries need the gate open at that minute."""
    import asyncio
    from datetime import timedelta
    import book_a_holdout as h
    from agentdesk.config import load_config
    cfg = h.variant_cfg(load_config(ROOT / "config.yaml"), "baseline", None, False)
    rng = np.random.default_rng(3)
    p, days = 765.0, []
    for i in range(8):
        q = p * np.exp(np.concatenate([[0], np.cumsum(rng.normal(0.00001, 0.0003, 390))]))
        p = q[-1]
        days.append(x.Sess(DAY + timedelta(days=i), "t", q[:-1], np.maximum(q[:-1], q[1:]),
                           np.minimum(q[:-1], q[1:]), q[1:], np.full(14, 1.0)))
    n_open = 0
    for i in range(5, 8):
        hist = [b for s in days[i - 5:i] for b in x.bars_of(s)]
        run = lambda gate: asyncio.run(x.engine_day(cfg, days[i], hist, x.bars_of(days[i]), "mid1", gate, 0.15))
        base = run(None)
        assert run(np.ones(451, bool)) == base
        assert run(np.zeros(451, bool)) == (0, 0)
        n_open += base[1]
    assert n_open > 0


def test_contract_is_picked_at_the_decision_not_at_the_fill():
    s = sess([100] * 12)
    spot = np.concatenate([[s.o[0]], s.c])
    spot[61:] = 101.0                                       # the price jumps a strike between decision and fill
    s.c = spot[1:]
    s.opt = opt_for(spot)
    s.opt["cb"][s.opt["strikes"] == 101] = 0                # the 101 call can't be bought
    ret, usd, _ = x.trade_opt(s, 60, 5.0, "C")              # so only the 100 strike gives a trade
    assert usd["mid1"] == pytest.approx((-.02 - .0008) * 100)


def test_next_row_fills_use_the_next_minutes_actual_quote():
    import asyncio
    from datetime import datetime, time
    from agentdesk.exits import Contract
    spot = np.linspace(100, 110, 391)
    panel = x.Panel(opt_for(spot))

    class F:
        t = datetime.combine(DAY, time(10, 30, 15), x.ET).timestamp()
    q = asyncio.run(x.NextRow(F, panel).quote(Contract("QQQ", str(DAY), 100.0, "call")))
    assert (q.bid + q.ask) / 2 == pytest.approx(spot[61] - 100 + 1, abs=1e-3)
