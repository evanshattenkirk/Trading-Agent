"""agentdesk/setups.py (the live tracker) against research/mb_fvg.py (the tested rules) on the same 1-minute bars."""
import sys
from datetime import date, time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "research"))
import mb_fvg as x  # noqa: E402

from agentdesk.bars import Bar  # noqa: E402
from agentdesk.clock import at_ct  # noqa: E402
from agentdesk.setups import SetupTracker  # noqa: E402

D0, D1 = date(2026, 9, 25), date(2026, 9, 28)


def bars(day, o, h, l, c):
    t0 = at_ct(day, time(8, 30))
    return [Bar("1m", t0 + 60 * k, o[k], h[k], l[k], c[k], 1.0, 1, t0 + 60 * k + 60) for k in range(len(o))]


def ohlc(rng, n, scale):
    p = 700 + np.cumsum(rng.standard_t(3, n + 1)) * scale
    o, c = p[:-1], p[1:]
    return o, np.maximum(o, c) + rng.random(n) * scale, np.minimum(o, c) - rng.random(n) * scale, c


def test_live_tracker_matches_the_tested_rules():
    rng, seen = np.random.default_rng(3), dict(mb=0, fvg=0, tap=0, both=0)
    for _ in range(200):
        p, d = ohlc(rng, 390, 0.1), ohlc(rng, 390, 0.1)
        _, h5, l5, _ = x.five(*p)
        s = x.Sess(D1, "t", *d, (h5 - l5)[-14:])
        o5, h5, l5, c5 = x.five(*d)
        atr = x.atrs(s.prev_rng, h5, l5)
        mb = x.momentum_breaks(o5, h5, l5, c5, atr)
        gaps, ok, t0 = x.fvgs(h5, l5, atr), x.allowed(s), at_ct(D1, time(8, 30))
        tr = SetupTracker()
        for b in bars(D0, *p):
            tr.on_1m(b)
        for j, b in enumerate(bars(D1, *d)):          # before bar j closes, bars 0..j-1 are known: decision minute j
            if j:
                g = tr.tag(t0 + 60 * j, b.o)
                assert (g["mb"], g["fvg"]) == (ok["A+MB"][j], ok["A+FVG"][j]), j
            tr.on_1m(b)
        st = tr.state()
        assert [m["t"] for m in st["mb"]] == [t0 + 300 * i for i in np.flatnonzero(mb)]
        assert [(z["from"], z["bot"], z["top"], z["mb"]) for z in st["fvg"]] == \
            [(t0 + 300 * (i + 1), h5[i - 2], l5[i], bool(mb[i - 1])) for i in gaps]
        taps = sorted((z["tap"] - t0) / 60 for z in st["fvg"] if z["tap"])
        assert [j for j in taps if x.FIRST <= j <= x.LAST] == [e[0] for e in x.signals(s)["S-FVG"]]
        seen["mb"] += len(st["mb"]); seen["fvg"] += len(st["fvg"]); seen["tap"] += len(taps)
        seen["both"] += sum(z["mb"] for z in st["fvg"])
    assert min(seen.values()) > 50, seen
