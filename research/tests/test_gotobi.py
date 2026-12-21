"""Tests for research/gotobi.py and research/fetch_histdata_usdjpy.py (rules in research/gotobi_prereg.md)."""
import io
import math
import sys
import zipfile
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

RESEARCH = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RESEARCH))

import fetch_histdata_usdjpy as fh  # noqa: E402
import gotobi as g  # noqa: E402

HOL = {date(2024, 1, 8), date(2024, 2, 12), date(2024, 5, 3), date(2024, 5, 6)}


def test_gotobi_rolls_back_to_the_previous_business_day():
    days = g.gotobi_days(2024, 2024, HOL, roll="prev")
    assert date(2024, 1, 5) in days                     # Friday, no roll
    assert date(2024, 2, 9) in days                     # 10 Feb is a Saturday -> Friday 9 Feb
    assert date(2024, 5, 2) in days                     # 5 May is a Sunday, 3 May a holiday, 4 May a Saturday
    assert date(2024, 2, 29) in days                    # last day of February stands in for the 30th
    assert all(g.is_business_day(d, HOL) for d in days)


def test_gotobi_next_roll_and_no_roll():
    nxt = g.gotobi_days(2024, 2024, HOL, roll="next")
    assert date(2024, 2, 13) in nxt                     # 10 Feb -> Monday 12 Feb is a holiday -> 13 Feb
    assert date(2024, 5, 7) in nxt
    none = g.gotobi_days(2024, 2024, HOL, roll="none")
    assert all(d.day in (5, 10, 15, 20, 25, 30) or (d.month, d.day) == (2, 29) for d in none)
    assert date(2024, 2, 9) not in none


def test_bank_holidays_at_new_year():
    for d in (date(2024, 12, 31), date(2025, 1, 1), date(2025, 1, 2), date(2025, 1, 3)):
        assert not g.is_business_day(d, set())
    assert g.is_business_day(date(2024, 12, 30), set())


def test_roll_over_the_year_end_stays_in_the_list():
    days = g.gotobi_days(2022, 2022, set(), roll="prev")   # 30 Dec 2022 is a Friday
    assert date(2022, 12, 30) in days
    assert min(days) >= date(2022, 1, 1)


def _bars(rows):
    """rows: (JST timestamp string, open)."""
    idx = pd.DatetimeIndex([r[0] for r in rows])
    return pd.Series([r[1] for r in rows], index=idx, dtype=float)


def test_price_at_uses_the_minute_or_the_next_five():
    s = _bars([("2024-01-05 03:00", 144.0), ("2024-01-05 09:58", 145.0), ("2024-01-05 12:06", 146.0)])
    px = g.prices_at(s, [date(2024, 1, 5)], [180, 595, 720])
    assert px.loc[date(2024, 1, 5), 180] == 144.0
    assert px.loc[date(2024, 1, 5), 595] == 145.0       # 09:55 missing, 09:58 is inside 5 minutes
    assert math.isnan(px.loc[date(2024, 1, 5), 720])    # 12:06 is not


def test_price_at_never_looks_before_the_time():
    s = _bars([("2024-01-05 02:59", 100.0), ("2024-01-05 09:55", 101.0)])
    assert math.isnan(g.prices_at(s, [date(2024, 1, 5)], [180]).iloc[0, 0])


def test_est_stamp_to_jst_crosses_midnight():
    t = g.to_jst(pd.Series(["20240104 130000", "20240104 195500"]))
    assert list(t) == [pd.Timestamp("2024-01-05 03:00"), pd.Timestamp("2024-01-05 09:55")]


def test_costs_in_bp():
    px = 125.0                                          # contract worth $100,000
    assert g.cost_bp("6j", px) == pytest.approx(10.99 / 100_000 * 1e4)
    assert g.cost_bp("m6j", px) == pytest.approx((100 / 125.0 + 2.02) / 10_000 * 1e4)
    assert g.cost_bp("gross", px) == 0


def test_g1_and_g2_returns_and_condition():
    px = pd.DataFrame({180: [100.0, 100.0], 540: [100.1, 99.9], 595: [100.2, 100.2], 720: [100.1, 100.1]},
                      index=[date(2024, 1, 5), date(2024, 1, 10)])
    a = g.leg(px, 180, 595, +1)
    assert a.gross_bp.tolist() == pytest.approx([20.0, 20.0])
    b = g.leg(px, 595, 720, -1, cond=(180, 540))
    assert list(b.index) == [date(2024, 1, 5)]          # only the day that was ahead at 09:00
    assert b.gross_bp.iloc[0] == pytest.approx(0.1 / 100.2 * 1e4)


def test_t_is_the_smaller_of_plain_and_newey_west():
    x = np.array([1.0, 1.2, 0.9, 1.1, -0.5, -0.4, 1.3, 1.2])
    s = g.stats(x)
    assert s["t"] == min(s["t_iid"], s["t_nw"])
    assert s["n"] == 8 and s["mean"] == pytest.approx(x.mean())


def test_welch():
    a, b = np.array([1.0, 2, 3, 4]), np.array([0.0, 1, 2, 3])
    se = math.sqrt(a.var(ddof=1) / 4 + b.var(ddof=1) / 4)
    assert g.welch(a, b) == pytest.approx(1 / se)


def _clock_frame(shift_min: int):
    """Quiet minutes with a payroll jump at 08:30 New York on first Fridays, stamps in EST plus shift_min."""
    rng, rows = np.random.default_rng(0), []
    d = date(2023, 1, 1)
    while d.year == 2023:
        if d.weekday() == 4 and d.day <= 7:
            summer = date(2023, 3, 12) <= d < date(2023, 11, 5)
            hit = (450 if summer else 510) + shift_min
            for m in range(360, 720):
                rows.append((pd.Timestamp(d) + pd.Timedelta(minutes=m), 100 * (1 + rng.normal(0, 1e-5)),
                             0.004 if m == hit else 0.0))
        d += timedelta(days=1)
    f = pd.DataFrame(rows, columns=["est", "open", "jump"])
    f["close"] = f.open * (1 + f.jump)
    return f.drop(columns="jump").set_index("est")


def test_clock_check_passes_est_and_catches_a_shifted_hour():
    ok = g.clock_check(_clock_frame(0))
    assert ok.shift_h.tolist() == [0, 0]
    bad = g.clock_check(_clock_frame(60))
    assert bad.shift_h.tolist() == [-1, -1]             # stamps run an hour late: subtract one
    lost = g.clock_check(_clock_frame(25))
    assert lost.shift_h.isna().all()


def test_verdict_needs_every_line():
    good = {"is_6j": 1.0, "oos_t_6j": 3.0, "oos_m6j": 0.5, "fresh_6j": 0.2, "excess_t": 2.0}
    assert g.verdict(good, 2.33)["pass"]
    for k, bad in (("is_6j", 0.0), ("oos_t_6j", 2.32), ("oos_m6j", -0.1), ("fresh_6j", -0.1), ("excess_t", 1.64)):
        assert not g.verdict({**good, k: bad}, 2.33)["pass"]
    assert not g.verdict({**good, "oos_t_6j": 2.5}, 2.58)["pass"]


def test_spread_rows_reads_bid_and_ask_at_jst_times():
    lines = ["20240104 130000123,144.000,144.003,0", "20240104 195500123,145.000,145.0145,0",
             "20240104 120000000,144.000,150.000,0"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("DAT_ASCII_USDJPY_T_202401.csv", "\n".join(lines))
    rows = {r["at"]: r for r in fh.spread_rows(buf.getvalue(), 2024, 1)}
    assert rows["0300"]["n"] == 1 and rows["0300"]["median_bp"] == pytest.approx(0.003 / 144 * 1e4)
    assert rows["0955"]["median_bp"] == pytest.approx(1.0)
    assert rows["1200"]["n"] == 0


def test_spread_rows_uses_new_york_summer_time():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:                # 14:00 New York in July is 03:00 in Tokyo
        z.writestr("DAT_ASCII_USDJPY_T_202407.csv", "20240703 140000123,160.000,160.016,0")
    rows = {r["at"]: r for r in fh.spread_rows(buf.getvalue(), 2024, 7)}
    assert rows["0300"]["n"] == 1 and rows["0300"]["median_bp"] == pytest.approx(1.0)


def test_inconclusive_clock_falls_back_to_the_currency_week():
    f = _clock_frame(25)
    week = []                                           # Sunday 17:00 to Friday 16:59 on the stamp
    for k in range(52):
        sun = pd.Timestamp("2023-01-01 17:00") + pd.Timedelta(weeks=k)
        week += [sun, sun + pd.Timedelta(days=4, hours=23, minutes=59)]
    f = pd.concat([f, pd.DataFrame({"open": 100.0, "close": 100.0}, index=pd.DatetimeIndex(week))])
    f = f[~f.index.duplicated()].sort_index()
    f = f[(f.index.weekday != 5)]
    # add midweek bars so only the weekend leaves a gap of more than 40 hours
    mid = pd.date_range("2023-01-01", "2023-12-31", freq="12h")
    mid = mid[(mid.weekday < 4) | ((mid.weekday == 4) & (mid.hour == 0))]
    f = pd.concat([f, pd.DataFrame({"open": 100.0, "close": 100.0}, index=mid)])
    f = f[~f.index.duplicated()].sort_index()
    out = g.clock_check(f)
    assert out.by.tolist() == ["week open and close"] * 2
    assert out.set_index("summer").shift_h.to_dict() == {False: 0, True: -1}


def test_apply_clock_moves_summer_and_drops_unknown():
    i = pd.DatetimeIndex(["2024-01-04 13:00", "2024-07-03 14:00", "2023-01-05 13:00"]).sort_values()
    m = pd.DataFrame({"open": [1.0, 2.0, 3.0]}, index=i)
    chk = pd.DataFrame({"year": [2023, 2024, 2024], "summer": [False, False, True], "shift_h": [np.nan, 0, -1]})
    s = g.apply_clock(m, chk)
    assert list(s.index) == [pd.Timestamp("2024-01-05 03:00"), pd.Timestamp("2024-07-04 03:00")]
