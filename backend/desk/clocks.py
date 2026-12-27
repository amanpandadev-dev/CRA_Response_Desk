"""Deadlines are arithmetic on recorded times. No model output reaches this file, and nothing here approves or files."""

import calendar
from datetime import datetime, timedelta
from uuid import UUID

from . import clock
from .db import Ctx, j
from .errors import Conflict, DeskError
from .library import FILED_STAGES, OBLIGATIONS, stage_label

TOO_LONG_AGO = 3652  # days


def add_months(at: datetime, months: int) -> datetime:
    y, m = divmod(at.month - 1 + months, 12)
    year, month = at.year + y, m + 1
    return at.replace(year=year, month=month, day=min(at.day, calendar.monthrange(year, month)[1]))


def due(rule: dict, start: datetime) -> datetime:
    from datetime import UTC

    start = start.astimezone(UTC)  # counting in UTC keeps 24 hours at 24 hours across a daylight-saving change
    return add_months(start, rule.get("months", 0)) + timedelta(days=rule.get("days", 0), hours=rule.get("hours", 0))


def effective_awareness(ctx: Ctx, case_id: UUID) -> datetime | None:
    """The confirmed time, unless an earlier one is waiting for the approver: the earlier time counts until then."""
    r = ctx.one("SELECT min(aware_at) AS at FROM awareness WHERE case_id=%s AND status IN ('confirmed','pending')", case_id)
    return r["at"] if r else None


def set_awareness(ctx: Ctx, case_id: UUID, aware_at: datetime, evidence: str) -> str:
    from . import facts

    if aware_at.tzinfo is None:
        raise DeskError("The awareness time needs a time zone.")
    if aware_at < clock.now() - timedelta(days=TOO_LONG_AGO):
        raise DeskError("This is more than ten years ago. Check the year.")
    if aware_at > clock.now():
        raise DeskError("The awareness time cannot be in the future.")
    if len(evidence.strip()) < 10:
        raise DeskError("Say what made you reasonably certain. This is the evidence behind the clock.")
    rows = ctx.all("SELECT * FROM awareness WHERE case_id=%s AND status IN ('confirmed','pending') FOR UPDATE", case_id)
    if any(r["aware_at"] == aware_at for r in rows):
        return "unchanged"
    if waiting := next((r for r in rows if r["status"] == "pending"), None):
        if aware_at > waiting["aware_at"]:  # the earlier time counts until a second person says otherwise
            raise Conflict("An earlier time is already waiting for the approver, and it counts until they decide. Ask them to refuse it first.")
        ctx.run("UPDATE awareness SET status='superseded' WHERE id=%s", waiting["id"])
        ctx.log("awareness.replaced", "awareness", waiting["id"], case_id, aware_at=waiting["aware_at"], by=aware_at)
    status = "pending" if rows else "confirmed"
    row = ctx.one("""INSERT INTO awareness (case_id, aware_at, evidence, status, set_by, created_at)
                     VALUES (%s,%s,%s,%s,%s,%s) RETURNING id""", case_id, aware_at, evidence.strip(), status, ctx.actor_id, clock.now())
    ctx.log("awareness.moved" if rows else "awareness.set", "awareness", row["id"], case_id, aware_at=aware_at, evidence=evidence.strip(),
            previous=rows[0]["aware_at"] if rows else None)
    if status == "pending":
        ref = ctx.get("The case", "SELECT ref FROM cases WHERE id=%s", case_id)["ref"]
        notify(ctx, [u["id"] for u in ctx.all("SELECT id FROM users WHERE role='approver' AND NOT disabled")], case_id, "approval",
               f"{ref}: a changed awareness time is waiting for your decision. Until then the earlier time counts.", f"{row['id']}:awareness")
    facts.sync(ctx, case_id)
    return status


def decide_awareness(ctx: Ctx, awareness_id: UUID, accept: bool, reason: str) -> UUID:
    from . import facts

    cid = ctx.get("The awareness time", "SELECT case_id FROM awareness WHERE id=%s", awareness_id)["case_id"]
    if ctx.get("The case", "SELECT status FROM cases WHERE id=%s FOR UPDATE", cid)["status"] == "closed":
        raise Conflict("This case is closed.")
    r = ctx.get("The awareness time", "SELECT * FROM awareness WHERE id=%s FOR UPDATE", awareness_id)
    if r["status"] != "pending":
        raise Conflict("This awareness time was already decided.")
    if r["set_by"] == ctx.actor_id:
        raise DeskError("A second person has to confirm this.")
    if not accept and not reason.strip():
        raise DeskError("Say why the change is refused.")
    now = clock.now()
    if accept:
        ctx.run("UPDATE awareness SET status='superseded' WHERE case_id=%s AND status='confirmed'", r["case_id"])
    ctx.run("UPDATE awareness SET status=%s, decided_by=%s, decided_at=%s WHERE id=%s",
            "confirmed" if accept else "refused", ctx.actor_id, now, awareness_id)
    ctx.log("awareness.confirmed" if accept else "awareness.refused", "awareness", awareness_id, r["case_id"], reason=reason)
    facts.sync(ctx, r["case_id"])
    return r["case_id"]


def recompute(ctx: Ctx, case_id: UUID) -> None:
    case = ctx.get("The case", "SELECT kind, status FROM cases WHERE id=%s", case_id)
    kind = case["kind"] if case["kind"] in ("vulnerability", "incident") else "vulnerability"
    fix = ctx.one("SELECT value FROM facts WHERE case_id=%s AND key='fix_available_at' AND superseded_at IS NULL", case_id)
    filed = ctx.one("""SELECT min(f.filed_at) AS at FROM filings f JOIN reports r ON r.id=f.report_id
                       WHERE r.case_id=%s AND r.stage='notification'""", case_id)
    starts = {"awareness": effective_awareness(ctx, case_id),
              "fix_available": datetime.fromisoformat(fix["value"]) if fix else None,
              "notification_filed": filed["at"] if filed else None}
    have = {c["stage"]: c for c in ctx.all("SELECT * FROM clocks WHERE case_id=%s FOR UPDATE", case_id)}
    now = clock.now()
    for stage in FILED_STAGES:
        rule = OBLIGATIONS["stages"][stage]["clock"][kind]
        start, old = starts[rule["from"]], have.get(stage)
        if start is None or (stage == "final_report" and starts["awareness"] is None):
            continue
        due_at = due(rule, start)
        if old and (old["state"] == "stopped" or (old["due_at"] == due_at and old["starts_at"] == start)):
            continue
        if old and old["state"] in ("met", "met_late"):
            _correct_filed(ctx, case_id, old, start, due_at)
            continue
        state = "overdue" if due_at <= now else "running"
        rule_id = f"{OBLIGATIONS['id']}/{stage}/{kind}"
        ctx.run("""INSERT INTO clocks (case_id, stage, starts_at, due_at, rule_id, rule_version, state)
                   VALUES (%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (tenant_id, case_id, stage) DO UPDATE SET starts_at=excluded.starts_at, due_at=excluded.due_at,
                     rule_id=excluded.rule_id, rule_version=excluded.rule_version, state=excluded.state, fired='{}'""",
                case_id, stage, start, due_at, rule_id, OBLIGATIONS["version"], state)
        ctx.log("clock.moved" if old else "clock.started", "clock", stage, case_id, starts_at=start, due_at=due_at,
                previous_due=old["due_at"] if old else None, rule=rule_id, rule_version=OBLIGATIONS["version"])


def _correct_filed(ctx: Ctx, case_id: UUID, old: dict, start: datetime, due_at: datetime) -> None:
    """The start of a clock was corrected after the filing, so whether it was on time is judged again."""
    state = "met" if old["met_at"] <= due_at else "met_late"
    ctx.run("UPDATE clocks SET starts_at=%s, due_at=%s, state=%s WHERE id=%s", start, due_at, state, old["id"])
    ctx.log("clock.corrected", "clock", old["stage"], case_id, starts_at=start, due_at=due_at, previous_due=old["due_at"], filed_at=old["met_at"], state=state, previous_state=old["state"])
    if state == old["state"]:
        return
    ref = ctx.get("The case", "SELECT ref FROM cases WHERE id=%s", case_id)["ref"]
    what = f"{ref}: the {stage_label(old['stage']).lower()} " + ("now counts as filed late, because the start of its deadline was corrected." if state == "met_late" else "counts as filed on time again.")
    people = {u for g in ("team", "manager") for u in recipients(ctx, case_id, g)}
    notify(ctx, sorted(people, key=str), case_id, "late", what, f"{old['id']}:{clock.iso(due_at)}:{state}")


def mark_filed(ctx: Ctx, case_id: UUID, stage: str, filed_at: datetime) -> None:
    c = ctx.one("SELECT * FROM clocks WHERE case_id=%s AND stage=%s AND state IN ('running','overdue') FOR UPDATE", case_id, stage)
    if c:
        state = "met" if filed_at <= c["due_at"] else "met_late"
        ctx.run("UPDATE clocks SET state=%s, met_at=%s WHERE id=%s", state, filed_at, c["id"])
        ctx.log(f"clock.{state}", "clock", stage, case_id, due_at=c["due_at"], filed_at=filed_at)
    recompute(ctx, case_id)


def stop_all(ctx: Ctx, case_id: UUID) -> None:
    for c in ctx.all("UPDATE clocks SET state='stopped' WHERE case_id=%s AND state IN ('running','overdue') RETURNING stage", case_id):
        ctx.log("clock.stopped", "clock", c["stage"], case_id)


def recipients(ctx: Ctx, case_id: UUID | None, to: str) -> list[UUID]:
    if to == "team":
        rows = ctx.all("""SELECT id FROM users WHERE NOT disabled AND (role='approver' AND NOT duties && ARRAY['backup_approver','manager']
                          OR id=(SELECT assignee_id FROM cases WHERE id=%s))""", case_id)
        if case_id and not ctx.one("SELECT 1 FROM cases c JOIN users u ON u.id=c.assignee_id WHERE c.id=%s AND NOT u.disabled", case_id):
            rows += ctx.all("SELECT id FROM users WHERE NOT disabled AND role='analyst'")  # nobody holds the case, so every analyst hears of it
    else:
        rows = ctx.all("SELECT id FROM users WHERE NOT disabled AND %s = ANY(duties)", to)
    if not rows:  # nobody holds that duty: fall back to every approver rather than telling no one
        rows = ctx.all("SELECT id FROM users WHERE NOT disabled AND role='approver'")
    return [r["id"] for r in rows]


def notify(ctx: Ctx, users: list[UUID], case_id: UUID | None, level: str, message: str, key: str) -> int:
    n = 0
    for u in users:
        n += ctx.run("""INSERT INTO notices (user_id, case_id, level, message, dedupe_key, created_at) VALUES (%s,%s,%s,%s,%s,%s)
                        ON CONFLICT DO NOTHING""", u, case_id, level, message, key, clock.now())
    return n


def left(delta: timedelta) -> str:
    s = int(abs(delta.total_seconds()))
    if s >= 48 * 3600:
        return f"{s // 86400} days"
    if s >= 3600:
        return f"{s // 3600} h {s % 3600 // 60:02d} min"
    return f"{s // 60} min"


def sweep(ctx: Ctx) -> int:
    """Remind, escalate, turn red. Runs every minute and is safe to repeat."""
    now, sent = clock.now(), 0
    # The cases first and in one order, like every other change, so this never blocks a person's work for good.
    ctx.all("""SELECT 1 FROM cases c WHERE c.status<>'closed' AND EXISTS (SELECT 1 FROM clocks k WHERE k.case_id=c.id AND k.state IN ('running','overdue')) ORDER BY c.id FOR UPDATE""")
    rows = ctx.all("""SELECT cl.*, c.ref, c.title FROM clocks cl JOIN cases c ON c.id=cl.case_id
                      WHERE cl.state IN ('running','overdue') AND c.status <> 'closed' ORDER BY cl.due_at FOR UPDATE OF cl""")
    for c in rows:
        fired, label = dict(c["fired"]), stage_label(c["stage"])
        span = c["due_at"] - now
        passed = [r for r in OBLIGATIONS["stages"][c["stage"]]["reminders"] if span <= timedelta(hours=r["hours_left"]) and r["level"] not in fired]
        if span <= timedelta(0):  # no time is left, so the reminders that were never sent stay unsent
            passed = [] if "overdue" in fired else [{"level": "overdue", "to": "everyone"}]
        for r in passed:
            fired[r["level"]] = clock.iso(now)
            people = {u for g in ("team", "backup_approver", "manager") for u in recipients(ctx, c["case_id"], g)} if r["to"] == "everyone" \
                else set(recipients(ctx, c["case_id"], r["to"]))
            msg = f"{c['ref']}: the {label.lower()} is overdue." if r["level"] == "overdue" else f"{c['ref']}: the {label.lower()} is due in {left(span)}."
            sent += notify(ctx, sorted(people, key=str), c["case_id"], r["level"], msg, f"{c['id']}:{clock.iso(c['due_at'])}:{r['level']}")
            ctx.log("clock.escalated", "clock", c["stage"], c["case_id"], level=r["level"], due_at=c["due_at"], people=len(people))
        if passed:
            ctx.run("UPDATE clocks SET fired=%s, state=%s WHERE id=%s", j(fired), "overdue" if span <= timedelta(0) else "running", c["id"])
    return sent + _undecided(ctx, now) + _undecided_matches(ctx, now) + _ask_for_fix(ctx, now)


def _undecided(ctx: Ctx, now: datetime) -> int:
    limit = now - timedelta(hours=OBLIGATIONS["undecided_awareness_hours"])
    sent = 0
    for c in ctx.all("""SELECT c.id, c.ref FROM cases c WHERE c.status='open' AND c.opened_at <= %s AND c.kind IS DISTINCT FROM 'none'
                        AND NOT EXISTS (SELECT 1 FROM awareness a WHERE a.case_id=c.id AND a.status IN ('confirmed','pending'))""", limit):
        people = recipients(ctx, c["id"], "backup_analyst") + recipients(ctx, c["id"], "manager")
        n = notify(ctx, people, c["id"], "undecided", f"{c['ref']}: nobody has decided when the manufacturer became aware. The legal clock may already be running.", f"{c['id']}:undecided")
        if n:
            ctx.log("awareness.escalated", "case", c["id"], c["id"], people=n)
        sent += n
    return sent


def _undecided_matches(ctx: Ctx, now: datetime) -> int:
    """Once the clock runs, a product nobody has decided on is missing from every report."""
    limit, sent = now - timedelta(hours=OBLIGATIONS["undecided_match_hours"]), 0
    for c in ctx.all("""SELECT c.id, c.ref, c.assignee_id, count(*)::int AS n, max(m.created_at) AS newest FROM cases c JOIN matches m ON m.case_id=c.id AND m.status='suggested' AND m.created_at <= %s
                        WHERE c.status='open' AND c.kind IS DISTINCT FROM 'none' AND EXISTS (SELECT 1 FROM awareness a WHERE a.case_id=c.id AND a.status IN ('confirmed','pending'))
                        GROUP BY c.id, c.ref, c.assignee_id""", limit):
        people = {u for u in (c["assignee_id"], *recipients(ctx, c["id"], "backup_analyst")) if u}
        n = notify(ctx, sorted(people, key=str), c["id"], "undecided", f"{c['ref']}: {c['n']} product match{'es wait' if c['n'] != 1 else ' waits'} for a decision. Until then the reports leave {'them' if c['n'] != 1 else 'it'} out.", f"{c['id']}:matches:{clock.iso(c['newest'])}")
        if n:
            ctx.log("match.escalated", "case", c["id"], c["id"], people=n, open=c["n"])
        sent += n
    return sent


def _ask_for_fix(ctx: Ctx, now: datetime) -> int:
    if now.weekday() >= 5:
        return 0
    sent = 0
    for c in ctx.all("""SELECT c.id, c.ref, c.assignee_id FROM cases c WHERE c.status='open' AND c.kind='vulnerability' AND c.assignee_id IS NOT NULL
                        AND EXISTS (SELECT 1 FROM clocks k WHERE k.case_id=c.id AND k.stage='notification' AND k.state IN ('met','met_late'))
                        AND NOT EXISTS (SELECT 1 FROM facts f WHERE f.case_id=c.id AND f.key='fix_available_at' AND f.superseded_at IS NULL)"""):
        sent += notify(ctx, [c["assignee_id"]], c["id"], "fix", f"{c['ref']}: is a fix available, and since when? The 14-day clock starts from that date.", f"{c['id']}:fix:{now.date()}")
    return sent
