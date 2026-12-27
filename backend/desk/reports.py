"""Drafts, checks, approval and filing. A field remembers the facts it came from, so a change reaches only the
fields that used it. No function here can approve or file without a person holding that role."""

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from . import clock, clocks, guard
from .db import Ctx, j
from .errors import Conflict, Denied, DeskError
from .ledger import canonical, sha256
from .library import CSIRTS, OBLIGATIONS, SCHEMA, STAGES, country_name, fields_for, stage_label

MAX_DRAFTS = OBLIGATIONS["max_ai_drafts_per_document"]


def latest(ctx: Ctx, case_id: UUID, stage: str, lock: bool = False) -> dict | None:
    return ctx.one("SELECT * FROM reports WHERE case_id=%s AND stage=%s ORDER BY revision DESC LIMIT 1" + (" FOR UPDATE" if lock else ""), case_id, stage)


def load(ctx: Ctx, report_id: UUID, lock: bool = False, closed_ok: bool = False) -> dict:
    """With lock, the case comes first, as in every other change to a case. Two people then wait for each other in turn."""
    if lock:
        r = ctx.get("The report", "SELECT case_id FROM reports WHERE id=%s", report_id)
        case = ctx.get("The case", "SELECT status FROM cases WHERE id=%s FOR UPDATE", r["case_id"])
        if case["status"] == "closed" and ctx.actor_id and not closed_ok:
            raise Conflict("This case is closed.")
    return ctx.get("The report", "SELECT * FROM reports WHERE id=%s" + (" FOR UPDATE" if lock else ""), report_id)


def fields(ctx: Ctx, report_id: UUID) -> dict[str, dict]:
    return {f["key"]: f for f in ctx.all("SELECT * FROM report_fields WHERE report_id=%s", report_id)}


def content(ctx: Ctx, r: dict) -> dict:
    return {"stage": r["stage"], "revision": r["revision"], "schema_version": r["schema_version"],
            "fields": {k: f["value"] for k, f in sorted(fields(ctx, r["id"]).items())}}


def content_hash(ctx: Ctx, r: dict) -> str:
    return sha256(canonical(content(ctx, r)))


def _kind(ctx: Ctx, case_id: UUID) -> str:
    kind = ctx.get("The case", "SELECT kind FROM cases WHERE id=%s", case_id)["kind"]
    if kind not in ("vulnerability", "incident"):
        raise DeskError("Confirm first whether this is an exploited vulnerability or a severe incident.")
    return kind


def _touch(ctx: Ctx, report_id: UUID, **cols: Any) -> None:
    cols["updated_at"] = clock.now()
    ctx.run(f"UPDATE reports SET {', '.join(f'{c}=%s' for c in cols)} WHERE id=%s", *cols.values(), report_id)


def _put(ctx: Ctx, report_id: UUID, key: str, value: str | None, origin: str, fact_ids: list, by: UUID | None = None) -> None:
    ctx.run("""INSERT INTO report_fields (report_id, key, value, origin, fact_ids, updated_by, updated_at) VALUES (%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (tenant_id, report_id, key) DO UPDATE SET
                 previous=CASE WHEN report_fields.value IS DISTINCT FROM excluded.value THEN report_fields.value ELSE report_fields.previous END,
                 value=excluded.value, origin=excluded.origin, fact_ids=excluded.fact_ids, stale=false, stale_reason=NULL,
                 updated_by=excluded.updated_by, updated_at=excluded.updated_at""",
            report_id, key, j(value) if value is not None else None, origin, fact_ids, by, clock.now())


def _fill_rules(ctx: Ctx, r: dict, kind: str, have: dict, only: set[str] | None = None) -> list[str]:
    filled = []
    for f in fields_for(r["stage"], kind):
        if f["by"] != "rule" or (only is not None and not only & set(f["facts"])):
            continue
        fact = have.get(f["facts"][0])
        _put(ctx, r["id"], f["key"], guard.fact_text(f["facts"][0], fact["value"]) if fact else None, "rule" if fact else "empty", [fact["id"]] if fact else [])
        filled.append(f["key"])
    return filled


def start(ctx: Ctx, case_id: UUID, stage: str, use_ai: bool = True) -> dict:
    """Open a report, or refresh the wording that is missing or out of date. Known facts are filled in by rules either way."""
    from . import facts, jobs

    if stage not in STAGES:
        raise DeskError("That is not a report stage.")
    kind = _kind(ctx, case_id)
    if not clocks.effective_awareness(ctx, case_id):
        raise DeskError("Record when the manufacturer became aware first. Every deadline counts from it.")
    if not facts.confirmed_versions(ctx, case_id):
        raise DeskError("Confirm at least one affected product first.")
    if stage == "final_report" and kind == "vulnerability" and "fix_available_at" not in facts.current(ctx, case_id):
        raise DeskError("The final report needs the date a fix became available. Record it as a fact first.")
    r, now = latest(ctx, case_id, stage, lock=True), clock.now()
    if r and r["status"] in ("filed", "approved", "pending_approval"):
        raise Conflict("This report is already with the approver or filed." if r["status"] != "approved" else "This report is approved. Changing a fact would reopen it.")
    if not r:
        r = ctx.one("""INSERT INTO reports (case_id, stage, schema_version, drafted_by, created_at, updated_at)
                       VALUES (%s,%s,%s,%s,%s,%s) RETURNING *""", case_id, stage, SCHEMA["version"], ctx.actor_id, now, now)
        ctx.log("report.opened", "report", r["id"], case_id, stage=stage, schema_version=SCHEMA["version"])
        _fill_rules(ctx, r, kind, facts.current(ctx, case_id))
        for f in fields_for(stage, kind):
            if f["by"] == "ai":
                _put(ctx, r["id"], f["key"], None, "empty", [])
    todo = ai_todo(ctx, r)
    if use_ai and todo:
        queue_draft(ctx, r, todo)
    else:
        run_checks(ctx, r["id"])
    return load(ctx, r["id"]) | {"job": bool(use_ai and todo) and jobs.is_open(ctx, case_id, "draft", stage)}


def ai_todo(ctx: Ctx, r: dict) -> list[str]:
    """Wording the drafter may write: empty, or its own and out of date. A person's words are never rewritten, and
    nothing is written about a measure nobody has recorded."""
    from . import facts

    have = facts.current(ctx, r["case_id"])
    ai = {f["key"] for f in SCHEMA["stages"][r["stage"]] if f["by"] == "ai" and all(k in have for k in f.get("needs", []))}
    return [k for k, f in fields(ctx, r["id"]).items() if k in ai and (f["origin"] == "empty" or (f["origin"] == "ai" and f["stale"]))]


def queue_draft(ctx: Ctx, r: dict, keys: list[str]) -> bool:
    from . import jobs

    if r["ai_drafts"] >= MAX_DRAFTS:
        _touch(ctx, r["id"], status_note=f"The assistant has written {MAX_DRAFTS} versions of this document. A person writes the rest.")
        run_checks(ctx, r["id"])
        return False
    if jobs.enqueue(ctx, r["case_id"], "draft", r["stage"], {"report_id": str(r["id"]), "fields": keys}):
        return True
    _touch(ctx, r["id"], status_note="AI is switched off. The known facts are filled in. Write the rest by hand.")
    run_checks(ctx, r["id"])
    return False


def apply_draft(ctx: Ctx, report_id: UUID, written: list[dict]) -> None:
    from . import facts, jobs

    r, have = load(ctx, report_id, lock=True), facts.current(ctx, load(ctx, report_id)["case_id"])
    if r["status"] not in ("draft", "rejected"):
        return
    open_fields = set(ai_todo(ctx, r))
    written = [w for w in written if w["key"] in open_fields]  # words a person typed meanwhile stay
    for w in written:
        _put(ctx, report_id, w["key"], w["value"], "ai", [have[k]["id"] for k in w["fact_keys"] if k in have])
    _touch(ctx, report_id, ai_drafts=r["ai_drafts"] + 1, status="draft", status_note=None)
    ctx.log("report.drafted", "report", report_id, r["case_id"], stage=r["stage"], fields=[w["key"] for w in written], version=r["ai_drafts"] + 1)
    run_checks(ctx, report_id)
    if not jobs.enqueue(ctx, r["case_id"], "check", r["stage"], {"report_id": str(report_id), "then_return": True}):
        return_to_approver(ctx, report_id)


def run_checks(ctx: Ctx, report_id: UUID) -> list[dict]:
    """Rule checks. They always run, whether or not AI is available."""
    from . import facts

    r = load(ctx, report_id)
    kind, have = _kind(ctx, r["case_id"]), facts.current(ctx, r["case_id"])
    rows, h, found = fields(ctx, report_id), content_hash(ctx, r), []
    values = {k: f["value"] for k, f in have.items()}
    codes = [p["code"] for p in ctx.all("SELECT code FROM products")]
    for f in fields_for(r["stage"], kind):
        row = rows.get(f["key"])
        text = (row or {}).get("value")
        if lacking := [guard.FACTS[k]["label"].lower() for k in f.get("needs", []) if k not in have]:
            found.append(("blocker", f["key"], f"{f['label']} rests on a fact nobody has recorded: {', '.join(lacking)}. Add it under Facts."))
        elif f["required"] and not text:
            found.append(("blocker", f["key"], f"{f['label']} is missing."))
        if not text:
            continue
        if row["stale"]:
            found.append(("blocker", f["key"], f"{f['label']} is out of date. {row['stale_reason'] or ''}".strip()))
        if f.get("max") and len(text) > f["max"]:
            found.append(("blocker", f["key"], f"{f['label']} is {len(text)} characters. The limit is {f['max']}."))
        if f["by"] == "rule":
            fact = have.get(f["facts"][0])
            if (guard.fact_text(f["facts"][0], fact["value"]) if fact else None) != text:
                found.append(("blocker", f["key"], f"{f['label']} differs from the case facts."))
        elif bad := guard.unsupported(text, values, codes):
            found.append(("warning", f["key"], f"No case fact supports: {', '.join(bad)}."))
    ctx.run("DELETE FROM report_checks WHERE report_id=%s AND kind='rule'", report_id)
    for severity, key, message in found:
        ctx.run("INSERT INTO report_checks (report_id, content_hash, kind, severity, field, message, created_at) VALUES (%s,%s,'rule',%s,%s,%s,%s)", report_id, h, severity, key, message, clock.now())
    # A check of older wording says nothing about this wording.
    ctx.run("DELETE FROM report_checks WHERE report_id=%s AND kind='ai' AND content_hash<>%s", report_id, h)
    return [{"severity": s, "field": k, "message": m} for s, k, m in found]


def apply_check(ctx: Ctx, report_id: UUID, checked_hash: str, problems: list[dict]) -> bool:
    r = load(ctx, report_id, lock=True)
    if content_hash(ctx, r) != checked_hash:
        return False
    ctx.run("DELETE FROM report_checks WHERE report_id=%s AND kind='ai'", report_id)
    for p in problems:
        ctx.run("INSERT INTO report_checks (report_id, content_hash, kind, severity, field, message, created_at) VALUES (%s,%s,'ai','warning',%s,%s,%s)", report_id, checked_hash, p["field"], p["message"], clock.now())
    ctx.run("UPDATE reports SET ai_checked_hash=%s WHERE id=%s", checked_hash, report_id)
    ctx.log("report.checked", "report", report_id, r["case_id"], content_hash=checked_hash, problems=len(problems))
    return True


def undecided_matches(ctx: Ctx, r: dict) -> list[dict]:
    """Read fresh each time: a match can turn up or be decided without the report changing."""
    if r["status"] not in ("draft", "rejected", "pending_approval"):
        return []
    rows = ctx.all("""SELECT DISTINCT p.code, pv.version FROM matches m JOIN product_versions pv ON pv.id=m.product_version_id JOIN products p ON p.id=pv.product_id
                      WHERE m.case_id=%s AND m.status='suggested' ORDER BY 1,2""", r["case_id"])
    if not rows:
        return []
    names = [f"{x['code']} {x['version']}" for x in rows]
    one = len(names) == 1
    return [{"kind": "rule", "severity": "warning", "field": "products", "message": f"Nobody has decided yet whether {', '.join(names[:6])}{f' and {len(names) - 6} more' if len(names) > 6 else ''} {'is' if one else 'are'} affected. This report leaves {'it' if one else 'them'} out."}]


def blockers(ctx: Ctx, report_id: UUID) -> list[dict]:
    return [c for c in run_checks(ctx, report_id) if c["severity"] == "blocker"]


def last_rejection(ctx: Ctx, report_id: UUID) -> dict | None:
    return ctx.one("""SELECT a.content_hash, a.reason, a.decided_at, u.name AS by FROM approvals a LEFT JOIN users u ON u.id=a.decided_by
                      WHERE report_id=%s AND decision='rejected' ORDER BY decided_at DESC LIMIT 1""", report_id)


def submit(ctx: Ctx, report_id: UUID, note: str = "") -> dict:
    r = load(ctx, report_id, lock=True)
    if r["status"] not in ("draft", "rejected"):
        raise Conflict("This report is not a draft.")
    if stop := blockers(ctx, report_id):
        raise DeskError("Fix this first: " + " ".join(b["message"] for b in stop[:3]))
    h, last, note = content_hash(ctx, r), last_rejection(ctx, report_id), note.strip()
    same = bool(last) and last["content_hash"] == h
    if same and len(note) < 5:
        raise Conflict(f"Nothing has changed since {last['by']} rejected this: \u201c{last['reason']}\u201d Change it, or say why it should stand as it is.")
    said = f"Sent again without a change. {ctx.actor} says why: {note}" if same else None
    _touch(ctx, report_id, status="pending_approval", submitted_by=ctx.actor_id, submitted_at=clock.now(), status_note=said)
    ctx.log("report.submitted", "report", report_id, r["case_id"], stage=r["stage"], content_hash=h, unchanged_since_rejection=same, note=note or None)
    _tell_approvers(ctx, r, f"is back unchanged, with a reason: {note}" if same else f"is changed and back for your approval. {last['by']} had rejected it: {last['reason']}" if last else "is waiting for your approval")
    return load(ctx, report_id)


def sentence(text: str) -> str:
    """People end their reasons with a full stop or without one. A message ends with exactly one."""
    return text.strip().rstrip(".") + "." if text.strip()[-1:] not in "!?" else text.strip()


def _tell_approvers(ctx: Ctx, r: dict, what: str) -> None:
    ref = ctx.get("The case", "SELECT ref FROM cases WHERE id=%s", r["case_id"])["ref"]
    people = [u["id"] for u in ctx.all("SELECT id FROM users WHERE role='approver' AND NOT disabled")]
    clocks.notify(ctx, people, r["case_id"], "approval", f"{ref}: the {stage_label(r['stage']).lower()} {sentence(what)}", f"{r['id']}:{clock.iso(clock.now())}")


def return_to_approver(ctx: Ctx, report_id: UUID) -> bool:
    """After a rework the report goes back by itself, but only to be looked at. Approving stays a person's act."""
    r = load(ctx, report_id, lock=True)
    if r["status"] != "draft" or not r["submitted_by"] or blockers(ctx, report_id):
        return False
    last = last_rejection(ctx, report_id)
    after = last and ctx.one("SELECT 1 FROM approvals WHERE report_id=%s AND decision<>'rejected' AND decided_at > %s", report_id, last["decided_at"])
    if last and not after and last["content_hash"] == content_hash(ctx, r):  # nothing was fixed, so the approver has nothing new to look at
        _touch(ctx, report_id, status_note=f"The new draft came back word for word the same. Change it by hand. The approver asked: {last['reason']}")
        case = ctx.get("The case", "SELECT ref, assignee_id FROM cases WHERE id=%s", r["case_id"])
        clocks.notify(ctx, [u for u in {case["assignee_id"], r["submitted_by"]} if u], r["case_id"], "rejected",
                      f"{case['ref']}: the new draft of the {stage_label(r['stage']).lower()} did not change. Please write it by hand.", f"{report_id}:same:{clock.iso(clock.now())}")
        return False
    _touch(ctx, report_id, status="pending_approval", submitted_at=clock.now(), status_note="Back after a change. Only the marked fields differ.")
    ctx.log("report.returned", "report", report_id, r["case_id"], stage=r["stage"], content_hash=content_hash(ctx, r))
    _tell_approvers(ctx, r, "changed and is back for your approval")
    return True


ANY = object()


def edit_field(ctx: Ctx, report_id: UUID, key: str, value: str, base: Any = ANY) -> None:
    """base: the text the person started from. When it is no longer the current text, somebody else's words would be lost."""
    from . import jobs

    r = load(ctx, report_id, lock=True)
    ok = {"analyst": ("draft", "rejected"), "approver": ("pending_approval",)}.get(ctx.role, ())
    if r["status"] not in ok:
        raise Conflict("Analysts edit drafts, and approvers edit reports waiting for approval. This one is neither for you.")
    spec = next((f for f in fields_for(r["stage"], _kind(ctx, r["case_id"])) if f["key"] == key), None)
    if not spec:
        raise DeskError("This report has no such field.")
    if spec["by"] == "rule":
        raise DeskError("This field comes straight from a fact. Change the fact, with its proof, and the field follows.")
    value = value.strip()
    if len(value) > spec["max"]:
        raise DeskError(f"Keep this under {spec['max']} characters.")
    old = fields(ctx, report_id).get(key)
    if old and old["value"] == value and not old["stale"]:
        return
    if base is not ANY and (base or "") != ((old or {}).get("value") or ""):
        raise Conflict("Somebody changed this text after you opened it. Your words are not saved yet. Compare the two, then save again.")
    _put(ctx, report_id, key, value or None, "person" if value else "empty", old["fact_ids"] if old else [], ctx.actor_id)
    _touch(ctx, report_id)
    ctx.log("report.worded", "report", report_id, r["case_id"], field=key, old=old["value"] if old else None, new=value)
    if ctx.role == "approver":
        case = ctx.get("The case", "SELECT ref, assignee_id FROM cases WHERE id=%s", r["case_id"])
        clocks.notify(ctx, [u for u in {case["assignee_id"], r["submitted_by"]} if u], r["case_id"], "reworded",
                      f"{case['ref']}: {ctx.actor} changed your text in the {stage_label(r['stage']).lower()}, field \u201c{spec['label']}\u201d. Read it, and speak up before it is approved if it is wrong.", f"{report_id}:{clock.iso(r['submitted_at'])}:reworded:{key}")
    run_checks(ctx, report_id)  # the analyst sends it when they are done; saving one field never sends it for them
    jobs.enqueue(ctx, r["case_id"], "check", r["stage"], {"report_id": str(report_id)})


def preparers(ctx: Ctx, case_id: UUID) -> list[UUID]:
    """Everyone who worked on the case as an analyst: its facts, matches, decisions or wording. The ledger remembers it
    after a change of role."""
    return [x["actor_id"] for x in ctx.all("""SELECT DISTINCT actor_id FROM ledger WHERE case_id=%s AND role='analyst' AND actor_id IS NOT NULL
                                              AND action<>'customers.viewed'""", case_id)]


def recipient(country: str | None) -> str:
    return f"{CSIRTS['countries'][country][1]}, {country_name(country)}" if country else "no CSIRT yet"


def approve(ctx: Ctx, report_id: UUID, seen_hash: str, seen_csirt: Any = ANY) -> dict:
    r = load(ctx, report_id, lock=True)
    if ctx.role != "approver" or not ctx.actor_id:
        raise Denied("Only an approver can approve a report.")
    if r["status"] == "approved" and r["locked_hash"] == seen_hash and r["approved_by"] == ctx.actor_id:
        return r  # the same request again changes nothing
    if r["status"] != "pending_approval":
        raise Conflict("This report is not waiting for approval.")
    if ctx.actor_id in (r["submitted_by"], r["drafted_by"], *preparers(ctx, r["case_id"])):
        raise Denied("A person who prepared a report cannot approve it. You worked on this case as an analyst.")
    csirt = ctx.get("The case", "SELECT csirt_country FROM cases WHERE id=%s", r["case_id"])["csirt_country"]
    if seen_csirt is not ANY and seen_csirt != csirt:
        raise Conflict(f"The coordinating CSIRT changed after you opened this. It now goes to {recipient(csirt)}.")
    h = content_hash(ctx, r)
    if h != seen_hash:
        raise Conflict("The report changed after you opened it. Read the marked fields, then approve again.")
    if stop := blockers(ctx, report_id):
        raise DeskError("This cannot be approved yet: " + " ".join(b["message"] for b in stop[:3]))
    now = clock.now()
    locked = content(ctx, r) | {"facts": _fact_snapshot(ctx, r), "csirt": csirt}
    _touch(ctx, report_id, status="approved", approved_by=ctx.actor_id, approved_at=now, locked_hash=h, locked_content=j(locked), status_note=None)
    ctx.run("INSERT INTO approvals (report_id, decision, content_hash, locked_content, decided_by, decided_at) VALUES (%s,'approved',%s,%s,%s,%s)", report_id, h, j(locked), ctx.actor_id, now)
    ctx.log("report.approved", "report", report_id, r["case_id"], stage=r["stage"], content_hash=h, ai_checked=r["ai_checked_hash"] == h, csirt=csirt, locked_sha256=sha256(canonical(locked)), approved_at=now)
    return load(ctx, report_id)


def _fact_snapshot(ctx: Ctx, r: dict) -> dict:
    from . import facts

    kind, have = _kind(ctx, r["case_id"]), facts.current(ctx, r["case_id"])
    keys = {k for f in fields_for(r["stage"], kind) for k in f["facts"]}
    return {k: have[k]["value"] for k in sorted(keys) if k in have}


def reject(ctx: Ctx, report_id: UUID, kind: str, reason: str, keys: list[str]) -> dict:
    r = load(ctx, report_id, lock=True)
    if r["status"] != "pending_approval":
        raise Conflict("This report is not waiting for approval.")
    if len(reason.strip()) < 5:
        raise DeskError("Give a reason the analyst can act on.")
    if kind not in ("unclear", "wrong_fact"):
        raise DeskError("Say whether the wording is unclear or a fact is wrong.")
    rows = fields(ctx, report_id)
    keys = [k for k in keys if k in rows]
    prose = {f["key"] for f in SCHEMA["stages"][r["stage"]] if f["by"] == "ai"}
    if kind == "unclear" and not prose & set(keys):
        raise DeskError("Mark at least one written field that is unclear. The other fields come straight from facts.")
    now = clock.now()
    ctx.run("INSERT INTO approvals (report_id, decision, reason_kind, reason, fields, content_hash, decided_by, decided_at) VALUES (%s,'rejected',%s,%s,%s,%s,%s,%s)",
            report_id, kind, reason.strip(), keys, content_hash(ctx, r), ctx.actor_id, now)
    note = f"Rejected by {ctx.actor}: {reason.strip()}"
    _touch(ctx, report_id, status="rejected", status_note=note)
    ctx.log("report.rejected", "report", report_id, r["case_id"], stage=r["stage"], content_hash=content_hash(ctx, r), kind=kind, reason=reason.strip(), fields=keys)
    case = ctx.get("The case", "SELECT ref, assignee_id FROM cases WHERE id=%s", r["case_id"])
    people = [u for u in {case["assignee_id"], r["submitted_by"]} if u]
    clocks.notify(ctx, people, r["case_id"], "rejected", f"{case['ref']}: the {stage_label(r['stage']).lower()} was rejected. {sentence(reason)}", f"{report_id}:rejected:{clock.iso(now)}")
    if kind == "unclear":
        ctx.run("UPDATE report_fields SET stale=true, stale_reason=%s WHERE report_id=%s AND key=ANY(%s)", f"The approver found it unclear: {reason.strip()}", report_id, sorted(prose & set(keys)))
        todo = ai_todo(ctx, load(ctx, report_id))
        if todo:
            queue_draft(ctx, load(ctx, report_id), todo)
    run_checks(ctx, report_id)
    return load(ctx, report_id)


def _minute(at: datetime) -> datetime:
    """People type times to the minute."""
    return at.replace(second=0, microsecond=0)


def file(ctx: Ctx, report_id: UUID, receipt: str, filed_at: datetime, proof: dict, seen_hash: str, although_cancelled: bool = False) -> dict:
    """Record what a named person filed by hand on the ENISA platform. The Desk itself sends nothing."""
    from . import cases

    r = load(ctx, report_id, lock=True, closed_ok=True)
    if ctx.role != "approver" or "representative" not in ctx.duties:
        raise Denied("Only the manufacturer's named representative records a filing.")
    if filed_at.tzinfo is None:
        raise DeskError("The filing time needs a time zone.")
    if done := ctx.one("SELECT * FROM filings WHERE report_id=%s", report_id):
        same_proof = "sha256" not in proof or ctx.one("SELECT 1 FROM files WHERE id=%s AND sha256=%s", done["proof_file_id"], proof["sha256"])
        if same_proof and done["receipt_ref"] == receipt.strip() and done["content_hash"] == seen_hash and abs(done["filed_at"] - filed_at) < timedelta(minutes=1):
            return done
        raise Conflict("A filing is already recorded for this report, with other details. The first record stands.")
    case = ctx.get("The case", "SELECT status, csirt_country FROM cases WHERE id=%s", r["case_id"])
    if case["status"] == "closed":
        raise Conflict("This case is closed.")
    if r["stage"] == "user_advisory":
        raise DeskError("The user advisory is not filed with ENISA.")
    # The same words can be approved twice, for two different recipients. The filing time tells which copy went out.
    earlier = None
    in_force = r["status"] == "approved" and r["locked_hash"] == seen_hash and content_hash(ctx, r) == r["locked_hash"]
    exact = filed_at.second or filed_at.microsecond  # the page sends whole minutes; anything finer is compared as it is
    if not in_force or filed_at < (r["approved_at"] if exact else _minute(r["approved_at"])):
        old = ctx.all("SELECT * FROM approvals WHERE report_id=%s AND decision='approved' AND content_hash=%s AND locked_content IS NOT NULL AND decided_at IS DISTINCT FROM %s ORDER BY decided_at DESC", report_id, seen_hash, r["approved_at"])
        earlier = next((a for a in old if _minute(a["decided_at"]) <= filed_at), old[-1] if old and not in_force else None)
    if not in_force:
        if not earlier:
            raise Conflict("This is not the copy that was approved. Reload the packet and compare." if r["status"] == "approved" else "This report is not approved, so there is nothing to file yet.")
        if not although_cancelled:
            raise Conflict("The approval of this copy was cancelled, so do not file it. If you had already filed it on the platform, use \u201cRecord that filing\u201d on the page of this report.")
    elif earlier and not although_cancelled:
        raise Conflict("The approval in force is newer than this filing time. The same text was approved before, and that approval was cancelled. If you filed that earlier copy, use \u201cRecord that filing\u201d on the page of this report.")
    approved_at = earlier["decided_at"] if earlier else r["approved_at"]
    for before in OBLIGATIONS["stages"][r["stage"]]["after"]:
        first = ctx.one("SELECT min(f.filed_at) AS at FROM reports r JOIN filings f ON f.report_id=r.id WHERE r.case_id=%s AND r.stage=%s", r["case_id"], before)["at"]
        if not first:
            raise DeskError(f"The platform needs the {stage_label(before).lower()} first.")
        if filed_at < _minute(first):
            raise DeskError(f"The {stage_label(before).lower()} was filed later than this, at {guard.fact_text('aware_at', clock.iso(first))}. The platform takes them only in order, so check the time.")
    if not case["csirt_country"]:
        raise DeskError("Confirm the coordinating CSIRT first. A wrong choice can invalidate the notice.")
    if len(receipt.strip()) < 3:
        raise DeskError("Enter the receipt reference from the platform.")
    if filed_at > clock.now() + timedelta(minutes=1):
        raise DeskError("The filing time cannot be in the future.")
    if filed_at < _minute(approved_at):
        raise DeskError("The filing time is before the approval. Only an approved report may be filed.")
    locked = dict((earlier or r)["locked_content"])
    note, too_late = None, False
    locked["csirt"] = locked.get("csirt") or case["csirt_country"]  # who received it is part of what was filed
    row = ctx.one("""INSERT INTO filings (report_id, receipt_ref, filed_at, filed_by, proof_file_id, content_hash, recorded_at)
                     VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *""", report_id, receipt.strip(), filed_at, ctx.actor_id, proof["id"], seen_hash, clock.now())
    if earlier:
        for key, value in locked["fields"].items():
            ctx.run("UPDATE report_fields SET previous=CASE WHEN value IS DISTINCT FROM %s THEN value ELSE previous END, value=%s, stale=false, stale_reason=NULL WHERE report_id=%s AND key=%s",
                    j(value) if value is not None else None, j(value) if value is not None else None, report_id, key)
        ctx.run("DELETE FROM report_checks WHERE report_id=%s", report_id)
        _touch(ctx, report_id, approved_by=earlier["decided_by"], approved_at=approved_at, locked_hash=seen_hash)
        cancelled = ctx.one("SELECT min(decided_at) AS at FROM approvals WHERE report_id=%s AND decision='cancelled' AND decided_at > %s", report_id, approved_at)["at"]
        too_late = bool(cancelled) and filed_at >= cancelled
        when = {k: guard.fact_text("aware_at", clock.iso(v)) for k, v in {"approved": approved_at, "filed": filed_at, "cancelled": cancelled or filed_at}.items()}
        note = f"Approved on {when['approved']}. The approval was cancelled on {when['cancelled']}, and this copy was filed after that, on {when['filed']}." if too_late \
            else f"Filed as approved on {when['approved']}. The approval was cancelled later, before this filing was recorded."
        if too_late:
            people = {u for g in ("team", "manager") for u in clocks.recipients(ctx, r["case_id"], g)}
            ref = ctx.get("The case", "SELECT ref FROM cases WHERE id=%s", r["case_id"])["ref"]
            clocks.notify(ctx, sorted(people, key=str), r["case_id"], "late", f"{ref}: a copy of the {stage_label(r['stage']).lower()} was filed after its approval had been cancelled. Compare what the authority has with the case.", f"{report_id}:filed-cancelled")
    _touch(ctx, report_id, status="filed", locked_content=j(locked), status_note=note)
    ctx.log("report.filed", "report", report_id, r["case_id"], stage=r["stage"], receipt=receipt.strip(), filed_at=filed_at, content_hash=seen_hash, proof_sha256=proof["sha256"],
            csirt=locked["csirt"], locked_sha256=sha256(canonical(locked)), approval_cancelled_before_record=bool(earlier), filed_after_cancellation=too_late,
            approved_by=(earlier or {"decided_by": r["approved_by"]})["decided_by"], approved_at=approved_at)
    r = load(ctx, report_id)
    if earlier:
        _compare(ctx, r, case["csirt_country"])
    _settle(ctx, r)
    clocks.mark_filed(ctx, r["case_id"], r["stage"], filed_at)
    cases.touch(ctx, r["case_id"])
    return row


def _settle(ctx: Ctx, filed: dict) -> None:
    """A change since an earlier filing needs no decision once a later filed report states the new value."""
    said = filed["locked_content"]["facts"]
    for d in ctx.all("SELECT id, report_id, fact_key, current_value FROM contradictions WHERE case_id=%s AND report_id<>%s AND decision IS NULL", filed["case_id"], filed["id"]):
        if d["fact_key"] in said and canonical(said[d["fact_key"]]) == canonical(d["current_value"]):
            why = f"The filed {stage_label(filed['stage']).lower()} states the new value."
            ctx.run("UPDATE contradictions SET decision='next_report', decision_reason=%s, decided_at=%s WHERE id=%s", why, clock.now(), d["id"])
            ctx.log("contradiction.settled", "report", d["report_id"], filed["case_id"], fact=d["fact_key"], by_report=filed["id"])


def _compare(ctx: Ctx, r: dict, csirt: str | None) -> None:
    """Everything the case says now against what was filed."""
    from . import facts

    have, kind = facts.current(ctx, r["case_id"]), _kind(ctx, r["case_id"])
    _contradict(ctx, r, fields_for(r["stage"], kind), set(have) | set(r["locked_content"]["facts"]), have)
    _csirt_differs(ctx, r, csirt)


def _cancel(ctx: Ctx, r: dict, why: str) -> None:
    """The approval was for something that is no longer so. The person who files must hear of it at once."""
    now = clock.now()
    ctx.run("INSERT INTO approvals (report_id, decision, reason, content_hash, decided_at) VALUES (%s,'cancelled',%s,%s,%s)", r["id"], why, r["locked_hash"], now)
    ctx.log("report.approval_cancelled", "report", r["id"], r["case_id"], stage=r["stage"], content_hash=r["locked_hash"], reason=why)
    _touch(ctx, r["id"], approved_by=None, approved_at=None, locked_hash=None, locked_content=None, status="draft", status_note=f"The approval was cancelled. {why}")
    case = ctx.get("The case", "SELECT ref, assignee_id FROM cases WHERE id=%s", r["case_id"])
    people = {u for u in (case["assignee_id"], r["submitted_by"], r["approved_by"], *clocks.recipients(ctx, r["case_id"], "representative")) if u}
    clocks.notify(ctx, sorted(people, key=str), r["case_id"], "approval", f"{case['ref']}: the approval of the {stage_label(r['stage']).lower()} was cancelled. {why} Do not file the old copy.", f"{r['id']}:cancelled:{clock.iso(now)}")


def on_csirt_changed(ctx: Ctx, case_id: UUID, old: str | None, new: str) -> None:
    for stage in STAGES:
        r = latest(ctx, case_id, stage, lock=True)
        if not r or stage == "user_advisory":
            continue
        if r["status"] == "filed":
            _csirt_differs(ctx, r, new)
        elif r["status"] == "approved" and (r["locked_content"].get("csirt") or new) != new:
            why = f"The coordinating CSIRT changed from {recipient(old)} to {recipient(new)}."
            _cancel(ctx, r, why)
            run_checks(ctx, r["id"])
            if return_to_approver(ctx, r["id"]):
                _touch(ctx, r["id"], status_note=f"{why} The text is the same as before.")
        elif r["status"] == "pending_approval" and old:
            _touch(ctx, r["id"], status_note=f"The coordinating CSIRT changed from {recipient(old)} to {recipient(new)}.")


def _csirt_differs(ctx: Ctx, r: dict, now: str | None) -> None:
    sent = r["locked_content"].get("csirt")
    if sent:
        _differ(ctx, r, "csirt_country", [], sent, now, f"Coordinating CSIRT: filed to \u201c{recipient(sent)}\u201d, now \u201c{recipient(now)}\u201d.")


def on_facts_changed(ctx: Ctx, case_id: UUID, changed: set[str]) -> None:
    from . import facts

    case = ctx.get("The case", "SELECT kind FROM cases WHERE id=%s", case_id)
    if case["kind"] not in ("vulnerability", "incident"):
        return
    have = facts.current(ctx, case_id)
    for stage in STAGES:
        r = latest(ctx, case_id, stage, lock=True)
        if not r:
            continue
        hit = [f for f in fields_for(stage, case["kind"]) if changed & set(f["facts"])]
        if r["status"] == "filed":
            _contradict(ctx, r, hit, changed, have)
            continue
        if not hit:
            continue
        before = content_hash(ctx, r)
        _fill_rules(ctx, r, case["kind"], have, only=changed)
        why = f"Changed: {', '.join(guard.FACTS[k]['label'].lower() for k in sorted(changed) if any(k in f['facts'] for f in hit))}."
        ctx.run("UPDATE report_fields SET stale=true, stale_reason=%s WHERE report_id=%s AND key=ANY(%s) AND value IS NOT NULL",
                why, r["id"], [f["key"] for f in hit if f["by"] == "ai"])
        prose_hit = ctx.one("SELECT 1 FROM report_fields WHERE report_id=%s AND stale", r["id"])
        if content_hash(ctx, r) == before and not prose_hit:
            continue
        if r["status"] == "approved":
            _cancel(ctx, r, why)
        elif r["status"] in ("pending_approval", "rejected"):
            _touch(ctx, r["id"], status="draft", status_note=f"Back in draft. {why}")
        run_checks(ctx, r["id"])
        if not prose_hit:
            return_to_approver(ctx, r["id"])


def _contradict(ctx: Ctx, r: dict, hit: list[dict], changed: set[str], have: dict) -> None:
    filed = r["locked_content"]["facts"]
    for key in sorted(changed):
        used = [f["key"] for f in hit if key in f["facts"]]
        old, new = filed.get(key), (have.get(key) or {}).get("value")
        if used:
            _differ(ctx, r, key, used, old, new, f"{guard.FACTS[key]['label']}: filed as \u201c{guard.fact_text(key, old) or 'empty'}\u201d, now \u201c{guard.fact_text(key, new) or 'empty'}\u201d.")


def _differ(ctx: Ctx, r: dict, key: str, used: list[str], old: Any, new: Any, msg: str) -> None:
    row = ctx.one("SELECT id FROM contradictions WHERE report_id=%s AND fact_key=%s AND decision IS NULL", r["id"], key)
    if canonical(old) == canonical(new):
        if row:
            ctx.run("UPDATE contradictions SET decision='next_report', decision_reason='It went back to its filed value.', decided_at=%s WHERE id=%s", clock.now(), row["id"])
            ctx.log("contradiction.settled", "report", r["id"], r["case_id"], fact=key, reason="It went back to its filed value.")
        return
    if row:
        ctx.run("UPDATE contradictions SET current_value=%s, message=%s WHERE id=%s", j(new), msg, row["id"])
    else:
        ctx.run("""INSERT INTO contradictions (case_id, report_id, fact_key, fields, filed_value, current_value, message, created_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""", r["case_id"], r["id"], key, used, j(old), j(new), msg, clock.now())
    ctx.log("report.contradicted", "report", r["id"], r["case_id"], stage=r["stage"], fact=key, filed=old, now=new)


def decide_contradiction(ctx: Ctx, cid: UUID, decision: str, reason: str) -> UUID:
    from . import facts

    r = load(ctx, ctx.get("That difference", "SELECT report_id FROM contradictions WHERE id=%s", cid)["report_id"], lock=True)
    c = ctx.get("That difference", "SELECT * FROM contradictions WHERE id=%s FOR UPDATE", cid)
    if c["decision"]:
        raise Conflict("This was already decided.")
    if decision not in ("update_now", "next_report", "outside"):
        raise DeskError("Choose to update now, to carry it into the next report, or to record how it was settled outside the Desk.")
    last = bool(ctx.one("SELECT 1 FROM reports WHERE case_id=%s AND stage='final_report' AND status='filed'", r["case_id"]))
    if decision == "update_now" and r["stage"] == "final_report":
        raise DeskError("A submitted final report cannot be edited on the ENISA platform. Take this to legal, then record here how it was settled.")
    if decision == "next_report" and last:
        raise DeskError("No report follows the final report. Update this one now, or record how the change was settled outside the Desk.")
    if decision == "outside" and not last:
        raise DeskError("A later report can still state this. Update now, or carry it into the next report.")
    if decision == "outside" and len(reason.strip()) < 5:
        raise DeskError("Say how this was settled, and with whom.")
    ctx.run("UPDATE contradictions SET decision=%s, decision_reason=%s, decided_by=%s, decided_at=%s WHERE id=%s", decision, reason.strip() or None, ctx.actor_id, clock.now(), cid)
    ctx.log("contradiction.decided", "report", r["id"], r["case_id"], fact=c["fact_key"], decision=decision, reason=reason)
    if decision == "update_now" and latest(ctx, r["case_id"], r["stage"])["id"] == r["id"]:
        now, kind, have = clock.now(), _kind(ctx, r["case_id"]), facts.current(ctx, r["case_id"])
        n = ctx.one("""INSERT INTO reports (case_id, stage, revision, schema_version, drafted_by, status_note, created_at, updated_at)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""", r["case_id"], r["stage"], r["revision"] + 1, SCHEMA["version"], ctx.actor_id,
                    "An update to the filed report. The filed copy stays as it is.", now, now)
        for key, f in fields(ctx, r["id"]).items():
            _put(ctx, n["id"], key, f["value"], f["origin"], f["fact_ids"])
        _fill_rules(ctx, n, kind, have)
        moved = {k for k, v in _fact_snapshot(ctx, r).items() if canonical(v) != canonical(r["locked_content"]["facts"].get(k))}
        keys = [f["key"] for f in fields_for(r["stage"], kind) if f["by"] == "ai" and moved & set(f["facts"])]
        ctx.run("UPDATE report_fields SET stale=true, stale_reason='A fact changed after filing.' WHERE report_id=%s AND key=ANY(%s)", n["id"], keys)
        ctx.log("report.opened", "report", n["id"], r["case_id"], stage=r["stage"], revision=n["revision"], schema_version=SCHEMA["version"])
        run_checks(ctx, n["id"])
    return r["case_id"]


def confirm_field(ctx: Ctx, report_id: UUID, key: str) -> None:
    """A person says their own wording still holds after a fact changed."""
    r = load(ctx, report_id, lock=True)
    if r["status"] not in {"analyst": ("draft", "rejected"), "approver": ("pending_approval",)}.get(ctx.role, ()):
        raise Conflict("Analysts keep wording in drafts, and approvers in reports waiting for approval. This one is neither for you.")
    if not ctx.run("UPDATE report_fields SET stale=false, stale_reason=NULL, updated_by=%s, updated_at=%s WHERE report_id=%s AND key=%s AND stale", ctx.actor_id, clock.now(), report_id, key):
        return
    ctx.log("report.wording_kept", "report", report_id, r["case_id"], field=key)
    run_checks(ctx, report_id)
