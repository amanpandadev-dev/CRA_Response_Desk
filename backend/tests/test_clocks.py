"""Deadlines with frozen time: zones, daylight saving, weekends, month ends, escalation."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from conftest import T0

from desk import cases, clock, clocks, facts, reports
from desk.errors import DeskError

BERLIN = ZoneInfo("Europe/Berlin")


def hours(a, b):
    return (b.astimezone(UTC) - a.astimezone(UTC)).total_seconds() / 3600


@pytest.mark.parametrize("start", [
    datetime(2026, 3, 28, 12, 0, tzinfo=BERLIN),   # the night that loses an hour
    datetime(2026, 10, 24, 12, 0, tzinfo=BERLIN),  # the night that gains an hour
    datetime(2026, 12, 25, 23, 59, tzinfo=BERLIN),  # a holiday before a weekend
    datetime(2028, 2, 28, 12, 0, tzinfo=UTC), datetime(2026, 7, 1, 8, 0, tzinfo=ZoneInfo("America/New_York"))])
def test_24_hours_are_24_hours(start):
    assert hours(start, clocks.due({"hours": 24}, start)) == 24
    assert hours(start, clocks.due({"hours": 72}, start)) == 72
    assert hours(start, clocks.due({"days": 14}, start)) == 336


@pytest.mark.parametrize("start,end", [((2026, 1, 31), (2026, 2, 28)), ((2028, 1, 31), (2028, 2, 29)), ((2026, 12, 15), (2027, 1, 15)), ((2026, 3, 31), (2026, 4, 30))])
def test_one_month(start, end):
    assert clocks.due({"months": 1}, datetime(*start, 10, 30, tzinfo=UTC)) == datetime(*end, 10, 30, tzinfo=UTC)


def clock_rows(desk, cid):
    return {k["stage"]: k for k in desk.rows("SELECT * FROM clocks WHERE case_id=%s", cid)}


def test_no_clock_without_awareness_and_no_awareness_from_ai(desk, at_t0):
    cid = desk.case(aware=False)
    desk.as_("analyst", lambda c: cases.investigate(c, cid))
    assert clock_rows(desk, cid) == {} and not desk.rows("SELECT * FROM awareness")


def test_awareness_rules(desk, at_t0):
    cid = desk.case(aware=False)
    for at, why, part in ((T0 + timedelta(hours=1), "Long enough evidence", "future"), (T0, "short", "certain"), (T0.replace(tzinfo=None), "Long enough evidence", "time zone")):
        with pytest.raises(DeskError, match=part):
            desk.as_("analyst", lambda c, at=at, why=why: clocks.set_awareness(c, cid, at, why))


def test_moving_awareness_earlier_counts_at_once_and_later_waits(desk):
    with clock.at(T0):
        cid = desk.case()
        assert desk.as_("analyst", lambda c: clocks.set_awareness(c, cid, T0 - timedelta(hours=5), "The ticket was read five hours earlier.")) == "pending"
        assert clock_rows(desk, cid)["early_warning"]["due_at"] == T0 + timedelta(hours=19)
        p = desk.rows("SELECT id FROM awareness WHERE status='pending'")[0]["id"]
        desk.as_("approver", lambda c: clocks.decide_awareness(c, p, True, ""))
        assert clock_rows(desk, cid)["early_warning"]["due_at"] == T0 + timedelta(hours=19)
        desk.as_("analyst", lambda c: clocks.set_awareness(c, cid, T0 - timedelta(hours=1), "Certainty came only with the log file."))
        assert clock_rows(desk, cid)["early_warning"]["due_at"] == T0 + timedelta(hours=19)  # the earlier time still counts
        p = desk.rows("SELECT id FROM awareness WHERE status='pending'")[0]["id"]
        desk.as_("approver", lambda c: clocks.decide_awareness(c, p, True, ""))
        assert clock_rows(desk, cid)["early_warning"]["due_at"] == T0 + timedelta(hours=23)


def test_escalation_ladder_fires_once_each_and_never_files(desk):
    with clock.at(T0):
        cid = desk.case()
    seen = []
    for h in (1, 12, 12.1, 18, 22, 23, 24, 30):
        with clock.at(T0 + timedelta(hours=h)):
            desk.as_("analyst", lambda c: None)
            from desk.db import tenant_tx
            with tenant_tx(desk.id) as ctx:
                clocks.sweep(ctx)
        seen.append(sorted(clock_rows(desk, cid)["early_warning"]["fired"]))
    assert seen == [[], ["reminder"], ["reminder"], ["backup", "reminder"], ["backup", "manager", "reminder"], ["backup", "manager", "reminder"], ["backup", "manager", "overdue", "reminder"], ["backup", "manager", "overdue", "reminder"]]
    k = clock_rows(desk, cid)
    assert k["early_warning"]["state"] == "overdue" and k["notification"]["state"] == "running"
    assert desk.rows("SELECT count(*) AS n FROM reports WHERE status IN ('approved','filed')")[0]["n"] == 0
    n = desk.rows("SELECT level, count(*) AS n FROM notices WHERE message LIKE '%%early warning%%' GROUP BY level")
    assert {x["level"] for x in n} == {"reminder", "backup", "manager", "overdue"}


def test_undecided_awareness_escalates(desk):
    from desk.db import tenant_tx

    with clock.at(T0):
        desk.case(aware=False)
    for h, want in ((3, 0), (4, 1), (9, 1)):
        with clock.at(T0 + timedelta(hours=h)), tenant_tx(desk.id) as ctx:
            clocks.sweep(ctx)
        assert desk.rows("SELECT count(*) AS n FROM ledger WHERE action='awareness.escalated'")[0]["n"] == want


def test_fix_question_repeats_on_working_days_only(desk):
    from desk.db import tenant_tx

    with clock.at(T0):  # Monday
        cid = desk.case()
        desk.filed(cid)
        desk.filed(cid, "notification")
    for day in range(8):
        for h in (1, 5):
            with clock.at(T0 + timedelta(days=day, hours=h)), tenant_tx(desk.id) as ctx:
                clocks.sweep(ctx)
    assert desk.rows("SELECT count(*) AS n FROM notices WHERE level='fix'")[0]["n"] == 6


def test_final_report_clock_for_vulnerability_and_incident(desk):
    with clock.at(T0):
        cid = desk.case()
        assert "final_report" not in clock_rows(desk, cid)
        with pytest.raises(DeskError, match="future"):
            desk.as_("analyst", lambda c: facts.set_by_person(c, cid, "fix_available_at", clock.iso(T0 + timedelta(days=1)), source="Plan"))
        desk.as_("analyst", lambda c: facts.set_by_person(c, cid, "fix_available_at", clock.iso(T0 - timedelta(hours=1)), source="Release note"))
        assert clock_rows(desk, cid)["final_report"]["due_at"] == T0 - timedelta(hours=1) + timedelta(days=14)
        i = desk.as_("analyst", lambda c: cases.open_case(c, "Signing key stolen"))["id"]
        pv = desk.rows("SELECT pv.id FROM product_versions pv JOIN products p ON p.id=pv.product_id WHERE p.code='CAM-5'")[0]["id"]
        desk.as_("analyst", lambda c: cases.add_match_by_hand(c, i, pv, "firmware signing", "Signed with this key."))
        desk.as_("analyst", lambda c: cases.classify(c, i, "incident", True, "Integrity is affected."))
        desk.as_("analyst", lambda c: clocks.set_awareness(c, i, T0, "The build team confirmed the theft."))
        for k, v in (("incident_nature", "The signing key was stolen."), ("malicious_act_suspected", "Yes"), ("severity", "High")):
            desk.as_("analyst", lambda c, k=k, v=v: facts.set_by_person(c, i, k, v, source="Build team"))
        desk.filed(i)
    with clock.at(T0 + timedelta(hours=60)):
        assert "final_report" not in clock_rows(desk, i)
        desk.filed(i, "notification")
    assert clock_rows(desk, i)["final_report"]["due_at"] == clocks.add_months(T0 + timedelta(hours=60), 1)


def test_late_filing_is_recorded_as_late(desk):
    with clock.at(T0):
        cid = desk.case()
    with clock.at(T0 + timedelta(hours=25)):
        desk.filed(cid)
    assert clock_rows(desk, cid)["early_warning"]["state"] == "met_late"


def test_order_and_csirt_are_enforced(desk, at_t0):
    from desk import seed, storage

    cid = desk.case()
    n = desk.approved(cid, "notification")

    def file(r):
        return desk.as_("approver", lambda c: reports.file(c, r["id"], "R-9", clock.now(), storage.save_proof(c, "r.png", seed.PNG), r["content_hash"]))

    with pytest.raises(DeskError, match="early warning first"):
        file(n)
    e = desk.approved(cid)
    with pytest.raises(DeskError, match="CSIRT"):
        file(e)
    desk.as_("analyst", lambda c: cases.confirm_csirt(c, cid, "DE", ""))
    assert file(e)["receipt_ref"] == "R-9"
    assert file(e)["receipt_ref"] == "R-9"  # the same request again does nothing
    assert desk.rows("SELECT count(*) AS n FROM filings")[0]["n"] == 1


def test_clocks_never_import_ai():
    import inspect

    src = inspect.getsource(clocks)
    assert "from .ai" not in src and "import ai" not in src and "gateway" not in src
