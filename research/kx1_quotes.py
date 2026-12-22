"""KX1 / KP1 Stage 2 quote recorder: Cboe KPI binary delayed quotes and the paired Kalshi markets (read-only).

Pre-registration: research/kx1_prereg.md (section 3). Run by launchd com.agentdesk.kpi on the Mac every hour at
:30 and :50, whatever its time zone; Cboe refuses cloud servers. Each run picks its slot from the Central time:

- full (14:25-14:39 and 14:45-14:59 CT): all 109 Cboe roots in kpi_roots.json and every Kalshi event in
  kx1_pairs.json;
- near (hh:25-hh:39 CT, 08-13): only roots with an expiry in the next 5 calendar days, and their Kalshi events;
- anything else, weekends included: nothing.

Every reply is kept raw (gzip) under <out>/raw/<day>/ and parsed into <out>/quotes.db. Standard library only,
about one request a second, never an order. `--check` reads KCHOD once, prints what it parsed and writes nothing.

Usage: python research/kx1_quotes.py [--out ~/.agentdesk/kpi] [--slot auto|full|near] [--check]
"""
from __future__ import annotations

import argparse
import gzip
import json
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
CT = ZoneInfo("America/Chicago")
CBOE_URL = "https://cdn.cboe.com/api/global/delayed_quotes/options/{root}.json"
KALSHI_URL = "https://api.elections.kalshi.com/trade-api/v2/markets?event_ticker={event}&limit=200"
UA = "agentdesk-research (read-only quote logger)"
PACE_S = 1.0
NEAR_DAYS = 5
OSI = re.compile(r"^([A-Z]{1,6})(\d{6})([CP])(\d{8})$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (id INTEGER PRIMARY KEY, ts_utc TEXT, ct TEXT, slot TEXT, venue TEXT,
  name TEXT, status INTEGER, n INTEGER, raw TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS cboe_quotes (snap_id INTEGER, root TEXT, symbol TEXT, expiry TEXT, cp TEXT,
  strike REAL, bid REAL, bid_size REAL, ask REAL, ask_size REAL, last REAL, volume REAL, oi REAL);
CREATE TABLE IF NOT EXISTS kalshi_quotes (snap_id INTEGER, event TEXT, ticker TEXT, floor_strike REAL,
  strike_type TEXT, yes_bid REAL, yes_bid_size REAL, yes_ask REAL, yes_ask_size REAL, no_bid REAL, no_ask REAL,
  last REAL, volume REAL, oi REAL, status TEXT, result TEXT);
CREATE INDEX IF NOT EXISTS cboe_snap ON cboe_quotes(snap_id);
CREATE INDEX IF NOT EXISTS kalshi_snap ON kalshi_quotes(snap_id);
"""


# ------------------------------------------------------------------ slots
def slot_for(ct_now: datetime) -> str | None:
    """'full', 'near' or None for a Central-time moment (pre-registration section 3)."""
    if ct_now.weekday() >= 5:
        return None
    hm = ct_now.hour * 100 + ct_now.minute
    if 1425 <= hm < 1440 or 1445 <= hm < 1500:
        return "full"
    if 8 <= ct_now.hour <= 13 and 25 <= ct_now.minute < 40:
        return "near"
    return None


# ------------------------------------------------------------------ parsing
def _num(v) -> float | None:
    try:
        return None if v is None or v == "" else float(v)
    except (TypeError, ValueError):
        return None


def parse_osi(sym: str) -> tuple[str, str, str, float] | None:
    """'KCHOD270302C00029000' -> ('KCHOD', '2027-03-02', 'C', 29.0)."""
    m = OSI.match(sym.replace(" ", ""))
    if not m:
        return None
    yymmdd = m.group(2)
    exp = f"20{yymmdd[:2]}-{yymmdd[2:4]}-{yymmdd[4:]}"
    return m.group(1), exp, m.group(3), int(m.group(4)) / 1000.0


def parse_cboe(doc: dict) -> list[dict]:
    """Rows from a Cboe delayed_quotes options reply. Unknown shapes give [] (the raw reply is kept)."""
    data = doc.get("data") if isinstance(doc, dict) else None
    opts = (data or {}).get("options") if isinstance(data, dict) else None
    rows = []
    for o in opts or []:
        p = parse_osi(str(o.get("option", "")))
        if not p:
            continue
        root, exp, cp, k = p
        rows.append({"root": root, "symbol": o.get("option"), "expiry": exp, "cp": cp, "strike": k,
                     "bid": _num(o.get("bid")), "bid_size": _num(o.get("bid_size")), "ask": _num(o.get("ask")),
                     "ask_size": _num(o.get("ask_size")), "last": _num(o.get("last_trade_price")),
                     "volume": _num(o.get("volume")), "oi": _num(o.get("open_interest"))})
    return rows


def parse_kalshi(doc: dict, event: str) -> list[dict]:
    """Rows from Kalshi's /markets reply (prices in the *_dollars and sizes in the *_fp string fields)."""
    rows = []
    for m in (doc or {}).get("markets", []):
        rows.append({"event": event, "ticker": m.get("ticker"), "floor_strike": _num(m.get("floor_strike")),
                     "strike_type": m.get("strike_type"), "yes_bid": _num(m.get("yes_bid_dollars")),
                     "yes_bid_size": _num(m.get("yes_bid_size_fp")), "yes_ask": _num(m.get("yes_ask_dollars")),
                     "yes_ask_size": _num(m.get("yes_ask_size_fp")), "no_bid": _num(m.get("no_bid_dollars")),
                     "no_ask": _num(m.get("no_ask_dollars")), "last": _num(m.get("last_price_dollars")),
                     "volume": _num(m.get("volume_fp")), "oi": _num(m.get("open_interest_fp")),
                     "status": m.get("status"), "result": m.get("result") or None})
    return rows


# ------------------------------------------------------------------ fetching
def http_get(url: str, tries: int = 4) -> tuple[int, bytes]:
    """(status, body). Retries 429 and 5xx with backoff; other HTTP errors come back as their status."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt == tries - 1:
                return exc.code, exc.read() or b""
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            if attempt == tries - 1:
                return 0, str(exc).encode()
        time.sleep(3 * (attempt + 1))
    return 0, b""


def load_roots() -> list[str]:
    return [r["root"] for r in json.loads((HERE / "kpi_roots.json").read_text())]


def load_pairs() -> list[dict]:
    return json.loads((HERE / "kx1_pairs.json").read_text())


def near_roots(db: sqlite3.Connection, today: date, days: int = NEAR_DAYS) -> set[str]:
    """Roots whose last recorded chain has an expiry between today and today + days."""
    hi = (today + timedelta(days=days)).isoformat()
    cur = db.execute("SELECT DISTINCT root FROM cboe_quotes WHERE expiry >= ? AND expiry <= ?",
                     (today.isoformat(), hi))
    return {r[0] for r in cur}


class Recorder:
    def __init__(self, out: Path, get=http_get, pace: float = PACE_S, now=None):
        self.out, self.get, self.pace = out, get, pace
        self.now = now or (lambda: datetime.now(timezone.utc))
        out.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(out / "quotes.db", timeout=30)
        self.db.executescript(SCHEMA)

    def log(self, msg: str) -> None:
        line = f"{self.now().astimezone(CT):%F %T %Z} kx1_quotes: {msg}"
        print(line)
        with open(self.out / "kpi.log", "a") as f:
            f.write(line + "\n")

    def _keep(self, ct: datetime, name: str, body: bytes) -> str:
        d = self.out / "raw" / ct.strftime("%Y-%m-%d")
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"{ct:%H%M}_{name}.json.gz"
        with gzip.open(p, "wb") as f:
            f.write(body)
        return str(p.relative_to(self.out))

    def _snap(self, venue: str, name: str, url: str, slot: str) -> tuple[int, list[dict], int]:
        utc = self.now()
        ct = utc.astimezone(CT)
        status, body = self.get(url)
        rows, note = [], ""
        if status == 200:
            try:
                doc = json.loads(body)
                rows = parse_cboe(doc) if venue == "cboe" else parse_kalshi(doc, name)
                if not rows:
                    note = "no rows; keys " + ",".join(sorted(doc)[:8]) if isinstance(doc, dict) else "not an object"
            except ValueError:
                note = "not JSON"
        raw = self._keep(ct, f"{venue}_{name}", body) if body else ""
        cur = self.db.execute(
            "INSERT INTO snapshots (ts_utc, ct, slot, venue, name, status, n, raw, note) VALUES (?,?,?,?,?,?,?,?,?)",
            (utc.isoformat(timespec="seconds"), ct.strftime("%Y-%m-%d %H:%M"), slot, venue, name, status,
             len(rows), raw, note))
        sid = cur.lastrowid
        if venue == "cboe":
            self.db.executemany(
                "INSERT INTO cboe_quotes VALUES (:sid,:root,:symbol,:expiry,:cp,:strike,:bid,:bid_size,:ask,"
                ":ask_size,:last,:volume,:oi)", [dict(r, sid=sid) for r in rows])
        else:
            self.db.executemany(
                "INSERT INTO kalshi_quotes VALUES (:sid,:event,:ticker,:floor_strike,:strike_type,:yes_bid,"
                ":yes_bid_size,:yes_ask,:yes_ask_size,:no_bid,:no_ask,:last,:volume,:oi,:status,:result)",
                [dict(r, sid=sid) for r in rows])
        self.db.commit()
        if self.pace:
            time.sleep(self.pace)
        return status, rows, sid

    def run(self, slot: str) -> int:
        """Records one slot. Exit code 1 when a full slot got no Cboe rows at all (the job then shows red)."""
        ct = self.now().astimezone(CT)
        pairs = load_pairs()
        if slot == "full":
            roots = load_roots()
        else:
            roots = sorted(near_roots(self.db, ct.date()))
        events = sorted({p["kalshi_event"] for p in pairs if slot == "full" or p["cboe_root"] in roots})
        ok_roots, bad = 0, {}
        for root in roots:
            status, rows, _ = self._snap("cboe", root, CBOE_URL.format(root=root), slot)
            if rows:
                ok_roots += 1
            else:
                bad[status] = bad.get(status, 0) + 1
        ok_events = 0
        for ev in events:
            status, rows, _ = self._snap("kalshi", ev, KALSHI_URL.format(event=ev), slot)
            ok_events += bool(rows)
        self.log(f"{slot}: Cboe {ok_roots}/{len(roots)} roots with quotes"
                 + (f" (no rows by HTTP status: {bad})" if bad else "")
                 + f", Kalshi {ok_events}/{len(events)} events")
        return 1 if slot == "full" and roots and ok_roots == 0 else 0


def check(get=http_get) -> int:
    """One read of KCHOD and one Kalshi event, printed; nothing written."""
    status, body = get(CBOE_URL.format(root="KCHOD"))
    print(f"Cboe KCHOD: HTTP {status}, {len(body)} bytes")
    if status == 200:
        try:
            doc = json.loads(body)
        except ValueError:
            print("  not JSON:", body[:200])
            return 1
        rows = parse_cboe(doc)
        print(f"  parsed {len(rows)} contracts; expiries {sorted({r['expiry'] for r in rows})}")
        for r in rows[:6]:
            print(f"  {r['symbol']} bid {r['bid']} x {r['bid_size']}  ask {r['ask']} x {r['ask_size']}")
        if not rows:
            print("  top-level keys:", sorted(doc)[:10], "| data keys:",
                  sorted((doc.get("data") or {}))[:10] if isinstance(doc.get("data"), dict) else None)
    else:
        print("  ", body[:200])
    ev = load_pairs()[0]["kalshi_event"]
    s2, b2 = get(KALSHI_URL.format(event=ev))
    n = len(parse_kalshi(json.loads(b2), ev)) if s2 == 200 else 0
    print(f"Kalshi {ev}: HTTP {s2}, {n} markets")
    return 0 if status == 200 else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=str(Path.home() / ".agentdesk" / "kpi"))
    ap.add_argument("--slot", choices=("auto", "full", "near"), default="auto")
    ap.add_argument("--check", action="store_true", help="read KCHOD once, print it, write nothing")
    a = ap.parse_args(argv)
    if a.check:
        return check()
    rec = Recorder(Path(a.out).expanduser())
    slot = slot_for(rec.now().astimezone(CT)) if a.slot == "auto" else a.slot
    if slot is None:
        print("outside the recording windows; nothing to do")     # most fires: not worth a line in kpi.log
        return 0
    return rec.run(slot)


if __name__ == "__main__":
    sys.exit(main())
