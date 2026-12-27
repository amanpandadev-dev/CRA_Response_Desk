"""One test for each problem the first test round found."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import psycopg
import pytest
from conftest import ADMIN, DB, T0
from test_api import client_for

from desk import cases, clock, clocks, evidence, facts, jobs, ledger, matching, reports, seed, storage, worker
from desk.config import settings
from desk.db import tenant_tx
from desk.errors import Conflict, Denied, DeskError


def test_an_overdue_report_is_not_announced_as_due_soon(desk):
    with clock.at(T0):
        cid = desk.case()
    with clock.at(T0 + timedelta(hours=25)), tenant_tx(desk.id) as ctx:
        clocks.sweep(ctx)
    said = {n["message"] for n in desk.rows("SELECT message FROM notices WHERE case_id=%s AND message LIKE '%%early warning%%'", cid)}
    assert said and all("is overdue" in m for m in said)


@pytest.mark.parametrize("bad", ["a\x00b text", "a\ud800b text"])
def test_unsaveable_text_is_refused_not_a_crash(desk, bad):
    import json

    c = client_for(desk, "analyst")
    r = c.post("/api/cases", content=json.dumps({"title": bad}), headers={"content-type": "application/json"})
    assert r.status_code in (400, 422), r.text


def test_an_unknown_document_is_refused_not_a_crash(desk):
    cid = desk.case()
    r = client_for(desk, "analyst").post(f"/api/cases/{cid}/facts", json={"key": "corrective_measure", "value": "Firmware 4.3", "source": "Note", "document_id": str(cid)})
    assert r.status_code == 400, r.text


def test_an_interrupted_job_is_taken_up_again_soon(desk, monkeypatch):
    monkeypatch.setattr(worker, "defer_job", lambda *_: None)
    settings().jobs_inline = False
    cid = desk.as_("analyst", lambda c: cases.open_case(c, "Log4Shell on RX-100", "CVE-2021-44228"))["id"]
    now = clock.now()
    with tenant_tx(desk.id) as ctx:
        ctx.run("UPDATE ai_jobs SET status='running', attempts=1, started_at=%s, heartbeat_at=%s", now, now)
    with clock.at(now + timedelta(seconds=30)), tenant_tx(desk.id) as ctx:
        jobs.recover(ctx)
        assert ctx.one("SELECT status FROM ai_jobs WHERE case_id=%s", cid)["status"] == "running"
    settings().jobs_inline = True
    with clock.at(now + timedelta(seconds=70)), tenant_tx(desk.id) as ctx:
        assert jobs.recover(ctx) == 1
        j = ctx.one("SELECT status, message FROM ai_jobs WHERE case_id=%s", cid)
        assert j["status"] == "queued" and "interrupted" in j["message"]
    assert desk.rows("SELECT status FROM ai_jobs WHERE case_id=%s", cid)[0]["status"] == "done"


def test_many_support_grants_at_once_do_not_block_each_other(desk):
    c = client_for(desk, "tenant_admin")
    with ThreadPoolExecutor(20) as pool:
        got = list(pool.map(lambda _: c.post("/api/admin/support-grants", json={"operator_email": "nobody@platform.example", "reason": "testing", "hours": 1}).status_code, range(20)))
    assert set(got) == {400}


# ---------------------------------------------------------------- who may approve
def acting(desk, who, role, fn, duties=()):
    u = desk.users[who]
    with tenant_tx(desk.id, actor=u["name"], actor_id=u["id"], role=role, duties=duties) as ctx:
        return fn(ctx)


def analyst2(desk):
    with tenant_tx(desk.id) as ctx:
        desk.users["analyst2"] = ctx.one("INSERT INTO users (email, name, role, duties, password_hash) VALUES (%s,'Second Analyst','analyst','{}','x') RETURNING *", f"a2@{desk.slug}.example")


@pytest.mark.parametrize("work", ["words", "fact"])
def test_whoever_worked_on_it_cannot_approve_it_later(desk, at_t0, work):
    analyst2(desk)
    cid = desk.case()
    desk.as_("analyst", lambda c: reports.start(c, cid, "early_warning"))
    r = desk.report(cid)
    if work == "words":
        desk.as_("analyst2", lambda c: reports.edit_field(c, r["id"], "title", "RX-100 is affected"))
    else:
        desk.as_("analyst2", lambda c: facts.set_by_person(c, cid, "root_cause", "A lookup.", source="Note"))
    desk.as_("analyst", lambda c: reports.submit(c, r["id"]))
    r = desk.report(cid)
    with pytest.raises(Denied, match="prepared"):
        acting(desk, "analyst2", "approver", lambda c: reports.approve(c, r["id"], r["content_hash"]))
    desk.as_("approver", lambda c: reports.edit_field(c, r["id"], "title", "RX-100 is affected by a flaw"))  # an approver's own wording is allowed
    desk.as_("approver", lambda c: reports.approve(c, r["id"], desk.report(cid)["content_hash"]))


# ---------------------------------------------------------------- reports that lack something
def fix(desk, cid, at, *, measure=True):
    rows = [("fix_available_at", clock.iso(at))] + ([("corrective_measure", "Firmware 4.3 replaces the part."), ("user_mitigation", "Install firmware 4.3.")] if measure else [])
    for k, v in rows:
        desk.as_("analyst", lambda c, k=k, v=v: facts.set_by_person(c, cid, k, v, source="Release note"))


def test_a_final_report_needs_the_measure_and_the_advice(desk, at_t0):
    cid = desk.case()
    desk.filed(cid)
    desk.filed(cid, "notification")
    fix(desk, cid, T0, measure=False)
    desk.as_("analyst", lambda c: reports.start(c, cid, "final_report"))
    r = desk.report(cid, "final_report")
    assert r["fields"]["corrective_measures"]["value"] is None and r["fields"]["user_actions"]["value"] is None
    desk.as_("analyst", lambda c: reports.edit_field(c, r["id"], "corrective_measures", "We fixed it."))
    desk.as_("analyst", lambda c: reports.edit_field(c, r["id"], "user_actions", "Update."))
    with pytest.raises(DeskError, match="nobody has recorded"):
        desk.as_("analyst", lambda c: reports.submit(c, r["id"]))


def test_an_unchanged_report_needs_a_reason_to_come_back(desk, at_t0):
    cid = desk.case()
    r = desk.pending(cid)
    desk.as_("approver", lambda c: reports.reject(c, r["id"], "wrong_fact", "The country list is wrong.", ["member_states"]))
    with pytest.raises(Conflict, match="Nothing has changed"):
        desk.as_("analyst", lambda c: reports.submit(c, r["id"]))
    with clock.at(T0 + timedelta(minutes=5)):
        desk.as_("analyst", lambda c: reports.submit(c, r["id"], "Sales confirmed the list."))
    assert "Sales confirmed the list." in desk.report(cid)["status_note"]
    assert desk.rows("SELECT 1 FROM notices WHERE message LIKE '%%unchanged%%Sales confirmed%%'")


def test_a_text_somebody_else_changed_is_not_overwritten(desk, at_t0):
    cid = desk.case()
    desk.as_("analyst", lambda c: reports.start(c, cid, "early_warning"))
    r = desk.report(cid)
    first = r["fields"]["title"]["value"]
    desk.as_("analyst", lambda c: reports.edit_field(c, r["id"], "title", "One", first))
    with pytest.raises(Conflict, match="changed this text"):
        desk.as_("analyst", lambda c: reports.edit_field(c, r["id"], "title", "Two", first))
    assert desk.report(cid)["fields"]["title"]["value"] == "One"


# ---------------------------------------------------------------- deadlines
def test_a_filing_is_judged_again_when_awareness_moves(desk):
    with clock.at(T0):
        cid = desk.case()
    with clock.at(T0 + timedelta(hours=23)):
        desk.filed(cid)
        desk.as_("analyst", lambda c: clocks.set_awareness(c, cid, T0 - timedelta(hours=5), "The first ticket came in earlier."))
        state = desk.rows("SELECT state, due_at FROM clocks WHERE stage='early_warning'")[0]
        assert state == {"state": "met_late", "due_at": T0 + timedelta(hours=19)}
        assert desk.rows("SELECT 1 FROM notices WHERE level='late'")
        a = desk.rows("SELECT id FROM awareness WHERE status='pending'")[0]["id"]
        desk.as_("approver", lambda c: clocks.decide_awareness(c, a, False, "That was another device."))
        assert desk.rows("SELECT state FROM clocks WHERE stage='early_warning'")[0]["state"] == "met"


def test_a_final_report_is_judged_again_when_the_fix_date_moves(desk):
    with clock.at(T0):
        cid = desk.case()
        desk.filed(cid)
        desk.filed(cid, "notification")
        fix(desk, cid, T0)
    with clock.at(T0 + timedelta(days=13)):
        desk.filed(cid, "final_report")
        desk.as_("analyst", lambda c: facts.set_by_person(c, cid, "fix_available_at", clock.iso(T0 - timedelta(days=3)), source="Release note", reason="Wrong date"))
    assert desk.rows("SELECT state FROM clocks WHERE stage='final_report'")[0]["state"] == "met_late"


def test_an_earlier_time_replaces_a_waiting_later_one(desk):
    with clock.at(T0):
        cid = desk.case()

        def move(hours):
            return desk.as_("analyst", lambda c: clocks.set_awareness(c, cid, T0 - timedelta(hours=hours), "The ticket arrived earlier."))

        move(1)
        assert desk.rows("SELECT 1 FROM notices WHERE message LIKE '%%awareness time is waiting%%'")
        assert move(3) == "pending"
        with pytest.raises(Conflict, match="earlier time"):  # a later one would quietly win hours
            move(2)
        assert [r["aware_at"] for r in desk.rows("SELECT aware_at FROM awareness WHERE status='pending'")] == [T0 - timedelta(hours=3)]
        assert verified(desk)["ok"]


# ---------------------------------------------------------------- the authority
def csirt(desk, cid, country, reason="Their main office moved."):
    desk.as_("analyst", lambda c: cases.confirm_csirt(c, cid, country, reason))


def test_a_new_csirt_cancels_an_approval(desk, at_t0):
    cid = desk.case()
    csirt(desk, cid, "DE")
    r = desk.approved(cid)
    csirt(desk, cid, "FR")
    now = desk.report(cid)
    assert now["status"] == "pending_approval" and now["decisions"][-1]["decision"] == "cancelled"
    assert desk.rows("SELECT 1 FROM notices WHERE message LIKE '%%Do not file the old copy%%'")
    with pytest.raises(Conflict, match="cancelled"):
        file(desk, r, clock.now())
    with pytest.raises(Conflict, match="CSIRT changed"):
        desk.as_("approver", lambda c: reports.approve(c, r["id"], now["content_hash"], "DE"))


def test_a_new_csirt_after_filing_is_a_difference_and_the_packet_keeps_the_old_one(desk, at_t0):
    cid = desk.case()
    csirt(desk, cid, "DE")
    r = desk.filed(cid)
    csirt(desk, cid, "FR")
    assert [d["fact_key"] for d in desk.bundle(cid)["differences"]] == ["csirt_country"]
    assert "Germany" in desk.as_("approver", lambda c: evidence.packet(c, r["id"]))["csirt"]
    assert verified(desk)["ok"]


def test_the_csirt_comes_before_the_early_warning(desk, at_t0):
    cid = desk.case()
    assert "CSIRT" in desk.bundle(cid)["next"]["text"]
    csirt(desk, cid, "DE")
    assert "early warning" in desk.bundle(cid)["next"]["text"]


def test_all_matches_rejected_says_what_to_do(desk, at_t0):
    cid = desk.case(confirm=False, aware=False)
    for m in desk.bundle(cid)["matches"]:
        desk.as_("analyst", lambda c, m=m: cases.decide_match(c, m["id"], False, "Not in this product."))
    assert "No product is left" in desk.bundle(cid)["next"]["text"]


# ---------------------------------------------------------------- filing and closing
def file(desk, r, at, receipt="R-1", **more):
    return desk.as_("approver", lambda c: reports.file(c, r["id"], receipt, at, storage.save_proof(c, "r.png", seed.PNG), r["content_hash"], **more))


def all_filed(desk):
    cid = desk.case()
    desk.filed(cid)
    desk.filed(cid, "notification")
    fix(desk, cid, T0)
    desk.filed(cid, "final_report")
    return cid


def test_a_case_with_an_unfinished_update_does_not_just_close(desk, at_t0):
    cid = all_filed(desk)
    desk.as_("analyst", lambda c: facts.set_by_person(c, cid, "member_states_added", ["NL"], source="Order"))
    left = {d["stage"]: d["id"] for d in desk.bundle(cid)["differences"] if d["decision"] is None and d["fact_key"] == "member_states"}
    with pytest.raises(DeskError, match="No report follows"):
        desk.as_("analyst", lambda c: reports.decide_contradiction(c, left["notification"], "next_report", ""))
    desk.as_("analyst", lambda c: reports.decide_contradiction(c, left["early_warning"], "update_now", ""))
    for d in desk.bundle(cid)["differences"]:
        if d["decision"] is None:
            desk.as_("analyst", lambda c, d=d: reports.decide_contradiction(c, d["id"], "outside", "Told the authority by phone."))
    assert desk.as_("analyst", lambda c: cases.request_close(c, cid, "All done here.")) == "closing"


def test_the_true_filing_time_can_be_recorded_after_a_change(desk):
    with clock.at(T0):
        cid = desk.case()
        csirt(desk, cid, "DE")
        r = desk.approved(cid)
    with clock.at(T0 + timedelta(hours=2)):  # filed on the platform at one hour, and the fact came in before it was recorded
        desk.as_("analyst", lambda c: facts.set_by_person(c, cid, "member_states_added", ["NL"], source="Order"))
        with pytest.raises(Conflict, match="cancelled"):
            file(desk, r, T0 + timedelta(hours=1))
        file(desk, r, T0 + timedelta(hours=1), although_cancelled=True)
        now = desk.report(cid)
        assert now["status"] == "filed" and now["content_hash"] == r["content_hash"] and "Netherlands" not in now["fields"]["member_states"]["value"]
        assert "member_states" in {d["fact_key"] for d in desk.bundle(cid)["differences"]}
        assert desk.rows("SELECT met_at FROM clocks WHERE stage='early_warning'")[0]["met_at"] == T0 + timedelta(hours=1)
        assert verified(desk)["ok"]


def test_the_same_receipt_with_other_details_is_refused(desk, at_t0):
    cid = desk.case()
    csirt(desk, cid, "DE")
    r = desk.approved(cid)
    file(desk, r, clock.now())
    file(desk, r, clock.now())
    with clock.at(T0 + timedelta(hours=1)), pytest.raises(Conflict, match="other details"):
        file(desk, r, clock.now())


# ---------------------------------------------------------------- learning
def test_a_rejected_version_does_not_hide_a_vulnerable_one():
    adv = [{"ecosystem": "maven", "name": "org.x:parselib", "range": "< 2.0"}]
    part = {"id": "p", "product_version_id": "v", "ecosystem": "maven", "name": "org.x:parselib-core", "version": "1.0"}
    rule = {"kind": "not_same", "component": part["name"], "package": adv[0]["name"], "scope": "version", "version": "3.0"}
    assert matching.evaluate([part], adv, [rule])["leftovers"]
    assert not matching.evaluate([part | {"version": "3.0"}], adv, [rule])["leftovers"]
    wide = matching.evaluate([part], adv, [rule | {"scope": "name"}])
    assert not wide["leftovers"] and [h["name"] for h in wide["hidden"]] == [part["name"]]


def test_what_a_correction_leaves_out_is_shown(desk, at_t0):
    from desk import learning

    cid = desk.case(confirm=False, aware=False)
    cam = next(m for m in desk.bundle(cid)["matches"] if m["code"] == "CAM-5")
    desk.as_("analyst", lambda c: cases.decide_match(c, cam["id"], False, "Another part.", "other_part"))
    desk.as_("approver", lambda c: learning.review(c, c.one("SELECT id FROM corrections")["id"], True, ""))
    second = desk.as_("analyst", lambda c: cases.open_case(c, "Follow-up", "CVE-2021-45046"))["id"]
    assert [x["code"] for x in desk.bundle(second)["left_out"]] == ["CAM-5"]


# ---------------------------------------------------------------- proof
def verified(desk):
    with tenant_tx(desk.id) as ctx:
        return ledger.verify(ctx.conn, desk.id)


@pytest.mark.parametrize("sql", ["UPDATE filings SET receipt_ref='FALSE'", "UPDATE filings SET filed_at=filed_at - interval '1 day'", "DELETE FROM filings", "UPDATE approvals SET decided_by=NULL", "DELETE FROM approvals",
                                 "UPDATE report_fields SET value='\"other\"' WHERE key='title'", "UPDATE reports SET locked_content=jsonb_set(locked_content, '{fields,title}', '\"other\"') WHERE status='filed'",
                                 "UPDATE reports SET locked_content=jsonb_set(locked_content, '{csirt}', '\"FR\"') WHERE status='filed'", "UPDATE reports SET status='draft' WHERE status='filed'",
                                 "UPDATE facts SET value='\"other\"' WHERE key='severity' AND superseded_at IS NULL", "UPDATE awareness SET aware_at=aware_at + interval '1 hour'"])
def test_a_record_changed_behind_the_app_is_found(desk, sql):
    desk.filed(desk.case())
    assert verified(desk) | {"head": 0, "entries": 0, "ai_calls": 0, "checkpoint": 0} == {"ok": True, "problems": [], "head": 0, "entries": 0, "ai_calls": 0, "checkpoint": 0}
    with psycopg.connect(ADMIN.rsplit("/", 1)[0] + "/" + DB, autocommit=True) as c, c.transaction():  # a superuser with triggers off
        c.execute("SET LOCAL session_replication_role = replica")
        table = sql.split()[2 if sql.startswith("DELETE") else 1]
        assert c.execute(sql + (" AND" if " WHERE " in sql else " WHERE") + f" {table}.tenant_id=%s", (desk.id,)).rowcount
    assert not verified(desk)["ok"]


def test_the_pack_can_be_checked_without_the_desk(desk, tmp_path):
    import io
    import subprocess
    import sys
    import zipfile

    cid = desk.case()
    r = desk.filed(cid)
    raw = client_for(desk, "auditor").get(f"/api/cases/{cid}/evidence-pack").content
    zipfile.ZipFile(io.BytesIO(raw)).extractall(tmp_path)

    def check():
        return subprocess.run(  # noqa: S603
            [sys.executable, "-I", str(tmp_path / "verify.py")], capture_output=True, text=True)

    ok = check()
    assert ok.returncode == 0 and "1 filed reports" in ok.stdout, ok.stdout + ok.stderr
    assert "+0" not in (tmp_path / "summary.html").read_text().split("<h2>Reports")[0]
    p = tmp_path / "ledger.jsonl"
    p.write_text(p.read_text().replace(r["filing"]["receipt_ref"], "OTHER"))
    assert check().returncode == 1


# ---------------------------------------------------------------- two people at once
def test_two_people_at_the_same_moment_both_get_an_answer(desk):
    cid = desk.case()
    desk.as_("analyst", lambda c: reports.start(c, cid, "early_warning"))
    rid = desk.report(cid)["id"]
    a, b = client_for(desk, "analyst"), client_for(desk, "analyst")
    with ThreadPoolExecutor(2) as pool:
        for n in range(12):
            one = pool.submit(a.put, f"/api/reports/{rid}/fields/title", json={"value": f"Title {n}"})
            two = pool.submit(b.post, f"/api/cases/{cid}/facts", json={"key": "member_states_added", "value": [["NL"], ["PL"]][n % 2], "source": "Order", "reason": "Another order"})
            assert (one.result().status_code, two.result().status_code) == (200, 200), (one.result().text, two.result().text)
    assert desk.report(cid)["fields"]["title"]["value"] == "Title 11"


def test_a_source_of_another_case_is_no_proof(desk, at_t0):
    one, two = desk.case(), desk.case()
    d = desk.as_("analyst", lambda c: cases.add_document(c, one, "note", "Note", "Text", "", clock.now()))["id"]
    with pytest.raises(DeskError, match="not part of the case"):
        desk.as_("analyst", lambda c: facts.set_by_person(c, two, "root_cause", "x", source="Note", document_id=d))


def test_entries_from_before_the_upgrade_raise_no_alarm(desk, at_t0, monkeypatch):
    """An older ledger has no hash of the whole locked copy, and none in rejections and cancellations."""
    real = ledger.append

    def old(conn, *a, payload, **k):
        return real(conn, *a, payload={x: v for x, v in payload.items() if x not in ("locked_sha256", "approved_by", "approved_at", "body_sha256", "document", "summary_sha256", "claims_sha256") and not (x == "content_hash" and ("reason" in payload))}, **k)

    monkeypatch.setattr(ledger, "append", old)
    cid = desk.case()
    r = desk.pending(cid)
    desk.as_("approver", lambda c: reports.reject(c, r["id"], "unclear", "Say it in one sentence.", ["summary"]))
    desk.as_("analyst", lambda c: reports.edit_field(c, r["id"], "summary", "RX-100 is affected."))
    desk.filed(desk.case())
    assert not [e for e in desk.rows("SELECT payload FROM ledger") if "locked_sha256" in str(e["payload"])]
    assert verified(desk)["problems"] == []
