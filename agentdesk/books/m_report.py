"""`python -m agentdesk m-report`: book M month by month.

"After cash" takes off the interest the stake would have earned in T-bills over the same days, the way the backtest
measured the trade (research/round8.md, M1). The fill gap compares each live fill with that day's official close, the
price the backtest used; sides booked from the close are left out, because their gap is the assumed 1 bp by definition.
"""
from __future__ import annotations

from datetime import date, timedelta

from ..clock import session_date

DIVIDENDS = "https://data.alpaca.markets/v1/corporate-actions"


def dividends_inside(ex_dates, buy: date, sell: date) -> date | None:
    """The ex-date a holder from the close of `buy` to the close of `sell` was paid for, if any."""
    return next((d for d in sorted(ex_dates) if buy < d <= sell), None)


def fetch_ex_dates(symbol: str, start: date, end: date, http=None) -> list[date]:
    """Cash-distribution ex-dates from Alpaca. It filters on the process date, up to weeks after the ex-date."""
    import httpx
    from ..feeds.alpaca import _headers
    r = (http or httpx).get(DIVIDENDS, headers=_headers(), timeout=30, params={
        "symbols": symbol, "types": "cash_dividend", "start": str(start), "end": str(end + timedelta(days=45)), "limit": 1000})
    r.raise_for_status()
    rows = (r.json().get("corporate_actions") or {}).get("cash_dividends") or []
    return sorted(date.fromisoformat(x["ex_date"]) for x in rows if x.get("symbol") == symbol)


def _fill_gaps(p) -> list[float]:
    """Basis points each live fill cost against the official close (positive = worse than the close)."""
    out, m = [], p.meta
    for side, sign in (("buy", 1), ("sell", -1)):
        close = m.get(f"close_{side}")
        px = next((f["px"] for f in p.fills if f["side"] == side), None)
        if close and px and not m.get(f"{side}_booked"):
            out.append(sign * (px / close - 1) * 1e4)
    return out


def build_m_report(j, cash_yield: float, ex_dates: list | None = None) -> dict:
    """ex_dates: the fund's distribution ex-dates, or None when they couldn't be read."""
    rows, months, gaps = j.rows(), [], []
    for r in rows:
        p = r["pos"]
        if r["status"] != "closed" or p is None:
            continue
        buy, sell = session_date(p.opened_ts), session_date(p.closed_ts)       # not the plan: a kill sells early
        pnl, cost = p.realized - p.fees, p.entry * p.qty_initial
        interest = cost * cash_yield * (sell - buy).days / 365
        ex = dividends_inside(ex_dates or [], buy, sell)
        gaps += _fill_gaps(p)
        months.append({"month": r["month"], "pnl": pnl, "cost": cost, "interest": interest, "after_cash": pnl - interest,
                       "entry": p.entry, "exit": p.mark, "qty": p.qty_initial, "why": p.exit_reason,
                       "booked": [s for s in ("buy", "sell") if p.meta.get(f"{s}_booked")],
                       "ex_dividend": str(ex) if ex else None})
    return {"months": months, "pnl": sum(m["pnl"] for m in months), "after_cash": sum(m["after_cash"] for m in months),
            "wins": sum(m["pnl"] > 0 for m in months), "gap_bp": sum(gaps) / len(gaps) if gaps else None,
            "live_fills": len(gaps), "booked": sum(len(m["booked"]) for m in months), "cash_yield": cash_yield,
            "dividends_checked": ex_dates is not None,
            "open": [(r["month"], r["pos"]) for r in rows if r["status"] == "open" and r["pos"]],
            "skipped": [(r["month"], r["reason"]) for r in rows if r["status"] == "skipped"],
            "bad": [r["month"] for r in rows if r["bad"]]}


def _usd(x: float) -> str:
    return f"{'-' if x < 0 else '+'}${abs(x):.2f}"


def format_m_report(r: dict) -> str:
    out = [f"Book M (month-end Treasuries), paper; 'after cash' takes off {r['cash_yield']:.2%} a year of T-bill interest"]
    n = len(r["months"])
    if n:
        out.append(f"  {n} month{'s' * (n != 1)}, {r['wins']} up: {_usd(r['pnl'])}, after cash {_usd(r['after_cash'])}"
                   + ("   (too few to judge: monthly swings are far bigger than the edge)" if n < 60 else ""))
    else:
        out.append("  no closed months yet")
    if r["gap_bp"] is not None:
        out.append(f"  live fills vs the official close: {r['gap_bp']:+.1f} bp a side over {r['live_fills']} "
                   "(+ is worse than the close; the backtest assumed 1.0)")
    if r["booked"]:
        out.append(f"  sides booked from the close because the engine missed them: {r['booked']} of {2 * n}")
    out.append("")
    for m in r["months"]:
        note = [f"{' and '.join(m['booked'])} booked"] if m["booked"] else []
        if not (m["why"] or "").startswith("month end"):
            note.append(m["why"] or "")
        if m["ex_dividend"]:
            note.append(f"distribution on {m['ex_dividend']} not counted")
        out.append(f"{m['month']}  {m['qty']} sh {m['entry']:.2f} -> {m['exit']:.2f}  {_usd(m['pnl']):>9}  after cash "
                   f"{_usd(m['after_cash']):>9}" + (f"  [{'; '.join(note)}]" if note else ""))
    out += [f"{month}  open: {p.qty} sh @ {p.entry:.2f}, last {p.mark:.2f}, {_usd(p.total_pnl)}, sells {p.meta['sell']}"
            for month, p in r["open"]]
    out += [f"{month}  no trade: {why}" for month, why in r["skipped"]]
    out += [f"{month}  unreadable row in m_positions" for month in r["bad"]]
    if n and not r["dividends_checked"]:
        out.append("Distributions inside a trade were not checked (no Alpaca answer).")
    return "\n".join(out)
