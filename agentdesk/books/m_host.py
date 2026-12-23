"""Runs book M (TLT held for each month's last five sessions) next to the other hosts, through HostGroup.
Design: docs/superpowers/specs/2026-12-23-book-m-design.md; evidence: research/round8.md, test M1.

Paper only: shares fill through F1's PaperEquityBroker (ask + 1 bp / bid - 1 bp, quote under 5 s old). In shadow/live
each order also goes to review_equity_order, never placed.
The dates are known a month ahead, so a side the engine missed (Mac asleep, engine off, quotes down until the close) is
booked from the official close the next time it runs, marked "booked from the close". A month's row in m_positions is
what makes it trade once: a month a halt, a pause, the risk cap or the pause line blocked at its order time is written
as skipped and never filled in later.
M holds for days: its position is restored at startup, left out of the engine's quote watchdog and NOT sold at shutdown.
The kill switch, an account-wide halt, M's own halt and the dashboard's Flatten button sell it. A failed quote or
price read never counts toward M's error halt.
"""
from __future__ import annotations

import asyncio
import copy
import logging
import math
from datetime import time, timedelta

from ..brokers.paper_equity import PaperEquityBroker
from ..clock import is_rth, session_date
from . import f_stocks_in_play as F
from . import month_end as M
from .account import AccountRisk
from .book import Book, todays_trades
from .m_journal import MJournal

log = logging.getLogger("agentdesk.book_m")
SYNC_RETRY_SEC = 300        # a price read for missed trades that failed, or whose bar isn't out yet, runs again this often
MAX_EXIT_TRIES = 3          # a forced sale without a usable quote closes at the last mark after this many tries
LIMIT_PCT = 0.001           # limit orders are sent this far through the quote
BOOKED = "booked from the close"


class MonthEnd:
    name = "MONTH-END TREASURIES"

    def __init__(self, cfg: dict):
        self.c = cfg


class MHost:
    def __init__(self, engine, cfg, data, account: AccountRisk | None = None, j: MJournal | None = None):
        from ..desks import holidays
        self.e, self.cfg, self.data = engine, cfg, data
        self.c = cfg["books"][M.KEY]
        self.sym = str(self.c["symbol"]).upper()
        self.slip = float(self.c["slip_bp"])
        self.book = Book(M.KEY, self.c, MonthEnd(self.c))
        self.account = account or AccountRisk((cfg.get("books") or {}).get("account"))
        self.other_risk = lambda: sum(p.entry * 100 * p.qty for p, _ in self.e.open)     # A (+ others via HostGroup)
        self.books_changed = lambda now: None      # HostGroup: refresh the dashboard's book strip
        self.broker = PaperEquityBroker(self, float(self.c["max_quote_age_s"]), self.slip)
        self.j = j or MJournal(engine.journal.db)
        self.holidays = holidays(cfg)
        self.max_errors = (cfg["risk"].get("watchdog") or {}).get("max_consecutive_errors", 3)
        self.day = None
        self.q: F.Q | None = None
        self._busy, self._tasks = False, set()
        self._outage: dict = {}             # what read is failing -> since when (one log line per outage)
        self._exit_tries = 0
        self._reset_day(None)

    def _reset_day(self, day) -> None:
        self.day = day
        self.synced = False                 # every missed trade and official close up to yesterday is in
        self._next_sync = self._next_order = self._next_poll = -1e18

    # ------------------------------------------------------------ state
    @property
    def enabled(self) -> bool:
        return True

    def positions(self) -> list:
        return list(self.book.open)

    def open_risk(self) -> float:
        return sum(p.risk for p in self.book.open)

    async def quote(self, sym: str) -> F.Q | None:
        """The paper broker's quote source: the last one _read_quote took."""
        return self.q

    def _window(self, month: str) -> M.Window | None:
        return M.window(month, self.holidays, int(self.c["window_days"]))

    def _ts(self, day) -> float:
        """That session's closing time."""
        return F.at_et(day, M.close_time(self.e.risk.early_close(F.at_et(day, time(12, 0)))))

    # ------------------------------------------------------------ lifecycle
    async def start(self) -> None:
        now = self.e.feed.now()
        self._reset_day(session_date(now))
        rows, bad = self.j.open_positions()
        for p in rows:
            p.last_quote_ts = now
            self.book.open.append(p)
            self._log(now, "warn", f"book M: restored {p.qty} {p.symbol} @ {p.entry:.2f}; sells {p.meta.get('sell')}")
        if bad:
            self.book.halt(f"unreadable m_positions rows: {', '.join(bad)}")
            self._log(now, "error", f"book M halted: {self.book.halt_reason}")
        today = str(self.day)
        self.account.on_closed(self.book.restore_day(todays_trades(self.e.journal, today, M.BOOK), today))
        self._day_starts(now)

    def _day_starts(self, now: float) -> None:
        for p in self.book.open:
            if p.start_day(self.day):
                self.j.save(p.meta["month"], "open", p, now)
        self._check_pause(now)
        if not self.book.open and self.day.weekday() < 5 and self.day not in self.holidays:
            self._skip(now, self._next_text())

    def _next_text(self) -> str:
        month = str(self.day)[:7]
        for m in M.months(month, f"{self.day.year + 1}-12")[:2]:
            w = self._window(m)
            if w is None:
                return f"no trade: calendar.holidays has no dates for {m[:4]}"
            if w.buy >= self.day and self.j.get(m) is None:
                return f"waiting: next buy {w.buy:%a %b} {w.buy.day} near the close"
        return "waiting for next month"

    async def on_bar(self, bar) -> None:
        return None

    async def on_second(self, now: float) -> None:
        if self._busy:
            return
        self._busy = True
        try:
            d = session_date(now)
            if d != self.day:
                self._reset_day(d)
                self.book.reset_day()
                self._day_starts(now)
            if d.weekday() < 5 and d not in self.holidays:
                await self._tick(now)
        finally:
            self._busy = False

    async def run(self, coro, inline: bool) -> None:
        if inline:
            await self._safe(coro, self.e.feed.now())
        else:
            t = asyncio.create_task(self._safe(coro, self.e.feed.now()))
            self._tasks.add(t)
            t.add_done_callback(self._tasks.discard)

    async def _safe(self, coro, now: float) -> None:
        b, kind = self.book, getattr(coro, "__qualname__", "")
        try:
            await coro
            b.succeeded(kind)
        except Exception as ex:
            b.failed(kind)
            log.exception("book M failed (%d in a row)", b.errors)
            self._log(now, "error", f"book M: {ex} ({b.errors} in a row)")
            if b.errors >= self.max_errors and not b.halted:
                b.halt(f"{b.errors} errors in a row: {ex}")
                self._log(now, "error", f"book M halted and selling: {b.halt_reason}")
                await self.flatten(f"book halted: {b.halt_reason}", now)

    async def _tick(self, now: float) -> None:
        if not self.synced and now >= self._next_sync:
            await self._sync(now)
        if not is_rth(now):
            return
        half = self.e.risk.early_close(now)
        ordering = M.order_time(self.c, half) <= F.et_time(now) < M.close_time(half)
        if self.book.open:
            p = self.book.open[0]
            why = self._forced()
            if why is None and ordering and p.meta["sell"] == str(self.day):
                why = "month end"
            if why and now >= self._next_order:
                self._next_order = now + float(self.c["retry_sec"])
                await self._sell(p, why, now, forced=why != "month end")
            elif not why and now >= self._next_poll:
                self._next_poll = now + float(self.c["poll_sec"])
                await self._mark(p, now)
            return
        if ordering and now >= self._next_order:
            w = self._window(str(self.day)[:7])
            if w is not None and w.buy == self.day and self.j.get(w.month) is None:
                self._next_order = now + float(self.c["retry_sec"])
                await self._buy(w, now)

    # ------------------------------------------------------------ prices
    async def _read_quote(self, now: float) -> bool:
        """A fresh TLT quote. A failed read is logged once per outage and never counted: the order is retried until the
        close, and booked from it the next session if nothing worked."""
        try:
            q = (await self.data.quotes([self.sym])).get(self.sym)
        except Exception as ex:
            return self._read_failed(now, "quotes", ex)
        if q is None or now - q.ts > float(self.c["max_quote_age_s"]):
            return self._read_failed(now, "quotes", "no fresh quote")
        self._read_ok(now, "quotes")
        self.q = q
        return True

    async def _mark(self, p: M.SharePosition, now: float) -> None:
        if not await self._read_quote(now):
            return
        p.mark, p.last_quote_ts = round((self.q.bid + self.q.ask) / 2, 4), now
        p.peak = max(p.peak, p.mark)
        self.j.save(p.meta["month"], "open", p, now)
        d = p.to_dict()
        self.e.bus.emit("book_position", now, event="update",
                        pos={k: d[k] for k in ("id", "book", "qty", "mark", "peak", "unrealized", "total_pnl", "pnl_pct", "status")})

    def _read_failed(self, now: float, what: str, ex) -> bool:
        if what not in self._outage:
            self._outage[what] = now
            self._log(now, "warn", f"book M: {what} unavailable ({str(ex)[:120]}); retrying")
        return False

    def _read_ok(self, now: float, what: str) -> None:
        if self._outage.pop(what, None) is not None:
            self._log(now, "info", f"book M: {what} back")

    # ------------------------------------------------------------ orders
    def _gate(self) -> str | None:
        """Why no new trade may open now, or None. Needs no quote: the stake is the most a trade can cost."""
        st, cost = self.e.risk.st, float(self.c["stake"])
        if self.e.risk.account_halted():
            return f"halted: {st.halt_reason}"
        if st.paused:
            return "paused"
        if self.book.halted:
            return f"book halted: {self.book.halt_reason}"
        if self.book.blocked:
            return self.book.blocked
        others = self.other_risk()
        ok, why = self.account.can_open(float(self.c["cap_risk"]), others, st.day_pnl)
        if not ok:
            return why
        eq = self.account.equity(st.day_pnl)
        return f"buying power ${eq - others:.0f} below the ${cost:.0f} cost" if eq - others < cost else None

    async def _buy(self, w: M.Window, now: float) -> None:
        if getattr(self.e, "rh_signed_out", None):      # halts the account, but it is an outage: booked after sign-in
            self._read_failed(now, "quotes", self.e.rh_signed_out)
            return
        why = self._gate()                              # before the quote: a block counts while quotes are down too
        if why:
            return self._skip_month(w.month, why, now)
        if not await self._read_quote(now):
            return
        qty = M.shares_for(float(self.c["stake"]), M.booked_px(self.q.ask, "buy", self.slip))
        if not qty:
            return self._skip_month(w.month, f"${self.c['stake']} buys no whole share at {self.q.ask:.2f}", now)
        limit = math.ceil(self.q.ask * (1 + LIMIT_PCT) * 100) / 100
        res = await self.broker.buy(self.sym, qty, limit, self.q.ask, now)
        self._order_event(now, "buy", qty, limit, res, "month end")
        if res.filled_qty <= 0:
            return
        p = self._position(w, res.filled_qty, res.avg_price, now)
        p.fills.append(self._fill(now, "buy", res.filled_qty, res.avg_price, "month end", self.q))
        self._open(p, now, live=True)

    def _position(self, w: M.Window, qty: int, px: float, ts: float) -> M.SharePosition:
        return M.SharePosition(self.sym, qty, px, ts, risk=float(self.c["cap_risk"]),
                               meta={"month": w.month, "buy": str(w.buy), "sell": str(w.sell)},
                               strike_reason=f"holds the last {self.c['window_days']} sessions of {w.month}; sells "
                                             f"{w.sell} near the close",
                               entry_reasons=[f"{qty} sh, ${qty * px:.0f} of the ${self.c['stake']} stake, no stop"])

    def _open(self, p: M.SharePosition, now: float, live: bool = False) -> None:
        self.j.save(p.meta["month"], "open", p, now)            # first: a failed write must not leave an unsaved position
        self.book.open.append(p)
        self.book.trades += live                                # a buy booked for an earlier day isn't today's trade
        self.e.bus.emit("book_position", now, pos=p.to_dict(), event="open", size_note=p.entry_reasons[0])
        self.books_changed(now)

    async def _sell(self, p: M.SharePosition, why: str, now: float, forced: bool) -> None:
        if p.exiting or p.status != "open":
            return
        p.exiting = True
        try:
            if await self._read_quote(now):
                limit = math.floor(self.q.bid * (1 - LIMIT_PCT) * 100) / 100
                res = await self.broker.sell(self.sym, p.qty, limit, now)
                self._order_event(now, "sell", p.qty, limit, res, why)
                if res.filled_qty > 0:
                    return self._close(p, res.avg_price, why, now, now, self.q)
            if forced:
                self._exit_tries += 1
                if self._exit_tries >= MAX_EXIT_TRIES:
                    self._close(p, p.mark, f"{why} (quotes unavailable: closed at last mark {p.mark:.2f})", now, now)
        finally:
            p.exiting = False

    def _close(self, p: M.SharePosition, px: float, why: str, closed_ts: float, now: float, q=None, **meta) -> None:
        """Close the whole position. Works on a copy: if the trade can't be written, the position stays open and the
        sale is tried again. A sale booked for an earlier day leaves today's P&L alone."""
        done = copy.deepcopy(p)
        done.realized, done.mark, done.qty = round((px - p.entry) * p.qty, 4), px, 0
        done.peak = max(p.peak, px)
        done.status, done.closed_ts, done.exit_reason = "closed", closed_ts, why
        done.fills.append(self._fill(closed_ts, "sell", p.qty, px, why, q))
        done.meta.update(meta)
        done.exiting = False
        day, net = session_date(closed_ts), done.realized - done.fees
        try:            # one transaction (record_trade commits both), so a retry can't write the trade twice
            self.j.save(done.meta["month"], "closed", done, now, commit=False)
            self.e.journal.record_trade(str(day), self.e.mode, done, book=M.BOOK)
        except Exception:
            self.j.db.rollback()
            raise
        self._exit_tries = 0
        if day == self.day:
            self.book.on_close(done, net)
            self.account.on_closed(net)
        else:
            self.book.open = [x for x in self.book.open if x.id != p.id]
        self.e.bus.emit("book_closed", now, pos=done.to_dict(), net=round(net, 2))
        self._check_pause(now)
        self.books_changed(now)

    def _skip_month(self, month: str, why: str, now: float) -> None:
        self.j.save(month, "skipped", None, now, why)
        self._skip(now, f"{month}: {why}")
        self._log(now, "warn", f"book M: no {month} trade: {why}")

    def _check_pause(self, now: float) -> None:
        lim, since = abs(float(self.c["pause_loss"])), str(self.c["loss_from"])
        total = self.j.total(since)
        if total <= -lim and not self.book.blocked:
            self.book.blocked = (f"paused: down ${-total:.0f} in total since {since} (limit ${lim:.0f}). To resume, set "
                                 f"books.{M.KEY}.loss_from to the month to count from")
            self._log(now, "warn", f"book M {self.book.blocked}")

    # ------------------------------------------------------------ missed trades and official closes
    @staticmethod
    def _needs(row: dict | None, w: M.Window, today) -> list:
        """The official closes this month still lacks, among sessions that have ended."""
        if row is None:
            want = [w.buy, w.sell] if w.buy < today else []
        elif row["pos"] is None:            # skipped, or unreadable
            want = []
        else:
            m, live_end = row["pos"].meta, row["status"] == "open" or (row["pos"].exit_reason or "").startswith("month end")
            want = [d for d, k in ((w.buy, "close_buy"), (w.sell, "close_sell")) if k not in m and (d == w.buy or live_end)]
        return [d for d in want if d < today]

    async def _sync(self, now: float) -> None:
        """Books every trade the engine missed and saves the official close beside each fill. Runs until everything up
        to yesterday is in, then once a session."""
        self._next_sync = now + SYNC_RETRY_SEC
        todo, uncovered = [], None
        for month in M.months(str(self.c["first_month"]), str(self.day)[:7]):
            w = self._window(month)
            if w is None:
                uncovered = uncovered or month
                continue
            need = self._needs(self.j.get(month), w, self.day)
            if need:
                todo.append((w, need))
        if uncovered:
            self._log(now, "warn", f"book M: calendar.holidays has no dates for {uncovered[:4]}; no trades until it does")
        if todo:
            try:
                px = await self.data.closes(self.sym, min(d for _, need in todo for d in need), self.day - timedelta(days=1))
            except Exception as ex:
                self._read_failed(now, "official closes", ex)
                return
            missing = [d for w, need in todo for d in need if d not in px]
            for w, need in todo:
                if all(d in px for d in need):
                    self._settle(w, px, now)
            if missing:
                self._read_failed(now, "official closes", f"no daily bar yet for {missing[0]}")
                return
            self._read_ok(now, "official closes")
        self.synced = True

    def _settle(self, w: M.Window, px: dict, now: float) -> None:
        row = self.j.get(w.month)
        ended = w.sell < self.day
        if row is None:
            if self.book.blocked:           # the pause line
                return self._skip_month(w.month, self.book.blocked, now)
            c = px[w.buy]
            entry = M.booked_px(c, "buy", self.slip)
            qty = M.shares_for(float(self.c["stake"]), entry)
            why = f"${self.c['stake']} buys no whole share at {c:.2f}" if not qty else None if ended else self._gate()
            if why:
                return self._skip_month(w.month, why, now)
            p = self._position(w, qty, entry, self._ts(w.buy))
            p.meta.update(buy_booked=True, close_buy=c)
            p.fills.append(self._fill(p.opened_ts, "buy", qty, entry, BOOKED))
            p.mark = px[max(d for d in px if d <= w.sell)]
            p.peak, p.last_quote_ts = max(entry, p.mark), now
            p.start_day(self.day)
            self._open(p, now)
            self._log(now, "warn", f"book M: missed the {w.buy} buy; {qty} {self.sym} @ {entry:.2f} {BOOKED}")
        else:
            p = next((x for x in self.book.open if x.id == row["pos"].id), row["pos"])
            for d, k in ((w.buy, "close_buy"), (w.sell, "close_sell")):
                if d in px and d < self.day and (k == "close_buy" or row["status"] == "closed"):
                    p.meta.setdefault(k, px[d])
            self.j.save(w.month, row["status"], p, now)
        if p.status == "open" and ended:
            c = px[w.sell]
            self._close(p, M.booked_px(c, "sell", self.slip), f"month end, {BOOKED}", self._ts(w.sell), now,
                        sell_booked=True, close_sell=c)
            self._log(now, "warn", f"book M: missed the {w.sell} sale; {BOOKED} at {c:.2f}")

    # ------------------------------------------------------------ engine controls
    def _forced(self) -> str | None:
        if self.account.halted and self.account.flatten:
            return self.account.halt_reason
        if self.e.risk.account_flatten():
            return self.e.risk.st.halt_reason or "kill switch"
        if self.book.halted:
            return f"book halted: {self.book.halt_reason}"
        return None

    def halt_all(self, reason: str, flatten: bool = False) -> None:
        self.account.halt(reason, flatten)

    async def kill(self, now: float) -> None:
        self.account.halt("KILL switch", flatten=True)
        await self.flatten("KILL switch", now)

    async def flatten(self, reason: str, now: float) -> None:
        if reason == "shutdown":
            if self.book.open:
                self._log(now, "info", "book M keeps its paper shares overnight (saved in m_positions)")
            return
        for p in list(self.book.open):
            try:
                self._exit_tries = MAX_EXIT_TRIES - 1       # one try: no fresh quote sells at the last mark
                await self._sell(p, reason, now, forced=True)
            except Exception as ex:
                log.exception("flatten %s failed", p.symbol)
                self._log(now, "error", f"book M: flatten failed: {ex}")

    # ------------------------------------------------------------ events
    @staticmethod
    def _fill(ts, side, qty, px, why, q=None) -> dict:
        return {"ts": ts, "side": side, "qty": qty, "px": px, "bid": q.bid if q else None, "ask": q.ask if q else None,
                "why": why}

    def _order_event(self, now, side, qty, limit, res, why) -> None:
        self.e.bus.emit("book_order", now, book=M.BOOK, action=side, symbol=self.sym, qty=qty, status=res.status,
                        filled=res.filled_qty, price=res.avg_price, limit=limit, why=why, review=res.review)

    def _skip(self, now: float, why: str) -> None:
        b = self.book
        if b.skips and b.skips[-1]["why"] == why:
            return
        b.skips.append({"ts": now, "book": M.BOOK, "why": why})
        self.e.bus.emit("book_skip", now, book=M.BOOK, why=why)

    def _log(self, now: float, level: str, msg: str) -> None:
        self.e.bus.emit("log", now, level=level, msg=msg)


def build_m(engine, cfg, rh=None, mode: str = "paper", provider: str = "sim", fhost=None, data=None):
    """MHost for `books.M_month_end`, or None when it is off. Paper only (enforced); idle in the simulator, whose day
    has no Treasury ETF."""
    bc = (cfg.get("books") or {}).get(M.KEY)
    if not isinstance(bc, dict) or not bc.get("enabled"):
        return None
    if bc.get("paper_only") is not True:
        raise SystemExit(f"books.{M.KEY}: only a paper path exists for book M; set paper_only: true")
    if data is None:
        if provider == "sim":
            return None
        if rh is None:
            log.warning("book M needs Robinhood equity data (quotes_source robinhood/auto); M is off this run")
            return None
        data = getattr(fhost, "data", None)
        if data is None:
            from ..feeds.f_data import RobinhoodEquityData
            data = RobinhoodEquityData(rh, cfg["books"].get("F1_stocks_in_play") or {})
    host = MHost(engine, cfg, data)
    if mode in ("shadow", "live") and rh is not None:
        from ..brokers.robinhood_equity import RobinhoodEquityBroker
        host.broker = RobinhoodEquityBroker(rh, host.broker, live=False, cfg=cfg)
    return host
