"""Fetch HistData.com's free USD/JPY files and the Japanese holiday list for research/gotobi_prereg.md.

    python research/fetch_histdata_usdjpy.py m1        # 1-minute bid bars, 2001 to the latest month posted
    python research/fetch_histdata_usdjpy.py spreads   # Feb/May/Aug/Nov ticks from 2015 -> spreads.csv (ticks not kept)
    python research/fetch_histdata_usdjpy.py holidays  # Cabinet Office national holidays

Output: research/data/gotobi/m1/*.zip, spreads.csv, jp_holidays.csv. Resumable: files already saved are skipped.
Each download uses the form on the site's own page, two at a time, with a pause between them.
Stamps are New York time with daylight saving, whatever the site says (gotobi_prereg.md, amendment 1).
"""
from __future__ import annotations

import argparse
import io
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gotobi import us_summer  # noqa: E402

OUT = Path(__file__).resolve().parent / "data" / "gotobi"
SITE = "https://www.histdata.com"
PAGE = SITE + "/download-free-forex-historical-data/?/ascii/{kind}/usdjpy/{y}{m}"
KIND = {"M1": "1-minute-bar-quotes", "T": "tick-data-quotes"}
HOLIDAYS = "https://www8.cao.go.jp/chosei/shukujitsu/syukujitsu.csv"
UA = {"User-Agent": "Mozilla/5.0 (research script)"}
SPREAD_AT = {"0300": 180, "0955": 595, "1200": 720}      # JST minute of day
PAUSE = 1.0


def _open(req, tries: int = 4) -> bytes:
    for i in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.read()
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if i == tries - 1:
                raise
            time.sleep(5 * 2 ** i)
    raise RuntimeError("unreachable")


def download(timeframe: str, y: int, m: int | None = None) -> bytes | None:
    """One zip through the page's own form, or None when the site has no such file."""
    page = PAGE.format(kind=KIND[timeframe], y=y, m=f"/{m}" if m else "")
    html = _open(urllib.request.Request(page, headers=UA)).decode("utf-8", "replace")
    form = html.split('id="file_down"', 1)
    if len(form) < 2:
        return None
    fields = dict(re.findall(r'name="(\w+)" id="\w+" value="([^"]*)"', form[1].split("</form>", 1)[0]))
    if not fields.get("tk"):
        return None
    time.sleep(PAUSE)
    req = urllib.request.Request(SITE + "/get.php", data=urllib.parse.urlencode(fields).encode(),
                                 headers={**UA, "Referer": page})
    blob = _open(req)
    return blob if blob[:2] == b"PK" else None


def fetch_m1(today: date) -> None:
    (OUT / "m1").mkdir(parents=True, exist_ok=True)
    jobs = [(y, None) for y in range(2001, today.year)] + [(today.year, m) for m in range(1, today.month + 1)]

    def one(job):
        y, m = job
        p = OUT / "m1" / (f"{y}.zip" if m is None else f"{y}-{m:02d}.zip")
        if p.exists():
            return f"{p.name} kept"
        blob = download("M1", y, m)
        if blob is None:
            return f"{p.name} not posted"
        p.write_bytes(blob)
        return f"{p.name} {len(blob) / 1e6:.1f} MB"

    with ThreadPoolExecutor(2) as ex:
        for msg in ex.map(one, jobs):
            print(msg, flush=True)


def spread_rows(blob: bytes, y: int, m: int) -> list[dict]:
    """Median quoted spread within 5 minutes either side of each JST time, all weekdays in the month."""
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        name = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        df = pd.read_csv(z.open(name), header=None, usecols=[0, 1, 2], names=["t", "bid", "ask"], dtype={"t": str})
    ny = df.t.str.slice(9, 11).astype(int) * 60 + df.t.str.slice(11, 13).astype(int)
    day = df.t.str.slice(0, 8)
    summer = day.map({d: us_summer(pd.Timestamp(d).date()) for d in day.unique()})
    jst = (ny + 14 * 60 - 60 * summer.astype(int)) % 1440
    out = []
    for key, mod in SPREAD_AT.items():
        s = df[(jst >= mod - 5) & (jst < mod + 5)]
        bp = (s.ask - s.bid) / s.bid * 1e4
        out.append({"year": y, "month": m, "at": key, "n": len(s), "median_bp": bp.median(), "p90_bp": bp.quantile(.9)})
    return out


def fetch_spreads(today: date) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / "spreads.csv"
    have = pd.read_csv(p, dtype={"at": str}) if p.exists() else pd.DataFrame(columns=["year", "month"])
    done = set(zip(have.year, have.month))
    jobs = [(y, m) for y in range(2015, today.year + 1) for m in (2, 5, 8, 11)
            if (y, m) not in done and (y, m) < (today.year, today.month)]

    def one(job):
        blob = download("T", *job)
        return job, None if blob is None else spread_rows(blob, *job)

    frames = [have] if len(have) else []
    with ThreadPoolExecutor(2) as ex:
        for job, rows in ex.map(one, jobs):
            print(job, "not posted" if rows is None else [round(r["median_bp"], 2) for r in rows], flush=True)
            if rows:
                frames.append(pd.DataFrame(rows))
                pd.concat(frames).to_csv(p, index=False)


def fetch_holidays() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    text = _open(urllib.request.Request(HOLIDAYS, headers=UA)).decode("cp932")
    days = [pd.Timestamp(line.split(",")[0]).date().isoformat() for line in text.splitlines()[1:] if line.strip()]
    (OUT / "jp_holidays.csv").write_text("date\n" + "\n".join(days) + "\n")
    print(len(days), "holidays", days[0], "to", days[-1])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["m1", "spreads", "holidays"])
    a = ap.parse_args()
    today = date.today()
    {"m1": lambda: fetch_m1(today), "spreads": lambda: fetch_spreads(today), "holidays": fetch_holidays}[a.what]()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
