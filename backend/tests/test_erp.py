"""The ERP connection: what is read, what is refused, where the key may go, and that each company stays on its own."""

import json

import httpx
import pytest
from conftest import Desk
from test_api import client_for

from desk import worker
from desk.config import Settings, settings
from desk.integrations import erp

URL, KEY = "https://abcdefghijklmnopqrst.supabase.co", "sb_secret_test_0123456789"
SBOM = {"bomFormat": "CycloneDX", "specVersion": "1.6", "components": [{"type": "library", "name": "log4j-core", "purl": "pkg:maven/org.apache.logging.log4j/log4j-core@2.14.1"}]}


class Erp:
    """Answers like PostgREST: select, order, limit, offset and eq."""

    def __init__(self):
        self.asked, self.status, self.page = [], 200, 1000
        self.t = {
            "erp_products": [{"code": "Q-1", "name": "Quill", "category": "connected_product"}],
            "erp_versions": [{"product_code": "Q-1", "version": "1.0", "sbom_md5": "a" * 32, "sbom": SBOM}],
            "erp_units": [{"id": "E-1", "product_code": "Q-1", "version": "1.0", "customer": "Secret Customer", "contact": None, "country": "IT", "units": 7, "confidence": "confirmed"},
                          {"id": "E-2", "product_code": "Q-1", "version": None, "customer": "Other", "contact": "x@y.example", "country": "Italy", "units": 3, "confidence": "confirmed"}],
            "erp_vulnerabilities": [{"id": "V-1", "cve": "cve-2021-44228", "product_code": "Q-1", "version": "1.0", "component": "log4j-core", "title": "Log4Shell", "details": "Seen in a scan.", "found_by": "Scan", "found_on": "2026-12-01", "status": "open"},
                                    {"id": "V-2", "cve": "nonsense", "title": "Default PIN", "details": "", "status": "open"}, {"id": "V-3", "title": "Old", "details": "", "status": "closed"}]}

    def __call__(self, request):
        self.asked.append(request)
        if self.status != 200:
            return httpx.Response(self.status, json={"message": "no"})
        q, rows = dict(request.url.params), self.t[request.url.path.rsplit("/", 1)[-1]]
        for k in set(q) - {"select", "order", "limit", "offset"}:
            rows = [r for r in rows if str(r.get(k)) == q[k].removeprefix("eq.")]
        first = int(q.get("offset", 0))
        rows = rows[first:first + min(int(q.get("limit", 1000)), self.page)]
        return httpx.Response(200, json=[{k: r.get(k) for k in q["select"].split(",")} for r in rows])


@pytest.fixture
def src(monkeypatch):
    e = Erp()
    monkeypatch.setattr(erp, "transport_for_tests", httpx.MockTransport(e))
    return e


def connect(c, url=URL, key=KEY):
    return c.put("/api/admin/integrations/supabase", json={"enabled": True, "url": url, "token": key})


def test_everything_comes_in_once(src):
    desk = Desk(products=False)
    c = client_for(desk, "tenant_admin")
    assert connect(c).status_code == 200
    got = c.post("/api/installed-base/sync").json()
    assert got["new"] == {"products": 1, "versions": 1, "parts_lists": 1, "customers": 1, "customers_changed": 0, "customers_removed": 0, "vulnerabilities": 2, "from_public_lists": got["new"]["from_public_lists"]}
    assert got["new"]["from_public_lists"] >= 1 and got["problem_count"] == 1 and "two letters" in got["problems"][0]
    s = {x["dedupe_key"]: x for x in desk.rows("SELECT * FROM signals WHERE source='erp'")}
    assert s["erp:V-1"]["cve"] == "CVE-2021-44228" and "Found on: 2026-12-01" in s["erp:V-1"]["body"] and s["erp:V-2"]["cve"] is None and len(s) == 2
    n = desk.rows("SELECT count(*) AS n FROM ledger")[0]["n"]
    again = c.post("/api/installed-base/sync").json()
    assert not any(again["new"].values()) and desk.rows("SELECT count(*) AS n FROM ledger")[0]["n"] == n
    assert all(r.method == "GET" and r.headers["apikey"] == KEY and r.url.host == "abcdefghijklmnopqrst.supabase.co" for r in src.asked)
    kept = str(desk.rows("SELECT payload FROM ledger")) + str(desk.rows("SELECT * FROM integrations"))
    assert "Secret Customer" not in kept and KEY not in kept and KEY not in c.get("/api/admin").text


def test_a_change_there_arrives_here(src):
    desk = Desk(products=False)
    c = client_for(desk, "tenant_admin")
    connect(c)
    src.t["erp_units"][1]["country"] = "FR"
    c.post("/api/installed-base/sync")
    src.t["erp_units"] = [src.t["erp_units"][0] | {"units": 9}]
    src.t["erp_versions"][0] |= {"sbom_md5": "b" * 32}
    new = c.post("/api/installed-base/sync").json()["new"]
    assert (new["customers_changed"], new["customers_removed"], new["parts_lists"]) == (1, 1, 1)
    src.t["erp_units"] = []  # a table that suddenly looks empty ends nothing
    c.post("/api/installed-base/sync")
    assert [r["units"] for r in desk.rows("SELECT units FROM installed_base")] == [9]


def test_small_pages_are_all_read(src):
    desk = Desk(products=False)
    c = client_for(desk, "tenant_admin")
    connect(c)
    src.page, src.t["erp_units"] = 2, [src.t["erp_units"][0] | {"id": f"E-{i}"} for i in range(5)]
    assert c.post("/api/installed-base/sync").json()["new"]["customers"] == 5


@pytest.mark.parametrize("url", ["http://169.254.169.254", "https://localhost", "https://abcdefghijklmnopqrst.supabase.co.evil.example", "https://evil.example/abcdefghijklmnopqrst.supabase.co", "http://abcdefghijklmnopqrst.supabase.co", "https://user@abcdefghijklmnopqrst.supabase.co", "http://db:5432", ""])
def test_only_a_supabase_address(src, desk, url):
    assert connect(client_for(desk, "tenant_admin"), url).status_code == 400 and not src.asked


def test_a_stored_key_never_goes_to_a_new_address(src, desk):
    c = client_for(desk, "tenant_admin")
    connect(c)
    other = "https://zzzzzzzzzzzzzzzzzzzz.supabase.co"
    assert connect(c, other, None).status_code == 400 and connect(c, URL, None).status_code == 200
    c.put("/api/admin/integrations/supabase", json={"enabled": False, "url": other})
    assert connect(c, other, None).status_code == 400  # not through switching it off either


@pytest.mark.parametrize(("status", "word"), [(401, "key"), (404, "01-tables"), (500, "500"), (302, "302")])
def test_a_failing_erp_changes_nothing(src, desk, status, word):
    c, before = client_for(desk, "tenant_admin"), desk.rows("SELECT * FROM installed_base ORDER BY id")
    connect(c)
    src.status = status
    r = c.post("/api/installed-base/sync")
    assert r.status_code == 400 and word in r.json()["error"]
    erp.sync_tenant(desk.id)
    last = c.get("/api/admin").json()["integrations"][0]["config"]["last"]
    assert last["ok"] is False and word in last["message"] and desk.rows("SELECT * FROM installed_base ORDER BY id") == before


def test_the_regular_run_reads_only_connected_companies(src):
    a, b = Desk(products=False), Desk(products=False)
    connect(client_for(a, "tenant_admin"))
    worker.read_erps(0)
    assert a.rows("SELECT code FROM products") == [{"code": "Q-1"}] and b.rows("SELECT code FROM products") == [] and b.rows("SELECT * FROM signals") == []
    assert a.rows("SELECT actor FROM ledger WHERE action='erp.read'") == [{"actor": "ERP connection"}]


def test_a_company_list_never_reaches_the_shared_advisories(src):
    desk = Desk(products=False)
    src.t["erp_vulnerabilities"][0]["cve"] = "CVE-2099-12345"
    c = client_for(desk, "tenant_admin")
    connect(c)
    c.post("/api/installed-base/sync")
    assert desk.rows("SELECT * FROM advisories WHERE id='CVE-2099-12345'") == []


def test_only_the_admin_connects_and_reads(src, desk):
    for who in ("analyst", "approver", "auditor"):
        c = client_for(desk, who)
        assert connect(c).status_code == 403 and c.post("/api/installed-base/sync").status_code == 403


def test_the_mock_needs_demo_mode(monkeypatch, src, desk):
    monkeypatch.setattr(settings(), "erp_mock_url", "http://erp-api:3000")
    assert connect(client_for(desk, "tenant_admin"), "http://erp-api:3000").status_code == 200
    with pytest.raises(ValueError, match="demo mode"):
        Settings(**(json.loads(settings().model_dump_json()) | {"demo_mode": False, "erp_mock_url": "http://erp-api:3000"}))
