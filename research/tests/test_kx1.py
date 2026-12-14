"""Synthetic tests for research/kx1_quotes.py and research/kx1_score.py (KX1 pre-registration)."""
import gzip
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import kx1_quotes as q  # noqa: E402
import kx1_score as s  # noqa: E402

CT = ZoneInfo("America/Chicago")
HERE = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------ frozen inputs
def test_roots_and_pairs_are_frozen_inputs():
    roots = json.loads((HERE / "kpi_roots.json").read_text())
    assert len(roots) == 109 and len({r["root"] for r in roots}) == 109
    by = {r["root"]: r for r in roots}
    pairs = json.loads((HERE / "kx1_pairs.json").read_text())
    assert len(pairs) == 6
    for p in pairs:
        assert p["cboe_root"] in by and by[p["cboe_root"]]["scale"] == p["scale"]
        assert p["u"] in (0.1, 0.01)
    assert {p["report"] for p in pairs} == {"HOOD_2026Q4", "META_2026Q4", "HOOD_2027Q1", "META_2027Q1"}


# ------------------------------------------------------------------ recorder
@pytest.mark.parametrize("hm,slot", [((14, 30), "full"), ((14, 50), "full"), ((14, 41), None), ((9, 30), "near"),
                                      ((13, 35), "near"), ((9, 45), None), ((15, 0), None), ((7, 30), None)])
def test_slot_windows(hm, slot):
    assert q.slot_for(datetime(2026, 12, 15, *hm, tzinfo=CT)) == slot   # a Tuesday


def test_no_slot_on_weekends():
    assert q.slot_for(datetime(2026, 12, 19, 14, 30, tzinfo=CT)) is None


def test_parse_osi():
    assert q.parse_osi("KCHOD270302C00029000") == ("KCHOD", "2027-03-02", "C", 29.0)
    assert q.parse_osi("KCMET270128P00003680") == ("KCMET", "2027-01-28", "P", 3.68)
    assert q.parse_osi("junk") is None


CBOE_DOC = {"timestamp": "2026-12-15 14:30:00", "data": {"symbol": "KCHOD", "options": [
    {"option": "KCHOD270302C00029000", "bid": 0.40, "bid_size": 50, "ask": 0.44, "ask_size": 20,
     "last_trade_price": 0.42, "volume": 12, "open_interest": 300},
    {"option": "KCHOD270302P00029000", "bid": 0.55, "bid_size": 30, "ask": 0.60, "ask_size": 15,
     "last_trade_price": 0, "volume": 0, "open_interest": 10},
    {"option": "not-a-symbol", "bid": 1}]}}
KALSHI_DOC = {"markets": [
    {"ticker": "KXHOODA-28JANFUNDED-29000000", "floor_strike": 29000000, "strike_type": "greater",
     "yes_bid_dollars": "0.4500", "yes_bid_size_fp": "100.00", "yes_ask_dollars": "0.4800", "yes_ask_size_fp": "80.00",
     "no_bid_dollars": "0.5200", "no_ask_dollars": "0.5500", "last_price_dollars": "0.47", "volume_fp": "1000",
     "open_interest_fp": "500", "status": "active", "result": ""}]}


def test_parse_cboe_and_kalshi():
    rows = q.parse_cboe(CBOE_DOC)
    assert [(r["cp"], r["strike"], r["ask"], r["ask_size"]) for r in rows] == [("C", 29.0, 0.44, 20), ("P", 29.0, 0.60, 15)]
    assert q.parse_cboe({"unexpected": 1}) == []
    k = q.parse_kalshi(KALSHI_DOC, "KXHOODA-28JANFUNDED")
    assert k[0]["yes_bid"] == 0.45 and k[0]["yes_ask_size"] == 80 and k[0]["result"] is None


def fake_get(status_cboe=200):
    calls = []

    def get(url):
        calls.append(url)
        if "cboe" in url:
            return status_cboe, json.dumps(CBOE_DOC).encode() if status_cboe == 200 else b"Forbidden"
        return 200, json.dumps(KALSHI_DOC).encode()
    return get, calls


def test_recorder_full_slot_writes_rows_and_raw(tmp_path, monkeypatch):
    monkeypatch.setattr(q, "load_roots", lambda: ["KCHOD", "KEHOD"])
    get, calls = fake_get()
    now = lambda: datetime(2026, 12, 15, 20, 30, tzinfo=timezone.utc)  # 14:30 CT  # noqa: E731
    rec = q.Recorder(tmp_path, get=get, pace=0, now=now)
    assert rec.run("full") == 0
    assert sum("cboe" in c for c in calls) == 2 and sum("kalshi" in c for c in calls) == 6
    n_c = rec.db.execute("SELECT COUNT(*) FROM cboe_quotes").fetchone()[0]
    assert n_c == 4
    ct = rec.db.execute("SELECT DISTINCT ct FROM snapshots").fetchone()[0]
    assert ct == "2026-12-15 14:30"
    raw = list((tmp_path / "raw" / "2026-12-15").glob("1430_cboe_KCHOD.json.gz"))
    assert raw and json.loads(gzip.open(raw[0]).read())["data"]["symbol"] == "KCHOD"
    assert "Cboe 2/2 roots" in (tmp_path / "kpi.log").read_text()


def test_recorder_full_slot_without_any_cboe_quote_exits_1(tmp_path, monkeypatch):
    monkeypatch.setattr(q, "load_roots", lambda: ["KCHOD"])
    get, _ = fake_get(status_cboe=403)
    rec = q.Recorder(tmp_path, get=get, pace=0, now=lambda: datetime(2026, 12, 15, 20, 30, tzinfo=timezone.utc))
    assert rec.run("full") == 1
    assert "403" in (tmp_path / "kpi.log").read_text()


def test_near_slot_reads_only_roots_close_to_expiry(tmp_path, monkeypatch):
    monkeypatch.setattr(q, "load_roots", lambda: ["KCHOD", "KCMET"])
    get, calls = fake_get()
    rec = q.Recorder(tmp_path, get=get, pace=0, now=lambda: datetime(2027, 2, 26, 15, 30, tzinfo=timezone.utc))
    rec.run("full")          # records KCHOD (and KCMET, from the same fake doc, as root KCHOD rows)
    calls.clear()
    rec.run("near")          # 2027-02-26: KCHOD expires 2027-03-02, within 5 days
    assert any("KCHOD" in c for c in calls) and not any("KCMET.json" in c for c in calls)
    assert any("KXHOODA-28JANFUNDED" in c for c in calls) and not any("KXMETA" in c for c in calls)


# ------------------------------------------------------------------ scoring
def test_kalshi_fee_rounds_up_per_10_lot():
    assert s.kalshi_fee(0.5) == pytest.approx(0.018)     # 0.07*10*0.25 = 0.175 -> $0.18 / 10
    assert s.kalshi_fee(0.9) == pytest.approx(0.007)     # 0.063 -> $0.07 / 10
    assert s.kalshi_fee(0.99) == pytest.approx(0.001)    # 0.00693 -> $0.01 / 10


def test_cboe_fee_switches_in_2027():
    from datetime import date
    assert s.cboe_fee(date(2026, 12, 31)) == 0 and s.cboe_fee(date(2027, 1, 4)) == 0.02


def rung(x, yb, ya, size=100, ticker=None):
    return {"x": x, "ticker": ticker or f"T{x}", "yes_bid": yb, "yes_ask": ya, "yes_bid_size": size,
            "yes_ask_size": size, "two_sided": 0 < yb < ya < 1, "result": None}


def quote(cp, k, bid, ask, size=50, sym=None):
    return {"symbol": sym or f"KCHOD270302{cp}{int(round(k * 1000)):08d}", "cp": cp, "strike": k, "bid": bid,
            "ask": ask, "ask_size": size, "bid_size": size, "expiry": "2027-03-02"}


def test_lock_a_needs_x_at_or_above_k_and_cost_under_99c():
    rungs = [rung(28.9, 0.70, 0.72), rung(29.0, 0.45, 0.48), rung(29.1, 0.20, 0.23)]
    cb = [quote("C", 29.0, 0.38, 0.40)]
    lk = s.locks_at(cb, rungs, 0.1, 0.0)
    # call 29.0 at 0.40 + NO on Above 29.0 at 1-0.45=0.55 (+fee 0.018) = 0.968 -> lock
    assert ("KCHOD270302C00029000", "T29.0", "a") in lk
    # NO on Above 29.1 is 0.80: too dear; Above 28.9 has X < K: never a lock for a call
    assert all(k[1] != "T28.9" for k in lk)
    assert lk[("KCHOD270302C00029000", "T29.0", "a")][2] == pytest.approx(0.40 + 0.55 + 0.018)


def test_lock_b_needs_margin_of_two_units():
    rungs = [rung(28.8, 0.90, 0.92), rung(28.9, 0.70, 0.72), rung(29.0, 0.45, 0.48)]
    cb = [quote("P", 29.0, 0.05, 0.06)]
    lk = s.locks_at(cb, rungs, 0.1, 0.0)
    # only X <= 28.8 qualifies; put 0.06 + YES 0.92 + fee 0.008 = 0.988 -> lock
    assert set(k[1] for k in lk) == {"T28.8"}


def test_thin_or_one_sided_quotes_never_lock():
    rungs = [rung(29.0, 0.45, 0.48, size=5)]
    assert s.locks_at([quote("C", 29.0, 0.1, 0.2)], rungs, 0.1, 0.0) == {}
    rungs = [rung(29.0, 0.45, 0.48)]
    assert s.locks_at([quote("C", 29.0, 0.0, 0.2)], rungs, 0.1, 0.0) == {}       # Cboe one-sided
    assert s.locks_at([quote("C", 29.0, 0.1, 0.2, size=9)], rungs, 0.1, 0.0) == {}


def test_kalshi_fair_interpolates_at_k_minus_half_unit():
    rungs = [rung(28.8, 0.80, 0.84), rung(29.0, 0.40, 0.44)]
    fair, h = s.kalshi_fair(rungs, 29.0, 0.1)       # x = 28.95: 3/4 of the way from 28.8 to 29.0
    assert fair == pytest.approx(0.82 + 0.75 * (0.42 - 0.82)) and h == pytest.approx(0.02)
    assert s.kalshi_fair(rungs, 30.0, 0.1) is None                       # no rung above: no extrapolation
    assert s.kalshi_fair([rung(28.0, .9, .92), rung(29.0, .4, .44)], 28.95, 0.1) is None   # gap > 4u


def test_rv_signal_needs_edge_over_5c_plus_half_spread():
    rungs = [rung(28.8, 0.80, 0.84), rung(29.0, 0.40, 0.44)]   # fair at K=29.0 = 0.52, h = 0.02
    assert ("KCHOD270302C00029000", "C") in s.rv_at([quote("C", 29.0, 0.40, 0.45)], rungs, 0.1)   # edge 0.07
    assert s.rv_at([quote("C", 29.0, 0.40, 0.46)], rungs, 0.1) == {}                              # edge 0.06 < 0.07


def test_cboe_settlement_truncates_and_call_pays_at_equality():
    assert s.cboe_pays("C", 29.0, 29.0) == 1 and s.cboe_pays("P", 29.0, 29.0) == 0
    assert s.cboe_pays("C", 29.0, 28.9999) == 0      # truncated to 28.999


def _db_with_day(tmp_path, cboe_a, cboe_b, kal_a, kal_b, result=None):
    import sqlite3
    db = sqlite3.connect(tmp_path / "quotes.db")
    db.executescript(q.SCHEMA)
    for hm, cb, ka in (("14:30", cboe_a, kal_a), ("14:50", cboe_b, kal_b)):
        for venue, name, rows in (("cboe", "KCHOD", cb), ("kalshi", "KXHOODA-28JANFUNDED", ka)):
            sid = db.execute("INSERT INTO snapshots (ts_utc, ct, slot, venue, name, status, n) VALUES (?,?,?,?,?,?,?)",
                             ("x", f"2027-01-05 {hm}", "full", venue, name, 200, len(rows))).lastrowid
            for r in rows:
                if venue == "cboe":
                    db.execute("INSERT INTO cboe_quotes VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                               (sid, "KCHOD", r["symbol"], r["expiry"], r["cp"], r["strike"], r["bid"], 50, r["ask"],
                                r["ask_size"], None, None, None))
                else:
                    db.execute("INSERT INTO kalshi_quotes VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                               (sid, name, r["ticker"], r["x"] * 1e6, "greater", r["yes_bid"], 100, r["yes_ask"], 100,
                                None, None, None, None, None, "settled" if result else "active", result))
    db.commit()
    return db


def test_score_pair_counts_lock_only_when_both_snapshots_hold_and_settles_it(tmp_path):
    pair = json.loads((HERE / "kx1_pairs.json").read_text())[0]
    ra = [rung(29.0, 0.45, 0.48, ticker="K29")]
    rb = [rung(29.0, 0.46, 0.49, ticker="K29")]
    db = _db_with_day(tmp_path, [quote("C", 29.0, 0.38, 0.40)], [quote("C", 29.0, 0.39, 0.41)], ra, rb, result="no")
    out = s.score_pair(db, pair, {"HOOD_2026Q4": {"KCHOD": 28.9}}, 0.02)
    assert len(out["locks"]) == 1
    lk = out["locks"][0]
    # higher asks: Cboe 0.41, Kalshi NO max(0.55, 0.54) = 0.55; 2027 day: Cboe fee 0.02; Kalshi fee 0.018
    assert lk["cost"] == pytest.approx(0.41 + 0.02 + 0.55 + 0.018)
    # V = 28.9: call pays 0, Kalshi result 'no' pays the NO leg 1
    assert lk["pnl"] == pytest.approx(1 - lk["cost"])
    (tmp_path / "b").mkdir()
    db2 = _db_with_day(tmp_path / "b", [quote("C", 29.0, 0.38, 0.40)], [quote("C", 29.0, 0.50, 0.52)], ra, rb)
    assert s.score_pair(db2, pair, {}, 0.02)["locks"] == []      # gone by 14:50: not counted


def test_verdict_l():
    lock = lambda rep, day, locked, pnl=None: {"report": rep, "day": day, "locked": locked, "pnl": pnl}  # noqa: E731
    good = [lock("HOOD_2026Q4", "2027-01-05", 0.05, 0.05), lock("HOOD_2026Q4", "2027-01-06", 0.04, 0.04),
            lock("META_2026Q4", "2027-01-07", 0.03, 0.03)]
    assert s.verdict_l(good).startswith("PASS")
    unsettled = [dict(x, pnl=None) for x in good]
    assert s.verdict_l(unsettled).startswith("pending settlement")     # no PASS before every lock is settled
    assert s.verdict_l(good[:2]).startswith("not passed")
    assert s.verdict_l(good + [lock("META_2026Q4", "2027-01-08", 0.05, pnl=-0.9)]).startswith("FAIL")
    assert s.verdict_l([]) == "no counted locks"


def test_pair_expiry_is_pinned_and_never_rolls_to_the_next_report(tmp_path):
    pair = json.loads((HERE / "kx1_pairs.json").read_text())[0]          # HOOD funded, Q4 2026
    ra = [rung(29.0, 0.45, 0.48, ticker="K29")]
    q4 = [quote("C", 29.0, 0.38, 0.40)]                                  # expiry 2027-03-02
    q1 = [dict(quote("C", 29.0, 0.38, 0.40, sym="KCHOD270505C00029000"), expiry="2027-05-05")]
    db = _db_with_day(tmp_path, q4, q4, ra, ra)
    assert s.pair_expiry(db, pair) == "2027-03-02"
    (tmp_path / "c").mkdir()
    db2 = _db_with_day(tmp_path / "c", q1, q1, ra, ra)                   # only the next report's expiry is listed
    assert s.pair_expiry(db2, pair) is None                              # 2027-05-05 > quarter end + 120 days
    assert s.score_pair(db2, pair, {}, 0.02)["locks"] == []


def test_kalshi_disagreement_drops_the_pair_from_rv_and_brier(tmp_path):
    assert s.kalshi_disagrees({"A": "yes", "B": "no"}, {"A": 28.9, "B": 29.1}, 29.0, 0.1) == []
    assert s.kalshi_disagrees({"A": "yes"}, {"A": 29.1}, 29.0, 0.1) == ["A"]     # Above 29.1 can't be yes at 29.0
    assert s.kalshi_disagrees({"B": "no"}, {"B": 28.8}, 29.0, 0.1) == ["B"]      # Above 28.8 can't be no at 29.0
    pair = json.loads((HERE / "kx1_pairs.json").read_text())[0]
    rungs = [rung(28.8, 0.80, 0.84, ticker="K288"), rung(29.0, 0.40, 0.44, ticker="K29")]
    cb = [quote("C", 29.0, 0.40, 0.45)]                                  # an RV buy (edge 0.07)
    db = _db_with_day(tmp_path, cb, cb, rungs, rungs, result="no")       # both 'no': Above 28.8 'no' disagrees
    out = s.score_pair(db, pair, {"HOOD_2026Q4": {"KCHOD": 29.0}}, 0.02)
    assert out["kalshi_mismatch"] == ["K288"] and out["rv"] == [] and out["brier"] == []
