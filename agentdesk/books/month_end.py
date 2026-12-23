"""Book M: long TLT for each month's last five sessions (docs/superpowers/specs/2026-12-23-book-m-design.md).

Pure functions and the position. The rule is research/round8.md's M1: buy the close of the session five before the
month's last one, sell the close of the last one. Rule times are US/Eastern.
"""
from __future__ import annotations

import calendar
import uuid
from dataclasses import dataclass, field
from datetime import date, time

from ..clock import session_date
from ..config import hhmm

KEY, BOOK = "M_month_end", "M"


@dataclass(frozen=True)
class Window:
    month: str      # "2026-12"
    buy: date
    sell: date


def sessions(month: str, holidays: set) -> list[date]:
    y, m = (int(x) for x in month.split("-"))
    ds = (date(y, m, i) for i in range(1, calendar.monthrange(y, m)[1] + 1))
    return [d for d in ds if d.weekday() < 5 and d not in holidays]


def window(month: str, holidays: set, days: int = 5) -> Window | None:
    """The month's trade dates, or None when calendar.holidays doesn't cover the year (the dates would be a guess)."""
    if not any(h.year == int(month[:4]) for h in holidays):
        return None
    ds = sessions(month, holidays)
    return Window(month, ds[-days - 1], ds[-1])


def months(first: str, last: str) -> list[str]:
    y, m = (int(x) for x in first.split("-"))
    out = []
    while f"{y}-{m:02d}" <= last:
        out.append(f"{y}-{m:02d}")
        y, m = (y, m + 1) if m < 12 else (y + 1, 1)
    return out


def order_time(cfg: dict, half_day: bool) -> time:
    return hhmm(cfg["half_day_et"] if half_day else cfg["order_et"])


def close_time(half_day: bool) -> time:
    return time(13, 0) if half_day else time(16, 0)


def shares_for(stake: float, price: float) -> int:
    return int(stake // price) if price > 0 else 0


def booked_px(close: float, side: str, slip_bp: float) -> float:
    """A trade the engine missed: the official close plus (buy) or less (sell) the paper cost."""
    return round(close * (1 + (1 if side == "buy" else -1) * slip_bp / 1e4), 4)


@dataclass
class SharePosition:
    symbol: str
    qty_initial: int
    entry: float
    opened_ts: float
    risk: float = 0.0               # what it counts toward the open-risk cap
    meta: dict = field(default_factory=dict)
    id: str = ""
    qty: int = 0
    mark: float = 0.0
    peak: float = 0.0
    realized: float = 0.0
    fees: float = 0.0               # Robinhood charges no commission on shares
    fills: list = field(default_factory=list)
    status: str = "open"
    closed_ts: float | None = None
    exit_reason: str | None = None
    strike_reason: str = ""
    entry_reasons: list = field(default_factory=list)
    l2: dict | None = None
    last_quote_ts: float = 0.0
    book: str = BOOK
    setup: str = "MONTH-END"
    exiting: bool = False
    watchdog_exempt: bool = True    # MHost quotes it every poll_sec itself
    overnight: bool = True

    def __post_init__(self):
        self.id = self.id or f"{BOOK}-{uuid.uuid4().hex[:8]}"
        self.qty = self.qty if self.qty or self.status == "closed" else self.qty_initial
        self.mark = self.mark or self.entry
        self.peak = self.peak or self.entry
        self.last_quote_ts = self.last_quote_ts or self.opened_ts

    @property
    def risk_basis(self) -> float:
        return round(self.entry * self.qty_initial, 2)

    @property
    def unrealized(self) -> float:
        return (self.mark - self.entry) * self.qty

    @property
    def total_pnl(self) -> float:
        return self.realized + self.unrealized - self.fees

    @property
    def pnl_pct(self) -> float:
        return self.total_pnl / self.risk_basis if self.risk_basis else 0.0

    @property
    def carried(self) -> float:
        """P&L up to the last close before today (0 when opened today), as ComboPosition.carried."""
        return float((self.meta.get("day_base") or [None, 0.0])[1])

    def start_day(self, day) -> bool:
        if (self.meta.get("day_base") or [None])[0] == str(day) or str(session_date(self.opened_ts)) == str(day):
            return False
        self.meta["day_base"] = [str(day), round(self.total_pnl, 2)]
        return True

    @property
    def label(self) -> str:
        return f"{self.symbol} shares"

    def to_dict(self) -> dict:
        return {
            "id": self.id, "book": self.book, "symbol": self.symbol, "contract": self.label, "occ": self.symbol,
            "setup": self.setup, "qty": self.qty, "qty_initial": self.qty_initial, "entry": round(self.entry, 4),
            "mark": round(self.mark, 4), "peak": round(self.peak, 4), "credit": False, "risk": self.risk,
            "max_loss": self.risk_basis, "pnl_pct": round(self.pnl_pct * 100, 2), "realized": round(self.realized, 2),
            "unrealized": round(self.unrealized, 2), "total_pnl": round(self.total_pnl, 2),
            "carried": self.carried, "fees": round(self.fees, 2), "opened_ts": self.opened_ts,
            "closed_ts": self.closed_ts, "status": self.status, "exit_reason": self.exit_reason,
            "strike_reason": self.strike_reason, "entry_reasons": self.entry_reasons, "fills": self.fills,
            "l2": self.l2, "meta": {k: v for k, v in self.meta.items() if isinstance(v, (int, float, str))},
        }
