"""The worked example from the requirements, end to end."""

from datetime import timedelta

from conftest import T0

from desk import cases, clock, clocks, facts, reports


def test_acme_example(desk):
    with clock.at(T0):
        s1 = desk.as_("analyst", lambda c: (cases.scan_feeds(c), c.one("SELECT id FROM signals WHERE cve='CVE-2021-44228'"))[1])["id"]
        s2 = desk.as_("analyst", lambda c: cases.add_signal(c, source="ticket", key="t1", title="Strange login on RX-100", body="Our RX-100 shows an unknown admin login at 02:14. Nobody was working."))["id"]
        cid = desk.as_("analyst", lambda c: cases.open_case(c, "Log4Shell on RX-100", "CVE-2021-44228", [s1, s2]))["id"]
    b = desk.bundle(cid)
    got = {(m["code"], m["product_version"], m["method"], m["status"]) for m in b["matches"]}
    assert got == {("RX-100", "4.2", "rule", "suggested"), ("CAM-5", "2.0", "ai", "suggested")}
    assert [x["version"] for x in b["no_parts_list"]] == ["4.1"]

    with clock.at(T0 + timedelta(minutes=3)):
        desk.as_("analyst", lambda c: cases.investigate(c, cid))
    f = desk.bundle(cid)["findings"][0]
    assert f["conclusion"] == "exploited" and f["complete"]
    assert f["claims"][0]["quote"] == "Our RX-100 shows an unknown admin login at 02:14."
    assert "Which firmware version did this customer have?" in f["questions"]
    assert {t["lookup"] for t in f["trace"]} == {"search_case_texts", "read_parts_list", "look_up_vulnerability", "count_affected_units", "read_past_matches"}

    with clock.at(T0 + timedelta(minutes=40)):
        desk.as_("analyst", lambda c: facts.set_by_person(c, cid, "customer_firmware_version", "4.2", source="Reply from support"))
        assert desk.bundle(cid)["findings"][0]["stale"]
        desk.as_("analyst", lambda c: cases.investigate(c, cid))
    f = desk.bundle(cid)["findings"][0]
    assert f["run_no"] == 2 and "Which firmware version did this customer have?" not in f["questions"]

    with clock.at(T0 + timedelta(minutes=50)):
        for m in desk.bundle(cid)["matches"]:
            ok = m["code"] == "RX-100"
            desk.as_("analyst", lambda c, m=m, ok=ok: cases.decide_match(c, m["id"], ok, "" if ok else "The bridge does not contain the faulty code."))
        desk.as_("analyst", lambda c: cases.classify(c, cid, "vulnerability", True, ""))
        desk.as_("analyst", lambda c: cases.confirm_csirt(c, cid, "DE", ""))

    aware = T0 + timedelta(hours=1)
    with clock.at(aware):
        desk.as_("analyst", lambda c: clocks.set_awareness(c, cid, aware, "Support confirmed firmware 4.2 at the customer."))
    due = {k["stage"]: k["due_at"] for k in desk.rows("SELECT stage, due_at FROM clocks WHERE case_id=%s", cid)}
    assert due == {"early_warning": aware + timedelta(hours=24), "notification": aware + timedelta(hours=72)}

    with clock.at(aware + timedelta(minutes=2)):
        desk.as_("analyst", lambda c: reports.start(c, cid, "early_warning"))
        r = desk.report(cid)
        assert r["fields"]["member_states"]["value"] == "Germany, France" and r["ai_check_done"]
        assert not [x for x in r["checks"] if x["severity"] == "blocker"]
        desk.as_("analyst", lambda c: reports.submit(c, r["id"]))
    with clock.at(aware + timedelta(hours=1)):
        desk.as_("approver", lambda c: reports.reject(c, r["id"], "wrong_fact", "We also sell through a Dutch reseller.", ["member_states"]))
    assert desk.report(cid)["status"] == "rejected"

    before = desk.report(cid)["fields"]
    with clock.at(aware + timedelta(minutes=75)):
        desk.as_("analyst", lambda c: facts.set_by_person(c, cid, "member_states_added", ["NL"], source="Reseller order 5512"))
        r = desk.report(cid)
        assert r["fields"]["member_states"]["value"] == "Germany, France, Netherlands"  # rules fill it at once
        assert r["to_write"] == ["summary"]                                              # and only this wording is out of date
        desk.as_("analyst", lambda c: reports.start(c, cid, "early_warning"))
    r = desk.report(cid)
    assert {k for k in before if before[k]["value"] != r["fields"][k]["value"]} == {"member_states", "summary"}
    assert r["status"] == "pending_approval"  # back with the approver, who still has to decide

    with clock.at(aware + timedelta(minutes=80)):
        desk.as_("approver", lambda c: reports.approve(c, r["id"], r["content_hash"]))
    from desk import seed, storage
    with clock.at(aware + timedelta(minutes=105)):
        desk.as_("approver", lambda c: reports.file(c, r["id"], "SRP-1", clock.now(), storage.save_proof(c, "receipt.png", seed.PNG), r["content_hash"]))
    assert desk.rows("SELECT state FROM clocks WHERE case_id=%s AND stage='early_warning'", cid)[0]["state"] == "met"

    with clock.at(aware + timedelta(hours=54)):
        desk.filed(cid, "notification")
    with clock.at(aware + timedelta(days=4)):  # firmware 4.1 turns out to be affected too
        v41 = desk.bundle(cid)["no_parts_list"][0]["id"]
        filed = {s: desk.report(cid, s)["content_hash"] for s in ("early_warning", "notification")}
        desk.as_("analyst", lambda c: cases.add_match_by_hand(c, cid, v41, "log4j-core", "Engineering found it in firmware 4.1."))
    b = desk.bundle(cid)
    assert {s: desk.report(cid, s)["content_hash"] for s in filed} == filed
    assert {(d["stage"], d["fact_key"]) for d in b["differences"]} >= {("early_warning", "affected_products"), ("notification", "affected_products"), ("early_warning", "member_states")}

    fix = aware + timedelta(days=7, hours=2)
    with clock.at(fix + timedelta(hours=1)):
        for k, v in (("fix_available_at", clock.iso(fix)), ("corrective_measure", "Firmware 4.3 replaces the affected part."), ("user_mitigation", "Install firmware 4.3 from the admin page.")):
            desk.as_("analyst", lambda c, k=k, v=v: facts.set_by_person(c, cid, k, v, source="Release note 4.3"))
        assert desk.rows("SELECT due_at FROM clocks WHERE case_id=%s AND stage='final_report'", cid)[0]["due_at"] == fix + timedelta(days=14)
        desk.filed(cid, "final_report")
        assert not [d for d in desk.bundle(cid)["differences"] if d["decision"] is None]  # the final report states every changed fact
        desk.approved(cid, "user_advisory")
        assert desk.as_("analyst", lambda c: cases.request_close(c, cid, "All reports are filed.")) == "closed"


def test_learning_from_the_cam5_correction(desk, at_t0):
    from desk import learning

    cid = desk.case(confirm=False, aware=False)
    cam = next(m for m in desk.bundle(cid)["matches"] if m["code"] == "CAM-5")
    desk.as_("analyst", lambda c: cases.decide_match(c, cam["id"], False, "The bridge does not contain the faulty code.", "other_part"))
    x = desk.rows("SELECT * FROM corrections")[0]
    assert (x["kind"], x["status"], x["statement"]) == ("not_same", "proposed", "org.slf4j:log4j-over-slf4j is not org.apache.logging.log4j:log4j-core")
    out = desk.as_("approver", lambda c: learning.review(c, x["id"], True, ""))
    assert out["status"] == "live"
    assert out["metric_after"]["precision"] > out["metric_before"]["precision"] and out["metric_after"]["recall"] >= out["metric_before"]["recall"]
    second = desk.as_("analyst", lambda c: cases.open_case(c, "Follow-up advisory", "CVE-2021-45046"))["id"]
    assert {m["code"] for m in desk.bundle(second)["matches"]} == {"RX-100"}
