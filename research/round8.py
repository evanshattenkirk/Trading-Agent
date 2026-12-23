"""Round 8: rebalancing pressure (R1), Treasury month-end (M1), nine-ETF trend (T1). Rules: round8_prereg.md.

    python research/round8.py --fetch     # Yahoo daily bars -> research/data/round8/*.json
    python research/round8.py             # validity check, then everything -> round8_results.json
"""
from __future__ import annotations

import json
import sys
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import nyse_calendar  # noqa: E402

DATA = HERE / "data" / "round8"
TREND = ["SPY", "IWM", "EFA", "EEM", "VNQ", "TLT", "IEF", "GLD", "DBC"]
FOREIGN = ["IGLT.L", "EXX6.DE", "XGB.TO", "VGB.AX"]            # amendment 1
SYMBOLS = TREND + ["^IRX", "^TNX", "^SP500TR"] + FOREIGN
END = pd.Timestamp("2026-12-22")
PAPER_END = pd.Timestamp("2023-03-17")
FRESH = {"R1": pd.Timestamp("2023-03-18"), "M1": pd.Timestamp("2019-12-01"), "T1": pd.Timestamp("2013-01-01")}
DELTAS = np.arange(26) / 1000.0
BP = 1e-4


# ---------- data ----------
def fetch():
    DATA.mkdir(parents=True, exist_ok=True)
    for s in SYMBOLS:
        url = ("https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(s)
               + "?period1=-1000000000&period2=1797984000&interval=1d&events=div,split")
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        (DATA / f"{s}.json").write_bytes(urllib.request.urlopen(req, timeout=60).read())


def load(sym):
    """Daily frame indexed by session: close (raw), adj (total return), aopen (open on the adjusted scale)."""
    r = json.loads((DATA / f"{sym}.json").read_text())["chart"]["result"][0]
    q = r["indicators"]["quote"][0]
    tz = r["meta"]["exchangeTimezoneName"]
    idx = pd.to_datetime(r["timestamp"], unit="s", utc=True).tz_convert(tz).tz_localize(None).normalize()
    df = pd.DataFrame({"open": q["open"], "close": q["close"], "adj": r["indicators"]["adjclose"][0]["adjclose"]},
                      index=idx, dtype=float).dropna(subset=["close"])
    df = df[~df.index.duplicated(keep="last")].loc[:END]
    df["aopen"] = df["open"] * df["adj"] / df["close"]
    return df


def cash_daily(index):
    """Daily bill return over the calendar days to each session, from the prior session's 13-week yield."""
    y = load("^IRX")["close"].reindex(index.union(load("^IRX").index)).ffill().reindex(index).shift(1).bfill() / 100
    days = pd.Series(index, index=index).diff().dt.days.fillna(1)
    return y * days / 365.0


# ---------- calendar ----------
def sessions_left(index):
    """Sessions after each day until its month's last session (0 = last). The last month is completed from the NYSE
    calendar, which is known in advance."""
    last = index[-1]
    end = (last + pd.offsets.MonthEnd(0)).date()
    closed = nyse_calendar.holidays(last.year)
    extra, d = [], last.date() + timedelta(days=1)
    while d <= end:
        if d.weekday() < 5 and d not in closed:
            extra.append(pd.Timestamp(d))
        d += timedelta(days=1)
    full = index.append(pd.DatetimeIndex(extra))
    s = pd.Series(1, index=full)
    left = s.groupby([full.year, full.month]).transform("size") - s.groupby([full.year, full.month]).cumsum()
    return left.reindex(index).to_numpy()


# ---------- R1 ----------
def drift(w, rs, rb):
    a, b = w * (1 + rs), (1 - w) * (1 + rb)
    return a / (a + b)


def threshold_signal(rs, rb):
    """Average deviation of the stock weight from 60% over the 26 reset bands; each day measured before the reset."""
    w = np.full(len(DELTAS), 0.6)
    out = np.zeros(len(rs))
    for t in range(len(rs)):
        w = drift(w, rs[t], rb[t])
        dev = w - 0.6
        out[t] = dev.mean()
        w = np.where(np.abs(dev) >= DELTAS - 1e-12, 0.6, w)
    return out


def calendar_signal(rs, rb, left):
    w, out = 0.6, np.zeros(len(rs))
    for t in range(len(rs)):
        w = drift(w, rs[t], rb[t])
        out[t] = w - 0.6
        if left[t] == 0:
            w = 0.6
    return out


def calendar_position(cal, left, late=False):
    """-sign(cal) at D-4..D-1, then the reversal: +sign(cal at D-4) at D. late=True: hold -sign through D and reverse at
    the first session's close (the other reading of the paper)."""
    c = np.zeros(len(cal))
    for t in range(len(cal)):
        if 1 <= left[t] <= 4 or (late and left[t] == 0):
            c[t] = -np.sign(cal[t])
        lag = 5 if late else 4
        at = left[t - 1] == 0 if (late and t) else (not late and left[t] == 0)
        if at and t >= lag:
            c[t] = np.sign(cal[t - lag])
    return c


def r1_weight(rs, rb, left, parts="both", cap=1.0, late=False):
    thr = -threshold_signal(rs, rb) / 0.015
    c = calendar_position(calendar_signal(rs, rb, left), left, late)
    w = {"both": 0.5 * thr + 0.5 * c, "threshold": 0.5 * thr, "calendar": 0.5 * c}[parts]
    return np.clip(w, -cap, cap) if cap else w


def pnl(w, fwd, cost_bp, legs=2):
    """w[t] set at t earns fwd[t] (the next period). Turnover is charged when it is traded."""
    turn = np.abs(np.diff(np.concatenate([[0.0], w])))
    return w * fwd - turn * legs * cost_bp * BP


def pair(stock="SPY", bond="IEF"):
    a, b = load(stock), load(bond)
    idx = a.index.intersection(b.index)
    return a.loc[idx], b.loc[idx]


def r1(stock="SPY", bond="IEF", cost=1.0, fill="close", **kw):
    """Net daily series dated by the day the return is earned."""
    a, b = pair(stock, bond)
    rs, rb = a["adj"].pct_change().fillna(0).to_numpy(), b["adj"].pct_change().fillna(0).to_numpy()
    w = r1_weight(rs, rb, sessions_left(a.index), **kw)
    n = len(w)
    fwd = np.full(n, np.nan)
    if fill == "close":
        fwd[:-1] = rs[1:] - rb[1:]
        dates = a.index[1:]
        cut = n - 1
    else:                                           # decide at close t, trade at open t+1, hold to open t+2
        oa, ob = a["aopen"].to_numpy(), b["aopen"].to_numpy()
        fwd[:-2] = oa[2:] / oa[1:-1] - ob[2:] / ob[1:-1]
        dates = a.index[2:]
        cut = n - 2
    return pd.Series(pnl(w[:cut], fwd[:cut], cost), index=dates), pd.Series(w, index=a.index)


# ---------- M1 ----------
def m1(sym="TLT", days=5, cost=1.0, fill="close"):
    """One return per complete month, over cash, dated by the month's last session."""
    df = load(sym)
    left = sessions_left(df.index)
    cash = cash_daily(df.index).to_numpy()
    px = df["adj" if fill == "close" else "aopen"].to_numpy()
    out = {}
    for t in np.where(left == 0)[0]:
        i, j = t - days, t
        if fill == "open":
            i, j = i + 1, j + 1
        if i < 0 or j >= len(df):
            continue
        out[df.index[t]] = px[j] / px[i] - 1 - cash[t - days + 1:t + 1].sum() - 2 * cost * BP
    return pd.Series(out)


def m1_daily(sym="TLT", days=5):
    """Excess daily returns split into the window and every other day."""
    df = load(sym)
    ex = df["adj"].pct_change() - cash_daily(df.index)
    inside = sessions_left(df.index) < days
    return ex[inside].dropna(), ex[~inside].dropna()


def window_gap(ret, left, days=5):
    """Per month: mean daily return of the last `days` sessions minus the mean of the month's other sessions."""
    ret = ret.where(ret.abs() <= 0.05)
    inside = pd.Series(left < days, index=ret.index)
    m = ret.index.to_period("M")
    return (ret[inside].groupby(m[inside]).mean() - ret[~inside].groupby(m[~inside]).mean()).dropna()


def par_note():
    """Daily total return of a par 10-year note repriced from ^TNX, 1962 on."""
    y = load("^TNX")["close"].dropna() / 100
    days = pd.Series(y.index, index=y.index).diff().dt.days
    y0 = y.shift(1)
    d = (1 + y / 2) ** -20
    return y0 / 2 * (1 - d) / (y / 2) + d - 1 + y0 * days / 365


def full_months(x, index):
    """Drop the fund's first month (partial) and any month that isn't over by END."""
    return x[(x.index > index[0].to_period("M")) & (x.index < END.to_period("M"))]


def m1x():
    per = {}
    for s in FOREIGN:
        df = load(s)
        # the month's last session is that market's own last row; the open month is dropped below
        ym = df.index.to_period("M")
        left = pd.Series(1, index=df.index).groupby(ym).transform("size").to_numpy() \
            - pd.Series(1, index=df.index).groupby(ym).cumsum().to_numpy()
        per[s] = full_months(window_gap(df["adj"].pct_change(), left), df.index)
    return per, pd.concat(per, axis=1).mean(axis=1)


# ---------- T1 ----------
def t1(months=12, cost=2.0):
    """Monthly excess returns of the trend portfolio and of the same portfolio with no switch."""
    px = pd.concat({s: load(s)["adj"] for s in TREND}, axis=1, join="inner").dropna()
    ret = px.pct_change()
    cash = cash_daily(px.index)
    vol = ret.rolling(60).std()
    ends = px.index[sessions_left(px.index) == 0]
    pm = px.loc[ends]
    cm = (1 + cash).cumprod().loc[ends]
    on = (pm / pm.shift(months)).gt(cm / cm.shift(months), axis=0)
    iv = 1 / vol.loc[ends]
    base = iv.div(iv.sum(axis=1), axis=0)
    ok = (pm.shift(months).notna().all(axis=1) & vol.loc[ends].notna().all(axis=1)).to_numpy()
    fwd = pm.shift(-1) / pm - 1
    cf = cm.shift(-1) / cm - 1

    def run(w):
        w = w[ok]
        grown = w.shift(1) * (1 + fwd[ok].shift(1))
        held = grown.div((grown.sum(axis=1) + (1 - w.shift(1).sum(axis=1)) * (1 + cf[ok].shift(1))), axis=0)
        turn = (w - held.fillna(0)).abs().sum(axis=1)
        x = (w * fwd[ok].sub(cf[ok], axis=0)).sum(axis=1, min_count=9) - turn * cost * BP
        x.index = list(ends[ok][1:]) + [pd.Timestamp.max.normalize()]
        return x.iloc[:-1].dropna()
    return run(base.where(on, 0.0)), run(base)


# ---------- statistics ----------
def nw_t(x, lags):
    x = np.asarray(x, float)
    n, e = len(x), x - x.mean()
    v = (e @ e) / n + 2 * sum((1 - k / (lags + 1)) * (e[k:] @ e[:-k]) / n for k in range(1, lags + 1))
    return x.mean() / np.sqrt(v / n) if v > 0 else 0.0


def ols(y, X, lags):
    """Intercept, betas and the smaller-magnitude of the plain and Newey-West t of the intercept."""
    X = np.column_stack([np.ones(len(y)), X])
    XtX = np.linalg.inv(X.T @ X)
    beta = XtX @ X.T @ y
    e = y - X @ beta
    plain = np.sqrt((e @ e) / (len(y) - X.shape[1]) * XtX[0, 0])
    u = X * e[:, None]
    S = u.T @ u
    for k in range(1, lags + 1):
        G = u[k:].T @ u[:-k]
        S += (1 - k / (lags + 1)) * (G + G.T)
    nw = np.sqrt((XtX @ S @ XtX)[0, 0])
    t = beta[0] / max(plain, nw)
    return float(beta[0]), beta[1:].tolist(), float(t)


def stats(x, per_year, lags):
    x = x.dropna()
    v = x.to_numpy()
    if len(v) < 3:
        return {"n": len(v)}
    plain = v.mean() / (v.std(ddof=1) / np.sqrt(len(v)))
    t = min(plain, nw_t(v, lags), key=abs)
    eq = np.cumprod(1 + v)
    dd = (eq / np.maximum.accumulate(np.maximum(eq, 1)) - 1).min()
    return {"n": len(v), "mean_bp": round(v.mean() / BP, 2), "ann_pct": round(v.mean() * per_year * 100, 2),
            "vol_pct": round(v.std(ddof=1) * np.sqrt(per_year) * 100, 2),
            "sharpe": round(v.mean() / v.std(ddof=1) * np.sqrt(per_year), 2), "t": round(float(t), 2),
            "max_dd_pct": round(float(dd) * 100, 1), "win_pct": round((v > 0).mean() * 100, 1)}


def split(x, name, per_year, lags):
    f = FRESH[name]
    fr = x[x.index >= f]
    mid = fr.index[len(fr) // 2]
    return {"full": stats(x, per_year, lags), "before": stats(x[x.index < f], per_year, lags),
            "fresh": stats(fr, per_year, lags), "fresh_h1": stats(fr[fr.index < mid], per_year, lags),
            "fresh_h2": stats(fr[fr.index >= mid], per_year, lags), "fresh_mid": str(mid.date())}


def by_year(x):
    return {str(y): round(float(g.sum()) * 100, 2) for y, g in x.groupby(x.index.year)}


def verdict(s, nxt, alpha_fresh):
    c = {"fresh_t": s["fresh"]["t"] >= 2.13, "full_t": s["full"]["t"] >= 3.0,
         "fresh_halves": min(s["fresh_h1"]["mean_bp"], s["fresh_h2"]["mean_bp"]) > 0}
    if nxt is not None:
        c["next_open"] = min(nxt["full"]["mean_bp"], nxt["fresh"]["mean_bp"]) > 0
        c["fresh_alpha"] = alpha_fresh > 0
    if all(c.values()):
        return "PASS", c
    rest = all(v for k, v in c.items() if k != "fresh_t")
    return ("PAPER" if rest and s["fresh"]["mean_bp"] >= 0.5 * s["before"]["mean_bp"] else "FAIL"), c


def placebo_1988():
    """R1 on the S&P 500 total return index and the par 10-year note, 1988 to 1997-09-09."""
    s = load("^SP500TR")["close"]
    idx = s.index.intersection(load("^TNX")["close"].dropna().index)
    rs, rb = s.loc[idx].pct_change().fillna(0), par_note().loc[idx].fillna(0)
    w = r1_weight(rs.to_numpy(), rb.to_numpy(), sessions_left(idx))
    return pd.Series(pnl(w[:-1], (rs - rb).to_numpy()[1:], 1.0), index=idx[1:])


def account(w, start, tilt=0.5, cost=1.0):
    """Long-only $10,000: 50/50 SPY/IEF, tilted by +-tilt*w. Returns curves for the tilt and the untouched 50/50."""
    a, b = pair()
    rs, rb = a["adj"].pct_change(), b["adj"].pct_change()
    base = 0.5 * rs + 0.5 * rb
    tw = w.shift(1).fillna(0) * tilt
    turn = (w * tilt).diff().abs().shift(1).fillna(0)
    x = base + tw * (rs - rb) - turn * 2 * cost * BP
    return x[x.index >= start].dropna(), base[base.index >= start].dropna()


def main():
    if "--fetch" in sys.argv:
        fetch()
    out = {"data_end": str(load("TLT").index[-1].date())}
    a, b = pair()
    assert not set(load("SPY").loc["2002-07-30":].index) ^ set(load("IEF").index), "SPY and IEF sessions differ"
    gross, _ = r1(cost=0.0)
    val = stats(gross[gross.index <= PAPER_END], 252, 5)
    out["validity"] = val
    print("validity (gross, to 2023-03-17):", val)
    if val["sharpe"] < 0.7:
        sys.exit("Validity check failed: the rebuild isn't the paper's strategy. Fresh period not read.")

    ex_s = a["adj"].pct_change() - cash_daily(a.index)
    ex_b = b["adj"].pct_change() - cash_daily(a.index)

    def alpha(x, since=None):
        x = x if since is None else x[x.index >= since]
        X = np.column_stack([ex_s.reindex(x.index), ex_b.reindex(x.index)])
        al, be, t = ols(x.to_numpy(), X, 5)
        return {"alpha_ann_pct": round(al * 252 * 100, 2), "t": round(t, 2), "beta_spy": round(be[0], 3),
                "beta_ief": round(be[1], 3)}

    x, w = r1()
    nxt, _ = r1(fill="open")
    s, sn = split(x, "R1", 252, 5), split(nxt, "R1", 252, 5)
    al = {"full": alpha(x), "fresh": alpha(x, FRESH["R1"])}
    v, checks = verdict(s, sn, al["fresh"]["alpha_ann_pct"])
    crises = ((x.index >= "2008-09-01") & (x.index < "2009-04-01")) | ((x.index >= "2020-03-01") & (x.index < "2020-04-01")) \
        | ((x.index >= "2025-04-01") & (x.index < "2025-05-01"))
    sens = {k: split(r1(**kw)[0], "R1", 252, 5) for k, kw in {
        "threshold only": {"parts": "threshold"}, "calendar only": {"parts": "calendar"}, "TLT for IEF": {"bond": "TLT"},
        "IWM for SPY": {"stock": "IWM"}, "uncapped": {"cap": None}, "later reversal day": {"late": True},
        "cost 0 bp": {"cost": 0.0}, "cost 3 bp": {"cost": 3.0}}.items()}
    sens["no crisis months"] = split(x[~crises], "R1", 252, 5)
    pl = placebo_1988()
    out["R1"] = {"verdict": v, "checks": checks, **s, "next_open": sn, "alpha": al, "by_year": by_year(x),
                 "sensitivity": {k: {p: q[p] for p in ("full", "before", "fresh")} for k, q in sens.items()},
                 "placebo_1988_1997": stats(pl[pl.index < "1997-09-10"], 252, 5),
                 "avg_abs_w": round(float(w.abs().mean()), 3), "turnover_per_year": round(float(w.diff().abs().mean() * 252), 1),
                 "account": {}}
    for nm, st in {"full": a.index[1], "fresh": FRESH["R1"]}.items():
        t_, b_ = account(w, st)
        out["R1"]["account"][nm] = {
            k: {"end_value": round(10000 * float((1 + q).prod())), **stats(q - cash_daily(a.index).reindex(q.index), 252, 5)}
            for k, q in {"tilted": t_, "plain 50/50": b_}.items()}

    m, mn = m1(), m1(fill="open")
    sm, smn = split(m, "M1", 12, 1), split(mn, "M1", 12, 1)
    ins, oth = m1_daily()
    # alpha: the window's TLT return left after what SPY and IEF earn on ordinary days would explain, daily
    tl = (load("TLT")["adj"].pct_change() - cash_daily(load("TLT").index)).dropna()
    on = pd.Series(sessions_left(load("TLT").index) < 5, index=load("TLT").index).reindex(tl.index)
    daily = (tl * on - 2 * BP * on / 5)
    alm = {"full": alpha(daily), "fresh": alpha(daily, FRESH["M1"])}
    v, checks = verdict(sm, smn, alm["fresh"]["alpha_ann_pct"])

    def cmp(since):
        i, o = ins[ins.index >= since], oth[oth.index >= since]
        return {"window_bp_day": round(i.mean() / BP, 2), "other_bp_day": round(o.mean() / BP, 2),
                "welch_t": round(float((i.mean() - o.mean()) / np.sqrt(i.var() / len(i) + o.var() / len(o))), 2)}
    out["M1"] = {"verdict": v, "checks": checks, **sm, "next_open": smn, "alpha": alm, "by_year": by_year(m),
                 "window_vs_other_days": {"full": cmp(ins.index[0]), "fresh": cmp(FRESH["M1"])},
                 "sensitivity": {k: {p: q[p] for p in ("full", "before", "fresh")} for k, q in {
                     "IEF": split(m1("IEF"), "M1", 12, 1), "last 4 days": split(m1(days=4), "M1", 12, 1),
                     "last 3 days": split(m1(days=3), "M1", 12, 1)}.items()}}

    # the same five-session trade ending k sessions before month-end: k = 0 is the rule
    df = load("TLT")
    ex = (df["adj"].pct_change() - cash_daily(df.index)).rolling(5).sum()
    left = sessions_left(df.index)
    slide = lambda f: {int(k): round(float(ex[(left == k) & (ex.index >= f)].mean()) / BP, 1) for k in range(16)}  # noqa: E731
    out["M1"]["five_day_window_ending_k_before_month_end_gross_bp"] = {"full": slide(ex.index[0]), "fresh": slide(FRESH["M1"])}
    out["M1"]["worst_months_pct"] = {str(k.date()): round(float(v_) * 100, 2) for k, v_ in m.nsmallest(5).items()}
    out["M1"]["best_months_pct"] = {str(k.date()): round(float(v_) * 100, 2) for k, v_ in m.nlargest(5).items()}

    per, pooled = m1x()
    note = par_note().dropna()
    early = full_months(window_gap(note, sessions_left(note.index)), note.index)
    gap = lambda g: {k: v for k, v in stats(g, 12, 1).items() if k in ("n", "mean_bp", "t")}  # noqa: E731
    since = pd.Period("2019-12")
    out["M1X"] = {"pooled_full": gap(pooled), "pooled_fresh": gap(pooled[pooled.index >= since]),
                  "funds": {k: {"from": str(g.index[0]), "full": gap(g), "fresh": gap(g[g.index >= since])}
                            for k, g in per.items()},
                  "us_10y_1962_1989": gap(early[early.index < pd.Period("1990-01")]),
                  "us_10y_1990_2018": gap(early[(early.index >= pd.Period("1990-01")) & (early.index < pd.Period("2019-01"))])}
    keeps = out["M1X"]["pooled_full"]["t"] >= 2.0 and out["M1X"]["pooled_full"]["mean_bp"] > 0 \
        and out["M1X"]["pooled_fresh"]["mean_bp"] > 0
    if out["M1"]["verdict"] == "PAPER" and not keeps:
        out["M1"]["verdict"] = "FAIL (replication)"
    print("M1X", out["M1X"])

    def trend(months):
        tr, bh = t1(months)
        res = {}
        for nm, g in {"full": tr.index >= tr.index[0], "before": tr.index < FRESH["T1"], "fresh": tr.index >= FRESH["T1"]}.items():
            al_, be_, t_ = ols(tr[g].to_numpy(), bh[g].to_numpy()[:, None], 1)
            res[nm] = {"trend": stats(tr[g], 12, 1), "no_switch": stats(bh[g], 12, 1),
                       "alpha_ann_pct": round(al_ * 1200, 2), "alpha_t": round(t_, 2), "beta": round(be_[0], 2)}
        return res, tr
    tt, tr = trend(12)
    out["T1"] = {"verdict": "PASS" if tt["fresh"]["alpha_t"] >= 2.13 and tt["full"]["alpha_t"] >= 3 else "FAIL", **tt,
                 "sensitivity": {"6-month signal": trend(6)[0]}, "by_year": by_year(tr)}

    mo = pd.concat({"R1": x.groupby(x.index.to_period("M")).sum(), "M1": m.groupby(m.index.to_period("M")).sum(),
                    "T1": tr.groupby(tr.index.to_period("M")).sum(),
                    "SPY": a["adj"].pct_change().groupby(a.index.to_period("M")).sum()}, axis=1).dropna()
    out["monthly_correlations"] = mo.corr().round(2).to_dict()
    (HERE / "round8_results.json").write_text(json.dumps(out, indent=1, default=lambda o: o.item()) + "\n")
    for k in ("R1", "M1"):
        print(k, out[k]["verdict"], out[k]["checks"])
        for p in ("full", "before", "fresh", "fresh_h1", "fresh_h2"):
            print("  ", p, out[k][p])
    print("T1", out["T1"]["verdict"], tt)


if __name__ == "__main__":
    main()
