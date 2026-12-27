"""One test for each problem the second test round found."""

import io
import json
import shutil
import subprocess
import sys
import zipfile
from datetime import timedelta
from pathlib import Path

import psycopg
import pytest
from conftest import ADMIN, DB, PASSWORD, T0
from fastapi.testclient import TestClient
from test_api import client_for
from test_round1 import all_filed, analyst2, csirt, file, verified

from desk import cases, clock, clocks, facts, learning, ledger, reports, seed
from desk.api.app import LIMITER, app
from desk.config import settings
from desk.db import tenant_tx
from desk.errors import Conflict, DeskError


def sweep(desk):
    with tenant_tx(desk.id) as ctx:
        clocks.sweep(ctx)


def notices(desk, cid, level):
    return desk.rows("SELECT u.role, u.duties, u.email, n.message FROM notices n JOIN users u ON u.id=n.user_id WHERE n.case_id=%s AND n.level=%s", cid, level)


# ---------------------------------------------------------------- filing
def approved_twice(desk):
    """Approved for Germany at 0 h, cancelled at 2 h because it goes to France, approved again with the same words at 3 h."""
    with clock.at(T0):
        cid = desk.case()
        csirt(desk, cid, "DE")
        r = desk.approved(cid)
    with clock.at(T0 + timedelta(hours=2)):
        csirt(desk, cid, "FR")
    with clock.at(T0 + timedelta(hours=3)):
        desk.as_("approver", lambda c: reports.approve(c, r["id"], r["content_hash"], "FR"))
    return cid, desk.report(cid)


@pytest.mark.parametrize("hours, to", [(1, "DE"), (4, "FR")])
def test_the_filing_time_decides_which_approval_was_used(desk, hours, to):
    cid, r = approved_twice(desk)
    with clock.at(T0 + timedelta(hours=5)):
        if to == "DE":
            with pytest.raises(Conflict, match="approved before"):
                file(desk, r, T0 + timedelta(hours=1))
        file(desk, r, T0 + timedelta(hours=hours), although_cancelled=to == "DE")
        sent = desk.rows("SELECT locked_content FROM reports WHERE id=%s", r["id"])[0]["locked_content"]["csirt"]
        assert sent == to
        assert [d["fact_key"] for d in desk.bundle(cid)["differences"]] == (["csirt_country"] if to == "DE" else [])
        assert verified(desk)["problems"] == []


def test_filing_after_the_approval_was_cancelled_is_recorded_as_that(desk):
    cid, r = approved_twice(desk)
    with clock.at(T0 + timedelta(hours=5)):
        file(desk, r, T0 + timedelta(hours=2, minutes=30), although_cancelled=True)
        assert "filed after that" in desk.report(cid)["status_note"]
        assert {"manager"} <= {d for n in notices(desk, cid, "late") for d in n["duties"]}


def test_reports_are_filed_in_order(desk):
    with clock.at(T0):
        cid = desk.case()
        csirt(desk, cid, "DE")
        first = desk.approved(cid)
    with clock.at(T0 + timedelta(hours=2)):
        file(desk, first, clock.now())
        r = desk.approved(cid, "notification")
    with clock.at(T0 + timedelta(hours=3)):
        with tenant_tx(desk.id) as ctx:  # approved early, so only the order is wrong
            ctx.run("UPDATE reports SET approved_at=%s WHERE id=%s", T0, r["id"])
        with pytest.raises(DeskError, match="was filed later than this"):
            file(desk, r, T0 + timedelta(hours=1), "R-2")
        file(desk, r, T0 + timedelta(hours=2), "R-2")


def test_another_proof_for_a_recorded_filing_is_refused(desk):
    cid = desk.case()
    csirt(desk, cid, "DE")
    r = desk.approved(cid)
    c = client_for(desk, "approver")

    def send(raw):
        return c.post(f"/api/reports/{r['id']}/file", data={"receipt": "R-1", "filed_at": at, "content_hash": r["locked_hash"]}, files={"proof": ("r.png", raw)}).status_code

    at = clock.iso(clock.now())
    assert [send(seed.PNG), send(seed.PNG), send(seed.PNG + b"other")] == [200, 200, 409]


# ---------------------------------------------------------------- closing and open questions
def test_a_change_after_the_request_to_close_has_to_be_decided_first(desk, at_t0):
    cid = desk.case()
    desk.filed(cid)
    assert desk.as_("analyst", lambda c: cases.request_close(c, cid, "Nothing more to report.")) == "closing"
    desk.as_("analyst", lambda c: facts.set_by_person(c, cid, "member_states_added", ["NL"], source="Order"))
    assert desk.bundle(cid)["next"]["who"] == "analyst"
    with pytest.raises(Conflict, match="not decided"):
        desk.as_("approver", lambda c: cases.decide_close(c, cid, True, ""))
    d = desk.bundle(cid)["differences"][0]
    desk.as_("analyst", lambda c: reports.decide_contradiction(c, d["id"], "next_report", ""))
    desk.as_("approver", lambda c: cases.decide_close(c, cid, True, ""))
    assert desk.bundle(cid)["status"] == "closed"


def undecided(desk):
    cid = desk.as_("analyst", lambda c: cases.open_case(c, "Log4Shell on RX-100", "CVE-2021-44228"))["id"]
    first, *_ = [m for m in desk.bundle(cid)["matches"] if m["method"] == "rule"]
    desk.as_("analyst", lambda c: cases.decide_match(c, first["id"], True, ""))
    desk.as_("analyst", lambda c: cases.classify(c, cid, "vulnerability", True, ""))
    desk.as_("analyst", lambda c: clocks.set_awareness(c, cid, clock.now(), "A customer log shows the attack."))
    return cid


def test_an_undecided_product_is_named_to_whoever_sends_and_approves(desk, at_t0):
    cid = undecided(desk)
    left = [m for m in desk.bundle(cid)["matches"] if m["status"] == "suggested"]
    r = desk.pending(cid)
    said = [k for k in r["checks"] if "decided yet" in k["message"]]
    assert left and len(said) == 1 and said[0]["severity"] == "warning" and left[0]["code"] in said[0]["message"]
    for m in left:
        desk.as_("analyst", lambda c, m=m: cases.decide_match(c, m["id"], False, "Not in this version."))
    assert not [k for k in desk.report(cid)["checks"] if "decided yet" in k["message"]]


def test_undecided_matches_are_escalated_while_the_clock_runs(desk):
    with clock.at(T0):
        cid = undecided(desk)
    with clock.at(T0 + timedelta(hours=3)):
        sweep(desk)
        assert not notices(desk, cid, "undecided")
    with clock.at(T0 + timedelta(hours=5)):
        sweep(desk)
        sweep(desk)
    got = notices(desk, cid, "undecided")
    assert "analyst" in {n["role"] for n in got} and "backup_analyst" in {d for n in got for d in n["duties"]}
    assert len(got) == len({n["email"] for n in got})


def test_a_case_of_a_blocked_person_reminds_every_analyst(desk, at_t0):
    cid = desk.case()
    analyst2(desk)
    with tenant_tx(desk.id) as ctx:
        ctx.run("UPDATE users SET disabled=true WHERE id=%s", desk.users["analyst"]["id"])
        assert ctx.one("SELECT 1 FROM users WHERE id=ANY(%s) AND role='analyst'", clocks.recipients(ctx, cid, "team"))


def test_urgent_cases_come_before_cases_without_a_clock(desk, at_t0):
    timed = desk.case()
    for title in ("Later one", "Later two"):
        desk.as_("analyst", lambda c, title=title: cases.open_case(c, title))
    assert desk.as_("analyst", cases.board)[0]["id"] == timed


def test_the_analyst_hears_when_an_approver_changes_the_words(desk, at_t0):
    cid = desk.case()
    r = desk.pending(cid)
    desk.as_("approver", lambda c: reports.edit_field(c, r["id"], "title", "Another title"))
    assert [n["role"] for n in notices(desk, cid, "reworded")] == ["analyst"]


def test_an_earlier_rejection_is_named_and_reasons_end_with_one_full_stop(desk):
    cid = desk.case()
    r = desk.pending(cid)
    desk.as_("approver", lambda c: reports.reject(c, r["id"], "wrong_fact", "Check the product list.", []))
    desk.as_("analyst", lambda c: reports.edit_field(c, r["id"], "title", "Another title"))
    desk.as_("analyst", lambda c: reports.submit(c, r["id"]))
    assert [n for n in notices(desk, cid, "approval") if "had rejected it: Check the product list." in n["message"]]
    assert not [n for n in desk.rows("SELECT message FROM notices") if ".." in n["message"]]


def test_a_correction_shows_the_cases_it_speaks_against(desk, at_t0):
    one, two = desk.case(confirm=False, aware=False), desk.case(confirm=False, aware=False)
    cam = [next(m for m in desk.bundle(c)["matches"] if m["code"] == "CAM-5") for c in (one, two)]
    desk.as_("analyst", lambda c: cases.decide_match(c, cam[0]["id"], True, ""))
    desk.as_("analyst", lambda c: cases.decide_match(c, cam[1]["id"], False, "Another part.", "other_part"))
    x = desk.rows("SELECT * FROM corrections WHERE kind='not_same'")[0]
    assert x["statement"] == f"{cam[1]['component_name']} is not {cam[1]['package_name']}"
    assert desk.bundle(one)["ref"] in " ".join(desk.as_("approver", lambda c: learning.against(c, x)))


# ---------------------------------------------------------------- the API
def test_loading_pages_does_not_block_signing_in(desk):
    LIMITER.hits.clear()
    c, u = TestClient(app), desk.users["analyst"]
    assert {c.get("/api/me").status_code for _ in range(320)} == {401, 429}
    who = {"organisation": desk.slug, "email": u["email"]}
    assert c.post("/api/login", json=who | {"password": PASSWORD}).status_code == 200
    got = [c.post("/api/login", json={"organisation": "none", "email": "x@y.example", "password": "wrong"}) for _ in range(11)]
    assert got[-1].status_code == 429 and "sign in" in got[-1].json()["error"]
    assert c.post("/api/login", json=who | {"password": PASSWORD}).status_code == 200
    LIMITER.hits.clear()


def test_signing_in_from_another_site_is_refused(desk):
    r = TestClient(app).post("/api/login", json={"organisation": desk.slug, "email": desk.users["analyst"]["email"], "password": PASSWORD}, headers={"origin": "https://evil.example"})
    assert r.status_code == 403


def test_refusals_are_in_plain_words(desk):
    c, cid = client_for(desk, "analyst"), desk.case(confirm=False, aware=False)
    assert c.post(f"/api/signals/{cid}/dismiss", json={"reason": "Not ours at all"}).status_code == 404
    said = [c.post("/api/cases", json={"title": "x" * 30_000}), c.post("/api/cases", json={}), c.post(f"/api/cases/{cid}/awareness", json={"aware_at": "soon", "evidence": "A customer log."})]
    assert {r.status_code for r in said} == {422}
    assert not [r.json()["error"] for r in said if any(w in r.json()["error"].lower() for w in ("string", "field required", "should", "iso"))]
    rid = desk.pending(desk.case())["id"]
    assert client_for(desk, "approver").post(f"/api/reports/{rid}/approve", json={"content_hash": "0" * 64}).status_code == 422


# ---------------------------------------------------------------- proof
CHANGES = ["reports SET approved_at=approved_at - interval '1 hour' WHERE status='filed'", "reports SET approved_by=(SELECT id FROM users u WHERE u.tenant_id=reports.tenant_id AND name='Second Approver') WHERE status='filed'", "reports SET submitted_by=NULL WHERE status='filed'",
           "clocks SET due_at=due_at + interval '1 day' WHERE stage='notification'", "clocks SET state='met' WHERE stage='notification'", "clocks SET met_at=met_at - interval '1 hour' WHERE stage='early_warning'",
           "cases SET kind='incident'", "cases SET status='closed'", "cases SET csirt_country='FR'", "cases SET title='Other'", "matches SET status='rejected' WHERE status='confirmed'", "matches SET decided_by=NULL WHERE status='confirmed'",
           "documents SET body='Other'", "signals SET status='dismissed'", "contradictions SET decision='next_report'", "contradictions SET filed_value='\"x\"'", "users SET role='approver' WHERE email LIKE 'new-%%'", "awareness SET evidence='Something else entirely'"]


def busy(desk):
    cid = desk.case()
    desk.as_("analyst", lambda c: cases.add_document(c, cid, "note", "Note", "Text", "", clock.now()))
    with tenant_tx(desk.id) as ctx:
        cases.add_signal(ctx, source="ticket", key="t1", title="Ticket", body="Text")
    client_for(desk, "tenant_admin").post("/api/admin/users", json={"email": f"new-{desk.slug}@x.example", "name": "New", "role": "analyst", "password": "a-long-test-pass-phrase-1"}).raise_for_status()
    desk.filed(cid)
    desk.as_("analyst", lambda c: facts.set_by_person(c, cid, "member_states_added", ["NL"], source="Order"))
    return cid


@pytest.mark.parametrize("sql", CHANGES)
def test_a_change_to_any_recorded_table_is_found(desk, sql):
    busy(desk)
    assert verified(desk)["problems"] == []
    with psycopg.connect(ADMIN.rsplit("/", 1)[0] + "/" + DB, autocommit=True) as c, c.transaction():
        c.execute("SET LOCAL session_replication_role = replica")
        table = sql.split()[0]
        assert c.execute(f"UPDATE {sql}{' AND' if ' WHERE ' in sql else ' WHERE'} {table}.tenant_id=%s", (desk.id,)).rowcount
    assert not verified(desk)["ok"]


@pytest.mark.parametrize("change", ["other", "gone"])
def test_a_changed_or_lost_proof_file_is_found(desk, change):
    cid = desk.case()
    desk.filed(cid)
    f = desk.rows("SELECT x.id, x.path FROM filings f JOIN files x ON x.id=f.proof_file_id")[0]
    path = settings().data_dir / f["path"]
    path.unlink() if change == "gone" else path.write_bytes(b"other")
    assert any("proof file" in p["problem"] for p in verified(desk)["problems"])
    c = client_for(desk, "auditor")
    assert c.get(f"/api/files/{f['id']}").status_code == (404 if change == "gone" else 400)
    assert c.get(f"/api/cases/{cid}/evidence-pack").status_code == 200


def test_a_reworked_pack_is_found_even_with_a_new_manifest(desk, tmp_path):
    cid = busy(desk)
    raw = client_for(desk, "auditor").get(f"/api/cases/{cid}/evidence-pack").content
    zipfile.ZipFile(io.BytesIO(raw)).extractall(tmp_path / "good")

    def check(folder):
        return subprocess.run([sys.executable, "-I", str(folder / "verify.py")], capture_output=True, text=True)  # noqa: S603

    ok = check(tmp_path / "good")
    assert ok.returncode == 0, ok.stdout + ok.stderr
    entry = json.loads(desk.rows("SELECT payload FROM ledger WHERE action='evidence.exported'")[0]["payload"])
    assert entry["manifest_sha256"] in ok.stdout and entry["sha256"] == ledger.sha256(raw)

    def edit(name, change):
        def do(d: Path):
            p = d / name
            v = json.loads(p.read_text())
            change(v)
            p.write_text(json.dumps(v))
        return do

    def swap(d: Path):
        next((d / "proof").iterdir()).write_bytes(b"other")

    tricks = {
        "status": edit("reports/early_warning-r1.json", lambda r: r.update(status="draft")), "approver": edit("reports/early_warning-r1.json", lambda r: r.update(approved_by=r["submitted_by"])),
        "csirt": edit("case.json", lambda c: c.update(csirt_country="FR")), "clock": edit("case.json", lambda c: c["clocks"][0].update(state="met_late")), "aware": edit("case.json", lambda c: c["awareness"][0].update(aware_at="2020-01-01T00:00:00Z")),
        "match": edit("case.json", lambda c: c["matches"].pop()), "difference": edit("case.json", lambda c: c["differences"].clear()), "fact": edit("facts.json", lambda f: f[0].update(value="other")), "source": edit("sources.json", lambda s: s[0].update(body="other")),
        "proof": swap, "report gone": lambda d: (d / "reports/early_warning-r1.json").unlink(),
    }
    for name, trick in tricks.items():
        d = tmp_path / name
        shutil.copytree(tmp_path / "good", d)
        trick(d)
        m = json.loads((d / "manifest.json").read_text())
        m["files"] = {n: ledger.sha256((d / n).read_bytes()) for n in m["files"] if (d / n).exists()}
        (d / "manifest.json").write_text(json.dumps(m))
        got = check(d)
        assert got.returncode == 1 and "Traceback" not in got.stderr, f"{name}: {got.stdout}{got.stderr}"
    (tmp_path / "good" / "extra.txt").write_text("x")
    assert "extra.txt is not part" in check(tmp_path / "good").stdout


def test_a_full_story_verifies(desk, at_t0):
    all_filed(desk)
    assert verified(desk)["problems"] == []


def test_seconds_count_when_the_same_words_were_approved_twice(desk):
    """Filed for Germany, and half a minute later the same words are approved for France."""
    filed = T0 + timedelta(seconds=10)
    with clock.at(T0):
        cid = desk.case()
        csirt(desk, cid, "DE")
        r = desk.approved(cid)
    with clock.at(T0 + timedelta(seconds=20)):
        csirt(desk, cid, "FR")
        assert "changed from CERT-Bund" in desk.report(cid)["status_note"] and "same as before" in desk.report(cid)["status_note"]
    with clock.at(T0 + timedelta(seconds=30)):
        desk.as_("approver", lambda c: reports.approve(c, r["id"], r["content_hash"], "FR"))
        file(desk, desk.report(cid), filed, although_cancelled=True)
    assert desk.rows("SELECT locked_content FROM reports WHERE id=%s", r["id"])[0]["locked_content"]["csirt"] == "DE"
