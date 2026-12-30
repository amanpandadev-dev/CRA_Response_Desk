"""Customers and units from a CSV file: what is read, what is refused, and that a check saves nothing."""

import time

import pytest
from conftest import Desk
from test_api import client_for

from desk import unitfile
from desk.errors import DeskError

HEAD = "id,product,version,customer,contact,country,units,confidence\r\n"


def send(c, text, whole=False, check=False):
    raw = text if isinstance(text, bytes) else text.encode()
    return c.post("/api/installed-base/upload", files={"file": ("units.csv", raw, "text/csv")}, data={"whole": str(whole).lower(), "check": str(check).lower()})


def units(desk):
    return {r["external_id"]: r for r in desk.rows("SELECT * FROM installed_base")}


@pytest.mark.parametrize("raw", [
    HEAD.encode() + "a,P,1,Büro Größe,,de,5,\r\n".encode(),
    b"\xef\xbb\xbf" + HEAD.encode() + "a,P,1,Büro Größe,,DE,5,\r\n".encode(),
    (HEAD.replace(",", ";") + "a;P;1;Büro Größe;;DE;5;\r\n").encode("cp1252"),
    (HEAD.replace(",", "\t") + "a\tP\t1\tBüro Größe\t\tDE\t5\t\r\n").encode("utf-16"),
    'Units , Country,ID,Product,Customer,Version,Region\n5,DE,a,P,"Büro Größe",1,North\n\n,,,,,,\n'.encode(),
])
def test_the_ways_spreadsheets_write_csv(raw):
    f = unitfile.parse(raw)
    assert not f["refused"] and [{k: r[k] for k in ("id", "product", "version", "customer", "contact", "country", "units", "confidence")} for r in f["rows"]] == [
        {"id": "a", "product": "P", "version": "1", "customer": "Büro Größe", "contact": None, "country": "DE", "units": 5, "confidence": "likely"}]


def test_each_mistake_is_named_with_its_line():
    lines = ["a,P,1,Ok,,DE,5,", "a,P,1,Twice,,DE,5,", "b,P,1,X,,Germany,5,", "c,P,1,X,,DE,1.200,", "d,P,1,X,,DE,-1,", "e,P,1,,,DE,5,", "f,P,1,X,,DE,5,maybe", "g,P,1,X,,EL,5,", "h,P,1,X,,DE,5,likely,extra", "i,P,1,X,,DE,٣,"]
    f = unitfile.parse((HEAD + "\r\n".join(lines)).encode())
    assert [r["id"] for r in f["rows"]] == ["a"] and [x["line"] for x in f["refused"]] == list(range(3, 12))
    for x, word in zip(f["refused"], ("line 2", "two letters", "whole number", "whole number", "customer", "Confidence", "GR", "more values", "whole number"), strict=True):
        assert word in x["why"], x


@pytest.mark.parametrize(("raw", "words"), [(b"", "Missing"), (b"id,product\r\n1,P", "customer, country, units"), (HEAD.encode(), "no records"), (b"PK\x03\x04rest", "Excel workbook"), (b"id,id,product,customer,country,units\n", "twice"),
                                            (b"\x00\x01\x02", "not text"), (b"x" * (unitfile.MAX_BYTES + 1), "5 MB")])
def test_a_file_that_cannot_be_used(raw, words):
    with pytest.raises(DeskError, match=words):
        unitfile.parse(raw)


def test_check_saves_nothing_then_save_does(desk):
    c, before, log = client_for(desk, "tenant_admin"), units(desk), "SELECT count(*) AS n FROM ledger WHERE action='installed_base.imported'"
    n = desk.rows(log)[0]["n"]
    text = HEAD + "N-1,RX-100,4.2,New Customer,it@new.example,PL,7,confirmed\r\nN-2,RX-100,9.9,Old Version,,PL,3,confirmed\r\nN-3,NOPE,1,Wrong,,PL,3,\r\n"
    seen = send(c, text, check=True).json()
    assert (seen["added"], seen["changed"], seen["refused_count"], seen["no_version"], seen["units"], seen["countries"]) == (2, 0, 1, 1, 10, ["PL"]) and "No product" in seen["refused"][0]["why"]
    assert units(desk) == before and desk.rows(log)[0]["n"] == n
    assert send(c, text).json() == seen
    now = units(desk)
    assert len(now) == len(before) + 2 and now["N-2"]["version"] is None and now["N-2"]["confidence"] == "unknown"
    again = send(c, text).json()
    assert (again["added"], again["changed"], again["same"]) == (0, 0, 2)
    assert send(c, text.replace(",7,confirmed", ",7,likely")).json()["changed"] == 1  # also when only the confidence differs
    assert "New Customer" not in str(desk.rows("SELECT payload FROM ledger WHERE action='installed_base.imported'"))


def test_whole_list_ends_the_others_but_not_a_mistyped_one(desk):
    c, before = client_for(desk, "tenant_admin"), units(desk)
    keep, wrong = sorted(before)[:2]
    text = HEAD + f"{keep},RX-100,4.2,Kept,,DE,11,\r\n{wrong},RX-100,4.2,Mistyped,,DE,many,\r\n"
    assert send(c, text, whole=True, check=True).json()["removed"] == len(before) - 2 and units(desk) == before
    send(c, text, whole=True)
    now = units(desk)
    assert set(now) == {keep, wrong} and now[wrong] == before[wrong] and now[keep]["units"] == 11 and now[keep]["source"] == "csv"  # taken over, not counted twice
    bad = send(c, HEAD + "x,NOPE,1,X,,DE,1,\r\n", whole=True)
    assert bad.status_code == 400 and units(desk) == now


def test_open_cases_use_the_new_numbers(desk):
    cid = desk.case()
    send(client_for(desk, "tenant_admin"), HEAD + "N-9,RX-100,4.2,New Country,,PT,900,confirmed\r\n")
    assert "PT" in str(desk.rows("SELECT * FROM facts WHERE case_id=%s", cid)) or "Portugal" in str(desk.rows("SELECT * FROM facts WHERE case_id=%s", cid))


def test_only_the_admin_and_only_their_company(desk):
    other = Desk()
    was = units(other)
    text = HEAD + "N-1,RX-100,4.2,Mine,,DE,1,\r\n"
    for who in ("analyst", "approver", "auditor"):
        assert send(client_for(desk, who), text).status_code == 403
    assert send(client_for(desk, "tenant_admin"), text, whole=True).status_code == 200
    assert units(other) == was


def test_a_large_file_in_reasonable_time(desk):
    text = HEAD + "".join(f"L-{i},RX-100,4.2,Customer {i},,DE,1,\r\n" for i in range(unitfile.MAX_ROWS))
    t = time.monotonic()
    assert send(client_for(desk, "tenant_admin"), text, check=True).json()["added"] == unitfile.MAX_ROWS
    assert time.monotonic() - t < 25  # one row at a time took over 30 seconds
