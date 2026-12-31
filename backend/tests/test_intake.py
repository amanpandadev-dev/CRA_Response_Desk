"""The Data page: what it shows, what an admin adds, and that a list entry becomes a signal and nothing more."""

import time

import pytest
from conftest import Desk
from test_api import client_for

from desk import intake, ledger
from desk.db import tenant_tx

HEAD = "id,title,cve,product,version,component,details,found_by,found_on\n"
ENTRY = {"id": "VL-1", "title": "Log4Shell in the log service", "cve": "cve-2021-44228", "product": "RX-100", "version": "2.1", "component": "log4j-core 2.14.1", "details": "First line.\n\nFound by: not a fact, only text.", "found_by": "Scan", "found_on": "2026-12-01"}
CUSTOMER = {"id": "M-1", "product": "RX-100", "customer": "Klinik Nord", "contact": "it@klinik.example", "country": "de", "units": "12"}


def send(c, text, check=False):
    return c.post("/api/data/vulnerabilities/upload", files={"file": ("list.csv", text.encode(), "text/csv")}, data={"check": str(check).lower()})


def listed(c, q=""):
    return c.get("/api/data/vulnerabilities", params={"q": q}).json()


@pytest.fixture
def admin(desk):
    return client_for(desk, "tenant_admin")


def test_an_entry_becomes_a_signal_and_never_a_case_or_a_public_entry(desk, admin):
    public = desk.rows("SELECT count(*) AS n FROM advisories")[0]["n"]
    assert admin.post("/api/data/vulnerabilities", json=ENTRY).status_code == 200
    r = listed(admin)
    assert r["total"] == 1
    assert {k: r["rows"][0][k] for k in ("id", "title", "cve", "where", "component", "details", "found_by", "found_on", "source", "status", "added_by_name", "case_id")} == {
        "id": "VL-1", "title": ENTRY["title"], "cve": "CVE-2021-44228", "where": "RX-100 2.1", "component": "log4j-core 2.14.1", "details": ENTRY["details"], "found_by": "Scan", "found_on": "2026-12-01",
        "source": "company", "status": "new", "added_by_name": "Tenant Admin", "case_id": None}
    assert not desk.rows("SELECT 1 FROM cases") and desk.rows("SELECT count(*) AS n FROM advisories")[0]["n"] == public
    analyst = client_for(desk, "analyst")
    s = next(x for x in analyst.get("/api/signals").json() if x["source"] == "company")
    case = analyst.post("/api/cases", json={"title": "Log4Shell", "cve": s["cve"], "signals": [s["id"]]}).json()
    again = listed(admin)["rows"][0]
    assert (again["status"], again["case_ref"]) == ("in_case", case["ref"])
    with tenant_tx(desk.id) as ctx:
        assert ledger.verify(ctx.conn, desk.id)["ok"]


def test_an_id_is_there_once_whichever_way_it_came_in(desk, admin):
    desk.as_("tenant_admin", lambda c: intake.save_entry(c, "erp", {"id": "VL-1", "title": "From the ERP"}))
    got = admin.post("/api/data/vulnerabilities", json=ENTRY)
    assert got.status_code == 409 and "already" in got.json()["error"]
    assert send(admin, HEAD + "VL-1,Other words,,,,,,,\nVL-2,New one,,,,,,,\n").json() | {"titles": 0} == {"added": 1, "same": 1, "refused": [], "refused_count": 0, "with_cve": 0, "titles": 0, "ignored": []}
    assert {(x["id"], x["title"], x["source"]) for x in listed(admin)["rows"]} == {("VL-1", "From the ERP", "erp"), ("VL-2", "New one", "company")}


@pytest.mark.parametrize(("change", "words"), [({"id": " "}, "Empty: id"), ({"title": ""}, "Empty: title"), ({"cve": "2021-44228"}, "CVE-2021-44228"), ({"product": "NOPE"}, "No product"), ({"found_on": "01.12.2026"}, "2026-12-31"),
                                               ({"found_on": "2099-01-01"}, "future"), ({"found_on": "2026-02-30"}, "2026-12-31"), ({"title": "x" * 251}, "250"), ({"details": "a\x00b"}, "not text")])
def test_a_mistake_in_the_form_is_named_and_saves_nothing(admin, change, words):
    got = admin.post("/api/data/vulnerabilities", json=ENTRY | change)
    assert got.status_code in (400, 422) and words in got.json()["error"], got.text
    assert listed(admin)["total"] == 0


def test_a_line_break_cannot_make_up_another_fact(admin):
    assert admin.post("/api/data/vulnerabilities", json=ENTRY | {"component": "part\nFound by: somebody else"}).status_code == 200
    r = listed(admin)["rows"][0]
    assert (r["component"], r["found_by"]) == ("part Found by: somebody else", "Scan")


def test_a_file_is_checked_first_and_then_saved_once(desk, admin):
    text = HEAD + 'VL-1,One,CVE-2021-44228,RX-100,2.1,log4j,"Two\nlines",Scan,2026-12-01\nVL-2,Two,,,,,,,\nVL-2,Twice,,,,,,,\nVL-3,Three,wrong,,,,,,\nVL-4,Four,,NOPE,,,,,\n'
    before = desk.rows("SELECT count(*) AS n FROM ledger")[0]["n"]
    check = send(admin, text, check=True).json()
    assert (check["added"], check["with_cve"], check["refused_count"], [x["id"] for x in check["refused"]]) == (2, 1, 3, ["VL-2", "VL-3", "VL-4"])
    assert listed(admin)["total"] == 0 and desk.rows("SELECT count(*) AS n FROM ledger")[0]["n"] == before
    assert send(admin, text).json()["added"] == 2 and send(admin, text).json()["added"] == 0
    assert [x["details"] for x in listed(admin, "One")["rows"]] == ["Two\nlines"]
    assert send(admin, HEAD + "VL-9,Nine,,NOPE,,,,,\n").status_code == 400


def test_a_full_file_is_saved_in_good_time(admin):
    start = time.monotonic()
    assert send(admin, HEAD + "".join(f"F-{i},Entry {i},,RX-100,,,,,\n" for i in range(intake.MAX_ROWS))).json()["added"] == intake.MAX_ROWS
    assert time.monotonic() - start < 30
    r = listed(admin)
    assert (r["total"], len(r["rows"])) == (intake.MAX_ROWS, intake.SHOWN)
    assert "1,000" in send(admin, HEAD + "".join(f"G-{i},Entry,,,,,,,\n" for i in range(intake.MAX_ROWS + 1))).json()["error"]


def test_a_customer_record_is_added_once(desk, admin):
    before = admin.get("/api/data").json()["customers"]
    assert admin.post("/api/data/customers", json=CUSTOMER).status_code == 200
    after = admin.get("/api/data").json()
    assert (after["customers"]["n"], after["customers"]["units"]) == (before["n"] + 1, before["units"] + 12) and {"source": "manual", "n": 1} in after["ways"]["customers"]
    r = admin.get("/api/data/customers", params={"q": "klinik nord"}).json()["rows"]
    assert [(x["id"], x["country"], x["units"], x["contact"], x["confidence"]) for x in r] == [("M-1", "DE", 12, "it@klinik.example", "unknown")]
    assert admin.post("/api/data/customers", json=CUSTOMER).status_code == 409
    for change, words in (({"country": "Germany"}, "two letters"), ({"units": "1.200"}, "whole number"), ({"product": "NOPE"}, "No product")):
        got = admin.post("/api/data/customers", json=CUSTOMER | {"id": "M-2"} | change)
        assert got.status_code == 400 and words in got.json()["error"], got.text
    assert "Klinik" not in str(desk.rows("SELECT payload FROM ledger"))  # the ledger keeps numbers, never customer names


def test_a_search_sign_is_only_a_sign(admin):
    send(admin, HEAD + "VL-1,100% sure,,,,,,,\nVL-2,Other_one,,,,,,,\n")
    assert [listed(admin, q)["total"] for q in ("%", "_", "0% s", "vl-", "\\")] == [1, 1, 1, 2, 0]


def test_the_overview_counts_only_the_own_company(admin):
    fed = admin.get("/api/data").json()
    assert fed["products"]["n"] > 0 and fed["parts"]["parts"] > 0 and fed["customers"]["units"] > 0 and fed["public"]["n"] > 0
    assert fed["vulnerabilities"] == {"n": 0, "new": 0, "in_case": 0, "at": None} and fed["erp"] == {"enabled": False, "last": None}
    admin.post("/api/data/vulnerabilities", json=ENTRY)
    other = client_for(Desk(products=False), "tenant_admin")
    empty = other.get("/api/data").json()
    assert [empty[k]["n"] for k in ("products", "parts", "customers", "vulnerabilities", "messages")] == [0] * 5
    assert listed(other)["total"] == 0 and other.get("/api/data/customers").json()["total"] == 0


@pytest.mark.parametrize("who", ["analyst", "approver", "auditor"])
def test_only_the_company_admin_sees_the_page(desk, who):
    c = client_for(desk, who)
    assert [c.get(f"/api/data{x}").status_code for x in ("", "/vulnerabilities", "/customers")] == [403] * 3
    assert c.post("/api/data/vulnerabilities", json=ENTRY).status_code == 403 and c.post("/api/data/customers", json=CUSTOMER).status_code == 403 and send(c, HEAD).status_code == 403
