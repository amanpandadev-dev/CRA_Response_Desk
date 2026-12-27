"""The other tests run jobs in place. These go through the real queue and a real worker."""

import asyncio
from datetime import timedelta

import pytest

from desk import cases, clock, jobs, worker
from desk.config import settings
from desk.db import tenant_tx


@pytest.fixture
def queued():
    settings().jobs_inline = False
    yield
    settings().jobs_inline = True
    if worker._sender:
        worker._sender.close()
        worker._sender = None


def drain(queue):
    async def go():
        async with worker.app.open_async():
            await worker.app.run_worker_async(queues=[queue], wait=False, install_signal_handlers=False, listen_notify=False)

    asyncio.run(go())


def test_a_job_goes_out_at_once_and_a_worker_does_it(desk, queued):
    cid = desk.as_("analyst", lambda c: cases.open_case(c, "Log4Shell on RX-100", "CVE-2021-44228"))["id"]
    with tenant_tx(desk.id) as ctx:
        assert ctx.one("SELECT status FROM ai_jobs")["status"] == "queued"
        sent = ctx.all("SELECT args FROM procrastinate_jobs WHERE task_name='ai_job' AND status='todo'")
    assert len(sent) == 1 and set(sent[0]["args"]) == {"tenant", "job"}  # ids only, never case content
    drain("ai")
    assert ("CAM-5", "ai") in {(m["code"], m["method"]) for m in desk.bundle(cid)["matches"]}


def test_a_lost_message_is_sent_again(desk, queued, monkeypatch):
    monkeypatch.setattr(worker, "defer_job", lambda *_: (_ for _ in ()).throw(RuntimeError("queue down")))
    desk.as_("analyst", lambda c: cases.open_case(c, "Log4Shell on RX-100", "CVE-2021-44228"))
    monkeypatch.undo()
    with clock.at(clock.now() + timedelta(minutes=2)), tenant_tx(desk.id) as ctx:
        assert jobs.recover(ctx) == 1
    drain("ai")
    assert desk.rows("SELECT status FROM ai_jobs")[0]["status"] == "done"
