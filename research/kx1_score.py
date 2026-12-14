"""KX1 scorer: locks (KX1-L) and relative-value trades (KX1-R) from the recorded quotes (research/kx1_prereg.md).

Reads <out>/quotes.db written by research/kx1_quotes.py. Settlement figures go in research/kx1_settlements.json
({"<report>": {"<cboe root>": <reported figure in the root's scale>}}); Kalshi legs settle on the `result` Kalshi
reports for its own market. Writes kx1_report.md and kx1_report.json next to the database, or to --report-dir.

Usage: python research/kx1_score.py [--out ~/.agentdesk/kpi] [--cboe-fee-2027 0.02]
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
import statistics as st
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOTS = 10
MIN_SIZE = 10
LOCK_MAX_COST = 0.99
RV_EDGE = 0.05
FREE_UNTIL = date(2026, 12, 31)
EPS = 1e-9


# ------------------------------------------------------------------ costs
def kalshi_fee(p: float, lots: int = LOTS) -> float:
    """Per-contract taker fee: 0.07 x lots x p x (1 - p) dollars rounded up to the next cent, over lots."""
    cents = math.ceil(round(0.07 * lots * p * (1 - p) * 100, 6))
    return cents / 100 / lots


def cboe_fee(day: date, fee_2027: float = 0.02) -> float:
    return 0.0 if day <= FREE_UNTIL else fee_2027


# ------------------------------------------------------------------ quote helpers
def cboe_buyable(q: dict) -> bool:
    """Two-sided, size >= 10 on the ask (the side bought)."""
    return bool(q.get("bid") and q.get("ask") and q["bid"] > 0 and 0 < q["ask"] and (q.get("ask_size") or 0) >= MIN_SIZE)


def kalshi_rungs(rows: list[dict], scale: float) -> list[dict]:
    """Kalshi markets as rungs X (in the Cboe root's scale) with two-sided YES quotes and sizes."""
    out = []
    for r in rows:
        if r.get("floor_strike") is None:
            continue
        yb, ya = r.get("yes_bid") or 0.0, r.get("yes_ask") or 0.0
        out.append({"x": r["floor_strike"] / scale, "ticker": r["ticker"], "yes_bid": yb, "yes_ask": ya,
                    "yes_bid_size": r.get("yes_bid_size") or 0.0, "yes_ask_size": r.get("yes_ask_size") or 0.0,
                    "two_sided": 0 < yb < ya < 1, "result": r.get("result")})
    return sorted(out, key=lambda z: z["x"])


def yes_buy(r: dict) -> float | None:
    return r["yes_ask"] if r["two_sided"] and r["yes_ask_size"] >= MIN_SIZE else None


def no_buy(r: dict) -> float | None:
    """NO ask = 1 - YES bid; its size is the YES bid size."""
    return round(1 - r["yes_bid"], 6) if r["two_sided"] and r["yes_bid_size"] >= MIN_SIZE else None


def kalshi_fair(rungs: list[dict], k: float, u: float) -> tuple[float, float] | None:
    """Fair P(V >= K) from Kalshi YES mids at x = K - u/2 (linear, bracketing rungs <= 4u apart); (fair, h)."""
    x = k - u / 2
    two = [r for r in rungs if r["two_sided"]]
    lo = [r for r in two if r["x"] <= x + EPS]
    hi = [r for r in two if r["x"] >= x - EPS]
    if not lo or not hi:
        return None
    a, b = lo[-1], hi[0]
    mid = lambda r: (r["yes_bid"] + r["yes_ask"]) / 2  # noqa: E731
    h = max((a["yes_ask"] - a["yes_bid"]) / 2, (b["yes_ask"] - b["yes_bid"]) / 2)
    if abs(b["x"] - a["x"]) < EPS:
        return mid(a), h
    if b["x"] - a["x"] > 4 * u + EPS:
        return None
    w = (x - a["x"]) / (b["x"] - a["x"])
    return mid(a) + w * (mid(b) - mid(a)), h


# ------------------------------------------------------------------ one snapshot
def locks_at(cboe: list[dict], rungs: list[dict], u: float, cfee: float) -> dict:
    """Locks in one snapshot: {(cboe symbol, kalshi ticker, kind): (cboe ask, kalshi ask, cost)}."""
    out = {}
    for q in cboe:
        if not cboe_buyable(q):
            continue
        k = q["strike"]
        for r in rungs:
            if q["cp"] == "C" and r["x"] >= k - EPS:          # (a) call K + Kalshi NO "Above X", X >= K
                ka, kind = no_buy(r), "a"
            elif q["cp"] == "P" and r["x"] <= k - 2 * u + EPS:  # (b) put K + Kalshi YES "Above X", X <= K - 2u
                ka, kind = yes_buy(r), "b"
            else:
                continue
            if ka is None:
                continue
            cost = q["ask"] + cfee + ka + kalshi_fee(ka)
            if cost <= LOCK_MAX_COST + EPS:
                out[(q["symbol"], r["ticker"], kind)] = (q["ask"], ka, cost)
    return out


def rv_at(cboe: list[dict], rungs: list[dict], u: float) -> dict:
    """Relative-value signals in one snapshot: {(cboe symbol, side): (ask, fair, edge)}."""
    out = {}
    for q in cboe:
        if not cboe_buyable(q):
            continue
        f = kalshi_fair(rungs, q["strike"], u)
        if f is None:
            continue
        fair, h = f
        val = fair if q["cp"] == "C" else 1 - fair
        edge = val - q["ask"]
        if edge >= RV_EDGE + h - EPS:
            out[(q["symbol"], q["cp"])] = (q["ask"], val, edge)
    return out


# ------------------------------------------------------------------ database
def which_snap(ct_hm: str) -> str | None:
    hm = int(ct_hm.replace(":", ""))
    if 1425 <= hm < 1440:
        return "A"   # the 14:30 CT snapshot
    if 1445 <= hm < 1500:
        return "B"   # the 14:50 CT final snapshot
    return None


MAX_REPORT_LAG_DAYS = 120   # a quarter's report comes well inside this; a later expiry belongs to the next report


def pair_expiry(db: sqlite3.Connection, pair: dict) -> str | None:
    """The pair's Cboe expiry, fixed once: the first expiry after quarter_end seen in any snapshot of the root,
    and no later than quarter_end + MAX_REPORT_LAG_DAYS (section 2). Never rolls to the next report's expiry."""
    qe = date.fromisoformat(pair["quarter_end"])
    hi = date.fromordinal(qe.toordinal() + MAX_REPORT_LAG_DAYS).isoformat()
    row = db.execute("SELECT MIN(expiry) FROM cboe_quotes WHERE root=? AND expiry > ? AND expiry <= ?",
                     (pair["cboe_root"], pair["quarter_end"], hi)).fetchone()
    return row[0] if row else None


def load_days(db: sqlite3.Connection, pair: dict) -> dict:
    """{day: {"A"|"B": (cboe rows for the pair's expiry, kalshi rows)}} from full-slot snapshots."""
    days: dict = defaultdict(dict)
    expiry = pair_expiry(db, pair)
    if expiry is None:
        return days
    snaps = db.execute("SELECT id, ct, venue, name FROM snapshots WHERE slot='full' AND n > 0 AND "
                       "((venue='cboe' AND name=?) OR (venue='kalshi' AND name=?)) ORDER BY id",
                       (pair["cboe_root"], pair["kalshi_event"])).fetchall()
    cb = {}
    ks = {}
    for sid, ct, venue, _ in snaps:
        day, hm = ct.split(" ")
        tag = which_snap(hm)
        if tag is None:
            continue
        (cb if venue == "cboe" else ks)[(day, tag)] = sid
    cols_c = ["root", "symbol", "expiry", "cp", "strike", "bid", "bid_size", "ask", "ask_size"]
    cols_k = ["ticker", "floor_strike", "yes_bid", "yes_bid_size", "yes_ask", "yes_ask_size", "result"]
    for key in set(cb) & set(ks):
        crow = [dict(zip(cols_c, r)) for r in db.execute(
            f"SELECT {','.join(cols_c)} FROM cboe_quotes WHERE snap_id=?", (cb[key],))]
        crow = [r for r in crow if r["expiry"] == expiry]
        if not crow:
            continue          # the pair's expiry is gone from this snapshot: skip it, never roll forward
        krow = [dict(zip(cols_k, r)) for r in db.execute(
            f"SELECT {','.join(cols_k)} FROM kalshi_quotes WHERE snap_id=?", (ks[key],))]
        days[key[0]][key[1]] = (crow, krow)
    return days


def kalshi_results(db: sqlite3.Connection, event: str) -> dict:
    """Latest non-empty Kalshi result per ticker ('yes'/'no')."""
    out = {}
    for t, res in db.execute("SELECT ticker, result FROM kalshi_quotes WHERE event=? AND result IN ('yes','no') "
                             "ORDER BY snap_id", (event,)):
        out[t] = res
    return out


def kalshi_disagrees(res: dict, rungs_x: dict, v: float | None, u: float) -> list[str]:
    """Kalshi markets whose settled result can't come from a figure within u of the reported v (section 2)."""
    if v is None:
        return []
    bad = []
    for t, r in res.items():
        x = rungs_x.get(t)
        if x is None:
            continue
        if (r == "yes" and x >= v + u - EPS) or (r == "no" and x < v - u - EPS):
            bad.append(t)
    return sorted(bad)


# ------------------------------------------------------------------ settlement
def cboe_pays(cp: str, strike: float, v: float) -> float:
    v = math.floor(v * 1000 + EPS) / 1000          # the press-release figure truncated to 3 decimals
    return 1.0 if (v >= strike - EPS if cp == "C" else v < strike - EPS) else 0.0


def strike_of(symbol: str) -> tuple[str, float]:
    return symbol[-9], int(symbol[-8:]) / 1000.0


# ------------------------------------------------------------------ scoring
def score_pair(db, pair: dict, settle: dict, fee_2027: float) -> dict:
    days = load_days(db, pair)
    res = kalshi_results(db, pair["kalshi_event"])
    v = settle.get(pair["report"], {}).get(pair["cboe_root"])
    locks, rv, seen_rv, briers = [], [], set(), []
    last_b = None
    for day in sorted(days):
        snaps = days[day]
        if "A" not in snaps or "B" not in snaps:
            continue
        cfee = cboe_fee(date.fromisoformat(day), fee_2027)
        rA = kalshi_rungs(snaps["A"][1], pair["scale"])
        rB = kalshi_rungs(snaps["B"][1], pair["scale"])
        la, lb = locks_at(snaps["A"][0], rA, pair["u"], cfee), locks_at(snaps["B"][0], rB, pair["u"], cfee)
        for key in sorted(set(la) & set(lb)):
            sym, ticker, kind = key
            ca, ka = max(la[key][0], lb[key][0]), max(la[key][1], lb[key][1])
            cost = ca + cfee + ka + kalshi_fee(ka)
            row = {"pair": pair["pair"], "report": pair["report"], "day": day, "cboe": sym, "kalshi": ticker,
                   "kind": kind, "cboe_ask": ca, "kalshi_ask": ka, "cost": round(cost, 4),
                   "locked": round(1 - cost, 4), "pnl": None}
            cp, k = strike_of(sym)
            if v is not None and ticker in res:
                kalshi_leg = (1.0 if res[ticker] == "no" else 0.0) if kind == "a" else (1.0 if res[ticker] == "yes" else 0.0)
                row["pnl"] = round(cboe_pays(cp, k, v) + kalshi_leg - cost, 4)
            locks.append(row)
        sa, sb = rv_at(snaps["A"][0], rA, pair["u"]), rv_at(snaps["B"][0], rB, pair["u"])
        for key in sorted(set(sa) & set(sb)):
            if key in seen_rv:
                continue
            seen_rv.add(key)
            sym, cp = key
            ask = max(sa[key][0], sb[key][0])
            cost = ask + cfee
            row = {"pair": pair["pair"], "report": pair["report"], "day": day, "cboe": sym, "ask": ask,
                   "fair": round(sb[key][1], 4), "edge": round(sb[key][1] - ask, 4), "pnl": None}
            if v is not None:
                row["pnl"] = round(cboe_pays(cp, strike_of(sym)[1], v) - cost, 4)
            rv.append(row)
        last_b = (snaps["B"][0], rB)
    if last_b is not None and v is not None:
        cboe_rows, rungs = last_b
        for q in cboe_rows:
            if q["cp"] != "C" or not (q.get("bid") and q.get("ask")):
                continue
            f = kalshi_fair(rungs, q["strike"], pair["u"])
            if f is None:
                continue
            y = cboe_pays("C", q["strike"], v)
            briers.append({"strike": q["strike"], "cboe": ((q["bid"] + q["ask"]) / 2 - y) ** 2,
                           "kalshi": (f[0] - y) ** 2})
    both = sum(1 for d in days.values() if "A" in d and "B" in d)
    xs = {t: x / pair["scale"] for t, x in db.execute(
        "SELECT ticker, floor_strike FROM kalshi_quotes WHERE event=? AND floor_strike IS NOT NULL",
        (pair["kalshi_event"],))}
    mismatch = kalshi_disagrees(res, xs, v, pair["u"])
    if mismatch:        # reported and dropped from KX1-R and the Brier comparison; locks stay (a lost lock is FAIL)
        rv, briers = [], []
    return {"pair": pair["pair"], "days": both, "locks": locks, "rv": rv, "brier": briers, "settled": v is not None,
            "kalshi_mismatch": mismatch}


def clustered_t(rows: list[dict]) -> tuple[float | None, float | None, int]:
    """Mean P&L per contract and t over company-report means (None when under 2 reports)."""
    by = defaultdict(list)
    for r in rows:
        if r["pnl"] is not None:
            by[r["report"]].append(r["pnl"])
    means = [st.mean(v) for v in by.values()]
    if not means:
        return None, None, 0
    allp = [p for v in by.values() for p in v]
    if len(means) < 2:
        return st.mean(allp), None, len(means)
    sd = st.stdev(means)
    t = st.mean(means) / (sd / math.sqrt(len(means))) if sd > 0 else None
    return st.mean(allp), t, len(means)


def verdict_l(locks: list[dict]) -> str:
    counted_days = {(r["report"], r["day"]) for r in locks}
    reports = {r["report"] for r in locks}
    if any(r["pnl"] is not None and r["pnl"] < -EPS for r in locks):
        return "FAIL (a lock lost at settlement: the venues read different figures)"
    if not locks:
        return "no counted locks"
    mean_locked = st.mean(r["locked"] for r in locks)
    ok = len({d for _, d in counted_days}) >= 3 and len(reports) >= 2 and mean_locked >= 0.03 - EPS
    head = "not passed"
    if ok:
        head = "PASS" if all(r["pnl"] is not None for r in locks) else "pending settlement (would pass)"
    return head + (f": {len(locks)} locks on {len({d for _, d in counted_days})} days in "
                                               f"{len(reports)} reports, mean locked ${mean_locked:.3f}/contract")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=str(Path.home() / ".agentdesk" / "kpi"))
    ap.add_argument("--report-dir", default=None)
    ap.add_argument("--cboe-fee-2027", type=float, default=0.02)
    a = ap.parse_args(argv)
    out = Path(a.out).expanduser()
    db = sqlite3.connect(out / "quotes.db")
    pairs = json.loads((HERE / "kx1_pairs.json").read_text())
    sp = HERE / "kx1_settlements.json"
    settle = json.loads(sp.read_text()) if sp.exists() else {}
    res = [score_pair(db, p, settle, a.cboe_fee_2027) for p in pairs]
    locks = [r for p in res for r in p["locks"]]
    rv = [r for p in res for r in p["rv"]]
    m, t, n = clustered_t(rv)
    br = [b for p in res for b in p["brier"]]
    summary = {"pairs": [{k: p[k] for k in ("pair", "days", "settled", "kalshi_mismatch")} | {"locks": len(p["locks"]), "rv": len(p["rv"])}
                         for p in res],
               "kx1_l": verdict_l(locks), "kx1_r": {"trades": len(rv), "mean_pnl": m, "t": t, "reports": n},
               "brier": {"n": len(br), "cboe": st.mean(b["cboe"] for b in br) if br else None,
                         "kalshi": st.mean(b["kalshi"] for b in br) if br else None},
               "locks": locks, "rv": rv}
    rd = Path(a.report_dir).expanduser() if a.report_dir else out
    rd.mkdir(parents=True, exist_ok=True)
    (rd / "kx1_report.json").write_text(json.dumps(summary, indent=1, default=str))
    lines = ["# KX1 report", "", f"KX1-L: {summary['kx1_l']}", "",
             f"KX1-R: {len(rv)} trades, mean P&L/contract {m}, t {t} over {n} reports", "",
             f"Brier (last 14:50 CT snapshot, calls): Cboe {summary['brier']['cboe']}, Kalshi {summary['brier']['kalshi']} "
             f"(n {len(br)})", "", "| Pair | days with both snapshots | locks | RV trades | settled | Kalshi disagrees |",
             "|---|---|---|---|---|---|"]
    lines += [f"| {p['pair']} | {p['days']} | {len(p['locks'])} | {len(p['rv'])} | {p['settled']} | "
              f"{', '.join(p['kalshi_mismatch']) or '-'} |" for p in res]
    (rd / "kx1_report.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
