"""Tells open browsers that something changed in their company, the moment it is saved.

One thread listens to Postgres and wakes the browsers of that company. A message says that something changed and in which
case, nothing more: the browser asks the normal routes again, and those decide what the person may see."""

import asyncio
import json
import logging
import threading
from collections.abc import AsyncIterator

import psycopg

from .config import settings

log = logging.getLogger("desk.live")
STREAM_SECONDS, BEAT_SECONDS = 120, 15  # the browser then connects again, and its session is checked again
MAX_OPEN = 2000


class Hub:
    def __init__(self) -> None:
        self.lock, self.open, self.thread = threading.Lock(), {}, None

    def join(self, tenant: str) -> tuple[asyncio.Queue, asyncio.AbstractEventLoop] | None:
        me = (asyncio.Queue(maxsize=50), asyncio.get_running_loop())
        with self.lock:
            if sum(len(x) for x in self.open.values()) >= MAX_OPEN:
                return None  # the pages still refresh by themselves, only slower
            self.open.setdefault(tenant, []).append(me)
            if not self.thread:
                self.thread = threading.Thread(target=self.listen, daemon=True, name="live")
                self.thread.start()
        return me

    def leave(self, tenant: str, me: tuple) -> None:
        with self.lock:
            left = [x for x in self.open.get(tenant, []) if x is not me]
            if left:
                self.open[tenant] = left
            else:
                self.open.pop(tenant, None)

    def tell(self, tenant: str | None, case: str = "") -> None:
        """tenant None: everyone, after the connection to the database was lost and something may have been missed."""
        with self.lock:
            to = [x for t, members in self.open.items() if tenant in (None, t) for x in members]
        for queue, loop in to:
            try:
                loop.call_soon_threadsafe(put, queue, case)
            except RuntimeError:  # this browser's connection just ended
                continue

    def listen(self) -> None:
        wait = 1
        while True:
            try:
                with psycopg.connect(settings().database_url, autocommit=True, connect_timeout=10, keepalives_idle=30, keepalives_interval=10, keepalives_count=3) as conn:
                    conn.execute("LISTEN desk_changes")
                    self.tell(None)
                    wait = 1
                    for n in conn.notifies():
                        tenant, _, case = n.payload.partition(" ")
                        self.tell(tenant, case)
            except psycopg.Error as e:
                log.warning("live updates: the database connection ended (%s)", type(e).__name__)
            threading.Event().wait(wait)
            wait = min(wait * 2, 30)


def put(queue: asyncio.Queue, case: str) -> None:
    if not queue.full():  # a full queue already means: ask again
        queue.put_nowait(case)


HUB = Hub()


async def stream(tenant: str) -> AsyncIterator[str]:
    """Server-sent events for one browser."""
    me = HUB.join(tenant)
    if not me:
        yield "retry: 60000\n\n"
        return
    end = asyncio.get_running_loop().time() + STREAM_SECONDS
    try:
        yield "retry: 2000\n\n"
        while (left := end - asyncio.get_running_loop().time()) > 0:
            try:
                case = await asyncio.wait_for(me[0].get(), min(BEAT_SECONDS, left))
            except TimeoutError:
                yield ": still here\n\n"
                continue
            yield f"data: {json.dumps({'case': case or None})}\n\n"
    finally:
        HUB.leave(tenant, me)
