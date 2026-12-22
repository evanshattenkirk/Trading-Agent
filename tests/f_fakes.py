"""Shared fakes for the book F tests."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

CFG = {"enabled": True, "paper_only": True, "instrument": "shares", "scan_et": "09:35", "rvol5_min": 2.0, "top_n": 5,
       "first_candle": "green", "entry_cutoff_et": "10:30", "stop_atr_frac": 0.10, "exit_et": "15:55",
       "risk_per_trade": 25, "max_notional": 1000, "max_positions": 5, "daily_loss": 75,
       "universe": {"min_price": 10, "min_atr": 0.50, "min_dollar_vol_20d": 100_000_000, "top_sp500_by_dollar_vol": 130,
                    "extra": ["NVDA", "AMD", "AVGO", "MU", "TSM", "ARM", "MRVL", "SMCI", "WDC", "STX", "MSFT", "META",
                              "GOOGL", "AMZN", "AAPL", "ORCL", "PLTR", "TSLA"]},
       "news_tag": "observe", "shorts": "log_only"}

from agentdesk.books.f_stocks_in_play import Q


class FakeEquityQuotes:
    def __init__(self, now: float = 1000.0):
        self.book, self.now, self.calls = {}, now, 0

    def set(self, sym, bid, ask, ts=None, last=None):
        self.book[sym] = Q(bid, ask, last if last is not None else round((bid + ask) / 2, 4),
                           self.now if ts is None else ts)

    async def quote(self, sym):
        self.calls += 1
        return self.book.get(sym)

    async def quotes(self, syms):
        self.calls += 1
        return {s: self.book[s] for s in syms if s in self.book}


class FakeRH:
    """Records tool calls. order_states: successive (state, filled qty, avg price) answers to get_equity_orders."""

    def __init__(self, order_states=None, positions=None):
        self.calls, self.states, self.positions = [], list(order_states or []), positions or []
        self.account = "123456"
        self.tools = {}

    async def call(self, tool, args):
        self.calls.append((tool, dict(args)))
        if tool == "review_equity_order":
            return {"alerts": []}
        if tool == "place_equity_order":
            return {"id": "ord-1", "state": "queued"}
        if tool == "get_equity_orders":
            st = self.states.pop(0) if len(self.states) > 1 else self.states[0]
            return {"orders": [{"id": "ord-1", "state": st[0], "cumulative_quantity": str(st[1]),
                                "average_price": str(st[2])}]}
        if tool == "cancel_equity_order":
            return {}
        if tool == "get_equity_positions":
            return {"positions": self.positions}
        raise AssertionError(f"unexpected tool {tool}")


class FakeData:
    """EquityData for tests: a day's opening ranges, bars and quotes, set by hand."""

    def __init__(self, day):
        from datetime import timedelta
        self.day, self.sp, self.daily, self.or_bars, self.hist, self.bars, self.qs = day, set(), {}, {}, {}, {}, {}
        self.fail_quotes, self.calls = False, []
        self.fail_volumes, self.no_volume = False, set()
        ds, d = [], day
        while len(ds) < 30:
            d -= timedelta(days=1)
            if d.weekday() < 5:
                ds.append(d)
        self.dates = sorted(ds)

    def add(self, sym, o, c, or_high, or_low, vol5, hist_vol, atr, px=100.0, sp=True):
        if sp:
            self.sp.add(sym)
        self.daily[sym] = [{"d": d, "o": px, "h": px + atr / 2, "l": px - atr / 2, "c": px, "v": 2_000_000}
                           for d in self.dates]
        mids = [o + (c - o) * i / 4 for i in range(5)]
        self.or_bars[sym] = [{"t": 570 + i, "o": mids[i - 1] if i else o, "h": or_high if i == 2 else max(mids[i], o),
                              "l": or_low if i == 1 else min(mids[i], o), "c": mids[i], "v": vol5 / 5} for i in range(5)]
        self.hist[sym] = hist_vol

    def set_quote(self, sym, bid, ask, ts, last=None):
        self.qs[sym] = Q(bid, ask, last if last is not None else round((bid + ask) / 2, 4), ts)

    def add_bar(self, sym, t, o, h, l, c, v=1000):
        self.bars.setdefault(sym, []).append({"t": t, "o": o, "h": h, "l": l, "c": c, "v": v})

    async def sp500(self):
        self.calls.append("sp500")
        return sorted(self.sp)

    async def daily_bars(self, symbols, day):
        self.calls.append("daily")
        return {s: [b for b in self.daily[s] if b["d"] < day] for s in symbols if s in self.daily}

    async def tradable(self, symbols):
        return set(symbols)

    async def or_volumes(self, symbols, dates):
        self.calls.append("or_volumes")
        return {d: {s: self.hist[s] for s in symbols if s in self.hist} for d in dates}

    async def minute_bars(self, symbols, day, start, end):
        self.calls.append("minute_bars")
        src = {s: self.or_bars.get(s, []) + self.bars.get(s, []) for s in symbols}
        return {s: [b for b in bs if start <= b["t"] < end] for s, bs in src.items() if bs}

    async def day_volumes(self, symbols, day, end):
        """(volume so far, 20-day average) per name from one source, and the minute it runs to."""
        self.calls.append("day_volumes")
        if self.fail_volumes:
            raise RuntimeError("SIP volumes down (test)")
        bars = await self.minute_bars(symbols, day, 570, end)
        return {s: (sum(b["v"] for b in bs), sum(b["v"] for b in self.daily[s][-20:]) / 20)
                for s, bs in bars.items() if s in self.daily and s not in self.no_volume}, end

    async def quotes(self, symbols):
        self.calls.append("quotes")
        if self.fail_quotes:
            raise RuntimeError("quotes down (test)")
        return {s: self.qs[s] for s in symbols if s in self.qs}
