"""Someone edits the database. The check has to notice."""

import psycopg
import pytest
from conftest import OWNER_URL

from desk import ledger
from desk.db import tenant_tx


def verify(desk):
    with tenant_tx(desk.id) as ctx:
        return ledger.verify(ctx.conn, desk.id)


def tamper(desk, *sql):
    """As the table owner with triggers off, the strongest attacker the chain is meant to expose."""
    with psycopg.connect(OWNER_URL, autocommit=True) as c, c.transaction():
        c.execute("SELECT set_config('app.tenant_id', %s, true)", (str(desk.id),))
        for t in ("ledger", "ai_calls"):
            c.execute(f"ALTER TABLE {t} DISABLE TRIGGER USER")
        for s in sql:
            assert c.execute(s).rowcount > 0, s
        for t in ("ledger", "ai_calls"):
            c.execute(f"ALTER TABLE {t} ENABLE TRIGGER USER")


@pytest.fixture
def busy(desk):
    desk.filed(desk.case())
    assert verify(desk)["ok"]
    return desk


@pytest.mark.parametrize("sql", ["UPDATE ledger SET actor='Someone else' WHERE seq=5", "UPDATE ledger SET payload='{}' WHERE seq=7", "UPDATE ledger SET at=at - interval '1 hour' WHERE seq=6", "DELETE FROM ledger WHERE seq=8",
                                 "UPDATE ai_calls SET response='{}' WHERE id=(SELECT id FROM ai_calls ORDER BY created_at LIMIT 1)", "UPDATE ai_calls SET prompt='x' WHERE id=(SELECT id FROM ai_calls ORDER BY created_at LIMIT 1)",
                                 "DELETE FROM ai_calls WHERE id=(SELECT id FROM ai_calls ORDER BY created_at LIMIT 1)"])
def test_every_edit_is_found(busy, sql):
    tamper(busy, sql)
    assert not verify(busy)["ok"]


def test_cutting_the_end_needs_the_checkpoint(busy):
    with tenant_tx(busy.id) as ctx:
        last = ledger.write_checkpoint(ctx.conn, busy.id)
    tamper(busy, f"DELETE FROM ledger WHERE seq > {last['seq'] - 3}")
    r = verify(busy)
    assert not r["ok"] and any("checkpoint" in p["problem"] or "AI call" in p["problem"] for p in r["problems"])


def test_a_forged_checkpoint_is_not_trusted(busy):
    with tenant_tx(busy.id) as ctx:
        ledger.write_checkpoint(ctx.conn, busy.id)
    p = ledger._checkpoint_path(busy.id)
    p.write_text(p.read_text().replace('"signature":"', '"signature":"0'))
    assert not verify(busy)["ok"]


@pytest.mark.parametrize("sql", ["UPDATE ledger SET actor='x'", "DELETE FROM ledger", "DELETE FROM ai_calls", "UPDATE ai_calls SET response='x'", "TRUNCATE ledger"])
def test_the_app_itself_cannot_rewrite_history(busy, sql):
    with pytest.raises(psycopg.Error), tenant_tx(busy.id) as ctx:
        ctx.run(sql)
