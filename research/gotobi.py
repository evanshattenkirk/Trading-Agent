"""G1/G2, the gotobi effect in USD/JPY. Rules frozen in research/gotobi_prereg.md before any price was downloaded.

    python research/fetch_histdata_usdjpy.py m1 && python research/fetch_histdata_usdjpy.py spreads
    python research/fetch_histdata_usdjpy.py holidays
    python research/gotobi.py                      # gotobi.md / gotobi_results.json

Prices are HistData 1-minute bid bars. The site documents the stamps as EST without daylight saving; the clock check
shows they are New York time (prereg amendment 1), so summer stamps are moved back an hour before JST = EST + 14 h.
"""
from __future__ import annotations

import argparse
import calendar
import json
import math
import zipfile
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
DATA = HERE / "data" / "gotobi"
IS = (date(2001, 1, 1), date(2014, 12, 31))
OOS = (date(2015, 1, 1), date(2099, 1, 1))
FRESH = (date(2021, 1, 1), date(2099, 1, 1))
PERIODS = {"is": IS, "oos": OOS, "fresh": FRESH}
T0300, T0700, T0900, T0955, T1200 = 180, 420, 540, 595, 720
SLACK = 5                                               # minutes a price may be late
BAR_T = {"G1": 2.33, "G2": 2.58}
EXCESS_T = 1.65


# ------------------------------------------------------------------------------------------------ calendar

def is_business_day(d: date, holidays: set[date]) -> bool:
    bank = (d.month, d.day) in {(12, 31), (1, 1), (1, 2), (1, 3)}
    return d.weekday() < 5 and d not in holidays and not bank


def _roll(d: date, holidays: set[date], step: int) -> date:
    while not is_business_day(d, holidays):
        d += timedelta(days=step)
    return d


def gotobi_dates(y0: int, y1: int, holidays: set[date], roll: str = "prev") -> dict[date, set[int]]:
    """Trading date -> the nominal day(s) of the month (5..30) it stands for. February's last day counts as the 30th."""
    out: dict[date, set[int]] = {}
    for y in range(y0, y1 + 1):
        for m in range(1, 13):
            last = calendar.monthrange(y, m)[1]
            for n in (5, 10, 15, 20, 25, 30):
                d = date(y, m, min(n, last))
                if roll == "none":
                    if not is_business_day(d, holidays):
                        continue
                else:
                    d = _roll(d, holidays, -1 if roll == "prev" else 1)
                out.setdefault(d, set()).add(n)
    return out


def gotobi_days(y0: int, y1: int, holidays: set[date], roll: str = "prev") -> set[date]:
    return set(gotobi_dates(y0, y1, holidays, roll))


def month_ends(y0: int, y1: int, holidays: set[date]) -> set[date]:
    return {_roll(date(y, m, calendar.monthrange(y, m)[1]), holidays, -1) for y in range(y0, y1 + 1)
            for m in range(1, 13)}


# ------------------------------------------------------------------------------------------------ data

def to_jst(stamp: pd.Series) -> pd.DatetimeIndex:
    return pd.DatetimeIndex(pd.to_datetime(stamp, format="%Y%m%d %H%M%S")) + pd.Timedelta(hours=14)


def load_m1(folder: Path) -> pd.DataFrame:
    """Open and close per minute, indexed by the EST stamp."""
    frames = []
    for p in sorted(folder.glob("*.zip")):
        with zipfile.ZipFile(p) as z:
            name = next(n for n in z.namelist() if n.lower().endswith(".csv"))
            frames.append(pd.read_csv(z.open(name), sep=";", header=None, usecols=[0, 1, 4],
                                      names=["t", "open", "h", "l", "close", "v"]))
    df = pd.concat(frames, ignore_index=True)
    df.index = pd.DatetimeIndex(pd.to_datetime(df.pop("t"), format="%Y%m%d %H%M%S"), name="est")
    return df[~df.index.duplicated()].sort_index()


def us_summer(d: date) -> bool:
    """New York daylight saving on date d (rules before and after 2007)."""
    def nth_sunday(m, n):
        first = date(d.year, m, 1)
        return first + timedelta(days=(6 - first.weekday()) % 7 + 7 * (n - 1))
    if d.year >= 2007:
        return nth_sunday(3, 2) <= d < nth_sunday(11, 1)
    last_oct = date(d.year, 10, 31)
    return nth_sunday(4, 1) <= d < last_oct - timedelta(days=(last_oct.weekday() + 1) % 7)


def weekend_edges(index: pd.DatetimeIndex) -> dict[tuple[int, bool], tuple[float, float]]:
    """(year, US summer) -> median minute of day of the first bar after a weekend and of the last bar before one."""
    gap = np.flatnonzero(np.diff(index.values) > np.timedelta64(40, "h"))
    f, last = index[gap + 1], index[gap]
    e = pd.DataFrame({"y": f.year, "s": [us_summer(d) for d in f.date], "first": f.hour * 60 + f.minute,
                      "last": last.hour * 60 + last.minute})
    return {k: (float(x["first"].median()), float(x["last"].median())) for k, x in e.groupby(["y", "s"])}


def clock_check(m1: pd.DataFrame) -> pd.DataFrame:
    """Per year and US season: the minute (stamp) with the biggest mean move on first Fridays, and the hour shift that
    puts the payroll release at 08:30 New York. When the minute doesn't fit a whole hour, the currency week's 17:00 New
    York open and close decide (amendment 1); shift_h is NaN when they don't fit either."""
    edges = weekend_edges(m1.index)
    mod = m1.index.hour * 60 + m1.index.minute
    f = m1[(m1.index.weekday == 4) & (m1.index.day <= 7) & (mod >= 360) & (mod < 660)]
    move = (f.close / f.open - 1).abs() * 1e4
    summer = np.array([us_summer(d) for d in f.index.date])
    g = pd.DataFrame({"year": f.index.year, "summer": summer, "mod": f.index.hour * 60 + f.index.minute, "move": move})
    rows = []
    for (y, s), x in g.groupby(["year", "summer"]):
        prof = x.groupby("mod").move.mean()
        peak, want = int(prof.idxmax()), 450 if s else 510
        off = peak - want
        hours = round(off / 60)
        ok, by = abs(off - 60 * hours) <= 1, "payrolls"
        if not ok and all(abs(e - 1020) <= 2 for e in edges.get((y, s), (0, 0))):
            ok, by, hours = True, "week open and close", 1 if s else 0
        rows.append({"year": int(y), "summer": bool(s), "peak": f"{peak // 60:02d}:{peak % 60:02d}",
                     "move_bp": float(prof.max()), "shift_h": -hours if ok else np.nan, "by": by if ok else "none"})
    return pd.DataFrame(rows)


def apply_clock(m1: pd.DataFrame, chk: pd.DataFrame) -> pd.Series:
    """Opens indexed by JST, with failed year-seasons shifted or dropped."""
    s = m1.open.copy()
    bad = chk[chk.shift_h != 0]
    if len(bad):
        days = pd.Series(m1.index.date, index=m1.index)
        season = days.map({d: us_summer(d) for d in days.unique()}).to_numpy()
        idx, keep = m1.index.to_series(), np.ones(len(m1), bool)
        for r in bad.itertuples():
            sel = (m1.index.year == r.year) & (season == r.summer)
            if math.isnan(r.shift_h):
                keep &= ~sel
            else:
                idx[sel] = idx[sel] + pd.Timedelta(hours=r.shift_h)
        s.index = pd.DatetimeIndex(idx)
        s = s[keep]
        s = s[~s.index.duplicated()].sort_index()
    s.index = s.index + pd.Timedelta(hours=14)
    return s


def prices_at(opens: pd.Series, days: list[date], mods: list[int]) -> pd.DataFrame:
    """Open of the bar at each JST minute-of-day, or of the first bar within the next 5 minutes, else NaN."""
    out = {}
    for mod in mods:
        want = pd.DatetimeIndex([pd.Timestamp(d) + pd.Timedelta(minutes=mod) for d in days])
        pos = opens.index.searchsorted(want)
        ok = pos < len(opens)
        got = np.full(len(want), np.nan)
        late = opens.index[np.minimum(pos, len(opens) - 1)] - want
        ok &= late <= pd.Timedelta(minutes=SLACK)
        got[ok] = opens.to_numpy()[pos[ok]]
        out[mod] = got
    return pd.DataFrame(out, index=pd.Index(days, name="day"))


# ------------------------------------------------------------------------------------------------ returns and costs

def cost_bp(model: str, px):
    """Round-trip cost in bp of notional at USD/JPY price px."""
    if model == "6j":
        return 10.99 / (12_500_000 / px) * 1e4
    if model == "m6j":
        return (100 / px + 2.02) / 10_000 * 1e4
    return px * 0


def leg(px: pd.DataFrame, t_in: int, t_out: int, side: int, cond: tuple[int, int] | None = None) -> pd.DataFrame:
    """One trade a day. cond=(a, b) keeps only days whose price at b is above the price at a."""
    x = px[[t_in, t_out]].dropna()
    if cond:
        c = px.loc[x.index]
        x = x[c[cond[1]] > c[cond[0]]]
    return pd.DataFrame({"px": x[t_in], "gross_bp": side * (x[t_out] / x[t_in] - 1) * 1e4})


def nw_t(x: np.ndarray, lags: int = 1) -> float:
    n, e = len(x), x - x.mean()
    v = e @ e / n + 2 * sum((1 - k / (lags + 1)) * (e[k:] @ e[:-k]) / n for k in range(1, lags + 1))
    return float(x.mean() / math.sqrt(v / n)) if v > 0 else float("nan")


def stats(x) -> dict:
    x = np.asarray(x, float)
    n = len(x)
    if n < 3:
        return {"n": n, "mean": float(x.mean()) if n else float("nan"), "t": float("nan")}
    sd = x.std(ddof=1)
    t_iid, t_nw = float(x.mean() / (sd / math.sqrt(n))), nw_t(x)
    loss = -x[x < 0].sum()
    return {"n": n, "mean": float(x.mean()), "sd": float(sd), "t_iid": t_iid, "t_nw": t_nw, "t": min(t_iid, t_nw),
            "win": float((x > 0).mean()), "pf": float(x[x > 0].sum() / loss) if loss else float("inf")}


def welch(a, b) -> float:
    a, b = np.asarray(a, float), np.asarray(b, float)
    return float((a.mean() - b.mean()) / math.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b)))


def within(x: pd.DataFrame, period: tuple[date, date]) -> pd.DataFrame:
    return x[(x.index >= period[0]) & (x.index <= period[1])]


def net(tr: pd.DataFrame, model: str) -> np.ndarray:
    return (tr.gross_bp - cost_bp(model, tr.px)).to_numpy()


def spot_cost(spreads: pd.DataFrame, t_in: str, t_out: str) -> dict[int, float]:
    """Half the median quoted spread at entry plus half at exit, by year (bp)."""
    y = spreads.groupby(["year", "at"]).median_bp.median().unstack()
    return ((y[t_in] + y[t_out]) / 2).to_dict()


def verdict(m: dict, bar_t: float) -> dict:
    lines = {"1 in-sample mean > 0 (6J)": m["is_6j"] > 0, f"2 out-of-sample t >= {bar_t} (6J)": m["oos_t_6j"] >= bar_t,
             "3 out-of-sample mean > 0 (M6J)": m["oos_m6j"] > 0, "4 2021 on, mean > 0 (6J)": m["fresh_6j"] > 0,
             f"5 beats other days, t >= {EXCESS_T}": m["excess_t"] >= EXCESS_T}
    return {"lines": {k: bool(v) for k, v in lines.items()}, "pass": all(lines.values())}


# ------------------------------------------------------------------------------------------------ run

def block(tr: pd.DataFrame) -> dict:
    return {p: {m: stats(net(within(tr, r), m)) for m in ("gross", "6j", "m6j")} for p, r in PERIODS.items()}


def run(data: Path) -> dict:
    m1 = load_m1(data / "m1")
    chk = clock_check(m1)
    opens = apply_clock(m1, chk)
    hol = {date.fromisoformat(d) for d in pd.read_csv(data / "jp_holidays.csv").date}
    y0, y1 = opens.index[0].year, opens.index[-1].year
    span = [d.date() for d in pd.date_range(opens.index[0].normalize(), opens.index[-1].normalize())]
    biz = [d for d in span if is_business_day(d, hol)]
    tue_fri = [d for d in biz if d.weekday() > 0]
    entries = [0, T0300, 300, T0700, 480, T0900, 570]
    px = prices_at(opens, biz, entries + [T0955, 630, 660, T1200])
    named = gotobi_dates(y0, y1 + 1, hol)
    got = set(named)
    is_got = px.index.isin(got)
    tf = px.index.isin(tue_fri)
    G, O = px[is_got & tf], px[~is_got & tf]
    spreads = pd.read_csv(data / "spreads.csv", dtype={"at": str})

    def g1(p, t_in=T0300):
        return leg(p, t_in, T0955, +1)

    def g2(p, t_out=T1200, cond=(T0300, T0900)):
        return leg(p, T0955, t_out, -1, cond)

    res: dict = {"data": {"first": str(biz[0]), "last": str(opens.index[-1].date()), "bars": len(opens),
                          "gotobi_tue_fri": int(len(G)), "g1_skipped": int(G[[T0300, T0955]].isna().any(axis=1).sum()),
                          "other_tue_fri": int(len(O))},
                 "clock": chk.to_dict("records"), "tests": {}}
    for name, f, at in (("G1", g1, ("0300", "0955")), ("G2", g2, ("0955", "1200"))):
        tr, ot = f(G), f(O)
        b = block(tr)
        ex = {p: {"other_mean": float(within(ot, r).gross_bp.mean()), "other_n": len(within(ot, r)),
                  "diff": float(within(tr, r).gross_bp.mean() - within(ot, r).gross_bp.mean()),
                  "t": welch(within(tr, r).gross_bp, within(ot, r).gross_bp)} for p, r in PERIODS.items()}
        sc = spot_cost(spreads, *at)
        sp = {p: stats([x.gross_bp - sc[d.year] for d, x in within(tr, PERIODS[p]).iterrows()]) for p in ("oos", "fresh")}
        m = {"is_6j": b["is"]["6j"]["mean"], "oos_t_6j": b["oos"]["6j"]["t"], "oos_m6j": b["oos"]["m6j"]["mean"],
             "fresh_6j": b["fresh"]["6j"]["mean"], "excess_t": ex["oos"]["t"]}
        yr = tr.groupby([d.year for d in tr.index])
        res["tests"][name] = {
            "net": b, "spot": sp, "spot_cost_bp": sc, "excess": ex, "bar": m, "verdict": verdict(m, BAR_T[name]),
            "by_year": {int(y): {"n": len(x), "gross": float(x.gross_bp.mean()), "6j": float(net(x, "6j").mean())}
                        for y, x in yr}}
    s: dict = {}
    for r in ("next", "none"):
        P = px[px.index.isin(gotobi_days(y0, y1 + 1, hol, r)) & tf]
        s[f"G1 roll: {r}"], s[f"G2 roll: {r}"] = g1(P), g2(P)
    P = px[px.index.isin(got | month_ends(y0, y1, hol)) & tf]
    s["G1 month-end added"], s["G2 month-end added"] = g1(P), g2(P)
    mon = px[is_got & ~tf]
    s["G1 Mondays from 07:00 added"] = pd.concat([g1(G), g1(mon, T0700)]).sort_index()
    for t in entries:
        if t != T0300:
            s[f"G1 entry {t // 60:02d}:{t % 60:02d}"] = g1(G, t)
    s["G2 without the 09:00 condition"] = g2(G, cond=None)
    s["G2 exit 10:30"], s["G2 exit 11:00"] = g2(G, 630), g2(G, 660)
    s["G1 on other days"], s["G2 on other days"] = g1(O), g2(O)
    for n in (5, 10, 15, 20, 25, 30):
        s[f"G1 the {n}th"] = g1(G[[n in named[d] for d in G.index]])
    res["sensitivities"] = {k: {p: {m: stats(net(within(v, r), m)) for m in ("gross", "6j")}
                                for p, r in PERIODS.items()} for k, v in s.items()}
    # after the result was seen: how the pass holds up (labelled post hoc in the report)
    q = prices_at(opens, list(G.index), [594, 596])
    G2 = G.join(q)
    late = {"09:54": leg(G2, T0300, 594, +1), "09:55 (the rule)": g1(G), "09:56": leg(G2, T0300, 596, +1)}
    tr = within(g1(G), OOS)
    fresh, early = within(tr, FRESH), tr[tr.index < FRESH[0]]
    usd = pd.Series(net(tr, "6j") / 1e4 * 12_500_000 / tr.px, index=pd.DatetimeIndex(tr.index))
    res["posthoc"] = {
        "exit": {k: {p: stats(net(within(v, r), "6j")) for p, r in PERIODS.items()} for k, v in late.items()},
        "blocks": {k: {m: stats(net(v, m)) for m in ("gross", "6j", "m6j")} for k, v in
                   (("2015-2020", early), ("2021-2022", fresh[fresh.index < date(2023, 1, 1)]),
                    ("2023 on", fresh[fresh.index >= date(2023, 1, 1)]))},
        "decay_t": welch(fresh.gross_bp, early.gross_bp),
        "usd_6j": {k: {"trades": len(v), "mean": float(v.mean()), "total": float(v.sum()), "worst": float(v.min()),
                       "max_dd": float((v.cumsum() - v.cumsum().cummax().clip(lower=0)).min())}
                   for k, v in (("2015-2020", usd[:"2020"]), ("2021 on", usd["2021":]), ("2023 on", usd["2023":]))},
        "skipped_by_year": {int(y): int(n) for y, n in pd.Series(
            [d.year for d in G.index[G[[T0300, T0955]].isna().any(axis=1)]]).value_counts().sort_index().items()}}
    return res


def report(res: dict) -> str:
    d, L = res["data"], []
    L += ["# G1/G2 gotobi USD/JPY: replay", "",
          "Rules frozen in `research/gotobi_prereg.md` before any price was downloaded. Returns are bp of notional a trade.",
          "", "**Result: " + ", ".join(f"{k} {'PASS' if v['verdict']['pass'] else 'FAIL'}" for k, v in res["tests"].items())
          + "**", "",
          f"HistData USD/JPY 1-minute bid bars, {d['first']} to {d['last']} ({d['bars']:,} bars). {d['gotobi_tue_fri']} "
          f"Tuesday-Friday gotobi days ({d['g1_skipped']} skipped for a missing price), {d['other_tue_fri']} other days.", ""]
    ck = res["clock"]
    pay, week = [c for c in ck if c["by"] == "payrolls"], [c for c in ck if c["by"].startswith("week")]
    lab = lambda c: f"{c['year']} {'summer' if c['summer'] else 'winter'}"                     # noqa: E731
    L += [f"Clock check: {len(pay)} of {len(ck)} year-seasons settled by payrolls at 08:30 New York, {len(week)} by the "
          f"currency week's open and close ({', '.join(map(lab, week)) or 'none'}); "
          f"{sum(c['shift_h'] == -1 for c in ck)} summers moved back an hour; "
          f"dropped: {', '.join(lab(c) for c in ck if c['by'] == 'none') or 'none'}.", ""]
    names = {"is": "in-sample 2001-14", "oos": "out-of-sample 2015+", "fresh": "fresh 2021+"}
    for k, v in res["tests"].items():
        L += [f"## {k}", "", "| Period | Cost | trades | mean bp | t | win | profit factor |", "|---|---|---|---|---|---|---|"]
        for p in PERIODS:
            for m, lab in (("gross", "none"), ("6j", "6J future"), ("m6j", "M6J micro")):
                x = v["net"][p][m]
                L += [f"| {names[p]} | {lab} | {x['n']} | {x['mean']:+.2f} | {x['t']:+.2f} | {x['win']:.0%} | {x['pf']:.2f} |"]
            if p in v["spot"]:
                x = v["spot"][p]
                L += [f"| {names[p]} | spot, quoted spread | {x['n']} | {x['mean']:+.2f} | {x['t']:+.2f} | {x['win']:.0%} | {x['pf']:.2f} |"]
        L += ["", "| Against other days, before cost | gotobi minus other, bp | t | other days' mean | other days |", "|---|---|---|---|---|"]
        L += [f"| {names[p]} | {e['diff']:+.2f} | {e['t']:+.2f} | {e['other_mean']:+.2f} | {e['other_n']} |"
              for p, e in v["excess"].items()]
        L += ["", "| Bar | Met |", "|---|---|"] + [f"| {a} | {'yes' if b else 'no'} |" for a, b in v["verdict"]["lines"].items()] + [""]
    L += ["## Sensitivities (reported, never selected from)", "",
          "| Row | IS gross | IS t | OOS trades | OOS gross | OOS 6J | OOS t (6J) | 2021+ 6J | 2021+ t (6J) |", "|---|---|---|---|---|---|---|---|---|"]
    for k, v in res["sensitivities"].items():
        i, o, f = v["is"], v["oos"], v["fresh"]
        L += [f"| {k} | {i['gross']['mean']:+.2f} | {i['gross']['t']:+.2f} | {o['6j']['n']} | {o['gross']['mean']:+.2f} | "
              f"{o['6j']['mean']:+.2f} | {o['6j']['t']:+.2f} | {f['6j']['mean']:+.2f} | {f['6j']['t']:+.2f} |"]
    L += ["", "## By year (bp a trade)", "", "| Year | G1 trades | G1 gross | G1 6J | G2 trades | G2 gross | G2 6J |", "|---|---|---|---|---|---|---|"]
    a, b = res["tests"]["G1"]["by_year"], res["tests"]["G2"]["by_year"]
    blank = {"n": 0, "gross": float("nan"), "6j": float("nan")}
    for y in sorted(set(a) | set(b)):
        p, q = a.get(y, blank), b.get(y, blank)
        L += [f"| {y} | {p['n']} | {p['gross']:+.2f} | {p['6j']:+.2f} | {q['n']} | {q['gross']:+.2f} | {q['6j']:+.2f} |"]
    h = res["posthoc"]
    L += ["", "## Post hoc: how G1's pass holds up (chosen after seeing the result; not part of the bar)", "",
          "| G1 trades in | trades | gross bp | gross t | 6J bp | 6J t | M6J bp |", "|---|---|---|---|---|---|---|"]
    for k, v in h["blocks"].items():
        L += [f"| {k} | {v['gross']['n']} | {v['gross']['mean']:+.2f} | {v['gross']['t']:+.2f} | {v['6j']['mean']:+.2f} | "
              f"{v['6j']['t']:+.2f} | {v['m6j']['mean']:+.2f} |"]
    L += ["", f"2021 on against 2015-2020, before cost: Welch t {h['decay_t']:+.2f}.", "",
          "| Exit at | OOS 6J bp | t | 2021+ 6J bp | t |", "|---|---|---|---|---|"]
    L += [f"| {k} | {v['oos']['mean']:+.2f} | {v['oos']['t']:+.2f} | {v['fresh']['mean']:+.2f} | {v['fresh']['t']:+.2f} |"
          for k, v in h["exit"].items()]
    L += ["", "| One 6J contract, after cost | trades | average | total | worst trade | max drawdown |", "|---|---|---|---|---|---|"]
    L += [f"| {k} | {v['trades']} | ${v['mean']:+,.2f} | ${v['total']:+,.0f} | ${v['worst']:+,.0f} | ${v['max_dd']:+,.0f} |"
          for k, v in h["usd_6j"].items()]
    L += ["", "Skipped G1 days by year: " + ", ".join(f"{y}: {n}" for y, n in h["skipped_by_year"].items()) + "."]
    return "\n".join(L) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=DATA)
    ap.add_argument("--out", type=Path, default=HERE)
    a = ap.parse_args()
    res = run(a.data)
    (a.out / "gotobi_results.json").write_text(json.dumps(res, indent=1, default=str) + "\n")
    text = report(res)
    (a.out / "gotobi.md").write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
