"""Sign-in, request forgery, limits and bad input, through the real HTTP stack."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from conftest import PASSWORD, Desk
from fastapi.testclient import TestClient

from desk import clock, security
from desk.api.app import app


def client_for(desk, who):
    c = TestClient(app, raise_server_exceptions=False)
    u = desk.users[who]
    r = c.post("/api/login", json={"organisation": desk.slug, "email": u["email"], "password": PASSWORD})
    assert r.status_code == 200, r.text
    c.headers["x-csrf-token"] = c.get("/api/me").json()["csrf"]
    return c


def test_sign_in_and_out(desk):
    c = client_for(desk, "analyst")
    assert c.get("/api/me").json()["role"] == "analyst"
    cookie = dict(c.cookies)
    assert c.post("/api/logout").status_code == 200
    again = TestClient(app, cookies=cookie)
    assert again.get("/api/me").status_code == 401  # the old cookie is dead on the server too


def test_cookie_flags(desk):
    r = TestClient(app).post("/api/login", json={"organisation": desk.slug, "email": desk.users["analyst"]["email"], "password": PASSWORD})
    flags = r.headers["set-cookie"].lower()
    assert "httponly" in flags and "samesite=strict" in flags


def test_wrong_logins_say_the_same_and_lock(desk):
    c, email = TestClient(app), desk.users["analyst"]["email"]
    texts = {c.post("/api/login", json={"organisation": o, "email": e, "password": "wrong-password"}).json()["error"] for o, e in ((desk.slug, email), (desk.slug, "nobody@x.example"), ("no-such-org", email))}
    assert len(texts) == 1
    for _ in range(4):
        c.post("/api/login", json={"organisation": desk.slug, "email": email, "password": "wrong-password"})
    assert c.post("/api/login", json={"organisation": desk.slug, "email": email, "password": PASSWORD}).status_code == 401  # locked
    assert desk.rows("SELECT count(*) AS n FROM ledger WHERE action='auth.login_failed'")[0]["n"] >= 5


def test_forged_and_tampered_requests(desk):
    c = client_for(desk, "analyst")
    body = {"title": "A case", "signals": []}
    assert c.post("/api/cases", json=body, headers={"x-csrf-token": "wrong"}).status_code == 403
    assert c.post("/api/cases", json=body, headers={"origin": "https://evil.example"}).status_code == 403
    assert c.post("/api/cases", json=body).status_code == 200
    tenant, token, mac = c.cookies["desk_session"].split(".")
    other = Desk(products=False)
    assert TestClient(app, cookies={"desk_session": f"{other.id}.{token}.{mac}"}).get("/api/me").status_code == 401


def test_idle_session_ends(desk):
    with clock.at(clock.now() - timedelta(days=1)):
        cookie, _ = security.sign_in(desk.slug, desk.users["analyst"]["email"], PASSWORD)
    assert TestClient(app, cookies={"desk_session": cookie}).get("/api/me").status_code == 401


@pytest.mark.parametrize("raw,part", [(b"{not json", "not valid JSON"), (b"[]", "not a parts list"), (b'{"bomFormat":"CycloneDX","components":"x"}', "must be a list"), (b'{"bomFormat":"CycloneDX","components":[1,null,{"name":7}]}', "No readable parts"),
                                      (b'{"hello":1}', "neither CycloneDX nor SPDX"), (b"[" * 200000, "not valid JSON")])
def test_malformed_parts_lists_are_refused(desk, raw, part):
    c = client_for(desk, "tenant_admin")
    v = c.get("/api/products").json()[0]["versions"][0]["id"]
    r = c.post(f"/api/versions/{v}/sbom", files={"file": ("x.json", raw, "application/json")})
    assert r.status_code == 400 and part in r.json()["error"]


def test_partly_bad_parts_list_loads_and_says_so(desk):
    c = client_for(desk, "tenant_admin")
    v = c.get("/api/products").json()[0]["versions"][0]["id"]
    doc = {"bomFormat": "CycloneDX", "specVersion": "1.6", "components": [{"name": "ok", "version": "1"}, {"name": ""}, {"name": "outer", "components": [{"name": "inner"}]}]}
    r = c.post(f"/api/versions/{v}/sbom", files={"file": ("x.json", json.dumps(doc).encode(), "application/json")}).json()
    assert (r["component_count"], r["skipped"], r["without_version"]) == (3, 1, 2)


def test_bad_input_is_a_clear_refusal_not_a_crash(desk):
    c = client_for(desk, "analyst")
    for method, path, body in (("post", "/api/cases", {"title": ""}), ("post", "/api/cases", {"title": "ok ok", "extra": 1}), ("post", "/api/signals", {"source": "ticket", "title": "abc", "body": "abc", "cve": "CVE-x"}),
                               ("get", "/api/cases/not-a-uuid", None), ("post", "/api/cases", "nonsense")):
        r = c.request(method, path, json=body)
        assert 400 <= r.status_code < 500 and r.json()["error"] and r.json()["request_id"], (path, r.status_code)


def test_proof_must_be_a_document(desk):
    cid = desk.case()
    r = desk.approved(cid)
    c = client_for(desk, "approver")
    x = c.post(f"/api/reports/{r['id']}/file", data={"receipt": "R-1", "filed_at": clock.iso(clock.now()), "content_hash": r["content_hash"]}, files={"proof": ("r.pdf", b"<script>alert(1)</script>", "application/pdf")})
    assert x.status_code == 400 and "PDF, PNG or JPEG" in x.json()["error"]


def test_security_headers():
    r = TestClient(app).get("/api/config")
    assert "default-src 'self'" in r.headers["content-security-policy"] and r.headers["x-content-type-options"] == "nosniff" and r.headers["cache-control"] == "no-store"


def test_demo_page_never_lists_the_password():
    assert "password" not in json.dumps(TestClient(app).get("/api/config").json()).lower()


def test_logs_are_scrubbed():
    import logging

    f = security.ScrubbingFormatter()
    line = f.format(logging.LogRecord("x", 20, "", 0, "token=abc123secret Authorization: Bearer abcdef123456 ghp_abcdefghij1234 postgresql://u:pw123@h/db {\"password\": \"hunter22\"}", (), None))
    for s in ("abc123secret", "abcdef123456", "abcdefghij1234", "pw123", "hunter22"):
        assert s not in line


def test_support_needs_a_grant_and_is_read_only(desk):
    import psycopg
    from conftest import HASH, OWNER_URL, WORKER

    from desk import seed
    from desk.db import tenant_tx

    ops = Desk.__new__(Desk)
    Desk.n += 1
    ops.slug = f"ops{Desk.n}-{WORKER}"
    ops.id = seed.create_tenant(OWNER_URL, ops.slug, "Ops", "platform", "Europe/Berlin", None, None, None, None, None)
    with tenant_tx(ops.id) as ctx:
        ops.users = {"operator": ctx.one("INSERT INTO users (email, name, role, password_hash) VALUES ('op@ops.example','Op','operator',%s) RETURNING *", HASH)}
    cid = desk.case()
    c = client_for(ops, "operator")
    assert c.get("/api/cases").status_code == 403 and c.get(f"/api/cases/{cid}").status_code == 403
    assert c.post("/api/ops/support/enter", json={"tenant": str(desk.id), "grant": "00000000-0000-0000-0000-000000000000"}).status_code == 400
    admin = client_for(desk, "tenant_admin")
    typo = admin.post("/api/admin/support-grants", json={"operator_email": "opp@ops.example", "reason": "Board does not load", "hours": 1})
    assert typo.status_code == 400 and "Nobody on the platform team" in typo.text
    gid = admin.post("/api/admin/support-grants", json={"operator_email": "op@ops.example", "reason": "Board does not load", "hours": 1}).json()["id"]
    assert c.get("/api/ops").json()["grants"][0]["id"] == gid
    assert c.post("/api/ops/support/enter", json={"tenant": str(desk.id), "grant": gid}).status_code == 200
    until = datetime.fromisoformat(c.get("/api/me").json()["support_expires"])
    assert timedelta(minutes=58) < until - datetime.now(UTC) <= timedelta(hours=1)
    assert c.get(f"/api/cases/{cid}").status_code == 200
    assert c.post(f"/api/cases/{cid}/match").status_code == 403 and c.get(f"/api/cases/{cid}/customers").status_code == 403
    admin.post(f"/api/admin/support-grants/{gid}/revoke")
    assert c.get("/api/me").status_code == 403  # says once that it ended
    me = c.get("/api/me").json()  # and then the operator is back on the platform view
    assert me["role"] == "operator" and me["support_expires"] is None
    assert c.get(f"/api/cases/{cid}").status_code == 403
    assert desk.rows("SELECT count(*) AS n FROM ledger WHERE action='support.session_started'")[0]["n"] == 1
    _ = psycopg
