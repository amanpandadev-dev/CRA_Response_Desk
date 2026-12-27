"""The first organisation on an empty server."""

import pytest
from conftest import OWNER_URL, WORKER

from desk import security, seed
from desk.config import settings
from desk.db import tenant_tx
from desk.errors import DeskError


@pytest.fixture(autouse=True)
def owner():
    settings().owner_database_url = OWNER_URL


def test_first_admin_can_start(desk):
    slug = f"first-{WORKER}"
    assert seed.add_tenant(slug.upper(), "First GmbH", "Admin@First.example", "Ada Admin", "a long first phrase", "Europe/Berlin", False) == slug
    from desk.db import global_tx

    with global_tx() as conn:
        tid = conn.execute("SELECT tenant_id_for(%s) AS id", (slug,)).fetchone()["id"]
    with tenant_tx(tid) as ctx:
        u = ctx.one("SELECT * FROM users")
        assert u["email"] == "admin@first.example" and u["role"] == "tenant_admin" and security.check_password("a long first phrase", u["password_hash"])
        assert ctx.one("SELECT action FROM ledger")["action"] == "user.added"
    with pytest.raises(DeskError, match="already exists"):
        seed.add_tenant(slug, "Again", "a@b.example", "A", "a long first phrase", "Europe/Berlin", False)


@pytest.mark.parametrize("bad", [{"slug": "x y"}, {"email": "nobody"}, {"password": "short"}, {"tz": "Mars/Base"}])
def test_bad_input_adds_nothing(desk, bad):
    good = {"slug": f"bad-{WORKER}", "name": "B", "email": "a@b.example", "person": "A", "password": "a long first phrase", "tz": "Europe/Berlin", "platform": False}
    with pytest.raises(DeskError):
        seed.add_tenant(**(good | bad))
