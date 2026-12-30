"""Live updates: a saved change reaches every open browser of that company, and only of that company."""

import asyncio
import time

import pytest
from conftest import Desk
from fastapi.testclient import TestClient

from desk import live
from desk.api.app import app


def after(tenant, act, seconds=5.0, other=None):
    """The messages that a browser of this tenant gets when act runs."""
    async def go():
        s, o, got = live.stream(str(tenant)), live.stream(str(other)) if other else None, []
        await anext(s)
        if o:
            await anext(o)
        await asyncio.sleep(1)  # the listener says hello to everybody once it is connected
        await asyncio.to_thread(act)
        for stream in (s, o):
            mine: list[str] = []
            end = time.monotonic() + (seconds if stream is s else 1.5)
            while stream and time.monotonic() < end:
                try:
                    mine.append(await asyncio.wait_for(anext(stream), 1.5))
                except (TimeoutError, StopAsyncIteration):
                    break
            got.append([m for m in mine if '"case": null' not in m])
        return got
    return asyncio.run(go())


def test_a_change_reaches_the_company_and_nobody_else():
    a, b = Desk(), Desk()
    mine, theirs = after(a.id, lambda: a.case(aware=False), other=b.id)
    assert mine and all(set(m) and m.startswith('data: {"case": "') for m in mine) and theirs == []


def test_a_change_that_is_taken_back_says_nothing(desk):
    def fails():
        with pytest.raises(ZeroDivisionError):
            desk.as_("analyst", lambda c: (c.log("x.y", "case", 1, case_id=None), 1 / 0))

    async def go():
        s = live.stream(str(desk.id))
        await anext(s)
        await asyncio.sleep(1)
        me = live.HUB.open[str(desk.id)][0][0]
        while not me.empty():
            me.get_nowait()
        await asyncio.to_thread(fails)
        await asyncio.sleep(1)
        assert me.empty()
        await s.aclose()
        assert str(desk.id) not in live.HUB.open  # and a closed browser is forgotten
    asyncio.run(go())


def test_signed_out_gets_no_stream():
    assert TestClient(app).get("/api/live").status_code == 401
