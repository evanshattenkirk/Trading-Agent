"""Robinhood MCP calls time out instead of hanging the engine, and a dropped session reconnects
(Evan, 2026-10-01, sweep item 8)."""
import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import anyio
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agentdesk.brokers.robinhood import RobinhoodMCP
from agentdesk.config import load_config

CFG = load_config()


class Transport:
    async def __aenter__(self):
        return ("r", "w", None)

    async def __aexit__(self, *a):
        return False


class Session:
    """behaviour: 'ok', 'hang' or 'dead' (the connection is gone: every call raises)."""
    made: list["Session"] = []

    def __init__(self, behaviour):
        self.behaviour, self.calls = behaviour, 0
        Session.made.append(self)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def initialize(self):
        pass

    async def list_tools(self):
        return SimpleNamespace(tools=[SimpleNamespace(name="get_accounts", inputSchema={}),
                                      SimpleNamespace(name="get_option_quotes", inputSchema={}),
                                      SimpleNamespace(name="get_equity_price_book", inputSchema={}),
                                      SimpleNamespace(name="cancel_option_order", inputSchema={})])

    async def call_tool(self, tool, args):
        self.calls += 1
        if self.behaviour == "hang" or (self.behaviour == "hang_reads" and tool != "cancel_option_order"):
            await asyncio.Event().wait()
        if self.behaviour == "dead":
            raise anyio.ClosedResourceError()
        return SimpleNamespace(isError=False, structuredContent={"data": {"ok": len(Session.made)}}, content=[])


def connected(*behaviours):
    """An RobinhoodMCP whose successive connections get sessions with these behaviours."""
    Session.made = []
    rh = RobinhoodMCP({**CFG, "robinhood": {**CFG["robinhood"], "call_budget": None}})
    rh.RECONNECT_GAP_S = 0
    seq = list(behaviours)
    rh._connect = (lambda: Transport(), lambda r, w: Session(seq.pop(0) if len(seq) > 1 else seq[0]))
    return rh


def test_a_hanging_call_times_out_and_frees_the_session():
    rh = connected("hang")
    rh.call_timeout = 0.05

    async def go():
        await rh._open()
        with pytest.raises(TimeoutError):
            await rh.call("get_option_quotes", {})
        assert not rh._lock.locked()
        await rh.close()
    asyncio.run(go())


def test_a_dead_session_reconnects_and_the_read_is_retried():
    rh = connected("dead", "ok")

    async def go():
        await rh._open()
        got = await rh.call("get_option_quotes", {})
        await rh.close()
        return got
    assert asyncio.run(go()) == {"ok": 2}
    assert [s.behaviour for s in Session.made] == ["dead", "ok"]


def test_a_session_that_ended_reconnects_on_the_next_call():
    rh = connected("ok")

    async def go():
        await rh._open()
        rh._closing.set()                     # the connection drops: the owner task ends
        await asyncio.wait({rh._owner}, timeout=1)
        got = await rh.call("get_accounts", {})
        await rh.close()
        return got
    assert asyncio.run(go()) == {"ok": 2}


def test_repeated_timeouts_reconnect():
    rh = connected("hang", "hang", "ok")
    rh.call_timeout = 0.05

    async def go():
        await rh._open()
        for _ in range(2):
            with pytest.raises(TimeoutError):
                await rh.call("get_option_quotes", {})
        got = await rh.call("get_option_quotes", {})
        await rh.close()
        return got
    assert asyncio.run(go())["ok"] >= 2


def test_a_closed_client_does_not_reconnect():
    rh = connected("ok")

    async def go():
        await rh._open()
        await rh.close()
        with pytest.raises(Exception):
            await rh.call("get_accounts", {})
    asyncio.run(go())
    assert len(Session.made) == 1


# ------------------------------------------------------------ review 2026-12-22, findings 2 and 6
def test_a_call_in_flight_when_the_connection_ends_is_retried_at_once():
    """The dead session never answers the call: it used to wait out call_timeout_sec (20 s) while the 10 s stale-quote
    watchdog halted book A."""
    rh = connected("hang", "ok")
    rh.call_timeout = rh.quote_timeout = 30

    async def go():
        await rh._open()
        t = asyncio.create_task(rh.call("get_option_quotes", {}))
        await asyncio.sleep(0.05)
        rh._closing.set()                     # the connection drops under the call
        got = await asyncio.wait_for(t, 3)
        await rh.close()
        return got
    assert asyncio.run(go()) == {"ok": 2}


def test_an_order_in_flight_when_the_connection_ends_fails_and_is_never_resent():
    rh = connected("hang", "ok")
    rh.call_timeout = 30

    async def go():
        await rh._open()
        t = asyncio.create_task(rh.call("cancel_option_order", {}))
        await asyncio.sleep(0.05)
        rh._closing.set()
        with pytest.raises(ConnectionError):
            await asyncio.wait_for(t, 3)
        await rh.close()
    asyncio.run(go())
    assert sum(s.calls for s in Session.made) == 1


def test_quotes_give_up_well_before_the_stale_quote_watchdog():
    from agentdesk.engine import WATCHDOG
    rh = RobinhoodMCP(CFG)
    assert 3 * rh.quote_timeout + 0.5 <= max(WATCHDOG["quote_stale_sec"], 13)      # a hung L2 poll, a quote and its retry
    assert 2 * rh.quote_timeout + 0.5 < WATCHDOG["quote_stale_sec"]
    assert rh.timeout_for("get_option_quotes") == rh.timeout_for("get_equity_quotes") == rh.quote_timeout
    assert rh.timeout_for("get_equity_historicals") == rh.call_timeout


def test_a_hung_level_2_poll_is_not_retried():
    rh = connected("hang")
    rh.quote_timeout = 0.05

    async def go():
        await rh._open()
        with pytest.raises(TimeoutError):
            await rh.call("get_equity_price_book", {})
        await rh.close()
    asyncio.run(go())
    assert Session.made[0].calls == 1


def test_an_order_does_not_wait_behind_a_hanging_read():
    rh = connected("hang_reads")
    rh.call_timeout = rh.quote_timeout = 30

    async def go():
        await rh._open()
        t = asyncio.create_task(rh.call("get_option_quotes", {}))
        await asyncio.sleep(0.05)
        got = await asyncio.wait_for(rh.call("cancel_option_order", {}), 1)
        t.cancel()
        await asyncio.wait({t})
        await rh.close()
        return got
    assert asyncio.run(go()) == {"ok": 1}


def test_an_order_does_not_wait_behind_a_read_the_budget_holds():
    from agentdesk.brokers.robinhood import CallBudget
    import time
    rh = connected("ok")
    rh.budget = CallBudget(per_min=1, per_s=0)
    rh.budget.recent = [time.monotonic()]

    async def go():
        await rh._open()
        t = asyncio.create_task(rh.call("get_option_quotes", {}))
        await asyncio.sleep(0.05)
        got = await asyncio.wait_for(rh.call("cancel_option_order", {}), 1)
        t.cancel()
        await asyncio.wait({t})
        await rh.close()
        return got
    assert asyncio.run(go()) == {"ok": 1}


def test_a_reconnect_never_closes_the_session_under_an_order():
    rh = connected("hang", "ok")
    rh.call_timeout, rh.quote_timeout = 1.0, 0.05

    async def go():
        await rh._open()
        order = asyncio.create_task(rh.call("cancel_option_order", {}))
        await asyncio.sleep(0.02)
        for _ in range(3):                    # enough timeouts to call the session dead
            with pytest.raises((TimeoutError, ConnectionError)):
                await rh.call("get_equity_price_book", {})
        assert not order.done() and len(Session.made) == 1
        with pytest.raises(TimeoutError):
            await order
        assert await rh.call("get_accounts", {}) == {"ok": 2}
        await rh.close()
    asyncio.run(go())


def test_an_order_reconnects_a_session_that_looks_dead():
    rh = connected("ok")

    async def go():
        await rh._open()
        rh._dead = True
        got = await rh.call("cancel_option_order", {})
        await rh.close()
        return got
    assert asyncio.run(go()) == {"ok": 2}
