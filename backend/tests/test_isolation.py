"""Tenant isolation, tested as the app role against every table."""

import psycopg
import pytest
from conftest import OWNER_URL, Desk

from desk.db import global_tx, tenant_tx
from desk.migrate import HERE

GLOBAL = {"advisories", "feed_runs", "model_prices", "ai_breaker", "tenant_health", "ops_alerts", "schema_migrations", "tenants"}


def tables(where=""):
    with psycopg.connect(OWNER_URL) as c:
        return {r[0]: r[1:] for r in c.execute(f"SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity, EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attname='tenant_id') FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind IN ('r','p') {where}")}


@pytest.fixture(scope="module")
def two():
    a, b = Desk(), Desk()
    for d in (a, b):
        cid = d.case()
        d.filed(cid)
        d.case_id = cid
    return a, b


def test_every_table_is_locked_or_knowingly_shared():
    for name, (enabled, forced, has_tenant) in tables().items():
        if name.startswith("procrastinate"):
            continue
        assert has_tenant or name in GLOBAL, f"{name} has no tenant and is not on the shared list"
        if has_tenant or name == "tenants":
            assert enabled and forced, f"{name} is not locked"


def test_app_role_is_weak():
    with global_tx() as c:
        r = c.execute("SELECT current_user AS u, rolsuper, rolbypassrls, rolcreaterole FROM pg_roles WHERE rolname=current_user").fetchone()
        assert r == {"u": "desk_app", "rolsuper": False, "rolbypassrls": False, "rolcreaterole": False}
        assert c.execute("SELECT count(*) AS n FROM pg_tables WHERE schemaname='public' AND tableowner='desk_app'").fetchone()["n"] == 0


def test_no_row_of_b_is_readable_from_a(two):
    a, b = two
    filled = 0
    for name, (_, _, has_tenant) in tables().items():
        if not has_tenant:
            continue
        with tenant_tx(a.id) as ctx:
            assert ctx.one(f"SELECT count(*) AS n FROM {name} WHERE tenant_id=%s", b.id)["n"] == 0, name
            filled += ctx.one(f"SELECT count(*) AS n FROM {name}")["n"] > 0
        with global_tx() as c:
            assert c.execute(f"SELECT count(*) AS n FROM {name}").fetchone()["n"] == 0, f"{name} is readable with no tenant set"
    assert filled >= 20  # the test proves something only if the tables hold rows


def test_a_cannot_write_into_b(two):
    a, b = two
    with pytest.raises(psycopg.errors.InsufficientPrivilege), tenant_tx(a.id) as ctx:
        ctx.run("INSERT INTO signals (tenant_id, source, dedupe_key, title, body, received_at) VALUES (%s,'analyst','x','x','x',now())", b.id)
    with tenant_tx(a.id) as ctx:
        assert ctx.run("UPDATE cases SET title='taken' WHERE id=%s", b.case_id) == 0
    with pytest.raises(psycopg.errors.ForeignKeyViolation), tenant_tx(a.id) as ctx:  # a foreign key must not reach across either
        ctx.run("INSERT INTO documents (case_id, kind, title, body, origin, occurred_at, created_at) VALUES (%s,'note','x','x','x',now(),now())", b.case_id)


def test_pooled_connection_forgets_the_tenant(two):
    a, _ = two
    for _i in range(12):
        with tenant_tx(a.id) as ctx:
            assert ctx.one("SELECT count(*) AS n FROM cases")["n"] == 1
        with global_tx() as c:
            assert c.execute("SELECT desk_tenant() AS t").fetchone()["t"] is None


def test_api_shows_nothing_of_another_tenant(two):
    from test_api import client_for

    a, b = two
    c = client_for(a, "analyst")
    r = b.report(b.case_id)
    assert c.get(f"/api/cases/{b.case_id}").status_code == 404
    assert c.get(f"/api/reports/{r['id']}/packet").status_code == 404
    assert c.get(f"/api/files/{r['filing']['proof_file_id']}").status_code == 404
    assert c.get(f"/api/cases/{b.case_id}/ledger").status_code == 403  # an analyst reads no ledger at all
    assert client_for(a, "auditor").get(f"/api/cases/{b.case_id}/ledger").json() == []
    assert [x["id"] for x in c.get("/api/cases").json()] == [str(a.case_id)]


def test_migrations_never_disable_the_lock():
    text = " ".join(f.read_text() for f in HERE.glob("*.sql")).upper()
    assert "DISABLE ROW LEVEL SECURITY" not in text and "NO FORCE" not in text and "BYPASSRLS" not in text
