"""Every role against every route, expecting allow or deny, plus the rules that need two different people."""

import pytest
from conftest import T0
from fastapi.routing import APIRoute

from desk import cases, clock, clocks, policy, reports, security
from desk.api.routes import r as router
from desk.errors import Conflict, Denied, DeskError

R, A, P, T, U, OP, PA, S = policy.ROLES, "analyst", "approver", "tenant_admin", "auditor", "operator", "product_admin", "support"
# Written out by hand from the requirements, so a change in policy.py has to be made twice on purpose.
EXPECTED = {
    "self.read": {A, P, T, U, OP, PA, S}, "self.update": {A, P, T, U, OP, PA, S}, "case.read": {A, P, T, U, S}, "case.open": {A}, "case.edit": {A}, "case.close": {A}, "case.close_confirm": {P}, "awareness.confirm": {P},
    "ai.request": {A}, "report.edit": {A, P}, "report.submit": {A}, "report.decide": {P}, "report.file": {P}, "contradiction.decide": {A}, "ticket.request": {A}, "ticket.decide": {P},
    "learning.read": {A, P, T, U, S}, "learning.decide": {P}, "product.read": {A, P, T, U, S}, "product.write": {T}, "customer.read": {A, P, T}, "data.manage": {T}, "ledger.read": {P, T, U, S}, "evidence.export": {P, U},
    "oversight.read": {A, P, T, U, S}, "tenant.admin": {T}, "ops.read": {OP}, "ops.support": {OP, PA}, "company.manage": {PA}, "help.use": {A, P, T, U}, "help.answer": {OP},
}
OPEN = {"/api/login", "/api/config", "/api/password/forgot", "/api/password/set"}


def action_of(route: APIRoute):
    return next((d.call.action for d in route.dependant.dependencies if hasattr(d.call, "action")), None)


def test_matrix():
    assert set(EXPECTED) == set(policy.ACTIONS)
    for action, roles in EXPECTED.items():
        for role in R:
            assert policy.allowed(role, action) == (role in roles), (role, action)


def test_every_route_names_an_action():
    routes = [x for x in router.routes if isinstance(x, APIRoute)]
    assert len(routes) > 60
    assert {x.path for x in routes if action_of(x) is None} == OPEN


def test_auditors_and_support_can_change_nothing():
    for x in router.routes:
        if isinstance(x, APIRoute) and x.methods - {"GET", "HEAD"} and x.path not in OPEN:
            for role in (U, S):
                assert not policy.allowed(role, action_of(x)) or action_of(x) in ("self.update", "help.use"), (role, x.path)  # asking a question changes no case


@pytest.mark.parametrize("role", [A, P, T, U])
def test_routes_enforce_the_matrix(desk, role, monkeypatch):
    from test_api import client_for

    from desk import live

    monkeypatch.setattr(live, "STREAM_SECONDS", 0)  # live updates would otherwise go on for two minutes
    c = client_for(desk, role)
    zero = "00000000-0000-0000-0000-000000000000"
    for x in router.routes:
        if not isinstance(x, APIRoute) or x.path in OPEN or x.path == "/api/logout":
            continue
        path = x.path
        for p in x.param_convertors:
            path = path.replace("{" + p + "}", {"stage": "early_warning", "key": "title", "kind": "github"}.get(p, zero))
        for m in x.methods:
            got = c.request(m, path, json={} if m != "GET" else None)
            denied = got.status_code == 403 and got.json()["error"] == "Your role does not allow this."
            assert denied == (role not in EXPECTED[action_of(x)]), (role, m, path, got.status_code)


def test_nothing_is_approved_without_an_approver(desk, at_t0):
    cid = desk.case()
    r = desk.pending(cid)
    for who in ("analyst", "tenant_admin", "auditor"):
        with pytest.raises(Denied):
            desk.as_(who, lambda c: reports.approve(c, r["id"], r["content_hash"]))
    from desk.db import tenant_tx
    with pytest.raises(Denied), tenant_tx(desk.id) as ctx:  # the rules engine itself
        reports.approve(ctx, r["id"], r["content_hash"])
    import psycopg
    for status in ("approved", "filed"):  # and the database refuses the state without an approver
        with pytest.raises(psycopg.errors.CheckViolation), tenant_tx(desk.id) as ctx:
            ctx.run("UPDATE reports SET status=%s WHERE id=%s", status, r["id"])


def test_preparer_cannot_approve_even_after_a_role_change(desk, at_t0):
    from desk.db import tenant_tx

    r = desk.pending(desk.case())
    a = desk.users["analyst"]
    with pytest.raises(Denied, match="prepared"), tenant_tx(desk.id, actor=a["name"], actor_id=a["id"], role="approver") as ctx:
        reports.approve(ctx, r["id"], r["content_hash"])


def test_approval_is_for_one_exact_copy(desk, at_t0):
    r = desk.pending(desk.case())
    desk.as_("approver", lambda c: reports.edit_field(c, r["id"], "title", "CVE-2021-44228 affects the router"))
    with pytest.raises(Conflict, match="changed after you opened it"):
        desk.as_("approver", lambda c: reports.approve(c, r["id"], r["content_hash"]))
    new = desk.report(r["case_id"])
    assert new["fields"]["title"]["origin"] == "person"
    desk.as_("approver", lambda c: reports.approve(c, r["id"], new["content_hash"]))


def test_only_the_named_representative_files(desk, at_t0):
    cid = desk.case()
    r = desk.approved(cid)
    for who in ("analyst", "approver2"):
        with pytest.raises(Denied):
            desk.as_(who, lambda c: reports.file(c, r["id"], "R-1", clock.now(), {"id": None, "sha256": ""}, r["content_hash"]))


def test_closing_without_reports_needs_two_people(desk, at_t0):
    cid = desk.case()
    assert desk.as_("analyst", lambda c: cases.request_close(c, cid, "The match was wrong.")) == "closing"
    a = desk.users["analyst"]
    from desk.db import tenant_tx
    with pytest.raises(DeskError, match="two different people"), tenant_tx(desk.id, actor_id=a["id"], role="approver") as ctx:
        cases.decide_close(ctx, cid, True, "")
    assert {k["state"] for k in desk.bundle(cid)["clocks"]} == {"running"}  # the clocks run until the second person agrees
    desk.as_("approver", lambda c: cases.decide_close(c, cid, True, ""))
    assert {k["state"] for k in desk.bundle(cid)["clocks"]} == {"stopped"}


def test_moved_awareness_needs_the_approver(desk):
    from datetime import timedelta

    with clock.at(T0):
        cid = desk.case()
        desk.as_("analyst", lambda c: clocks.set_awareness(c, cid, T0 - timedelta(hours=3), "The ticket arrived three hours earlier."))
    p = desk.rows("SELECT id FROM awareness WHERE status='pending'")[0]["id"]
    with pytest.raises(DeskError, match="second person"):
        desk.as_("analyst", lambda c: clocks.decide_awareness(c, p, True, ""))


def test_passwords():
    h = security.hash_password("correct horse battery")
    assert security.check_password("correct horse battery", h) and not security.check_password("wrong", h)
    assert security.password_problem("short") and not security.password_problem("long enough pass")
