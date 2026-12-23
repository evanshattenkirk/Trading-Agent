"""Momentum break (MB) and fair value gap (FVG): signal tests. Rules frozen in research/mb_fvg_prereg.md.

    python research/mb_fvg.py extract --src <dir with qqq_0dte/ and iwm_0dte/>   # parquet quotes -> small npz cache
    python research/mb_fvg.py stage1                 # S&P 500 1-minute bars 2005-2020, stand-alone tests
    python research/mb_fvg.py stage2                 # QQQ + IWM real 0DTE quotes, stand-alone tests
    python research/mb_fvg.py filters --stage 1|2    # book A's engine, unfiltered v filtered
    python research/mb_fvg.py report                 # pass bar -> mb_fvg_results.json
Results per step go to research/mb_fvg_out/ (JSON). No broker, no orders, no network.

Time convention: minute index 0 = 09:30 ET. 1-minute bar k covers [k, k+1). "Decision at j" means bars 0..j-1 are
closed and nothing later is known. Quote row j is the NBBO snapshot at 09:30 + j minutes.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "research"))
ET = ZoneInfo("America/New_York")
OUT = ROOT / "research" / "mb_fvg_out"
CACHE = ROOT / "research" / "data" / "mb_fvg_cache"
SYMS = ("qqq", "iwm")
N = 390                                     # RTH minutes

# ---------------------------------------------------------------- frozen parameters
LOOKBACK, MIN_BARS, ATR_N = 12, 6, 14
BODY_ATR, TOP_FRAC, GAP_ATR = 1.0, 0.25, 0.25
FVG_LIFE, MB_WINDOW, MAX_HOLD = 60, 30, 60
FIRST, LAST, FLAT = 35, 330, 370            # 10:05, 15:00, 15:40 ET
MIN_STOP_ATR, TARGET_R = 0.5, 2.0
MAX_SPREAD, FEE = 0.12, 0.0004              # $0.04 a contract a side, per share
T_PASS, N_PLACEBO, SPLIT = 2.33, 5, date(2023, 1, 1)
TESTS = ("S-MB", "S-FVG", "S-BOTH")


# ---------------------------------------------------------------- signals
@dataclass
class Sess:
    day: date
    sym: str
    o: np.ndarray
    h: np.ndarray
    l: np.ndarray
    c: np.ndarray
    prev_rng: np.ndarray                    # the prior session's last 14 five-minute ranges
    opt: dict | None = None                 # strikes, cb, ca, pb, pa (K x 391), spot (391)

    def mirror(self) -> "Sess":
        return Sess(self.day, self.sym, -self.o, -self.l, -self.h, -self.c, self.prev_rng, self.opt)


def five(o, h, l, c):
    n = len(o) // 5
    r = lambda x: x[:n * 5].reshape(n, 5)
    return r(o)[:, 0], r(h).max(1), r(l).min(1), r(c)[:, -1]


def atrs(prev_rng, h5, l5):
    """atr[i] = mean range of the 14 bars before bar i; atr[n] is what is known after the last bar."""
    rng = np.concatenate([prev_rng, h5 - l5])
    cs = np.concatenate([[0.0], np.cumsum(rng)])
    i = np.arange(len(h5) + 1) + len(prev_rng)
    return (cs[i] - cs[i - ATR_N]) / ATR_N


def momentum_breaks(o5, h5, l5, c5, atr) -> np.ndarray:
    out = np.zeros(len(o5), bool)
    for i in range(MIN_BARS, len(o5)):
        rng = h5[i] - l5[i]
        out[i] = (c5[i] > h5[max(0, i - LOOKBACK):i].max() and c5[i] - o5[i] >= BODY_ATR * atr[i]
                  and rng > 0 and h5[i] - c5[i] <= TOP_FRAC * rng)
    return out


def fvgs(h5, l5, atr) -> list[int]:
    """Indices of third bars."""
    return [i for i in range(2, len(h5)) if l5[i] > h5[i - 2] and l5[i] - h5[i - 2] >= GAP_ATR * atr[i]]


def signals(s: Sess) -> dict:
    """test -> [(decision minute, stop price, atr)] for the long side, in time order."""
    o5, h5, l5, c5 = five(s.o, s.h, s.l, s.c)
    atr = atrs(s.prev_rng, h5, l5)
    mb = momentum_breaks(o5, h5, l5, c5, atr)
    out = {t: [] for t in TESTS}
    for i in np.flatnonzero(mb):
        out["S-MB"].append((5 * (i + 1), l5[i], atr[i + 1]))
    for i in fvgs(h5, l5, atr):
        top, bot, j3 = l5[i], h5[i - 2], 5 * (i + 1)
        for k in range(j3, min(j3 + FVG_LIFE, len(s.c))):
            if s.c[k] < bot:
                break
            if s.l[k] <= top:
                e = (k + 1, l5[i - 1], atr[(k + 1) // 5])
                out["S-FVG"].append(e)
                if mb[i - 1]:
                    out["S-BOTH"].append(e)
                break
    for t in TESTS:
        out[t] = sorted(((int(j), float(x), float(a)) for j, x, a in out[t] if FIRST <= j <= LAST), key=lambda e: e[0])
    return out


def allowed(s: Sess) -> dict:
    """Filter tests: per minute j, may book A enter given bars 0..j-1?"""
    o5, h5, l5, c5 = five(s.o, s.h, s.l, s.c)
    atr = atrs(s.prev_rng, h5, l5)
    a_mb, a_fvg = np.zeros(N + 61, bool), np.zeros(N + 61, bool)
    for i in np.flatnonzero(momentum_breaks(o5, h5, l5, c5, atr)):
        a_mb[5 * (i + 1):5 * (i + 1) + MB_WINDOW + 1] = True
    for i in fvgs(h5, l5, atr):
        bot, j3 = h5[i - 2], 5 * (i + 1)
        for j in range(j3, min(j3 + FVG_LIFE, N)):
            if j > j3 and s.c[j - 1] < bot:
                break
            a_fvg[j] = True
    return {"A+MB": a_mb, "A+FVG": a_fvg}


# ---------------------------------------------------------------- trades
def dist_of(price, stop, atr):
    return max(price - stop, MIN_STOP_ATR * atr)


def trade_spot(s: Sess, j: int, dist: float, snap: bool = False):
    """Stage 1: in at minute j's open, stop/target on 1-minute extremes. Returns (return in bp, exit minute).
    snap (closes-only bars): a hit is seen at the minute's close and fills there; filling at the stop price would
    flatter every entry, random ones included."""
    ref, px0 = s.c[j - 1], s.o[j]
    stop, tgt, end = ref - dist, ref + TARGET_R * dist, min(j + MAX_HOLD, FLAT)
    for k in range(j, end):
        if s.l[k] <= stop:
            px = s.c[k] if snap else min(s.o[k], stop)
            break
        if s.h[k] >= tgt:
            px = s.c[k] if snap else max(s.o[k], tgt)
            break
    else:
        px = s.c[k]
    return (px - px0) / abs(px0) * 1e4, k + 1


def fill(b, a, side, model):
    mid = (a + b) / 2
    if model == "taker":
        return a if side > 0 else b
    return min(a, mid + 0.01) if side > 0 else max(b, mid - 0.01)


def trade_opt(s: Sess, j: int, dist: float, right: str, lag: int = 1):
    """Stage 2: decision at j fills on quote row j + lag. Returns ({model: return on premium}, usd, exit) or None."""
    q = s.opt
    bid, ask = (q["cb"], q["ca"]) if right == "C" else (q["pb"], q["pa"])
    r = j + lag
    k = int(np.argmin(np.abs(q["strikes"] - q["spot"][j])))      # the contract is picked at the decision, then filled
    b, a = float(bid[k, r]), float(ask[k, r])
    if not (b > 0 and a >= b) or (a - b) / ((a + b) / 2) > MAX_SPREAD:
        return None
    ref = s.c[j - 1]
    stop, tgt, end = ref - dist, ref + TARGET_R * dist, min(j + MAX_HOLD, FLAT)
    x = end
    for m in range(r, end):                 # snapshot m is s.c[m-1]
        if s.c[m - 1] <= stop or s.c[m - 1] >= tgt:
            x = m
            break
    b2, a2 = float(bid[k, x + lag]), float(ask[k, x + lag])
    if not a2 >= b2 >= 0:
        return None
    ret, usd = {}, {}
    for f in ("mid1", "taker"):
        p0, p1 = fill(b, a, 1, f), fill(b2, a2, -1, f)
        usd[f] = (p1 - p0 - 2 * FEE) * 100
        ret[f] = (p1 - p0 - 2 * FEE) / p0
    return ret, usd, x + lag


# ---------------------------------------------------------------- statistics
def cluster_t(x, days):
    """Mean of x and its t with errors clustered by day."""
    x = np.asarray(x, float)
    if len(x) < 3:
        return (float(x.mean()) if len(x) else 0.0), 0.0
    m = x.mean()
    _, inv = np.unique(np.asarray(days).astype(str), return_inverse=True)
    g = np.bincount(inv, x - m)
    c = len(g)
    se = math.sqrt((g ** 2).sum() * c / max(1, c - 1)) / len(x)
    return float(m), float(m / se) if se > 0 else 0.0


def pf(x):
    x = np.asarray(x)
    lo = -x[x < 0].sum()
    return round(float(x[x > 0].sum() / lo), 2) if lo > 0 else None


# ---------------------------------------------------------------- data
def from_bars(rows) -> list[Sess]:
    """rows: (day, sym, o, h, l, c, opt) per session in time order -> sessions with the prior session's ranges."""
    out, prev = [], {}
    for day, sym, o, h, l, c, opt in rows:
        _, h5, l5, _ = five(o, h, l, c)
        if sym in prev:
            out.append(Sess(day, sym, o, h, l, c, prev[sym], opt))
        prev[sym] = (h5 - l5)[-ATR_N:]
    return out


def load_spx(closes_only=False) -> list[Sess]:
    import pandas as pd
    df = pd.read_pickle(ROOT / "research" / "data" / "spx_rth_1m.pkl")
    rows = []
    for day, g in df.groupby("day", sort=True):
        g = g.assign(k=g.hm - 570).drop_duplicates("k").set_index("k").reindex(range(N))
        c = g.close.ffill().bfill().to_numpy()
        pc = np.concatenate([[c[0]], c[:-1]])
        o, h, l = (g[x].fillna(pd.Series(pc)).to_numpy() for x in ("open", "high", "low"))
        if closes_only:
            snap = np.concatenate([[o[0]], c])
            o, h, l = snap[:-1], np.maximum(snap[:-1], snap[1:]), np.minimum(snap[:-1], snap[1:])
        rows.append((day, "spx", o, h, l, c, None))
    return from_bars(rows)


def extract_one(job):
    import pandas as pd
    src, dst = job
    try:
        df = pd.read_parquet(src, columns=["strike", "right", "timestamp", "bid", "ask"])
        df = df[(df.ask > 0) & (df.bid >= 0) & (df.ask >= df.bid)]
        ts = df.timestamp.dt
        df = df.assign(k=ts.hour * 60 + ts.minute - 570, r=df.right.astype(str).str.upper().str[0])
        df = df[(df.k >= 0) & (df.k <= N)]
        p = df.pivot_table(index=["r", "strike"], columns="k", values=["bid", "ask"], aggfunc="last")
        p = p.reindex(columns=pd.MultiIndex.from_product([["bid", "ask"], range(N + 1)]))
        ks = sorted(set(p.loc["C"].index) & set(p.loc["P"].index))
        g = {(r, x): p.loc[r][x].reindex(ks).to_numpy() for r in "CP" for x in ("bid", "ask")}
        chg = np.zeros(N + 1, bool)
        for v in g.values():
            chg[1:] |= (np.abs(np.diff(v, axis=1)) > 0).any(0)
        last = int(np.flatnonzero(chg).max()) if chg.any() else 0
        if last < 385:
            return src.name, f"quotes stop at minute {last}"
        g = {k: pd.DataFrame(v).ffill(axis=1).to_numpy() for k, v in g.items()}
        ks = np.array(ks, float)
        cm, pm = (g["C", "bid"] + g["C", "ask"]) / 2, (g["P", "bid"] + g["P", "ask"]) / 2
        d = np.where(np.isnan(cm - pm), np.inf, np.abs(cm - pm))
        order = np.argsort(d, axis=0, kind="stable")[:5]
        est = np.take_along_axis(ks[:, None] + cm - pm, order, 0)
        est[~np.isfinite(np.take_along_axis(d, order, 0))] = np.nan
        spot = np.nanmedian(est, axis=0)
        if np.isnan(spot[1:]).any():
            return src.name, "no parity spot at some minute"
        keep = (ks > spot[1:].min() * 0.985) & (ks < spot[1:].max() * 1.015)
        f = lambda a: a[keep].astype(np.float32)
        np.savez_compressed(dst, strikes=ks[keep], spot=spot, cb=f(g["C", "bid"]), ca=f(g["C", "ask"]),
                            pb=f(g["P", "bid"]), pa=f(g["P", "ask"]))
        return src.name, "ok"
    except Exception as e:                                       # noqa: BLE001  (a bad file is counted, never hidden)
        return src.name, f"error {type(e).__name__}: {e}"


def load_quotes(syms=SYMS, start=None) -> list[Sess]:
    rows = []
    for sym in syms:
        for f in sorted((CACHE / sym).glob("*.npz")):
            day = date.fromisoformat(f.stem)
            if start and day < start:
                continue
            q = dict(np.load(f))
            s = q["spot"].copy()
            s[0] = s[1]                      # the 09:30:00 row is the pre-open book
            q["spot"] = s
            rows.append((day, sym, s[:-1], np.maximum(s[:-1], s[1:]), np.minimum(s[:-1], s[1:]), s[1:], q))
    return from_bars(rows)


# ---------------------------------------------------------------- stand-alone runs
def run_side(sess: list[Sess], short: bool, stage: int, lag: int = 1, seed: int = 7, snap: bool = False) -> dict:
    """test -> trades [(day, sym, minute, values, placebo values)]; one position at a time per test."""
    rng = np.random.default_rng(seed)
    S = [s.mirror() for s in sess] if short else sess
    month: dict = {}
    for s in S:
        month.setdefault((s.sym, s.day.year, s.day.month), []).append(s)
    right = "P" if short else "C"

    def go(s, j, dist):
        if stage == 1:
            v = trade_spot(s, j, dist, snap)
            return ({"bp": v[0]}, v[1])
        v = trade_opt(s, j, dist, right, lag)
        return None if v is None else ({**v[0], "usd_mid1": v[1]["mid1"], "usd_taker": v[1]["taker"]}, v[2])

    out = {t: [] for t in TESTS}
    for s in S:
        sig = signals(s)
        for t in TESTS:
            free = 0
            for j, stop, atr in sig[t]:
                if j < free or atr <= 0:
                    continue
                dist = dist_of(s.c[j - 1], stop, atr)
                v = go(s, j, dist)
                if v is None:
                    continue
                free = v[1]
                pool, pl = month[(s.sym, s.day.year, s.day.month)], []
                for _ in range(N_PLACEBO):
                    p = pool[rng.integers(len(pool))]
                    lo = j // 30 * 30
                    pj = int(rng.integers(max(lo, FIRST), min(lo + 29, LAST) + 1))
                    _, h5, l5, _ = five(p.o, p.h, p.l, p.c)
                    w = go(p, pj, dist / atr * atrs(p.prev_rng, h5, l5)[pj // 5])
                    if w is not None:
                        pl.append(w[0])
                mean = {k: float(np.mean([x[k] for x in pl])) for k in v[0]} if pl else None
                out[t].append((s.day, s.sym, j, v[0], mean))
    return out


def describe(tr, key, scale=1.0) -> dict:
    x = [r[3][key] * scale for r in tr]
    m, t = cluster_t(x, [r[0] for r in tr])
    d = {"n": len(x), "mean": round(m, 3), "t": round(t, 2), "win": round(float(np.mean(np.array(x) > 0)), 3) if x else 0,
         "pf": pf(x) if x else None}
    pl = [(r[3][key] - r[4][key], r[4][key], r[0]) for r in tr if r[4]]
    if pl:
        dm, dt = cluster_t([p[0] * scale for p in pl], [p[2] for p in pl])
        d.update(placebo=round(float(np.mean([p[1] for p in pl])) * scale, 3), vs_placebo=round(dm, 3),
                 vs_placebo_t=round(dt, 2))
    return d


def stage1() -> dict:
    out = {}
    for name, co in (("ohlc", False), ("closes_only", True)):
        sess = load_spx(co)
        out[name] = {"sessions": len(sess)}
        for side in ("long", "short"):
            tr = run_side(sess, side == "short", 1, snap=co)
            out[name][side] = {t: {
                "2005-14": describe([r for r in tr[t] if r[0].year <= 2014], "bp"),
                "2015-20": describe([r for r in tr[t] if r[0].year >= 2015], "bp")} for t in TESTS}
    return out


def stage2() -> dict:
    sess = load_quotes()
    out = {"sessions": {k: sum(s.sym == k for s in sess) for k in SYMS}, "dates": len({s.day for s in sess})}
    for side in ("long", "short"):
        tr = run_side(sess, side == "short", 2)
        fast = run_side(sess, side == "short", 2, lag=0)
        out[side] = {}
        for t in TESTS:
            a = tr[t]
            out[side][t] = {
                "all": {f: describe(a, f, 100) for f in ("mid1", "taker")},
                "usd": {f: describe(a, f"usd_{f}") for f in ("mid1", "taker")},
                "before_2023": describe([r for r in a if r[0] < SPLIT], "mid1", 100),
                "from_2023": describe([r for r in a if r[0] >= SPLIT], "mid1", 100),
                "by_symbol": {k: describe([r for r in a if r[1] == k], "mid1", 100) for k in SYMS},
                "by_year": {str(y): describe([r for r in a if r[0].year == y], "mid1", 100)
                            for y in sorted({r[0].year for r in a})},
                "same_minute": describe(fast[t], "mid1", 100)}
    return out


# ---------------------------------------------------------------- filters on book A's engine
class Panel:
    """The bit of bd_real_quotes.QuotePanel that ThetaQuotes uses, on the cached arrays."""

    def __init__(self, q):
        self.q, self.i = q, {float(k): n for n, k in enumerate(q["strikes"])}

    def ba(self, right, strike, minute):
        n = self.i.get(float(strike))
        if n is None:
            return None
        b, a = ("cb", "ca") if right == "C" else ("pb", "pa")
        x, y = self.q[b][n, minute - 570], self.q[a][n, minute - 570]
        return None if np.isnan(x) or np.isnan(y) else (round(float(x), 4), round(float(y), 4))


def bars_of(s: Sess, k: float = 1.0):
    from agentdesk.bars import Bar
    t0 = datetime.combine(s.day, time(9, 30), ET).timestamp()
    return [Bar("1m", t0 + 60 * i, s.o[i] * k, s.h[i] * k, s.l[i] * k, s.c[i] * k, 1.0, 0, t0 + 60 * i + 60)
            for i in range(N)]


class NextRow:
    """Fills on the next minute's actual quote row (never re-centred); decisions keep ThetaQuotes' price."""

    def __init__(self, feed, panel):
        self.feed, self.panel = feed, panel

    async def quote(self, c):
        from agentdesk.feeds.base import Quote
        t = datetime.fromtimestamp(self.feed.t + 1e-6, ET)
        m = min(max(t.hour * 60 + t.minute + 1, 571), 570 + N)
        ba = self.panel.ba("C" if c.right == "call" else "P", c.strike, m)
        return None if ba is None or ba[1] <= 0 else Quote(ba[0], ba[1], self.feed.t)


async def engine_day(cfg, s, hist, bars, fill_model, gate, iv=None, next_row=False):
    import book_a_holdout as h
    from agentdesk.backtest import ModelQuotes, ReplayFeed
    from agentdesk.bus import Bus
    from agentdesk.journal import Journal
    feed = ReplayFeed(s.day, hist, bars)
    h._FEED[0] = feed
    if s.opt is None:
        quotes = ModelQuotes(feed, iv)
    else:
        quotes = h.ThetaQuotes(feed, Panel(s.opt))
        quotes._spot = {570 + i: float(x) for i, x in enumerate(s.opt["spot"])}
    fills = NextRow(feed, Panel(s.opt)) if next_row else quotes
    eng = h.bav.MirrorEngine(cfg, feed, quotes, h.bav.FillBroker(fills, fill_model), Bus(), Journal(None), "backtest")
    if gate is not None:
        base, t0 = eng.sig.check, bars[0].t

        def check(now, side="call"):
            ok, passed, failed = base(now, side)
            j = int((now - t0) / 60 + 1e-6)
            if not (0 <= j < len(gate) and gate[j]):
                return False, passed, failed + ["mb/fvg filter"]
            return ok, passed, failed

        eng.sig.check = check
    await eng.run()
    for pos, _ in list(eng.open):
        q = await quotes.quote(pos.contract)
        pos.realized += ((q.bid if q else 0) - pos.entry) * 100 * pos.qty
        eng.closed.append(pos)
    return round(sum(p.realized - p.fees for p in eng.closed), 2), len(eng.closed)


def filter_chunk(job):
    import book_a_holdout as h
    import book_a_variants as bav
    from agentdesk.config import load_config
    stage, sym, w, nw, limit, next_row = job
    cfg = h.variant_cfg(load_config(ROOT / "config.yaml"), "baseline", None, False)
    warm = 5
    if stage == 1:
        import pandas as pd
        sess = load_spx()
        v = pd.read_csv(ROOT / "research" / "data" / "vix.csv")
        vix = {date.fromisoformat(d): float(c) for d, c in zip(v["DATE"], v["CLOSE"])}
        vdays = sorted(vix)
    else:
        sess = load_quotes((sym,), date(2020, 6, 1))
    rows = []
    idx = list(range(warm, len(sess)))[:limit or None]
    for i in idx[w::nw]:
        s = sess[i]
        k = bav.REBASE / sess[i - 1].c[-1] if stage == 1 else 1.0
        iv = bav.prior_vix(vix, vdays, s.day) / 100 * 0.80 if stage == 1 else None
        hist = [b for p in sess[i - warm:i] for b in bars_of(p, k)]
        bars, gates = bars_of(s, k), {"A": None, **allowed(s)}
        idle = set()                         # a gate only removes entries: no unfiltered trade, no filtered trade
        for name, gate in gates.items():
            for f in ("mid1", "taker"):
                net, n = (0.0, 0) if f in idle else asyncio.run(engine_day(cfg, s, hist, bars, f, gate, iv, next_row))
                if name == "A" and n == 0:
                    idle.add(f)
                rows.append((str(s.day), sym, name, f, net, n))
    return rows


def filters(stage: int, workers: int, limit: int, next_row: bool = False) -> dict:
    jobs = [(stage, sym, w, workers, limit, next_row) for sym in (("spx",) if stage == 1 else SYMS) for w in range(workers)]
    with ProcessPoolExecutor(workers) as ex:
        rows = [r for c in ex.map(filter_chunk, jobs) for r in c]
    OUT.mkdir(exist_ok=True)
    daily: dict = {}
    for d, sym, name, f, net, n in rows:
        x = daily.setdefault((name, f), {}).setdefault(d, [0.0, 0])
        x[0] += net
        x[1] += n
    parts = {"all": lambda d: True}
    if stage == 1:
        parts.update({"2005-14": lambda d: d < "2015", "2015-20": lambda d: d >= "2015"})
    else:
        parts.update({"before_2023": lambda d: d < "2023", "from_2023": lambda d: d >= "2023"})
    out = {}
    for (name, f), byd in sorted(daily.items()):
        for p, ok in parts.items():
            ds = sorted(d for d in byd if ok(d))
            x = [byd[d][0] for d in ds]
            m, t = cluster_t(x, ds)
            r = {"sessions": len(ds), "trades": sum(byd[d][1] for d in ds), "mean_day": round(m, 2), "t": round(t, 2)}
            r["per_trade"] = round(sum(x) / max(1, r["trades"]), 2)
            if name != "A":
                dm, dt = cluster_t([byd[d][0] - daily["A", f][d][0] for d in ds], ds)
                r.update(vs_A_day=round(dm, 2), vs_A_t=round(dt, 2))
            out.setdefault(name, {}).setdefault(f, {})[p] = r
    if stage == 2:
        for sym in SYMS:
            for name in ("A", "A+MB", "A+FVG"):
                x = [(r[4], r[5]) for r in rows if r[1] == sym and r[2] == name and r[3] == "mid1"]
                out[name].setdefault("by_symbol", {})[sym] = {
                    "sessions": len(x), "trades": sum(b for _, b in x),
                    "per_trade": round(sum(a for a, _ in x) / max(1, sum(b for _, b in x)), 2)}
    return out


# ---------------------------------------------------------------- pass bar
def report() -> dict:
    r = {k: json.loads((OUT / f"{k}.json").read_text()) for k in ("stage1", "stage2", "filters1", "filters2", "filters2_next_row")}
    verdict = {}
    for t in TESTS:
        a, b = r["stage1"]["ohlc"]["long"][t], r["stage2"]["long"][t]
        verdict[t] = {"stage1_both_positive": a["2005-14"]["mean"] > 0 and a["2015-20"]["mean"] > 0,
                      "t_mid1": b["all"]["mid1"]["t"] >= T_PASS, "taker_positive": b["all"]["taker"]["mean"] > 0,
                      "halves_positive": b["before_2023"]["mean"] > 0 and b["from_2023"]["mean"] > 0}
    for t in ("A+MB", "A+FVG"):
        a, b = r["filters1"][t]["mid1"], r["filters2"][t]
        verdict[t] = {"stage1_both_positive": a["2005-14"]["mean_day"] > 0 and a["2015-20"]["mean_day"] > 0,
                      "t_mid1": b["mid1"]["all"]["t"] >= T_PASS, "taker_positive": b["taker"]["all"]["mean_day"] > 0,
                      "halves_positive": b["mid1"]["before_2023"]["mean_day"] > 0 and b["mid1"]["from_2023"]["mean_day"] > 0}
    for v in verdict.values():
        v["PASS"] = all(v.values())
    r["verdict"] = verdict
    (ROOT / "research" / "mb_fvg_results.json").write_text(json.dumps(r, indent=1))
    return verdict


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["extract", "stage1", "stage2", "filters", "report"])
    ap.add_argument("--src", type=Path)
    ap.add_argument("--stage", type=int, choices=[1, 2], default=2)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--next-row", action="store_true", help="filters --stage 2: fill on the next minute's quote row")
    ap.add_argument("--limit", type=int, default=0, help="first N sessions only (plumbing check; nothing is saved)")
    a = ap.parse_args()
    if a.step == "extract":
        jobs = []
        for sym in SYMS:
            (CACHE / sym).mkdir(parents=True, exist_ok=True)
            jobs += [(f, CACHE / sym / f"{f.stem}.npz") for f in sorted((a.src / f"{sym}_0dte").glob("*.parquet"))]
        jobs = [j for j in jobs if not j[1].exists()]
        with ProcessPoolExecutor(a.workers) as ex:
            res = list(ex.map(extract_one, jobs, chunksize=8))
        bad = [(j[0].parent.name, *r) for j, r in zip(jobs, res) if r[1] != "ok"]
        print(len(jobs), "files,", len(bad), "dropped")
        for b in bad:
            print(*b)
        return
    res = {"stage1": stage1, "stage2": stage2, "report": report,
           "filters": lambda: filters(a.stage, a.workers, a.limit, a.next_row)}[a.step]()
    if a.step != "report" and not a.limit:
        OUT.mkdir(exist_ok=True)
        (OUT / f"{a.step}{a.stage if a.step == 'filters' else ''}{'_next_row' if a.next_row else ''}.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
