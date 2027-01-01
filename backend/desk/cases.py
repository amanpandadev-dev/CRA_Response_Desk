"""The case workflow. Rules move a case forward; a person decides wherever there is legal weight."""

import json
from datetime import datetime
from uuid import UUID

from . import clock, clocks, facts, learning, matching
from .db import Ctx
from .errors import Conflict, DeskError
from .ledger import sha256
from .library import COUNTRIES, CSIRTS, FACTS, FILED_STAGES, SCHEMA, STAGES, stage_label, suggest_csirt

KINDS = {"vulnerability": "Actively exploited vulnerability", "incident": "Severe incident", "none": "Neither, no report needed"}
OUT_OF_SCOPE = {"medical_device": "Medical devices under Regulation (EU) 2017/745 are outside the CRA (Article 2(2)).",
                "vehicle": "Type-approved vehicles under Regulation (EU) 2019/2144 are outside the CRA (Article 2(2)).",
                "aviation": "Products certified under Regulation (EU) 2018/1139 are outside the CRA (Article 2(3))."}
CATEGORIES = {"connected_product": "Connected product", "medical_device": "Medical device", "vehicle": "Vehicle", "aviation": "Aviation equipment"}


def get(ctx: Ctx, case_id: UUID, open_only: bool = False) -> dict:
    c = ctx.get("The case", "SELECT * FROM cases WHERE id=%s FOR UPDATE", case_id)
    if open_only and c["status"] == "closed":
        raise Conflict("This case is closed.")
    return c


def _lock_of(ctx: Ctx, table: str, what: str, row_id: UUID) -> dict:
    """The case first, then the row in it. Every change keeps this order, so two of them never wait for each other."""
    get(ctx, ctx.get(what, f"SELECT case_id FROM {table} WHERE id=%s", row_id)["case_id"], open_only=True)
    return ctx.get(what, f"SELECT * FROM {table} WHERE id=%s FOR UPDATE", row_id)


def touch(ctx: Ctx, case_id: UUID) -> None:
    ctx.run("UPDATE cases SET version=version+1 WHERE id=%s", case_id)


# ---------------------------------------------------------------- signals
def add_signal(ctx: Ctx, *, source: str, key: str, title: str, body: str, cve: str | None = None, reporter: str | None = None, received_at: datetime | None = None) -> dict | None:
    """Returns None when the same signal was already taken in."""
    row = ctx.one("""INSERT INTO signals (source, dedupe_key, title, body, cve, reporter, received_at, added_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                     ON CONFLICT (tenant_id, dedupe_key) DO NOTHING RETURNING *""", source, key, title[:300], body[:20000], cve, reporter, received_at or clock.now(), ctx.actor_id)
    if row:
        ctx.log("signal.received", "signal", row["id"], source=source, title=row["title"], cve=cve, body_sha256=sha256(row["body"]))
    return row


def scan_feeds(ctx: Ctx) -> int:
    """Turn exploited vulnerabilities that touch this tenant's parts lists into candidate signals. Never into a case."""
    parts, learned, n = parts_in_use(ctx), learning.live_rules(ctx), 0
    for a in ctx.all("SELECT * FROM advisories WHERE exploited_kev IS NOT NULL OR exploited_euvd IS NOT NULL ORDER BY coalesce(exploited_kev, exploited_euvd)"):
        if matching.evaluate(parts, a["packages"], learned)["matches"]:
            src = "kev" if a["exploited_kev"] else "euvd"
            n += bool(add_signal(ctx, source=src, key=f"feed:{a['id']}", title=f"{a['id']}: {a['title']}", cve=a["id"], reporter="CISA KEV" if src == "kev" else "ENISA EUVD",
                                 body=a["description"]))
    return n


def dismiss_signal(ctx: Ctx, signal_id: UUID, reason: str) -> None:
    if len(reason.strip()) < 5:
        raise DeskError("Say why this needs no case, in at least 5 characters.")
    ctx.get("The signal", "SELECT 1 FROM signals WHERE id=%s", signal_id)
    if not ctx.run("UPDATE signals SET status='dismissed', dismissed_reason=%s, decided_by=%s WHERE id=%s AND status='new'", reason.strip(), ctx.actor_id, signal_id):
        raise Conflict("This signal was already handled.")
    ctx.log("signal.dismissed", "signal", signal_id, reason=reason.strip())


def _attach(ctx: Ctx, case_id: UUID, s: dict) -> None:
    kind = "advisory" if s["source"] in ("kev", "euvd", "github", "osv") else {"ticket": "ticket", "customer": "customer_report", "threat_intel": "threat_note"}.get(s["source"], "note")
    ctx.run("UPDATE signals SET status='in_case', decided_by=%s WHERE id=%s", ctx.actor_id, s["id"])
    d = ctx.one("INSERT INTO documents (case_id, signal_id, kind, title, body, origin, occurred_at, added_by, created_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            case_id, s["id"], kind, s["title"], s["body"], s["reporter"] or s["source"], s["received_at"], ctx.actor_id, clock.now())
    ctx.log("signal.attached", "signal", s["id"], case_id, title=s["title"], document=d["id"], body_sha256=sha256(s["body"]))


def open_case(ctx: Ctx, title: str, cve: str | None = None, signal_ids: list[UUID] = ()) -> dict:
    title = title.strip()
    if not title:
        raise DeskError("Give the case a title.")
    now = clock.now()
    ctx.conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 11))", (str(ctx.tenant_id),))
    ctx.all("SELECT 1 FROM signals WHERE id=ANY(%s) ORDER BY id FOR UPDATE", list(signal_ids))
    n = ctx.one("SELECT count(*) AS n FROM cases WHERE ref LIKE %s", f"CRA-{now.year}-%")["n"] + 1
    c = ctx.one("INSERT INTO cases (ref, title, cve, assignee_id, opened_at, opened_by) VALUES (%s,%s,%s,%s,%s,%s) RETURNING *", f"CRA-{now.year}-{n:03d}", title[:300], cve, ctx.actor_id, now, ctx.actor_id)
    ctx.log("case.opened", "case", c["id"], c["id"], ref=c["ref"], title=c["title"], cve=cve)
    for sid in signal_ids:
        s = ctx.get("The signal", "SELECT * FROM signals WHERE id=%s FOR UPDATE", sid)
        if s["status"] != "new":
            raise Conflict("This signal already belongs to a case or was dismissed.")
        _attach(ctx, c["id"], s)
    facts.sync(ctx, c["id"])
    if cve:
        run_matching(ctx, c["id"])
    return ctx.one("SELECT * FROM cases WHERE id=%s", c["id"])


def attach_signal(ctx: Ctx, case_id: UUID, signal_id: UUID) -> None:
    get(ctx, case_id, open_only=True)
    s = ctx.get("The signal", "SELECT * FROM signals WHERE id=%s FOR UPDATE", signal_id)
    if s["status"] != "new":
        raise Conflict("This signal already belongs to a case or was dismissed.")
    _attach(ctx, case_id, s)
    touch(ctx, case_id)


def add_document(ctx: Ctx, case_id: UUID, kind: str, title: str, body: str, origin: str, occurred_at: datetime) -> dict:
    get(ctx, case_id, open_only=True)
    if kind not in ("ticket", "customer_report", "threat_note", "vendor_bulletin", "note", "engineering"):
        raise DeskError("Choose what kind of source this is.")
    if not title.strip() or not body.strip():
        raise DeskError("A source needs a title and its text.")
    d = ctx.one("INSERT INTO documents (case_id, kind, title, body, origin, occurred_at, added_by, created_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
                case_id, kind, title.strip()[:300], body[:20000], origin.strip()[:200] or "Analyst", occurred_at, ctx.actor_id, clock.now())
    ctx.log("document.added", "document", d["id"], case_id, kind=kind, title=d["title"], body_sha256=sha256(d["body"]))
    facts.bump(ctx, case_id, new_evidence=True)
    return d


# ---------------------------------------------------------------- matching
def parts_in_use(ctx: Ctx) -> list[dict]:
    return ctx.all("""SELECT c.id, c.product_version_id, c.ecosystem, c.name, c.version FROM components c JOIN sboms s ON s.id=c.sbom_id AND s.is_current""")


def evaluate(ctx: Ctx, case: dict) -> dict | None:
    adv = ctx.one("SELECT * FROM advisories WHERE id=%s", case["cve"]) if case["cve"] else None
    if not adv:
        return None
    return matching.evaluate(parts_in_use(ctx), adv["packages"], learning.live_rules(ctx)) | {"advisory": adv}


def add_match(ctx: Ctx, case_id: UUID, part: dict, method: str, reason: str, score: float | None) -> int:
    row = ctx.one("""INSERT INTO matches (case_id, product_version_id, component_name, component_version, ecosystem, package_name, method, reason, score, created_at)
                     VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (tenant_id, case_id, product_version_id, component_name) DO NOTHING RETURNING id""",
                  case_id, part["product_version_id"], part["name"], part.get("version"), part.get("ecosystem"), part["package"], method, reason, score, clock.now())
    if row:
        ctx.log("match.suggested", "match", row["id"], case_id, component=part["name"], version=part.get("version"), package=part["package"], method=method, reason=reason)
    return int(bool(row))


def run_matching(ctx: Ctx, case_id: UUID) -> dict:
    from . import jobs

    case = get(ctx, case_id, open_only=True)
    found = evaluate(ctx, case)
    if not found:
        raise DeskError("No saved advisory covers this case. Add the CVE to the case, or add the affected product by hand.")
    n = sum(add_match(ctx, case_id, m, "rule", m["reason"], 1.0) for m in found["matches"])
    ctx.log("match.rules_run", "case", case_id, case_id, matched=len(found["matches"]), left_over=len(found["leftovers"]), left_out_by_learned_rule=[f"{h['name']} {h.get('version') or ''}".strip() for h in found["hidden"]] or None)
    asked = bool(found["leftovers"]) and jobs.enqueue(ctx, case_id, "match")
    return {"added": n, "leftovers": len(found["leftovers"]), "ai_asked": asked, "left_out": len(found["hidden"])}


def add_match_by_hand(ctx: Ctx, case_id: UUID, product_version_id: UUID, component: str, reason: str) -> None:
    case = get(ctx, case_id, open_only=True)
    if len(reason.strip()) < 5 or not component.strip():
        raise DeskError("Name the part and say how you know this version is affected.")
    ctx.get("The product version", "SELECT id FROM product_versions WHERE id=%s", product_version_id)
    adv = ctx.one("SELECT packages FROM advisories WHERE id=%s", case["cve"]) if case["cve"] else None
    pkg = adv["packages"][0]["name"] if adv and adv["packages"] else component.strip()
    row = ctx.one("""INSERT INTO matches (case_id, product_version_id, component_name, package_name, method, reason, status, decided_by, decided_at, decision_reason, created_at)
                     VALUES (%s,%s,%s,%s,'person',%s,'confirmed',%s,%s,%s,%s)
                     ON CONFLICT (tenant_id, case_id, product_version_id, component_name) DO UPDATE SET status='confirmed', decided_by=excluded.decided_by,
                       decided_at=excluded.decided_at, decision_reason=excluded.decision_reason RETURNING id""",
                  case_id, product_version_id, component.strip(), pkg, reason.strip(), ctx.actor_id, clock.now(), reason.strip(), clock.now())
    ctx.log("match.added_by_hand", "match", row["id"], case_id, component=component, reason=reason.strip())
    facts.sync(ctx, case_id)
    facts.bump(ctx, case_id, new_evidence=True)


def decide_match(ctx: Ctx, match_id: UUID, confirm: bool, reason: str, why: str | None = None) -> UUID:
    """why, for a rejection: other_part teaches that the names differ, this_version that only this version is not affected."""
    m = _lock_of(ctx, "matches", "The match", match_id)
    status = "confirmed" if confirm else "rejected"
    if m["status"] == status:
        return m["case_id"]
    if (not confirm or m["status"] != "suggested") and len(reason.strip()) < 5:
        raise DeskError("Say why. The reason is kept with the case and can teach the matcher.")
    ctx.run("UPDATE matches SET status=%s, decided_by=%s, decided_at=%s, decision_reason=%s WHERE id=%s", status, ctx.actor_id, clock.now(), reason.strip() or None, match_id)
    ctx.log(f"match.{status}", "match", match_id, m["case_id"], component=m["component_name"], package=m["package_name"], method=m["method"], reason=reason.strip())
    differs = matching.norm(m["component_name"]) != matching.norm(m["package_name"])
    if m["method"] == "ai" and differs:
        scope = "name" if confirm or why == "other_part" else "version"
        part = m["component_name"] + (f" {m['component_version'] or 'without a version'}" if scope == "version" else "")
        learning.capture(ctx, m["case_id"], "same_as" if confirm else "not_same", {"component": m["component_name"], "package": m["package_name"], "ecosystem": m["ecosystem"], "version": m["component_version"], "scope": scope},
                         f"{part} is {'' if confirm else 'not '}{m['package_name']}{' in an affected version' if why == 'this_version' else ''}", reason.strip() or "Confirmed by the analyst.")
    facts.sync(ctx, m["case_id"])
    left = ctx.one("SELECT 1 FROM matches WHERE case_id=%s AND status<>'rejected'", m["case_id"])
    if not confirm and (m["method"] != "ai" or not left):  # the finding may rest on a product that is now ruled out
        facts.bump(ctx, m["case_id"], new_evidence=True)
    return m["case_id"]


# ---------------------------------------------------------------- classification, findings, awareness, CSIRT
def suggestion(ctx: Ctx, case: dict) -> dict:
    """Rules suggest; the analyst confirms. A feed hit is a candidate trigger and nothing more."""
    adv = ctx.one("SELECT * FROM advisories WHERE id=%s", case["cve"]) if case["cve"] else None
    finding = ctx.one("SELECT * FROM findings WHERE case_id=%s ORDER BY run_no DESC LIMIT 1", case["id"])
    versions = facts.confirmed_versions(ctx, case["id"])
    kind, reasons = None, []
    if adv and (adv["exploited_kev"] or adv["exploited_euvd"]):
        kind = "vulnerability"
        reasons.append(f"{adv['id']} is on {'the CISA KEV list' if adv['exploited_kev'] else 'the ENISA EUVD'} of exploited vulnerabilities. That shows it is exploited somewhere, not that your product was attacked.")
    if versions:
        reasons.append(f"{len(versions)} product version{'s are' if len(versions) != 1 else ' is'} confirmed to contain the affected part.")
    if finding:
        if finding["conclusion"] == "severe_incident":
            kind = "incident"
        elif finding["conclusion"] == "exploited":
            kind = "vulnerability"
        elif finding["conclusion"] == "none" and not versions:
            kind = "none"
        reasons.append(f"Investigation: {finding['summary']}")
    if kind is None:
        reasons.append("There is not enough in the case yet. Add a source or run the investigation.")
    cats = ctx.all("""SELECT DISTINCT p.code, p.category FROM matches m JOIN product_versions pv ON pv.id=m.product_version_id JOIN products p ON p.id=pv.product_id
                      WHERE m.case_id=%s AND m.status='confirmed'""", case["id"])
    outside = [c for c in cats if c["category"] in OUT_OF_SCOPE]
    in_scope = None if not cats else len(outside) < len(cats)
    scope = "Confirm an affected product to check the scope." if not cats else \
        " ".join(f"{c['code']}: {OUT_OF_SCOPE[c['category']]}" for c in outside) or "Every confirmed product is a connected product with no listed exclusion."
    return {"kind": kind, "reasons": reasons, "in_scope": in_scope, "scope_reason": scope}


def classify(ctx: Ctx, case_id: UUID, kind: str, in_scope: bool, reason: str) -> None:
    case = get(ctx, case_id, open_only=True)
    if kind not in KINDS:
        raise DeskError("Choose a classification.")
    hint = suggestion(ctx, case)
    overrides = (hint["kind"] and hint["kind"] != kind) or (hint["in_scope"] is not None and hint["in_scope"] != in_scope)
    if (overrides or case["kind"]) and len(reason.strip()) < 5:
        raise DeskError("This differs from the suggestion or from the earlier decision. Say why, in at least 5 characters.")
    if case["kind"] and case["kind"] != kind and ctx.one("SELECT 1 FROM reports WHERE case_id=%s AND status IN ('approved','filed')", case_id):
        raise Conflict("A report was already approved or filed under the earlier classification. Close this case and open a linked one.")
    if case["kind"] != kind:
        ctx.run("""UPDATE reports SET status='draft', status_note='The classification changed. Read every field again.' WHERE case_id=%s AND status IN ('pending_approval','rejected')""", case_id)
    ctx.run("UPDATE cases SET kind=%s, kind_reason=%s, kind_by=%s, in_scope=%s, scope_reason=%s WHERE id=%s", kind, reason.strip() or None, ctx.actor_id, in_scope, hint["scope_reason"], case_id)
    ctx.log("case.classified", "case", case_id, case_id, kind=kind, in_scope=in_scope, suggested=hint["kind"], reason=reason.strip())
    if overrides:
        learning.capture(ctx, case_id, "classification", {"suggested": hint["kind"], "decided": kind}, f"Classified as {KINDS[kind].lower()}", reason.strip())
    facts.sync(ctx, case_id)
    clocks.recompute(ctx, case_id)


def investigate(ctx: Ctx, case_id: UUID) -> None:
    from . import jobs

    get(ctx, case_id, open_only=True)
    done = ctx.one("SELECT count(*) AS n FROM findings WHERE case_id=%s", case_id)["n"]
    if done >= jobs.MAX_RUNS:
        raise DeskError(f"The investigator has run {jobs.MAX_RUNS} times on this case, which is its limit. Decide from the evidence found.")
    if not jobs.enqueue(ctx, case_id, "investigate"):
        raise DeskError("AI is switched off for this organisation. Read the sources and classify the case by hand.")
    ctx.log("investigation.requested", "case", case_id, case_id, run=done + 1)


def decide_finding(ctx: Ctx, finding_id: UUID, accept: bool, conclusion: str | None, reason: str) -> UUID:
    f = _lock_of(ctx, "findings", "The finding", finding_id)
    if f["status"] != "proposed":
        raise Conflict("This finding was already decided.")
    if f["stale"]:
        raise Conflict("The case changed after this run. Run the investigation again, or decide by hand under classification.")
    if not accept and (not conclusion or conclusion == f["conclusion"] or len(reason.strip()) < 5):
        raise DeskError("Choose a different conclusion and say why.")
    final = f["conclusion"] if accept else conclusion
    if final not in ("exploited", "affected", "severe_incident", "none", "unclear"):
        raise DeskError("Choose a conclusion.")
    ctx.run("UPDATE findings SET status=%s, conclusion=%s, decided_by=%s, decided_at=%s, decision_reason=%s WHERE id=%s", "accepted" if accept else "changed", final, ctx.actor_id, clock.now(), reason.strip() or None, finding_id)
    ctx.log("finding.accepted" if accept else "finding.changed", "finding", finding_id, f["case_id"], proposed=f["conclusion"], decided=final, reason=reason.strip())
    if not accept:
        learning.capture(ctx, f["case_id"], "finding", {"proposed": f["conclusion"], "decided": final}, f"Finding changed from {f['conclusion']} to {final}", reason.strip())
    return f["case_id"]


def confirm_csirt(ctx: Ctx, case_id: UUID, country: str, reason: str) -> None:
    before = get(ctx, case_id, open_only=True)["csirt_country"]
    if country not in COUNTRIES:
        raise DeskError("Choose an EU Member State.")
    hint = csirt_hint(ctx, case_id)
    if (not hint or hint["country"] != country) and len(reason.strip()) < 5:
        raise DeskError("This differs from the suggestion. Say why, in at least 5 characters. A wrong choice can invalidate the notice.")
    ctx.run("UPDATE cases SET csirt_country=%s, csirt_reason=%s, csirt_by=%s WHERE id=%s", country, reason.strip() or hint["why"], ctx.actor_id, case_id)
    ctx.log("csirt.confirmed", "case", case_id, case_id, country=country, csirt=CSIRTS["countries"][country][1], suggested=hint["country"] if hint else None, previous=before, reason=reason.strip())
    if before != country:
        from . import reports

        reports.on_csirt_changed(ctx, case_id, before, country)


def csirt_hint(ctx: Ctx, case_id: UUID) -> dict | None:
    tenant = ctx.get("The tenant", "SELECT * FROM tenants WHERE id=%s", ctx.tenant_id)
    use = ctx.all("SELECT country, sum(units)::int AS units FROM installed_base GROUP BY country")
    return suggest_csirt(tenant, use)


def assign(ctx: Ctx, case_id: UUID, user_id: UUID) -> None:
    get(ctx, case_id, open_only=True)
    u = ctx.get("That person", "SELECT * FROM users WHERE id=%s AND NOT disabled", user_id)
    if u["role"] != "analyst":
        raise DeskError("Cases are assigned to analysts.")
    ctx.run("UPDATE cases SET assignee_id=%s WHERE id=%s", user_id, case_id)
    ctx.log("case.assigned", "case", case_id, case_id, to=u["name"])


def link(ctx: Ctx, case_id: UUID, other_ref: str, reason: str) -> None:
    ctx.get("The case", "SELECT 1 FROM cases WHERE id=%s", case_id)
    other = ctx.get("A case with that number", "SELECT id, ref FROM cases WHERE ref=%s", other_ref.strip().upper())
    ctx.all("SELECT 1 FROM cases WHERE id=ANY(%s) ORDER BY id FOR UPDATE", [case_id, other["id"]])
    if other["id"] == case_id:
        raise DeskError("A case cannot be linked to itself.")
    for a, b in ((case_id, other["id"]), (other["id"], case_id)):
        ctx.run("INSERT INTO case_links (case_id, other_id, reason, created_by, created_at) VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING", a, b, reason.strip() or "Related", ctx.actor_id, clock.now())
    ctx.log("case.linked", "case", case_id, case_id, other=other["ref"], reason=reason.strip())


# ---------------------------------------------------------------- closing
def request_close(ctx: Ctx, case_id: UUID, reason: str) -> str:
    c = get(ctx, case_id)
    if c["status"] != "open":
        raise Conflict("This case is already closed or waiting to be closed.")
    if len(reason.strip()) < 5:
        raise DeskError("Say why the case can be closed.")
    if ctx.one("SELECT 1 FROM contradictions WHERE case_id=%s AND decision IS NULL LIMIT 1", case_id):
        raise Conflict("A fact changed after a report was filed. Decide under Reports what to do about it, then close the case.")
    # An update that was promised and never filed leaves its stage open, whatever was filed before it.
    done = {r["stage"] for r in ctx.all("SELECT DISTINCT ON (stage) stage, status FROM reports WHERE case_id=%s ORDER BY stage, revision DESC", case_id) if r["status"] == "filed"}
    if set(FILED_STAGES) <= done:
        ctx.run("UPDATE cases SET status='closed', close_reason=%s, close_requested_by=%s, closed_by=%s, closed_at=%s WHERE id=%s", reason.strip(), ctx.actor_id, ctx.actor_id, clock.now(), case_id)
        ctx.log("case.closed", "case", case_id, case_id, reason=reason.strip(), reports="all filed")
        return "closed"
    ctx.run("UPDATE cases SET status='closing', close_reason=%s, close_requested_by=%s WHERE id=%s", reason.strip(), ctx.actor_id, case_id)
    ctx.log("case.close_requested", "case", case_id, case_id, reason=reason.strip(), filed=sorted(done))
    clocks.notify(ctx, [u["id"] for u in ctx.all("SELECT id FROM users WHERE role='approver' AND NOT disabled")], case_id, "approval", f"{c['ref']}: closing without every report or update filed needs your confirmation.", f"{case_id}:close:{clock.iso(clock.now())}")
    return "closing"


def decide_close(ctx: Ctx, case_id: UUID, confirm: bool, reason: str) -> None:
    c = get(ctx, case_id)
    if c["status"] != "closing":
        raise Conflict("Nobody asked to close this case.")
    if c["close_requested_by"] == ctx.actor_id:
        raise DeskError("Closing without a report needs two different people.")
    if confirm and (n := ctx.one("SELECT count(*)::int AS n FROM contradictions WHERE case_id=%s AND decision IS NULL", case_id)["n"]):
        raise Conflict(f"Facts changed after a report was filed, and {n} of these differences {'is' if n == 1 else 'are'} not decided. An analyst decides that under Reports first.")
    if not confirm:
        if len(reason.strip()) < 5:
            raise DeskError("Say why the case stays open.")
        ctx.run("UPDATE cases SET status='open', close_reason=NULL, close_requested_by=NULL WHERE id=%s", case_id)
        ctx.log("case.close_refused", "case", case_id, case_id, reason=reason.strip())
        return
    clocks.stop_all(ctx, case_id)
    ctx.run("UPDATE cases SET status='closed', closed_by=%s, closed_at=%s WHERE id=%s", ctx.actor_id, clock.now(), case_id)
    ctx.log("case.closed", "case", case_id, case_id, reason=c["close_reason"], second_person=ctx.actor)


# ---------------------------------------------------------------- what comes next
def next_action(c: dict) -> dict:
    """One plain sentence on what the case waits for, and who has to act."""
    def say(who: str, text: str, tab: str) -> dict:
        return {"who": who, "text": text, "tab": tab}

    if c["status"] == "closed":
        return say("nobody", "Closed", "proof")
    if c["status"] == "closing" and c["difference_stage"]:
        return say("analyst", "Decide what to do about the changes since filing, before the case can close", c["difference_stage"])
    if c["status"] == "closing":
        return say("approver", "Confirm closing without every report", "overview")
    if not c["confirmed_products"] and not c["open_matches"] and c["rejected_matches"] and c["kind"] != "none":
        return say("analyst", "No product is left. Close the case, or add an affected product", "evidence")
    if not c["confirmed_products"] and c["kind"] != "none":
        return say("analyst", "Decide the product matches" if c["open_matches"] else "Find the affected products", "evidence")
    if not c["kind"]:
        return say("analyst", "Confirm the classification", "overview")
    if c["kind"] == "none":
        return say("analyst", "Close the case, or change the classification", "overview")
    if c["awareness_pending"]:
        return say("approver", "Confirm the changed awareness time", "overview")
    if not c["aware"]:
        return say("analyst", "Record when you became aware", "overview")
    if not c["csirt_country"]:
        return say("analyst", "Confirm the coordinating CSIRT", "overview")
    todo = [(s, c["reports"].get(s), stage_label(s).lower()) for s in FILED_STAGES]
    if not any(st not in (None, "filed") for _, st, _ in todo):  # a first report already under way goes before an update
        todo = [(s, c["updates"][s], f"update to the {stage_label(s).lower()}") for s in FILED_STAGES if s in c["updates"]] + todo
    for stage, status, label in todo:
        if status == "filed":
            continue
        if status is None or status == "draft":
            if stage == "final_report" and c["kind"] == "vulnerability" and not c["fix_known"]:
                return say("analyst", "Record when a fix became available", "facts")
            return say("analyst", f"{'Prepare' if status is None else 'Finish'} the {label}", stage)
        if status == "rejected":
            return say("analyst", f"Rework the rejected {label}", stage)
        if status == "pending_approval":
            return say("approver", f"Approve or reject the {label}", stage)
        return say("representative", f"File the {label} and save the receipt", stage)
    if c["open_matches"]:
        return say("analyst", "Decide the product matches that are still open", "evidence")
    if c["difference_stage"]:
        return say("analyst", "Decide what to do about the changes since filing", c["difference_stage"])
    return say("analyst", "Close the case", "overview")


SUMMARY_SQL = """
SELECT c.id, c.ref, c.title, c.kind, c.status, c.version, c.cve, c.csirt_country, c.opened_at, c.closed_at, u.name AS assignee,
  (SELECT count(*) FROM matches m WHERE m.case_id=c.id AND m.status='confirmed')::int AS confirmed_products,
  (SELECT count(*) FROM matches m WHERE m.case_id=c.id AND m.status='suggested')::int AS open_matches,
  (SELECT count(*) FROM matches m WHERE m.case_id=c.id AND m.status='rejected')::int AS rejected_matches,
  EXISTS (SELECT 1 FROM awareness a WHERE a.case_id=c.id AND a.status IN ('confirmed','pending')) AS aware,
  EXISTS (SELECT 1 FROM awareness a WHERE a.case_id=c.id AND a.status='pending') AS awareness_pending,
  (SELECT min(aware_at) FROM awareness a WHERE a.case_id=c.id AND a.status IN ('confirmed','pending')) AS aware_at,
  EXISTS (SELECT 1 FROM facts f WHERE f.case_id=c.id AND f.key='fix_available_at' AND f.superseded_at IS NULL) AS fix_known,
  coalesce((SELECT jsonb_object_agg(stage, status) FROM (SELECT DISTINCT ON (stage) stage, CASE WHEN bool_or(status='filed') OVER (PARTITION BY stage) THEN 'filed' ELSE status END AS status
     FROM reports r WHERE r.case_id=c.id ORDER BY stage, revision DESC) x), '{}') AS reports,
  coalesce((SELECT jsonb_object_agg(stage, status) FROM (SELECT DISTINCT ON (stage) stage, status, revision FROM reports r WHERE r.case_id=c.id ORDER BY stage, revision DESC) x
     WHERE revision > 1 AND status <> 'filed'), '{}') AS updates,
  coalesce((SELECT jsonb_agg(jsonb_build_object('stage', stage, 'starts_at', starts_at, 'due_at', due_at, 'state', state, 'met_at', met_at) ORDER BY due_at) FROM clocks k WHERE k.case_id=c.id), '[]') AS clocks,
  coalesce((SELECT jsonb_agg(DISTINCT p.code) FROM matches m JOIN product_versions pv ON pv.id=m.product_version_id JOIN products p ON p.id=pv.product_id WHERE m.case_id=c.id AND m.status='confirmed'), '[]') AS products,
  (SELECT count(*) FROM contradictions x WHERE x.case_id=c.id AND x.decision IS NULL)::int AS open_differences,
  (SELECT r.stage FROM contradictions x JOIN reports r ON r.id=x.report_id WHERE x.case_id=c.id AND x.decision IS NULL ORDER BY x.created_at LIMIT 1) AS difference_stage,
  coalesce((SELECT sum(cost_usd) FROM ai_calls a WHERE a.case_id=c.id), 0)::float AS cost_usd
FROM cases c LEFT JOIN users u ON u.id=c.assignee_id """


def board(ctx: Ctx, include_closed: bool = False) -> list[dict]:
    rows = ctx.all(SUMMARY_SQL + ("" if include_closed else "WHERE c.status<>'closed' ") + "ORDER BY c.opened_at DESC LIMIT 500")
    for r in rows:
        r["next"] = next_action(r)
        live = [k for k in r["clocks"] if k["state"] in ("running", "overdue")]
        r["due_at"] = live[0]["due_at"] if live else None
    far = "9999"
    # A deadline that runs comes first. Then cases nobody has dated yet, whose clock may already be running, oldest first.
    return sorted(rows, key=lambda r: (r["status"] == "closed", r["due_at"] or far, r["aware"], r["opened_at"]))


def bundle(ctx: Ctx, case_id: UUID) -> dict:
    """Everything one screen needs about a case."""
    from . import jobs, reports

    c = ctx.get("The case", SUMMARY_SQL + "WHERE c.id=%s", case_id)
    full = ctx.one("""SELECT c.kind_reason, c.in_scope, c.scope_reason, c.csirt_reason, c.close_reason, c.assignee_id, r.name AS close_requested_by, x.name AS closed_by
                      FROM cases c LEFT JOIN users r ON r.id=c.close_requested_by LEFT JOIN users x ON x.id=c.closed_by WHERE c.id=%s""", case_id)
    out = c | full | {"next": next_action(c), "suggestion": suggestion(ctx, c | full), "csirt_hint": csirt_hint(ctx, case_id)}
    out["csirt_name"] = CSIRTS["countries"][c["csirt_country"]][1] if c["csirt_country"] else None
    out["documents"] = ctx.all("SELECT d.*, u.name AS added_by_name FROM documents d LEFT JOIN users u ON u.id=d.added_by WHERE case_id=%s ORDER BY occurred_at", case_id)
    out["matches"] = ctx.all("""SELECT m.*, p.code, p.name AS product_name, pv.version AS product_version, u.name AS decided_by_name FROM matches m JOIN product_versions pv ON pv.id=m.product_version_id
                                JOIN products p ON p.id=pv.product_id LEFT JOIN users u ON u.id=m.decided_by WHERE m.case_id=%s ORDER BY m.status='rejected', m.method<>'rule', p.code, pv.version""", case_id)
    out["no_parts_list"] = ctx.all("""SELECT pv.id, p.code, pv.version FROM product_versions pv JOIN products p ON p.id=pv.product_id
                                      WHERE NOT EXISTS (SELECT 1 FROM sboms s WHERE s.product_version_id=pv.id) ORDER BY 2,3""")
    out["left_out"] = _left_out(ctx, c)
    out["prepared_by"] = reports.preparers(ctx, case_id)
    out["findings"] = ctx.all("SELECT f.*, u.name AS decided_by_name FROM findings f LEFT JOIN users u ON u.id=f.decided_by WHERE case_id=%s ORDER BY run_no DESC", case_id)
    out["runs_left"] = max(0, jobs.MAX_RUNS - len(out["findings"]))
    out["awareness"] = ctx.all("SELECT a.*, u.name AS set_by_name, d.name AS decided_by_name FROM awareness a JOIN users u ON u.id=a.set_by LEFT JOIN users d ON d.id=a.decided_by WHERE case_id=%s ORDER BY created_at DESC", case_id)
    out["facts"] = sorted(facts.current(ctx, case_id).values(), key=lambda f: list(FACTS).index(f["key"]))
    out["usage"] = facts.usage(ctx, facts.confirmed_versions(ctx, case_id))
    out["report_list"] = [_report_view(ctx, r) for r in ctx.all("SELECT * FROM reports WHERE case_id=%s ORDER BY created_at, revision", case_id)]
    out["differences"] = ctx.all("""SELECT x.*, r.stage, r.revision, u.name AS decided_by_name FROM contradictions x JOIN reports r ON r.id=x.report_id LEFT JOIN users u ON u.id=x.decided_by
                                    WHERE x.case_id=%s ORDER BY x.decision IS NOT NULL, x.created_at DESC""", case_id)
    out["jobs"] = ctx.all("SELECT id, step, stage, status, message, created_at, finished_at FROM ai_jobs WHERE case_id=%s ORDER BY created_at DESC LIMIT 12", case_id)
    out["links"] = ctx.all("SELECT c.id, c.ref, c.title, l.reason FROM case_links l JOIN cases c ON c.id=l.other_id WHERE l.case_id=%s", case_id)
    out["tickets"] = ctx.all("SELECT t.*, u.name AS requested_by_name, a.name AS approved_by_name FROM tickets t JOIN users u ON u.id=t.requested_by LEFT JOIN users a ON a.id=t.approved_by WHERE case_id=%s ORDER BY created_at", case_id)
    out["ai_cost"] = ctx.all("SELECT step, stage, count(*)::int AS calls, sum(tokens_in)::int AS tokens_in, sum(tokens_out)::int AS tokens_out, sum(cost_usd)::float AS cost_usd, avg(latency_ms)::int AS latency_ms, count(*) FILTER (WHERE outcome<>'ok')::int AS failed FROM ai_calls WHERE case_id=%s GROUP BY 1,2 ORDER BY 1,2", case_id)
    out["stages"] = [{"stage": s, "label": stage_label(s), "fields": [f for f in SCHEMA["stages"][s] if f.get("only") in (None, c["kind"] or "vulnerability")]} for s in STAGES]
    return out


def _left_out(ctx: Ctx, case: dict) -> list[dict]:
    """Parts a learned correction keeps out of the suggestions. Shown, because a correction can be wrong."""
    if case["status"] == "closed" or not learning.live_rules(ctx):
        return []
    found = evaluate(ctx, case)
    if not found or not found["hidden"]:
        return []
    listed = {(m["product_version_id"], m["component_name"]) for m in ctx.all("SELECT product_version_id, component_name FROM matches WHERE case_id=%s", case["id"])}
    names = {v["id"]: v for v in ctx.all("SELECT pv.id, p.code, pv.version FROM product_versions pv JOIN products p ON p.id=pv.product_id")}
    return [{"product_version_id": h["product_version_id"], "code": names[h["product_version_id"]]["code"], "product_version": names[h["product_version_id"]]["version"],
             "component": h["name"], "component_version": h.get("version"), "package": h["package"]} for h in found["hidden"] if (h["product_version_id"], h["name"]) not in listed]


def _report_view(ctx: Ctx, r: dict) -> dict:
    from . import reports

    h = reports.content_hash(ctx, r)
    names = {u["id"]: u["name"] for u in ctx.all("SELECT id, name FROM users")}
    return {k: v for k, v in r.items() if k not in ("locked_content", "tenant_id")} | {
        "label": stage_label(r["stage"]), "content_hash": h, "ai_check_done": r["ai_checked_hash"] == h,
        "drafts_left": max(0, reports.MAX_DRAFTS - r["ai_drafts"]), "to_write": reports.ai_todo(ctx, r),
        "fields": reports.fields(ctx, r["id"]),
        "checks": ctx.all("SELECT kind, severity, field, message FROM report_checks WHERE report_id=%s AND content_hash=%s ORDER BY severity, id", r["id"], h) + reports.undecided_matches(ctx, r),
        "decisions": [d | {"by": names.get(d["decided_by"])} for d in ctx.all("SELECT decision, reason_kind, reason, fields, content_hash, decided_by, decided_at FROM approvals WHERE report_id=%s ORDER BY decided_at, decision='cancelled'", r["id"])],
        "sent_again": [{"at": x["at"], "by": x["actor"], "note": p["note"]} for x in ctx.all("SELECT at, actor, payload FROM ledger WHERE case_id=%s AND action='report.submitted' AND object_id=%s ORDER BY seq", r["case_id"], str(r["id"]))
                       if (p := json.loads(x["payload"])).get("unchanged_since_rejection") and p.get("note")],
        "filing": ctx.one("SELECT f.*, u.name AS filed_by_name, x.name AS proof_name, x.sha256 AS proof_sha256 FROM filings f JOIN users u ON u.id=f.filed_by JOIN files x ON x.id=f.proof_file_id WHERE report_id=%s", r["id"]),
        "submitted_by_name": names.get(r["submitted_by"]), "drafted_by_name": names.get(r["drafted_by"]), "approved_by_name": names.get(r["approved_by"])}
