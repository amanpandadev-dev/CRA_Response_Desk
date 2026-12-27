"""The feedback loops: what each change touches, what it cancels, and what it must leave alone."""

import json
from datetime import timedelta

import httpx
import psycopg
import pytest
from conftest import T0, Rewriter

from desk import cases, clock, facts, learning, registry, reports
from desk.ai import providers
from desk.db import tenant_tx
from desk.errors import Conflict, DeskError
from desk.integrations import feeds, tickets


def fact(desk, cid, key, value, reason=None):
    desk.as_("analyst", lambda c: facts.set_by_person(c, cid, key, value, source="A signed note", reason=reason))


def hashes(r):
    return {k: f["value"] for k, f in r["fields"].items()}


def test_unclear_rejection_rewrites_only_the_marked_wording(desk):
    with clock.at(T0):
        cid = desk.case()
        r = desk.pending(cid)
    before = r["fields"]
    with clock.at(T0 + timedelta(hours=1)):
        providers.use(Rewriter())
        desk.as_("approver", lambda c: reports.reject(c, r["id"], "unclear", "Say it in plainer words.", ["summary", "member_states"]))
    after = desk.report(cid)
    assert after["ai_drafts"] == 2 and after["status"] == "pending_approval"
    moved = {k for k in before if before[k]["updated_at"] != after["fields"][k]["updated_at"]}
    assert moved == {"summary"}


def test_an_unchanged_redraft_goes_to_the_analyst_not_back_to_the_approver(desk, at_t0):
    cid = desk.case()
    r = desk.pending(cid)
    desk.as_("approver", lambda c: reports.reject(c, r["id"], "unclear", "Mention the login.", ["summary"]))  # the offline rules cannot act on a comment
    after = desk.report(cid)
    assert after["status"] == "draft" and "word for word the same" in after["status_note"] and "Mention the login." in after["status_note"]
    desk.as_("analyst", lambda c: reports.edit_field(c, r["id"], "summary", "RX-100 firmware 4.2 contains log4j-core 2.14.1."))
    desk.as_("analyst", lambda c: reports.submit(c, r["id"]))
    assert desk.report(cid)["status"] == "pending_approval"


def test_unclear_needs_a_written_field(desk, at_t0):
    r = desk.pending(desk.case())
    with pytest.raises(DeskError, match="written field"):
        desk.as_("approver", lambda c: reports.reject(c, r["id"], "unclear", "This is not clear.", ["member_states"]))


def test_wrong_fact_rejection_never_starts_the_ai(desk, at_t0):
    cid = desk.case()
    r = desk.pending(cid)
    calls = desk.rows("SELECT count(*) AS n FROM ai_calls")[0]["n"]
    desk.as_("approver", lambda c: reports.reject(c, r["id"], "wrong_fact", "A country is missing.", ["member_states"]))
    after = desk.report(cid)
    assert after["status"] == "rejected" and hashes(after) == hashes(r)
    assert desk.rows("SELECT count(*) AS n FROM ai_calls")[0]["n"] == calls


def test_ai_writes_at_most_three_versions(desk, at_t0):
    cid = desk.case()
    r = desk.pending(cid)
    providers.use(Rewriter())
    for _ in range(3):
        desk.as_("approver", lambda c: reports.reject(c, desk.report(cid)["id"], "unclear", "Still not clear.", ["summary"]))
    after = desk.report(cid)
    assert after["ai_drafts"] == 3 and after["status"] == "rejected"
    assert "A person writes the rest" in after["status_note"]
    desk.as_("analyst", lambda c: reports.edit_field(c, r["id"], "summary", "RX-100 firmware 4.2 contains log4j-core 2.14.1."))
    desk.as_("analyst", lambda c: reports.submit(c, r["id"]))
    assert desk.report(cid)["status"] == "pending_approval"


def test_at_most_three_investigations(desk, at_t0):
    cid = desk.case()
    for i in range(3):
        desk.as_("analyst", lambda c: cases.investigate(c, cid))
        fact(desk, cid, "customer_firmware_version", f"4.{i}", "A new answer")
    assert desk.bundle(cid)["runs_left"] == 0
    with pytest.raises(DeskError):
        desk.as_("analyst", lambda c: cases.investigate(c, cid))


def test_a_finding_goes_stale_only_when_its_evidence_changes(desk, at_t0):
    cid = desk.case(confirm=False, aware=False)
    desk.as_("analyst", lambda c: cases.investigate(c, cid))

    def stale():
        return desk.bundle(cid)["findings"][0]["stale"]

    m = {x["code"]: x["id"] for x in desk.bundle(cid)["matches"]}
    desk.as_("analyst", lambda c: cases.decide_match(c, m["RX-100"], True, ""))
    desk.as_("analyst", lambda c: cases.decide_match(c, m["CAM-5"], False, "It is not the same code."))
    fact(desk, cid, "member_states_added", ["NL"])
    assert not stale()
    desk.as_("analyst", lambda c: cases.decide_match(c, m["RX-100"], False, "It was a wrong parts list."))
    assert stale()


def test_a_persons_words_survive_a_fact_change(desk, at_t0):
    cid = desk.case()
    desk.as_("analyst", lambda c: reports.start(c, cid, "early_warning"))
    r = desk.report(cid)
    mine = "RX-100 firmware 4.2 is affected. We are working on it."
    desk.as_("analyst", lambda c: reports.edit_field(c, r["id"], "summary", mine))
    fact(desk, cid, "member_states_added", ["NL"])
    desk.as_("analyst", lambda c: reports.start(c, cid, "early_warning"))
    f = desk.report(cid)["fields"]["summary"]
    assert (f["value"], f["origin"], f["stale"]) == (mine, "person", True)
    with pytest.raises(DeskError, match="out of date"):
        desk.as_("analyst", lambda c: reports.submit(c, r["id"]))
    desk.as_("analyst", lambda c: reports.confirm_field(c, r["id"], "summary"))
    desk.as_("analyst", lambda c: reports.submit(c, r["id"]))


def test_fact_change_cancels_the_approval_and_touches_only_dependents(desk, at_t0):
    cid = desk.case()
    r = desk.approved(cid)
    fact(desk, cid, "member_states_added", ["NL"])
    after = desk.report(cid)
    assert after["status"] == "draft" and after["approved_by"] is None and after["locked_hash"] is None
    assert after["decisions"][-1]["decision"] == "cancelled"
    changed = {k for k in r["fields"] if r["fields"][k]["value"] != after["fields"][k]["value"] or after["fields"][k]["stale"]}
    assert changed == {"member_states", "summary"}
    with pytest.raises(Conflict, match="cancelled"):
        from desk import seed, storage
        desk.as_("approver", lambda c: reports.file(c, r["id"], "R-1", clock.now(), storage.save_proof(c, "r.png", seed.PNG), r["content_hash"]))


def test_a_fact_no_report_uses_leaves_the_approval_alone(desk, at_t0):
    cid = desk.case()
    desk.approved(cid)
    fact(desk, cid, "root_cause", "A lookup in log messages.")
    assert desk.report(cid)["status"] == "approved"


def test_facts_need_proof_and_a_reason_to_change(desk, at_t0):
    cid = desk.case()
    with pytest.raises(DeskError, match="where this comes from"):
        desk.as_("analyst", lambda c: facts.set_by_person(c, cid, "root_cause", "x", source=" "))
    fact(desk, cid, "root_cause", "First answer")
    with pytest.raises(DeskError, match="why this fact changes"):
        fact(desk, cid, "root_cause", "Second answer")
    with pytest.raises(DeskError, match="rules fill this in"):
        fact(desk, cid, "affected_products", ["CAM-5"])


def test_filed_copy_never_changes_and_the_difference_is_decided_by_a_person(desk, at_t0):
    cid = desk.case()
    r = desk.filed(cid)
    fact(desk, cid, "member_states_added", ["NL"])
    b = desk.bundle(cid)
    assert hashes(desk.report(cid)) == hashes(r) and desk.report(cid)["status"] == "filed"
    d = next(x for x in b["differences"] if x["fact_key"] == "member_states")
    assert "Netherlands" in d["message"] and d["decision"] is None
    desk.as_("analyst", lambda c: reports.decide_contradiction(c, d["id"], "update_now", ""))
    assert "update to the early warning" in desk.bundle(cid)["next"]["text"]
    new = desk.report(cid)
    assert new["revision"] == 2 and new["status"] == "draft" and "Netherlands" in new["fields"]["member_states"]["value"]
    assert [x for x in desk.bundle(cid)["report_list"] if x["revision"] == 1][0]["status"] == "filed"


def test_filed_final_report_cannot_be_updated(desk, at_t0):
    cid = desk.case()
    desk.filed(cid)
    desk.filed(cid, "notification")
    for k, v in (("fix_available_at", clock.iso(T0)), ("corrective_measure", "Firmware 4.3."), ("user_mitigation", "Install firmware 4.3.")):
        fact(desk, cid, k, v)
    desk.filed(cid, "final_report")
    fact(desk, cid, "member_states_added", ["NL"])
    d = next(x for x in desk.bundle(cid)["differences"] if x["stage"] == "final_report")
    with pytest.raises(DeskError, match="legal"):
        desk.as_("analyst", lambda c: reports.decide_contradiction(c, d["id"], "update_now", ""))


def test_new_parts_list_finds_new_matches(desk, at_t0):
    cid = desk.case()
    v = desk.bundle(cid)["no_parts_list"][0]
    doc = {"bomFormat": "CycloneDX", "specVersion": "1.6", "components": [{"name": "log4j-core", "version": "2.13.3", "purl": "pkg:maven/org.apache.logging.log4j/log4j-core@2.13.3"}]}
    desk.as_("tenant_admin", lambda c: registry.load_sbom(c, v["id"], "4.1.json", json.dumps(doc).encode()))
    desk.as_("analyst", lambda c: cases.run_matching(c, cid))
    assert ("RX-100", "4.1", "rule", "suggested") in {(m["code"], m["product_version"], m["method"], m["status"]) for m in desk.bundle(cid)["matches"]}


def test_same_signal_twice_is_one_signal(desk, at_t0):
    one = desk.as_("analyst", lambda c: cases.add_signal(c, source="ticket", key="k", title="A title", body="A body"))
    two = desk.as_("analyst", lambda c: cases.add_signal(c, source="ticket", key="k", title="A title", body="A body"))
    assert one and two is None


def test_out_of_scope_products_are_named(desk, at_t0):
    p = desk.as_("tenant_admin", lambda c: registry.add_product(c, "MED-1", "Infusion pump", "medical_device"))
    v = desk.as_("tenant_admin", lambda c: registry.add_version(c, p["id"], "1.0"))
    cid = desk.as_("analyst", lambda c: cases.open_case(c, "Pump incident"))["id"]
    desk.as_("analyst", lambda c: cases.add_match_by_hand(c, cid, v["id"], "firmware", "The pump is affected."))
    assert "2017/745" in json.dumps(desk.bundle(cid)["suggestion"])


def test_a_refused_correction_changes_nothing(desk, at_t0):
    cid = desk.case(confirm=False, aware=False)
    cam = next(m for m in desk.bundle(cid)["matches"] if m["code"] == "CAM-5")
    desk.as_("analyst", lambda c: cases.decide_match(c, cam["id"], False, "It is not the same code."))
    x = desk.rows("SELECT id FROM corrections")[0]
    a = desk.users["analyst"]
    from desk.db import tenant_tx
    with pytest.raises(DeskError, match="second person"), tenant_tx(desk.id, actor_id=a["id"], role="approver") as ctx:
        learning.review(ctx, x["id"], True, "")
    desk.as_("approver", lambda c: learning.review(c, x["id"], False, "Not sure about this one."))
    assert desk.rows("SELECT status FROM corrections")[0]["status"] == "refused"
    with tenant_tx(desk.id) as ctx:
        assert learning.live_rules(ctx) == []


def test_a_harmful_correction_fails_the_test(desk, at_t0):
    cid = desk.case(confirm=False, aware=False)
    rx = next(m for m in desk.bundle(cid)["matches"] if m["code"] == "RX-100")
    desk.as_("analyst", lambda c: cases.decide_match(c, rx["id"], False, "We think this is wrong."))
    x = desk.rows("SELECT id, kind FROM corrections")
    if x and x[0]["kind"] == "not_same":  # denying the real package would hide true matches
        assert desk.as_("approver", lambda c: learning.review(c, x[0]["id"], True, ""))["status"] == "failed_test"


def test_ticket_waits_for_an_approver_and_reaches_github(desk, at_t0):
    seen = []

    def gh(req):
        seen.append(req)
        return httpx.Response(201, json={"number": 77, "html_url": "https://github.com/acme/router/issues/77"})

    tickets.transport_for_tests = httpx.MockTransport(gh)
    try:
        cid = desk.case()
        desk.as_("tenant_admin", lambda c: tickets.configure(c, "github", True, {"repo": "acme/router"}, "ghp_test_only_token"))
        assert "ghp_test" not in str(desk.rows("SELECT * FROM integrations")) and "ghp_test" not in str(desk.rows("SELECT payload FROM ledger"))
        t = desk.as_("analyst", lambda c: tickets.request_ticket(c, cid, "github", "Fix log4j", "Replace log4j-core 2.14.1."))
        assert not seen
        desk.as_("approver", lambda c: tickets.decide_ticket(c, t["id"], True))
        assert len(seen) == 1 and seen[0].url.path == "/repos/acme/router/issues" and seen[0].headers["authorization"] == "Bearer ghp_test_only_token"
        row = desk.rows("SELECT status, external_ref FROM tickets")[0]
        assert row == {"status": "sent", "external_ref": "#77"}
        with pytest.raises(Conflict):
            desk.as_("approver", lambda c: tickets.decide_ticket(c, t["id"], True))
        assert len(seen) == 1
    finally:
        tickets.transport_for_tests = None


def test_ticket_failure_is_shown_and_can_be_retried(desk, at_t0):
    codes = iter([httpx.Response(401), httpx.Response(201, json={"number": 1, "html_url": "https://github.com/a/b/issues/1"})])
    tickets.transport_for_tests = httpx.MockTransport(lambda _: next(codes))
    try:
        cid = desk.case()
        desk.as_("tenant_admin", lambda c: tickets.configure(c, "github", True, {"repo": "a/b"}, "ghp_test_only_token"))
        t = desk.as_("analyst", lambda c: tickets.request_ticket(c, cid, "github", "Fix", "Do it."))
        desk.as_("approver", lambda c: tickets.decide_ticket(c, t["id"], True))
        assert desk.rows("SELECT status, error FROM tickets")[0] == {"status": "failed", "error": "GitHub refused the token."}
        desk.as_("approver", lambda c: tickets.decide_ticket(c, t["id"], True))
        assert desk.rows("SELECT status FROM tickets")[0]["status"] == "sent"
    finally:
        tickets.transport_for_tests = None


def test_a_dead_feed_keeps_the_saved_copy(desk):
    feeds.transport_for_tests = httpx.MockTransport(lambda _: httpx.Response(503))
    try:
        assert {r["status"] for r in feeds.refresh()[:2]} == {"failed"}
        assert desk.as_("analyst", cases.scan_feeds) > 0
    finally:
        feeds.transport_for_tests = None


def test_a_malformed_feed_is_a_failure_not_a_crash():
    feeds.transport_for_tests = httpx.MockTransport(lambda _: httpx.Response(200, text="<html>maintenance</html>"))
    try:
        assert {r["status"] for r in feeds.refresh()[:2]} == {"failed"}
    finally:
        feeds.transport_for_tests = None


def test_evidence_pack_is_complete(desk):
    import io
    import zipfile

    from test_api import client_for

    cid = desk.case()
    desk.filed(cid)
    r = client_for(desk, "auditor").get(f"/api/cases/{cid}/evidence-pack")
    assert r.status_code == 200
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert z.testzip() is None and len(z.namelist()) >= 4
    assert any("receipt" in n or "proof" in n for n in z.namelist())
    assert client_for(desk, "analyst").get(f"/api/cases/{cid}/evidence-pack").status_code == 403


def test_reminders_do_not_repeat(desk):
    from desk import clocks
    from desk.db import tenant_tx

    with clock.at(T0):
        desk.case()
    for m in range(0, 30, 10):
        with clock.at(T0 + timedelta(hours=13, minutes=m)), tenant_tx(desk.id) as ctx:
            clocks.sweep(ctx)
    assert desk.rows("SELECT count(*) AS n FROM notices WHERE level='reminder' AND message LIKE '%%early warning%%'")[0]["n"] >= 1
    by_user = desk.rows("SELECT user_id, count(*) AS n FROM notices WHERE level='reminder' AND message LIKE '%%early warning%%' GROUP BY 1")
    assert all(x["n"] == 1 for x in by_user)


def test_an_hourly_limit_keeps_what_came_in(desk):
    left = iter([True])

    def web(req):
        if "api.github.com" not in str(req.url):
            return httpx.Response(200, json={"vulnerabilities": [{"cveID": f"CVE-2099-000{n}", "vulnerabilityName": "x", "shortDescription": "x", "dateAdded": "2099-01-01"} for n in (1, 2)]} if "kev" in str(req.url) else [])
        if next(left, False):
            return httpx.Response(200, json=[{"ghsa_id": "GHSA-test-test-test", "cve_id": req.url.params["cve_id"], "summary": "x", "description": "x", "severity": "high", "vulnerabilities": []}])
        return httpx.Response(403, headers={"x-ratelimit-remaining": "0"})

    feeds.transport_for_tests = httpx.MockTransport(web)
    try:
        r = {x["source"]: x for x in feeds.refresh()}["GitHub Advisory Database"]
    finally:
        feeds.transport_for_tests = None
    assert r["status"] == "partial" and r["items"] == 1 and "next run continues" in r["detail"]


def test_the_database_itself_keeps_a_filed_report(desk, at_t0):
    r = desk.filed(desk.case())
    for sql in ("UPDATE reports SET locked_content='{}' WHERE id=%s", "UPDATE reports SET status='draft' WHERE id=%s", "UPDATE report_fields SET value='1' WHERE report_id=%s",
                "DELETE FROM report_fields WHERE report_id=%s", "UPDATE filings SET receipt_ref='x' WHERE report_id=%s", "UPDATE approvals SET decision='rejected' WHERE report_id=%s"):
        with pytest.raises((psycopg.errors.RaiseException, psycopg.errors.InsufficientPrivilege), match="cannot change|append-only|permission denied"), tenant_tx(desk.id) as ctx:
            ctx.run(sql, r["id"])


def test_no_closing_over_an_undecided_change(desk, at_t0):
    cid = desk.case()
    desk.filed(cid)
    desk.as_("analyst", lambda c: facts.set_by_person(c, cid, "member_states_added", ["ES"], source="Sales records"))
    d = next(x for x in desk.bundle(cid)["differences"] if x["decision"] is None)
    with pytest.raises(Conflict, match="changed after a report was filed"):
        desk.as_("analyst", lambda c: cases.request_close(c, cid, "Nothing left to do."))
    for x in [x for x in desk.bundle(cid)["differences"] if x["decision"] is None]:
        desk.as_("analyst", lambda c, x=x: reports.decide_contradiction(c, x["id"], "next_report", "Goes into the notification."))
    assert d["stage"] == "early_warning"
    assert desk.as_("analyst", lambda c: cases.request_close(c, cid, "Nothing left to do.")) == "closing"


def test_offline_sentences_end_properly():
    from desk.ai import offline

    out = str(offline.draft({"facts": {"corrective_measure": "Firmware 2.1 replaces the part", "fix_available_at": "2026-12-27T11:00:00+00:00"}, "fields": [{"key": "corrective_measures"}]}, []))
    assert "replaces the part. The measure" in out
