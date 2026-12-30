"""Background work on a Postgres queue (Procrastinate). Messages carry the tenant and ids, never case content."""

import logging
import threading
from uuid import UUID

import procrastinate

from . import cases, clocks, jobs, ledger, oversight
from .config import settings
from .db import tenant_ids, tenant_tx

log = logging.getLogger("desk.worker")
app = procrastinate.App(connector=procrastinate.PsycopgConnector(conninfo=settings().database_url, min_size=1, max_size=4))
_sender: procrastinate.App | None = None
_lock = threading.Lock()


def sender() -> procrastinate.App:
    """A second app that only sends. It knows no tasks, because a registered task would use the worker's own connection."""
    global _sender
    with _lock:
        if _sender is None:
            new = procrastinate.App(connector=procrastinate.SyncPsycopgConnector(conninfo=settings().database_url, min_size=1, max_size=2))
            new.open()
            _sender = new
    return _sender


@app.task(name="ai_job", queue="ai")
def ai_job(tenant: str, job: str) -> None:
    jobs.run(UUID(tenant), UUID(job))


def defer_job(tenant_id: UUID, job_id: UUID) -> None:
    sender().configure_task("ai_job", allow_unknown=True, queue="ai").defer(tenant=str(tenant_id), job=str(job_id))


def each_tenant(fn) -> None:
    for tid in tenant_ids():
        try:
            with tenant_tx(tid) as ctx:
                fn(ctx)
        except Exception:  # one tenant's trouble never stops another tenant's clocks
            log.exception("periodic step failed for one tenant")


def sweep_all() -> None:
    each_tenant(clocks.sweep)
    each_tenant(jobs.recover)
    each_tenant(oversight.health)


def checkpoint_all() -> None:
    each_tenant(lambda ctx: oversight.health(ctx, check_ledger=True))
    each_tenant(lambda ctx: ledger.write_checkpoint(ctx.conn, ctx.tenant_id))


@app.periodic(cron="* * * * *")
@app.task(name="sweep", queue="clocks", queueing_lock="sweep", pass_context=False)
def sweep(timestamp: int) -> None:
    sweep_all()


@app.periodic(cron="0 2 * * *")
@app.task(name="checkpoint", queue="clocks", queueing_lock="checkpoint")
def checkpoint(timestamp: int) -> None:
    checkpoint_all()


@app.periodic(cron="*/5 * * * *")
@app.task(name="erp", queue="feeds", queueing_lock="erp")
def read_erps(timestamp: int = 0) -> None:
    from .integrations import erp

    for tid in tenant_ids():
        try:
            erp.sync_tenant(tid)
        except Exception:
            log.exception("reading the ERP failed for one tenant")


@app.periodic(cron="15 */6 * * *")
@app.task(name="feeds", queue="feeds", queueing_lock="feeds")
def refresh_feeds(timestamp: int = 0) -> None:
    from .integrations import feeds

    feeds.refresh()
    each_tenant(cases.scan_feeds)
