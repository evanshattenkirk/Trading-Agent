"""Checks for research/round8.py on hand-made inputs; no price files needed."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import round8 as r8


def test_drift_matches_the_papers_example():
    # the paper: equities beating bonds by 10% in a day lifts a 60% weight by about 2.26 points
    assert r8.drift(0.6, 0.10, 0.0) - 0.6 == pytest.approx(0.0226, abs=2e-4)


def test_sessions_left_completes_the_last_month_from_the_calendar():
    idx = pd.bdate_range("2026-11-02", "2026-12-22").drop(pd.Timestamp("2026-11-26"))
    left = pd.Series(r8.sessions_left(idx), index=idx)
    assert left["2026-11-30"] == 0 and left["2026-11-24"] == 3
    assert left["2026-12-22"] == 6                                  # 23, 24, 28, 29, 30, 31; closed on the 25th


def test_threshold_zero_band_resets_daily_and_wide_band_accumulates(monkeypatch):
    rs, rb = np.array([0.01, 0.01]), np.zeros(2)
    one = r8.drift(0.6, 0.01, 0) - 0.6
    monkeypatch.setattr(r8, "DELTAS", np.array([0.0]))
    assert r8.threshold_signal(rs, rb) == pytest.approx([one, one])
    monkeypatch.setattr(r8, "DELTAS", np.array([0.02]))
    assert r8.threshold_signal(rs, rb)[1] > 1.9 * one


def test_calendar_signal_resets_only_after_month_end():
    left = np.array([1, 0, 1, 0])
    s = r8.calendar_signal(np.array([0.01, 0.01, 0.01, 0.0]), np.zeros(4), left)
    assert s[1] > s[0] > 0 and s[2] == pytest.approx(s[0]) and s[3] == pytest.approx(s[2])


def test_calendar_position_sells_the_winner_then_reverses():
    left = np.array([5, 4, 3, 2, 1, 0, 3, 2])
    cal = np.full(8, 0.01)
    assert r8.calendar_position(cal, left).tolist() == [0, -1, -1, -1, -1, 1, -1, -1]
    left2 = np.array([5, 4, 3, 2, 1, 0, 20, 19])
    assert r8.calendar_position(cal, left2, late=True).tolist() == [0, -1, -1, -1, -1, -1, 1, 0]


def test_position_never_uses_a_later_price():
    rng = np.random.default_rng(1)
    rs, rb = rng.normal(0, .01, 300), rng.normal(0, .004, 300)
    left = np.tile(np.arange(20, -1, -1), 15)[:300]
    w = r8.r1_weight(rs, rb, left)
    rs2 = rs.copy()
    rs2[200:] += 0.05
    assert np.array_equal(w[:200], r8.r1_weight(rs2, rb, left)[:200])


def test_pnl_uses_the_next_return_and_charges_both_legs():
    got = r8.pnl(np.array([1.0, 1.0, 0.0]), np.array([0.01, 0.02, 0.03]), 1.0)
    assert got == pytest.approx([0.01 - 2e-4, 0.02, -2e-4])


def test_no_edge_in_pure_noise():
    rng = np.random.default_rng(7)
    ts = []
    for _ in range(40):
        rs, rb = rng.normal(0, .011, 1500), rng.normal(0, .004, 1500)
        left = np.tile(np.arange(20, -1, -1), 72)[:1500]
        w = r8.r1_weight(rs, rb, left)
        x = w[:-1] * (rs - rb)[1:]
        ts.append(x.mean() / x.std() * np.sqrt(len(x)))
    assert abs(np.mean(ts)) < 0.5 and 0.6 < np.std(ts) < 1.4


def test_finds_a_planted_reversal():
    rng = np.random.default_rng(3)
    n = 4000
    left = np.tile(np.arange(20, -1, -1), n // 21 + 1)[:n]
    rb, rs = rng.normal(0, .004, n), rng.normal(0, .011, n)
    for t in range(1, n):
        rs[t] -= 0.3 * rs[t - 1]
    w = r8.r1_weight(rs, rb, left)
    x = w[:-1] * (rs - rb)[1:]
    assert x.mean() / x.std() * np.sqrt(n) > 3


def test_ols_recovers_alpha_and_beta():
    rng = np.random.default_rng(5)
    m = rng.normal(0, .01, 5000)
    a, b, t = r8.ols(0.001 + 0.5 * m + rng.normal(0, .002, 5000), m[:, None], 5)
    assert a == pytest.approx(0.001, abs=2e-4) and b[0] == pytest.approx(0.5, abs=0.02) and t > 10


def _s(full_t=4, fresh_t=3, before=2.0, fresh=2.0, h1=1.0, h2=1.0):
    return {"full": {"t": full_t, "mean_bp": 2}, "before": {"mean_bp": before}, "fresh": {"t": fresh_t, "mean_bp": fresh},
            "fresh_h1": {"mean_bp": h1}, "fresh_h2": {"mean_bp": h2}}


def test_verdict_tiers():
    ok = _s()
    assert r8.verdict(ok, ok, 1.0)[0] == "PASS"
    assert r8.verdict(_s(fresh_t=1.5), ok, 1.0)[0] == "PAPER"
    assert r8.verdict(_s(fresh_t=1.5, fresh=0.9), ok, 1.0)[0] == "FAIL"
    assert r8.verdict(_s(fresh_t=1.5, h2=-0.1), ok, 1.0)[0] == "FAIL"
    assert r8.verdict(_s(full_t=2.9), ok, 1.0)[0] == "FAIL"
    assert r8.verdict(ok, ok, -0.1)[0] == "FAIL"


def test_window_gap_measures_last_five_sessions_against_the_rest():
    idx = pd.bdate_range("2026-09-01", "2026-09-30")
    left = np.arange(len(idx))[::-1]
    ret = pd.Series(np.where(left < 5, 0.002, 0.0005), index=idx)
    ret.iloc[3] = 0.5                                                # a bad print is dropped
    g = r8.window_gap(ret, left)
    assert len(g) == 1 and g.iloc[0] == pytest.approx(0.0015)


def test_full_months_drops_the_partial_first_and_open_last_month():
    idx = pd.date_range("2026-10-15", "2026-12-22")
    x = pd.Series(1.0, index=pd.period_range("2026-10", "2026-12", freq="M"))
    assert [str(p) for p in r8.full_months(x, idx).index] == ["2026-11"]


def test_m1_charges_cash_over_the_sessions_actually_held(monkeypatch):
    idx = pd.bdate_range("2026-09-01", "2026-10-30")
    flat = pd.DataFrame({"adj": 100.0, "aopen": 100.0}, index=idx)
    monkeypatch.setattr(r8, "load", lambda s: flat)
    monkeypatch.setattr(r8, "cash_daily", lambda i: pd.Series(np.arange(len(i)) * 1e-4, index=i))
    t = idx.get_loc(pd.Timestamp("2026-09-30"))
    close, opened = r8.m1(cost=0)[idx[t]], r8.m1(cost=0, fill="open")[idx[t]]
    assert close == pytest.approx(-sum(range(t - 4, t + 1)) * 1e-4)
    assert opened == pytest.approx(-sum(range(t - 3, t + 2)) * 1e-4)
