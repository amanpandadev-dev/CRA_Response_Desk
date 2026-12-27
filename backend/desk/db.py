"""Connections and the request context. The tenant is set inside each transaction, so a pooled connection
cannot carry it over to the next request."""

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb, set_json_dumps
from psycopg_pool import ConnectionPool

from . import ledger
from .config import settings
from .errors import NotFound

log = logging.getLogger("desk")
set_json_dumps(ledger.canonical)
_pool: ConnectionPool | None = None


def pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        _pool = ConnectionPool(settings().database_url, min_size=1, max_size=settings().pool_size, open=True,
                               kwargs={"row_factory": dict_row}, check=ConnectionPool.check_connection, timeout=10)
    return _pool


def close_pool() -> None:
    global _pool
    if _pool:
        _pool.close()
        _pool = None


@dataclass
class Ctx:
    """Who is acting, for which tenant, inside which transaction."""

    conn: Any
    tenant_id: UUID
    actor: str = "Rules engine"
    actor_id: UUID | None = None
    role: str = "system"
    duties: tuple[str, ...] = ()
    after_commit: list[Callable[[], None]] = field(default_factory=list)

    def one(self, sql: str, *args: Any) -> dict | None:
        return self.conn.execute(sql, args).fetchone()

    def get(self, what: str, sql: str, *args: Any) -> dict:
        row = self.one(sql, *args)
        if not row:
            raise NotFound(what)
        return row

    def all(self, sql: str, *args: Any) -> list[dict]:
        return self.conn.execute(sql, args).fetchall()

    def run(self, sql: str, *args: Any) -> int:
        return self.conn.execute(sql, args).rowcount

    def log(self, action: str, object_type: str, object_id: Any, case_id: UUID | None = None, **payload: Any) -> dict:
        return ledger.append(self.conn, self.tenant_id, actor=self.actor, actor_id=self.actor_id, role=self.role,
                             action=action, object_type=object_type, object_id=object_id, case_id=case_id, payload=payload)


def j(value: Any) -> Jsonb:
    return Jsonb(value)


@contextmanager
def tenant_tx(tenant_id: UUID, **who: Any) -> Iterator[Ctx]:
    with pool().connection() as conn:
        with conn.transaction():
            conn.execute("SELECT set_config('app.tenant_id', %s, true)", (str(tenant_id),))
            ctx = Ctx(conn=conn, tenant_id=tenant_id, **who)
            yield ctx
    for fn in ctx.after_commit:  # only reached when the transaction committed
        try:
            fn()
        except Exception:
            log.exception("post-commit step failed; the sweeper will pick the job up")


@contextmanager
def visiting(ctx: Ctx, tenant_id: UUID, **who: Any) -> Iterator[Ctx]:
    """Look into another tenant on the connection this request already holds. Taking a second one while holding the
    first lets a handful of simultaneous requests wait for each other until they all fail. After an error the whole
    transaction is rolled back, so the tenant only has to be put back when all went well."""
    ctx.conn.execute("SELECT set_config('app.tenant_id', %s, true)", (str(tenant_id),))
    yield Ctx(conn=ctx.conn, tenant_id=tenant_id, after_commit=ctx.after_commit, **who)
    ctx.conn.execute("SELECT set_config('app.tenant_id', %s, true)", (str(ctx.tenant_id),))


@contextmanager
def global_tx() -> Iterator[Any]:
    """No tenant set: tenant tables return zero rows here."""
    with pool().connection() as conn, conn.transaction():
        yield conn


def tenant_ids(kind: str = "manufacturer") -> list[UUID]:
    with global_tx() as conn:
        return [r["all_tenant_ids"] for r in conn.execute("SELECT all_tenant_ids(%s)", (kind,))]
