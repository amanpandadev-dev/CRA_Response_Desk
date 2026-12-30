"""The product admin: companies, their admins and new passwords, and no way to the data."""

from datetime import timedelta

import conftest
import psycopg
import pytest
from conftest import OWNER_URL, PASSWORD, WORKER, Desk
from fastapi.testclient import TestClient
from test_api import client_for

from desk import clock, companies, ledger, policy, seed
from desk.api.app import LIMITER, app
from desk.db import global_tx, tenant_tx
from desk.errors import Denied, DeskError

NEW = "a brand new passphrase"


@pytest.fixture
def platform():
    LIMITER.hits.clear()
    ops = Desk.__new__(Desk)
    Desk.n += 1
    ops.slug = f"plat{Desk.n}-{WORKER}"
    ops.id = seed.create_tenant(OWNER_URL, ops.slug, "Platform", "platform", "Europe/Berlin", None, None, None, None, None)
    with tenant_tx(ops.id) as ctx:
        ops.users = {r: ctx.one("INSERT INTO users (email, name, role, password_hash) VALUES (%s,%s,%s,%s) RETURNING *", f"{r}@{ops.slug}.example", r.replace("_", " ").title(), r, conftest.HASH) for r in ("product_admin", "operator")}
    return ops


def new_company(c, **over):
    Desk.n += 1
    slug = f"co{Desk.n}-{WORKER}"
    return slug, c.post("/api/companies", json={"name": "New Pumps", "slug": slug, "timezone": "Europe/Copenhagen", "person": "Ada Admin", "email": f"Ada@{slug}.example"} | over)


def sign_in(slug, email, password):
    c = TestClient(app, raise_server_exceptions=False)
    r = c.post("/api/login", json={"organisation": slug, "email": email, "password": password})
    if r.status_code == 200:
        c.headers["x-csrf-token"] = c.get("/api/me").json()["csrf"]
    return r.status_code, c


def test_from_new_company_to_first_employee(platform):
    c = client_for(platform, "product_admin")
    slug, r = new_company(c)
    assert r.status_code == 200, r.text
    code, email = r.json()["code"], f"ada@{slug}.example"
    row = next(x for x in c.get("/api/companies").json() if x["slug"] == slug)
    assert row["admins"][0]["awaiting_password"] and row["timezone"] == "Europe/Copenhagen"
    anyone = TestClient(app)
    assert anyone.post("/api/password/set", json={"code": code, "password": "short"}).status_code == 400  # and the link still works
    assert anyone.post("/api/password/set", json={"code": code, "password": NEW}).json() == {"organisation": slug, "email": email}
    assert anyone.post("/api/password/set", json={"code": code, "password": NEW}).status_code == 400  # once only
    status, ada = sign_in(slug, email, NEW)
    assert status == 200 and ada.get("/api/me").json()["role"] == "tenant_admin"
    # the company admin adds the employees, with a link instead of a password
    e = ada.post("/api/admin/users", json={"email": f"bo@{slug}.example", "name": "Bo", "role": "analyst"}).json()
    anyone.post("/api/password/set", json={"code": e["code"], "password": NEW})
    assert sign_in(slug, f"bo@{slug}.example", NEW)[0] == 200
    assert ada.post("/api/admin/users", json={"email": f"x@{slug}.example", "name": "Xi", "role": "product_admin"}).status_code == 400
    with global_tx() as conn:
        tid = conn.execute("SELECT tenant_id_for(%s) AS id", (slug,)).fetchone()["id"]
    with tenant_tx(tid) as ctx:
        assert ctx.one("SELECT role, actor FROM ledger WHERE action='company.created'") == {"role": "product_admin", "actor": "Product Admin (product admin)"}
        assert not ctx.all("SELECT 1 FROM ledger WHERE payload LIKE %s", f"%{code.split('.')[1]}%")  # the code itself is kept nowhere
        assert ledger.verify(ctx.conn, tid)["ok"]


def test_bad_company_adds_nothing(platform):
    c = client_for(platform, "product_admin")
    slug, _ = new_company(c)
    for bad in ({"slug": slug}, {"slug": "x y"}, {"timezone": "Mars/Base"}, {"email": "nobody"}, {"name": ""}):
        n = len(c.get("/api/companies").json())
        assert new_company(c, **bad)[1].status_code in (400, 422), bad
        assert len(c.get("/api/companies").json()) == n


def test_product_admin_sees_no_data(platform, desk):
    c, cid = client_for(platform, "product_admin"), desk.case()
    for path in ("/api/cases", f"/api/cases/{cid}", "/api/signals", "/api/products", "/api/installed-base", "/api/ledger", "/api/oversight", "/api/admin", "/api/ops"):
        assert c.get(path).status_code in (403, 404), path
    text = c.get("/api/companies").text
    assert desk.users["tenant_admin"]["email"] in text and desk.users["analyst"]["email"] not in text and "Log4Shell" not in text
    # not even as a company admin's tool: other people of the company are out of reach
    assert c.post(f"/api/companies/{desk.id}/admins/{desk.users['analyst']['id']}/password-link").status_code == 404
    assert c.post(f"/api/companies/{platform.id}/admins", json={"person": "Eve", "email": "eve@x.example"}).status_code == 404


def test_access_only_with_a_grant(platform, desk):
    c, cid, admin = client_for(platform, "product_admin"), desk.case(), client_for(desk, "tenant_admin")
    email = platform.users["product_admin"]["email"]
    g = admin.post("/api/admin/support-grants", json={"operator_email": email, "reason": "Board does not load", "hours": 1}).json()["id"]
    assert next(x for x in c.get("/api/companies").json() if x["id"] == str(desk.id))["grant"]["id"] == g
    assert c.post("/api/ops/support/enter", json={"tenant": str(desk.id), "grant": g}).status_code == 200
    assert c.get(f"/api/cases/{cid}").status_code == 200
    assert c.get(f"/api/cases/{cid}/customers").status_code == 403 and c.post(f"/api/cases/{cid}/match").status_code == 403
    admin.post(f"/api/admin/support-grants/{g}/revoke")
    c.get("/api/me")
    assert c.get(f"/api/cases/{cid}").status_code == 403


@pytest.mark.parametrize("who", ["analyst", "approver", "tenant_admin", "auditor", "operator"])
def test_nobody_else_manages_companies(platform, desk, who):
    c = client_for(platform if who == "operator" else desk, who)
    assert c.get("/api/companies").status_code == 403 and new_company(c)[1].status_code == 403
    assert c.post(f"/api/companies/{desk.id}/admins", json={"person": "Eve", "email": "eve@x.example"}).status_code == 403


def test_the_database_and_service_refuse_too(desk):
    with pytest.raises(psycopg.errors.InsufficientPrivilege), tenant_tx(desk.id) as ctx:
        ctx.one("SELECT create_company('sneaky','Sneaky','UTC')")
    with pytest.raises(psycopg.errors.InsufficientPrivilege), global_tx() as conn:
        conn.execute("SELECT create_company('sneaky','Sneaky','UTC')")
    with pytest.raises(psycopg.errors.InsufficientPrivilege), tenant_tx(desk.id) as ctx:
        ctx.run("INSERT INTO tenants (slug, name) VALUES ('sneaky','Sneaky')")
    with pytest.raises(Denied), tenant_tx(desk.id, role=policy.ADMIN) as ctx:
        companies.create(ctx, "sneaky", "Sneaky", "UTC", "Eve", "eve@x.example")


def test_forgotten_admin_password(platform, desk):
    ada, c = desk.users["tenant_admin"], client_for(platform, "product_admin")
    old = client_for(desk, "tenant_admin")
    anyone = TestClient(app)
    ask = lambda o, e: anyone.post("/api/password/forgot", json={"organisation": o, "email": e})  # noqa: E731
    assert ask(desk.slug, ada["email"]).text == ask(desk.slug, "nobody@x.example").text == ask("no-such-org", "a@b.example").text
    ask(desk.slug, ada["email"])  # asking again within the hour adds nothing
    mine = [n for n in c.get("/api/notices").json() if desk.slug in n["message"]]
    assert len(mine) == 1 and "asked for a new password" in mine[0]["message"]
    row = next(x for x in c.get("/api/companies").json() if x["id"] == str(desk.id))
    assert row["admins"][0]["reset_asked_at"]
    path = f"/api/companies/{desk.id}/admins/{ada['id']}/password-link"
    first, second = c.post(path).json()["code"], c.post(path).json()["code"]
    assert sign_in(desk.slug, ada["email"], PASSWORD)[0] == 200  # nothing changes until the link is used
    assert anyone.post("/api/password/set", json={"code": first, "password": NEW}).status_code == 400  # replaced
    assert anyone.post("/api/password/set", json={"code": second, "password": NEW}).status_code == 200
    assert old.get("/api/me").status_code == 401 and sign_in(desk.slug, ada["email"], PASSWORD)[0] == 401
    assert sign_in(desk.slug, ada["email"], NEW)[0] == 200
    # the company is told, so nobody takes over an admin account in silence
    for who in ("approver", "auditor"):
        assert any("made a new password link" in n["message"] for n in client_for(desk, who).get("/api/notices").json())
    assert desk.rows("SELECT count(*) AS n FROM ledger WHERE action='user.password_link' AND role='product_admin'")[0]["n"] == 2


def test_company_admin_helps_the_employees(platform, desk):
    LIMITER.hits.clear()
    a, admin = desk.users["analyst"], client_for(desk, "tenant_admin")
    TestClient(app).post("/api/password/forgot", json={"organisation": desk.slug, "email": a["email"]})
    assert any("asked for a new password" in n["message"] for n in admin.get("/api/notices").json())
    assert not client_for(platform, "product_admin").get("/api/notices").json()  # an employee is the company's business
    code = admin.post(f"/api/admin/users/{a['id']}/password-link").json()["code"]
    assert TestClient(app).post("/api/password/set", json={"code": code, "password": NEW}).status_code == 200
    assert sign_in(desk.slug, a["email"], NEW)[0] == 200
    assert admin.post(f"/api/admin/users/{desk.users['tenant_admin']['id']}/password-link").status_code == 400
    other = Desk(products=False)
    assert admin.post(f"/api/admin/users/{other.users['analyst']['id']}/password-link").status_code == 404


def test_links_end_and_cannot_be_forged(desk):
    uid = desk.users["analyst"]["id"]
    link = lambda: desk.as_("tenant_admin", lambda c: companies.link(c, uid))["code"]  # noqa: E731
    with clock.at(clock.now() - timedelta(hours=73)):
        late = link()
    tenant, token, mac = link().split(".")
    other = Desk(products=False)
    for bad in (late, "", "x", f"{other.id}.{token}.{mac}", f"{tenant}.{token}.{'0' * 64}", f"{tenant}.{token}.é"):
        with pytest.raises(DeskError, match="Ask for a new one"):
            companies.use_link(bad, NEW)
    good = link()
    assert TestClient(app, cookies={"desk_session": good}).get("/api/me").status_code == 401  # a link is not a session
    desk.as_("tenant_admin", lambda c: c.run("UPDATE users SET disabled=true WHERE id=%s", uid))
    with pytest.raises(DeskError, match="Ask for a new one"):
        companies.use_link(good, NEW)


def test_command_line_adds_platform_staff(platform, desk):
    x = companies.platform_person(platform.slug, "Nia@plat.example", "Nia New", "product_admin")
    companies.use_link(x["code"], NEW)
    assert sign_in(platform.slug, "nia@plat.example", NEW)[0] == 200
    assert companies.platform_person(platform.slug, "nia@plat.example", "Nia New", "product_admin")["code"] != x["code"]
    for org, role in ((desk.slug, "operator"), ("no-such-org", "operator"), (platform.slug, "analyst")):
        with pytest.raises(DeskError):
            companies.platform_person(org, "e@x.example", "Eve Else", role)
