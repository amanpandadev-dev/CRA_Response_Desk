from datetime import date, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, File, Form, Query, Request, Response, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from .. import (
    cases,
    clock,
    clocks,
    companies,
    evidence,
    facts,
    helpdesk,
    intake,
    learning,
    ledger,
    library,
    live,
    oversight,
    policy,
    registry,
    reports,
    security,
    storage,
)
from ..config import settings
from ..db import Ctx, visiting
from ..errors import DeskError, NotFound
from ..integrations import erp, tickets
from .deps import COOKIE, TooMany, need, same_site

r = APIRouter(prefix="/api")


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_max_length=20_000)


# ---------------------------------------------------------------- session
class Login(In):
    organisation: str = Field(max_length=80)
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


@r.post("/login")
def login(body: Login, request: Request, response: Response) -> dict:
    from .app import LIMITER

    same_site(request)
    who = request.client.host if request.client else "?"
    if not LIMITER.ok(f"login:{who}:{body.organisation.strip().lower()}:{body.email.strip().lower()}", 10) or not LIMITER.ok(f"login:{who}", 60):
        raise TooMany("Too many attempts to sign in. Wait a minute, then try again.")
    cookie, _ = security.sign_in(body.organisation, body.email, body.password)
    response.set_cookie(COOKIE, cookie, httponly=True, samesite="strict", secure=settings().cookie_secure, max_age=settings().session_hours * 3600, path="/")
    return {"ok": True}


class Forgot(In):
    organisation: str = Field(max_length=80)
    email: str = Field(max_length=200)


@r.post("/password/forgot")
def forgot_password(body: Forgot, request: Request, later: BackgroundTasks) -> dict:
    _few(request, "forgot", 5)
    later.add_task(companies.forgot, body.organisation, body.email)
    return {"ok": True}  # the same for every account, also for one that does not exist


class NewPassword(In):
    code: str = Field(max_length=300)
    password: str = Field(max_length=200)


@r.post("/password/set")
def set_password(body: NewPassword, request: Request) -> dict:
    _few(request, "set", 20)
    return companies.use_link(body.code, body.password)


def _few(request: Request, what: str, limit: int) -> None:
    from .app import LIMITER

    same_site(request)
    if not LIMITER.ok(f"{what}:{request.client.host if request.client else '?'}", limit):
        raise TooMany("Too many tries. Wait a minute, then try again.")


@r.get("/config")
def config() -> dict:
    """What the sign-in page may know. Demo accounts are listed only in demo mode, and never with a password."""
    import json

    accounts = []
    path = settings().synthetic_dir / "demo-users.json"
    if settings().demo_mode and path.exists():
        accounts = [{k: u[k] for k in ("organisation", "email", "name", "role", "note")} for u in json.loads(path.read_text())["users"]]
    return {"demo": settings().demo_mode, "accounts": accounts}


@r.post("/logout")
def logout(request: Request, response: Response, ctx: Ctx = need("self.update", home=True)) -> dict:
    ctx.run("DELETE FROM sessions WHERE id=%s", request.state.sid)
    ctx.log("auth.logout", "user", ctx.actor_id)
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@r.get("/live")
def live_updates(request: Request, ctx: Ctx = need("self.read")) -> StreamingResponse:
    """Says that something changed, never what. The transaction is over before the stream starts."""
    return StreamingResponse(live.stream(request.state.tenant), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})


@r.get("/me")
def me(request: Request, ctx: Ctx = need("self.read")) -> dict:
    t = ctx.get("The organisation", "SELECT name, slug, timezone, kind, ai_enabled FROM tenants WHERE id=%s", ctx.tenant_id)
    return {"id": ctx.actor_id, "name": request.state.session["name"], "email": request.state.session["email"], "role": ctx.role, "duties": ctx.duties, "permissions": policy.permissions(ctx.role),
            "tenant": t, "csrf": security.csrf_for(request.state.sid), "ai_provider": settings().ai_provider, "support_expires": request.state.session.get("support_until"),
            "unread": ctx.one("SELECT count(*)::int AS n FROM notices WHERE user_id=%s AND read_at IS NULL", ctx.actor_id)["n"], "now": clock.now(),
            "library": {"facts": library.FACTS, "countries": library.COUNTRIES, "csirts": {k: v[1] for k, v in library.CSIRTS["countries"].items()}, "csirt_note": library.CSIRTS["note"], "schema_version": library.SCHEMA["version"],
                        "schema_note": library.SCHEMA["note"], "rules_version": library.OBLIGATIONS["version"], "to_verify": library.OBLIGATIONS["to_verify"], "counting": library.OBLIGATIONS["counting"],
                        "manual_hours": library.OBLIGATIONS["manual_form_when_hours_left"], "kinds": cases.KINDS, "categories": registry.CATEGORIES}}


class Password(In):
    current: str
    new: str


@r.post("/me/password")
def change_password(body: Password, request: Request, ctx: Ctx = need("self.update", home=True)) -> dict:
    u = ctx.get("The user", "SELECT * FROM users WHERE id=%s", ctx.actor_id)
    from .app import LIMITER

    if not LIMITER.ok(f"password:{ctx.actor_id}", 5):
        raise DeskError("Too many tries. Wait a minute.")
    if not security.check_password(body.current, u["password_hash"]):
        raise DeskError("The current password is not right.")
    if why := security.password_problem(body.new):
        raise DeskError(why)
    ctx.run("UPDATE users SET password_hash=%s WHERE id=%s", security.hash_password(body.new), ctx.actor_id)
    ctx.run("DELETE FROM sessions WHERE user_id=%s AND id<>%s", ctx.actor_id, request.state.sid)
    ctx.log("user.password_changed", "user", ctx.actor_id)
    return {"ok": True}


@r.get("/notices")
def notices(ctx: Ctx = need("self.read")) -> list[dict]:
    return ctx.all("SELECT id, case_id, level, message, created_at, read_at FROM notices WHERE user_id=%s ORDER BY created_at DESC LIMIT 100", ctx.actor_id)


@r.post("/notices/read")
def read_notices(ctx: Ctx = need("self.update")) -> dict:
    return {"read": ctx.run("UPDATE notices SET read_at=%s WHERE user_id=%s AND read_at IS NULL", clock.now(), ctx.actor_id)}


# ---------------------------------------------------------------- signals
@r.get("/signals")
def signals(ctx: Ctx = need("case.read")) -> list[dict]:
    return ctx.all("""SELECT s.*, u.name AS decided_by_name, d.case_id, c.ref AS case_ref FROM signals s LEFT JOIN users u ON u.id=s.decided_by LEFT JOIN documents d ON d.signal_id=s.id LEFT JOIN cases c ON c.id=d.case_id
                      ORDER BY s.status<>'new', s.received_at DESC LIMIT 300""")


class NewSignal(In):
    source: str
    title: str = Field(min_length=3, max_length=300)
    body: str = Field(min_length=3)
    cve: str | None = Field(None, pattern=r"^CVE-\d{4}-\d{4,}$")
    reporter: str | None = Field(None, max_length=200)
    key: str | None = Field(None, max_length=200)


@r.post("/signals")
def new_signal(body: NewSignal, ctx: Ctx = need("case.open")) -> dict:
    if body.source not in ("ticket", "customer", "threat_intel", "analyst"):
        raise DeskError("Choose where this signal comes from.")
    key = body.key or f"{body.source}:{ledger.sha256(body.title + body.body)[:32]}"
    s = cases.add_signal(ctx, source=body.source, key=key, title=body.title, body=body.body, cve=body.cve, reporter=body.reporter)
    return {"duplicate": s is None, "id": s and s["id"]}


class OpenCase(In):
    title: str = Field(min_length=3, max_length=300)
    cve: str | None = Field(None, pattern=r"^CVE-\d{4}-\d{4,}$")
    signals: list[UUID] = []


@r.post("/cases")
def open_case(body: OpenCase, ctx: Ctx = need("case.open")) -> dict:
    c = cases.open_case(ctx, body.title, body.cve, body.signals)
    return {"id": c["id"], "ref": c["ref"]}


class Reason(In):
    reason: str = ""


@r.post("/signals/{sid}/dismiss")
def dismiss(sid: UUID, body: Reason, ctx: Ctx = need("case.open")) -> dict:
    cases.dismiss_signal(ctx, sid, body.reason)
    return {"ok": True}


@r.post("/feeds/scan")
def scan(ctx: Ctx = need("case.open")) -> dict:
    return {"new": cases.scan_feeds(ctx)}


@r.get("/feeds")
def feed_status(ctx: Ctx = need("case.read")) -> dict:
    runs = ctx.all("SELECT DISTINCT ON (source) source, status, items, detail, at FROM feed_runs ORDER BY source, id DESC")
    return {"runs": runs, "advisories": ctx.one("SELECT count(*)::int AS n FROM advisories")["n"], "exploited": ctx.one("SELECT count(*)::int AS n FROM advisories WHERE exploited_kev IS NOT NULL OR exploited_euvd IS NOT NULL")["n"]}


# ---------------------------------------------------------------- cases
@r.get("/cases")
def board(closed: bool = False, ctx: Ctx = need("case.read")) -> list[dict]:
    return cases.board(ctx, include_closed=closed)


@r.get("/cases/{cid}")
def case(cid: UUID, ctx: Ctx = need("case.read")) -> dict:
    return cases.bundle(ctx, cid)


def done(ctx: Ctx, cid: UUID) -> dict:
    return {"ok": True, "version": ctx.get("The case", "SELECT version FROM cases WHERE id=%s", cid)["version"]}


class Assign(In):
    user_id: UUID


@r.post("/cases/{cid}/assign")
def assign(cid: UUID, body: Assign, ctx: Ctx = need("case.edit")) -> dict:
    cases.assign(ctx, cid, body.user_id)
    return done(ctx, cid)


@r.get("/analysts")
def analysts(ctx: Ctx = need("case.read")) -> list[dict]:
    return ctx.all("SELECT id, name FROM users WHERE role='analyst' AND NOT disabled ORDER BY name")


class Link(In):
    ref: str
    reason: str = ""


@r.post("/cases/{cid}/links")
def link(cid: UUID, body: Link, ctx: Ctx = need("case.edit")) -> dict:
    cases.link(ctx, cid, body.ref, body.reason)
    return done(ctx, cid)


@r.post("/cases/{cid}/signals/{sid}")
def attach(cid: UUID, sid: UUID, ctx: Ctx = need("case.edit")) -> dict:
    cases.attach_signal(ctx, cid, sid)
    return done(ctx, cid)


class Document(In):
    kind: str
    title: str = Field(max_length=300)
    body: str
    origin: str = ""
    occurred_at: datetime | None = None


@r.post("/cases/{cid}/documents")
def add_document(cid: UUID, body: Document, ctx: Ctx = need("case.edit")) -> dict:
    d = cases.add_document(ctx, cid, body.kind, body.title, body.body, body.origin, body.occurred_at or clock.now())
    return done(ctx, cid) | {"id": d["id"]}


@r.post("/cases/{cid}/match")
def run_match(cid: UUID, ctx: Ctx = need("case.edit")) -> dict:
    return cases.run_matching(ctx, cid)


class HandMatch(In):
    product_version_id: UUID
    component: str = Field(max_length=300)
    reason: str


@r.post("/cases/{cid}/matches")
def hand_match(cid: UUID, body: HandMatch, ctx: Ctx = need("case.edit")) -> dict:
    cases.add_match_by_hand(ctx, cid, body.product_version_id, body.component, body.reason)
    return done(ctx, cid)


class Verdict(In):
    accept: bool
    reason: str = ""


class MatchVerdict(Verdict):
    why: Literal["other_part", "this_version"] | None = Field(None, description="For a rejection. other_part: a different part, which can teach the matcher for every version. this_version: the same part, but this version is not affected.")


@r.post("/matches/{mid}/decide")
def decide_match(mid: UUID, body: MatchVerdict, ctx: Ctx = need("case.edit")) -> dict:
    return done(ctx, cases.decide_match(ctx, mid, body.accept, body.reason, body.why))


@r.post("/cases/{cid}/investigate")
def investigate(cid: UUID, ctx: Ctx = need("ai.request")) -> dict:
    cases.investigate(ctx, cid)
    return done(ctx, cid)


class FindingVerdict(Verdict):
    conclusion: str | None = None


@r.post("/findings/{fid}/decide")
def decide_finding(fid: UUID, body: FindingVerdict, ctx: Ctx = need("case.edit")) -> dict:
    return done(ctx, cases.decide_finding(ctx, fid, body.accept, body.conclusion, body.reason))


class Classify(In):
    kind: str
    in_scope: bool
    reason: str = ""


@r.post("/cases/{cid}/classify")
def classify(cid: UUID, body: Classify, ctx: Ctx = need("case.edit")) -> dict:
    cases.classify(ctx, cid, body.kind, body.in_scope, body.reason)
    return done(ctx, cid)


class Aware(In):
    aware_at: datetime
    evidence: str


@r.post("/cases/{cid}/awareness")
def awareness(cid: UUID, body: Aware, ctx: Ctx = need("case.edit")) -> dict:
    cases.get(ctx, cid, open_only=True)
    return {"status": clocks.set_awareness(ctx, cid, body.aware_at, body.evidence)}


@r.post("/awareness/{aid}/decide")
def decide_awareness(aid: UUID, body: Verdict, ctx: Ctx = need("awareness.confirm")) -> dict:
    return done(ctx, clocks.decide_awareness(ctx, aid, body.accept, body.reason))


class Csirt(In):
    country: str
    reason: str = ""


@r.post("/cases/{cid}/csirt")
def csirt(cid: UUID, body: Csirt, ctx: Ctx = need("case.edit")) -> dict:
    cases.confirm_csirt(ctx, cid, body.country, body.reason)
    return done(ctx, cid)


class Fact(In):
    key: str
    value: Any
    source: str
    document_id: UUID | None = None
    reason: str | None = None


@r.post("/cases/{cid}/facts")
def set_fact(cid: UUID, body: Fact, ctx: Ctx = need("case.edit")) -> dict:
    cases.get(ctx, cid, open_only=True)
    changed = facts.set_by_person(ctx, cid, body.key, body.value, source=body.source, document_id=body.document_id, reason=body.reason)
    return done(ctx, cid) | {"changed": sorted(changed)}


@r.get("/cases/{cid}/facts/{key}/history")
def fact_history(cid: UUID, key: str, ctx: Ctx = need("case.read")) -> list[dict]:
    return ctx.all("SELECT f.value, f.source, f.origin, f.reason, f.created_at, f.superseded_at, u.name AS entered_by_name FROM facts f LEFT JOIN users u ON u.id=f.entered_by WHERE case_id=%s AND key=%s ORDER BY created_at DESC", cid, key)


@r.get("/cases/{cid}/ledger")
def case_ledger(cid: UUID, ctx: Ctx = need("ledger.read")) -> list[dict]:
    return ctx.all("SELECT seq, at, actor, role, action, object_type, object_id, payload, hash FROM ledger WHERE case_id=%s ORDER BY seq DESC LIMIT 1000", cid)


@r.get("/cases/{cid}/customers")
def customers(cid: UUID, ctx: Ctx = need("customer.read")) -> list[dict]:
    """Who should get the user advisory. Built by rules; names never reach the AI."""
    out = []
    for v in facts.confirmed_versions(ctx, cid):
        out += ctx.all("SELECT customer_name, customer_contact, country, %s::text AS product, coalesce(version,'unknown') AS version, units, confidence, source FROM installed_base WHERE product_id=%s AND (version=%s OR version IS NULL)", v["code"], v["product_id"], v["version"])
    ctx.log("customers.viewed", "case", cid, cid, rows=len(out))
    return list({(x["customer_name"], x["product"], x["version"], x["country"]): x for x in out}.values())


@r.post("/cases/{cid}/close")
def close(cid: UUID, body: Reason, ctx: Ctx = need("case.close")) -> dict:
    return {"status": cases.request_close(ctx, cid, body.reason)}


@r.post("/cases/{cid}/close/decide")
def decide_close(cid: UUID, body: Verdict, ctx: Ctx = need("case.close_confirm")) -> dict:
    cases.decide_close(ctx, cid, body.accept, body.reason)
    return done(ctx, cid)


@r.get("/cases/{cid}/evidence-pack")
def evidence_pack(cid: UUID, ctx: Ctx = need("evidence.export")) -> Response:
    name, data = evidence.pack(ctx, cid)
    return Response(data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---------------------------------------------------------------- reports
class Start(In):
    use_ai: bool = True


@r.post("/cases/{cid}/reports/{stage}")
def start_report(cid: UUID, stage: str, body: Start, ctx: Ctx = need("report.submit")) -> dict:
    cases.get(ctx, cid, open_only=True)
    x = reports.start(ctx, cid, stage, body.use_ai)
    return {"id": x["id"], "ai_asked": x["job"]}


class Wording(In):
    value: str
    base: str | None = Field(None, description="The text you started from. With it, a text somebody else changed meanwhile is never overwritten.")


@r.put("/reports/{rid}/fields/{key}")
def edit_field(rid: UUID, key: str, body: Wording, ctx: Ctx = need("report.edit")) -> dict:
    reports.edit_field(ctx, rid, key, body.value, body.base if "base" in body.model_fields_set else reports.ANY)
    return {"ok": True}


@r.post("/reports/{rid}/fields/{key}/keep")
def keep_field(rid: UUID, key: str, ctx: Ctx = need("report.edit")) -> dict:
    reports.confirm_field(ctx, rid, key)
    return {"ok": True}


class Submit(In):
    note: str = Field("", max_length=1000, description="Needed only when nothing changed since a rejection: why the report should stand as it is.")


@r.post("/reports/{rid}/submit")
def submit(rid: UUID, body: Submit | None = None, ctx: Ctx = need("report.submit")) -> dict:
    return {"status": reports.submit(ctx, rid, body.note if body else "")["status"]}


class Approve(In):
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    csirt_country: str | None = Field(description="The CSIRT you saw, or null when none was confirmed. A change of recipient since then is refused.")


@r.post("/reports/{rid}/approve")
def approve(rid: UUID, body: Approve, ctx: Ctx = need("report.decide")) -> dict:
    return {"status": reports.approve(ctx, rid, body.content_hash, body.csirt_country if "csirt_country" in body.model_fields_set else reports.ANY)["status"]}


class Reject(In):
    kind: str
    reason: str
    fields: list[str] = []


@r.post("/reports/{rid}/reject")
def reject(rid: UUID, body: Reject, ctx: Ctx = need("report.decide")) -> dict:
    return {"status": reports.reject(ctx, rid, body.kind, body.reason, body.fields)["status"]}


@r.get("/reports/{rid}/packet")
def packet(rid: UUID, ctx: Ctx = need("case.read")) -> dict:
    return evidence.packet(ctx, rid)


@r.post("/reports/{rid}/file")
def file_report(rid: UUID, receipt: str = Form(max_length=200), filed_at: datetime = Form(), content_hash: str = Form(max_length=64), although_cancelled: bool = Form(False, description="True when this copy was filed on the platform although its approval has been cancelled since. The Desk then records what really happened."), proof: UploadFile = File(), ctx: Ctx = need("report.file")) -> dict:
    from ..errors import Denied

    if "representative" not in ctx.duties:
        raise Denied("Only the manufacturer's named representative records a filing.")
    if done_ := ctx.one("SELECT receipt_ref FROM filings WHERE report_id=%s", rid):
        sent = storage.sha256(proof.file.read(storage.MAX_PROOF + 1))
        reports.file(ctx, rid, receipt, filed_at, {"sha256": sent}, content_hash)  # the same filing again is a no-op, another one is refused
        return {"receipt": done_["receipt_ref"]}
    saved = storage.save_proof(ctx, proof.filename or "receipt", proof.file.read(storage.MAX_PROOF + 1))
    return {"receipt": reports.file(ctx, rid, receipt, filed_at, saved, content_hash, although_cancelled)["receipt_ref"]}


@r.get("/files/{fid}")
def get_file(fid: UUID, ctx: Ctx = need("case.read")) -> Response:
    f, raw = storage.read(ctx, fid)
    return Response(raw, media_type=f["mime"], headers={"Content-Disposition": f'attachment; filename="{f["name"]}"', "X-Content-Type-Options": "nosniff"})


class Difference(In):
    decision: str
    reason: str = ""


@r.post("/differences/{did}/decide")
def decide_difference(did: UUID, body: Difference, ctx: Ctx = need("contradiction.decide")) -> dict:
    return done(ctx, reports.decide_contradiction(ctx, did, body.decision, body.reason))


@r.get("/approvals")
def approvals(ctx: Ctx = need("case.read")) -> dict:
    return {
        "reports": ctx.all("""SELECT r.id, r.case_id, r.stage, r.revision, r.status, r.submitted_at, r.status_note, s.name AS submitted_by, c.ref, c.title, k.due_at, k.state AS clock_state FROM reports r JOIN cases c ON c.id=r.case_id
            LEFT JOIN users s ON s.id=r.submitted_by LEFT JOIN clocks k ON k.case_id=r.case_id AND k.stage=r.stage WHERE r.status='pending_approval' OR (r.status='approved' AND r.stage<>'user_advisory') ORDER BY k.due_at NULLS LAST"""),
        "awareness": ctx.all("SELECT a.id, a.case_id, a.aware_at, a.evidence, a.created_at, u.name AS set_by, c.ref, c.title FROM awareness a JOIN cases c ON c.id=a.case_id JOIN users u ON u.id=a.set_by WHERE a.status='pending' ORDER BY a.created_at"),
        "closing": ctx.all("SELECT c.id AS case_id, c.ref, c.title, c.close_reason, u.name AS requested_by FROM cases c LEFT JOIN users u ON u.id=c.close_requested_by WHERE c.status='closing'"),
        "tickets": ctx.all("SELECT t.id, t.case_id, t.integration, t.title, t.body, t.status, t.error, u.name AS requested_by, c.ref FROM tickets t JOIN cases c ON c.id=t.case_id JOIN users u ON u.id=t.requested_by WHERE t.status IN ('pending_approval','failed') ORDER BY t.created_at"),
    }


class Ticket(In):
    integration: str
    title: str
    body: str


@r.post("/cases/{cid}/tickets")
def request_ticket(cid: UUID, body: Ticket, ctx: Ctx = need("ticket.request")) -> dict:
    return {"id": tickets.request_ticket(ctx, cid, body.integration, body.title, body.body)["id"]}


@r.post("/tickets/{tid}/decide")
def decide_ticket(tid: UUID, body: Verdict, ctx: Ctx = need("ticket.decide")) -> dict:
    return done(ctx, tickets.decide_ticket(ctx, tid, body.accept))


# ---------------------------------------------------------------- learning
@r.get("/corrections")
def corrections(ctx: Ctx = need("learning.read")) -> dict:
    rows = ctx.all("SELECT x.*, m.name AS made_by_name, v.name AS reviewed_by_name, c.ref FROM corrections x JOIN users m ON m.id=x.made_by LEFT JOIN users v ON v.id=x.reviewed_by JOIN cases c ON c.id=x.case_id ORDER BY x.status<>'proposed', x.created_at DESC LIMIT 200")
    for x in rows:
        x["against"] = learning.against(ctx, x) if x["status"] == "proposed" else []
    return {"rows": rows, "baseline": learning.score(learning.gold(), learning.live_rules(ctx))}


@r.post("/corrections/{xid}/review")
def review(xid: UUID, body: Verdict, ctx: Ctx = need("learning.decide")) -> dict:
    x = learning.review(ctx, xid, body.accept, body.reason)
    return {"status": x["status"], "before": x["metric_before"], "after": x["metric_after"]}


# ---------------------------------------------------------------- products
@r.get("/products")
def products(ctx: Ctx = need("product.read")) -> list[dict]:
    rows = ctx.all("SELECT * FROM products ORDER BY code")
    versions = ctx.all("""SELECT pv.*, s.format, s.spec_version, s.component_count, s.skipped, s.created_at AS sbom_at, (SELECT count(*)::int FROM components c WHERE c.sbom_id=s.id AND c.version IS NULL) AS without_version,
                          (SELECT count(*)::int FROM sboms x WHERE x.product_version_id=pv.id) AS uploads FROM product_versions pv LEFT JOIN sboms s ON s.product_version_id=pv.id AND s.is_current ORDER BY pv.version DESC""")
    units = ctx.all("SELECT product_id, coalesce(version,'unknown') AS version, country, confidence, sum(units)::int AS units FROM installed_base GROUP BY 1,2,3,4 ORDER BY units DESC")
    return [p | {"versions": [v for v in versions if v["product_id"] == p["id"]], "installed": [u for u in units if u["product_id"] == p["id"]]} for p in rows]


@r.get("/versions/{vid}/parts")
def parts(vid: UUID, q: str = Query("", max_length=100), ctx: Ctx = need("product.read")) -> list[dict]:
    return ctx.all("SELECT c.name, c.version, c.ecosystem, c.licence FROM components c JOIN sboms s ON s.id=c.sbom_id AND s.is_current WHERE c.product_version_id=%s AND c.name ILIKE %s ORDER BY c.name LIMIT 500", vid, f"%{q}%")


class Product(In):
    code: str = Field(max_length=60)
    name: str = Field(max_length=200)
    category: str = "connected_product"
    description: str = ""


@r.post("/products")
def add_product(body: Product, ctx: Ctx = need("product.write")) -> dict:
    return {"id": registry.add_product(ctx, body.code, body.name, body.category, body.description)["id"]}


class Version(In):
    version: str = Field(max_length=60)
    released_on: date | None = None


@r.post("/products/{pid}/versions")
def add_version(pid: UUID, body: Version, ctx: Ctx = need("product.write")) -> dict:
    return {"id": registry.add_version(ctx, pid, body.version, body.released_on)["id"]}


@r.post("/versions/{vid}/sbom")
def upload_sbom(vid: UUID, file: UploadFile = File(), ctx: Ctx = need("product.write")) -> dict:
    from ..sbom import MAX_BYTES

    s = registry.load_sbom(ctx, vid, file.filename or "sbom.json", file.file.read(MAX_BYTES + 1))
    return {k: s[k] for k in ("id", "format", "spec_version", "component_count", "skipped", "without_version")}


@r.post("/installed-base/upload")
def upload_installed(file: UploadFile = File(), whole: bool = Form(False), check: bool = Form(True), ctx: Ctx = need("product.write")) -> dict:
    from ..unitfile import MAX_BYTES

    return registry.upload_installed(ctx, file.file.read(MAX_BYTES + 1), whole, check)


@r.post("/installed-base/sync")
def sync_installed(ctx: Ctx = need("product.write")) -> dict:
    """Reads the connected ERP. A demo company without a connection has a sample file instead."""
    import json

    if ctx.one("SELECT 1 FROM integrations WHERE kind='supabase' AND enabled"):
        return erp.sync(ctx)
    slug = ctx.get("The organisation", "SELECT slug FROM tenants WHERE id=%s", ctx.tenant_id)["slug"]
    path = settings().synthetic_dir / "erp" / f"{slug}.json"
    if not path.exists():
        raise DeskError("No ERP is connected. Set it up under Settings.")
    return registry.import_installed(ctx, "erp-simulated", json.loads(path.read_text())["rows"])


# ---------------------------------------------------------------- the Data page
@r.get("/data")
def data(ctx: Ctx = need("data.manage")) -> dict:
    return intake.overview(ctx)


@r.get("/data/vulnerabilities")
def own_vulnerabilities(q: str = Query("", max_length=100), ctx: Ctx = need("data.manage")) -> dict:
    return intake.entries(ctx, q)


class NewVulnerability(In):
    id: str
    title: str
    cve: str = ""
    product: str = ""
    version: str = ""
    component: str = ""
    details: str = ""
    found_by: str = ""
    found_on: str = ""


@r.post("/data/vulnerabilities")
def add_vulnerability(body: NewVulnerability, ctx: Ctx = need("data.manage")) -> dict:
    return {"id": intake.add_entry(ctx, body.model_dump())["id"]}


@r.post("/data/vulnerabilities/upload")
def upload_vulnerabilities(file: UploadFile = File(), check: bool = Form(True), ctx: Ctx = need("data.manage")) -> dict:
    from ..unitfile import MAX_BYTES

    return intake.upload_entries(ctx, file.file.read(MAX_BYTES + 1), check)


@r.get("/data/customers")
def all_customers(q: str = Query("", max_length=100), ctx: Ctx = need("data.manage")) -> dict:
    return intake.customers(ctx, q)


class NewCustomer(In):
    id: str
    product: str
    version: str = ""
    customer: str
    contact: str = ""
    country: str
    units: str
    confidence: str = ""


@r.post("/data/customers")
def add_customer(body: NewCustomer, ctx: Ctx = need("data.manage")) -> dict:
    intake.add_customer(ctx, body.model_dump())
    return {"ok": True}


# ---------------------------------------------------------------- proof and oversight
@r.get("/ledger")
def ledger_rows(before: int | None = None, action: str = Query("", max_length=60), ctx: Ctx = need("ledger.read")) -> list[dict]:
    return ctx.all("""SELECT l.seq, l.at, l.actor, l.role, l.action, l.object_type, l.object_id, l.case_id, c.ref, l.payload, l.prev_hash, l.hash FROM ledger l LEFT JOIN cases c ON c.id=l.case_id
                      WHERE (%s::bigint IS NULL OR l.seq < %s) AND l.action LIKE %s ORDER BY l.seq DESC LIMIT 100""", before, before, f"{action}%")


@r.get("/ledger/verify")
def verify_ledger(ctx: Ctx = need("ledger.read")) -> dict:
    out = ledger.verify(ctx.conn, ctx.tenant_id)
    ctx.log("ledger.verified", "ledger", ctx.tenant_id, ok=out["ok"], entries=out["entries"])
    return out


@r.get("/ai-calls/{aid}")
def ai_call(aid: UUID, ctx: Ctx = need("ledger.read")) -> dict:
    return ctx.get("The AI call", "SELECT * FROM ai_calls WHERE id=%s", aid)


@r.get("/oversight")
def oversee(ctx: Ctx = need("oversight.read")) -> dict:
    return oversight.view(ctx)


# ---------------------------------------------------------------- administration
@r.get("/admin")
def admin(ctx: Ctx = need("tenant.admin")) -> dict:
    return {"tenant": ctx.get("The organisation", "SELECT name, slug, legal_name, address, contact_email, main_establishment, establishment_basis, timezone, ai_enabled, daily_cost_cap::float AS daily_cost_cap FROM tenants WHERE id=%s", ctx.tenant_id),
            "users": ctx.all("SELECT id, email, name, role, duties, disabled, locked_until, awaiting_password, reset_asked_at FROM users ORDER BY disabled, role, name"),
            "integrations": ctx.all("SELECT kind, config, enabled, token_encrypted IS NOT NULL AS has_token, updated_at FROM integrations ORDER BY kind"),
            "grants": ctx.all("SELECT g.*, u.name AS granted_by_name FROM support_grants g JOIN users u ON u.id=g.granted_by ORDER BY g.created_at DESC LIMIT 50")}


class Settings_(In):
    legal_name: str | None = Field(None, max_length=200)
    address: str | None = Field(None, max_length=300)
    contact_email: str | None = Field(None, max_length=200)
    main_establishment: str | None = None
    establishment_basis: str | None = Field(None, max_length=500)
    timezone: str | None = None
    ai_enabled: bool | None = None
    daily_cost_cap: float | None = Field(None, ge=0, le=10000)


@r.patch("/admin/settings")
def save_settings(body: Settings_, ctx: Ctx = need("tenant.admin")) -> dict:
    from zoneinfo import available_timezones

    new = body.model_dump(exclude_unset=True)
    if new.get("timezone") and new["timezone"] not in available_timezones():
        raise DeskError("That time zone is not known.")
    if new.get("main_establishment") and new["main_establishment"] not in library.COUNTRIES:
        raise DeskError("Choose an EU Member State, or leave it empty.")
    if new:
        ctx.run(f"UPDATE tenants SET {', '.join(f'{k}=%s' for k in new)} WHERE id=%s", *new.values(), ctx.tenant_id)  # keys come from the model above
        ctx.log("settings.changed", "tenant", ctx.tenant_id, **new)
        for c in ctx.all("SELECT id FROM cases WHERE status='open'"):
            facts.sync(ctx, c["id"])
    return {"ok": True}


class User(In):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)
    name: str = Field(min_length=2, max_length=100)
    role: str
    duties: list[str] = []
    password: str | None = Field(None, max_length=200)  # without one, the answer holds a link


DUTIES = {"representative": "approver", "backup_approver": "approver", "manager": "approver", "backup_analyst": "analyst"}


def check_role(role: str, duties: list[str]) -> None:
    if role not in ("analyst", "approver", "tenant_admin", "auditor"):
        raise DeskError("Choose a role.")
    if bad := [d for d in duties if DUTIES.get(d) != role]:
        raise DeskError(f"This role cannot hold the duty: {', '.join(bad).replace('_', ' ')}.")


@r.post("/admin/users")
def add_user(body: User, ctx: Ctx = need("tenant.admin")) -> dict:
    check_role(body.role, body.duties)
    uid = companies.add_person(ctx, body.email.lower(), body.name, body.role, body.duties, body.password)
    return {"id": uid} | (companies.link(ctx, uid) if body.password is None else {})


@r.post("/admin/users/{uid}/password-link")
def user_password_link(uid: UUID, ctx: Ctx = need("tenant.admin")) -> dict:
    if uid == ctx.actor_id:
        raise DeskError("Change your own password under Account.")
    return companies.link(ctx, uid)


class UserChange(In):
    role: str
    duties: list[str] = []
    disabled: bool = False


@r.patch("/admin/users/{uid}")
def change_user(uid: UUID, body: UserChange, ctx: Ctx = need("tenant.admin")) -> dict:
    if uid == ctx.actor_id:
        raise DeskError("Another admin has to change your own access.")
    check_role(body.role, body.duties)
    u = ctx.get("The user", "SELECT * FROM users WHERE id=%s FOR UPDATE", uid)
    ctx.run("UPDATE users SET role=%s, duties=%s, disabled=%s, locked_until=NULL WHERE id=%s", body.role, body.duties, body.disabled, uid)
    ctx.run("DELETE FROM sessions WHERE user_id=%s", uid)
    ctx.log("user.changed", "user", uid, before={"role": u["role"], "duties": u["duties"], "disabled": u["disabled"]}, after=body.model_dump())
    return {"ok": True}


class Integration(In):
    enabled: bool
    repo: str = ""
    url: str = Field("", max_length=200)
    token: str | None = Field(None, max_length=2000)


@r.put("/admin/integrations/{kind}")
def set_integration(kind: str, body: Integration, ctx: Ctx = need("tenant.admin")) -> dict:
    if kind == "supabase":
        erp.configure(ctx, body.enabled, body.url, body.token)
        return {"ok": True}
    tickets.configure(ctx, kind, body.enabled, {"repo": body.repo}, body.token or None)
    return {"ok": True}


class Grant(In):
    operator_email: str = Field(max_length=200)
    reason: str = Field(min_length=5)
    hours: int = Field(ge=1, le=24)


@r.post("/admin/support-grants")
def grant(body: Grant, ctx: Ctx = need("tenant.admin")) -> dict:
    now, email = clock.now(), body.operator_email.strip().lower()
    known = False
    for tid in companies.tenants(ctx, "platform"):
        with visiting(ctx, tid) as t:
            known = known or bool(t.one("SELECT 1 FROM users WHERE lower(email)=%s AND role IN ('operator','product_admin') AND NOT disabled", email))
    if not known:
        raise DeskError("Nobody on the platform team uses this email. Check it with them.")
    g = ctx.one("INSERT INTO support_grants (operator_email, reason, granted_by, created_at, expires_at) VALUES (%s,%s,%s,%s,%s) RETURNING id", email, body.reason, ctx.actor_id, now, now + timedelta(hours=body.hours))
    ctx.log("support.granted", "support_grant", g["id"], operator=body.operator_email, reason=body.reason, hours=body.hours)
    return {"id": g["id"]}


@r.post("/admin/support-grants/{gid}/revoke")
def revoke(gid: UUID, ctx: Ctx = need("tenant.admin")) -> dict:
    if not ctx.run("UPDATE support_grants SET revoked_at=%s WHERE id=%s AND revoked_at IS NULL", clock.now(), gid):
        raise NotFound("An open grant")
    ctx.log("support.revoked", "support_grant", gid)
    return {"ok": True}


# ---------------------------------------------------------------- companies, for the product admin
@r.get("/companies")
def list_companies(request: Request, ctx: Ctx = need("company.manage", home=True)) -> list[dict]:
    return companies.overview(ctx, request.state.session["email"])


class Admin(In):
    person: str = Field(min_length=2, max_length=100)
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)


class Company(Admin):
    name: str = Field(min_length=2, max_length=100)
    slug: str = Field(max_length=40)
    timezone: str = Field("Europe/Berlin", max_length=60)


@r.post("/companies")
def create_company(body: Company, ctx: Ctx = need("company.manage", home=True)) -> dict:
    return companies.create(ctx, body.slug, body.name, body.timezone, body.person, body.email)


@r.post("/companies/{company}/admins")
def add_company_admin(company: UUID, body: Admin, ctx: Ctx = need("company.manage", home=True)) -> dict:
    return companies.add_admin(ctx, company, body.person, body.email)


@r.post("/companies/{company}/admins/{uid}/password-link")
def company_admin_link(company: UUID, uid: UUID, ctx: Ctx = need("company.manage", home=True)) -> dict:
    return companies.admin_link(ctx, company, uid)


# ---------------------------------------------------------------- platform operations
@r.get("/ops")
def ops(request: Request, ctx: Ctx = need("ops.read", home=True)) -> dict:
    from .app import METRICS

    grants = []
    for tid in companies.tenants(ctx, "manufacturer"):
        with visiting(ctx, tid) as t:
            name = t.get("The organisation", "SELECT name FROM tenants WHERE id=%s", tid)["name"]
            grants += [g | {"tenant": tid, "tenant_name": name} for g in t.all("SELECT id, reason, expires_at FROM support_grants WHERE operator_email=%s AND revoked_at IS NULL AND expires_at > %s", request.state.session["email"], clock.now())]
    tenants = ctx.all("SELECT * FROM tenant_health ORDER BY name")  # these five tables hold counts and no tenant content
    alerts = ctx.all("SELECT a.id, a.kind, a.message, a.opened_at, a.closed_at, h.name FROM ops_alerts a LEFT JOIN tenant_health h ON h.tenant=a.tenant ORDER BY a.closed_at IS NOT NULL, a.opened_at DESC LIMIT 50")
    feeds = ctx.all("SELECT DISTINCT ON (source) source, status, items, at FROM feed_runs ORDER BY source, id DESC")
    breaker = ctx.all("SELECT * FROM ai_breaker")
    queue = ctx.all("SELECT queue_name, status::text, count(*)::int AS n FROM procrastinate_jobs WHERE status IN ('todo','doing','failed') GROUP BY 1,2 ORDER BY 1,2")
    return {"tenants": tenants, "alerts": alerts, "feeds": feeds, "breaker": breaker, "queue": queue, "grants": grants, "requests": METRICS.view(), "in_support": request.state.session["support_tenant"]}


class Enter(In):
    tenant: UUID
    grant: UUID


@r.post("/ops/support/enter")
def enter(body: Enter, request: Request, ctx: Ctx = need("ops.support", home=True)) -> dict:
    s = request.state.session
    with visiting(ctx, body.tenant, actor=f"{s['name']} (platform support)", actor_id=ctx.actor_id, role=policy.SUPPORT) as t:
        g = t.one("SELECT * FROM support_grants WHERE id=%s AND operator_email=%s AND revoked_at IS NULL AND expires_at > %s", body.grant, s["email"], clock.now())
        if not g:
            raise DeskError("This organisation has not granted you access, or the grant has ended.")
        t.log("support.session_started", "support_grant", g["id"], reason=g["reason"], expires_at=g["expires_at"])
    ctx.run("UPDATE sessions SET support_tenant=%s, support_grant=%s WHERE id=%s", body.tenant, body.grant, request.state.sid)
    ctx.log("support.entered", "tenant", body.tenant, grant=body.grant)
    return {"ok": True}


@r.post("/ops/support/leave")
def leave(request: Request, ctx: Ctx = need("ops.support", home=True)) -> dict:
    s = request.state.session
    if s["support_tenant"]:
        with visiting(ctx, s["support_tenant"], actor=f"{s['name']} (platform support)", actor_id=ctx.actor_id, role=policy.SUPPORT) as t:
            t.log("support.session_ended", "support_grant", s["support_grant"])
        ctx.run("UPDATE sessions SET support_tenant=NULL, support_grant=NULL WHERE id=%s", request.state.sid)
    return {"ok": True}


# ---------------------------------------------------------------- help chat
class Message(In):
    body: str = Field(min_length=1, max_length=2000)


class Done(In):
    solved: bool


class Seen(In):
    chat: UUID
    up_to: int = Field(ge=0, le=2**62)


@r.get("/help")
def help_chat(ctx: Ctx = need("help.use")) -> dict:
    return helpdesk.mine(ctx)


@r.post("/help/messages")
def help_write(body: Message, later: BackgroundTasks, ctx: Ctx = need("help.use")) -> dict:
    from .app import LIMITER

    if not LIMITER.ok(f"help:{ctx.actor_id}", 15):
        raise TooMany("That was a lot at once. Wait a minute, then go on.")
    got = helpdesk.write(ctx, body.body)
    if got["ask_dex"]:
        later.add_task(helpdesk.answer, ctx.tenant_id, got["chat"], got["message"])  # after the message is saved
    return {"ok": True}


@r.post("/help/team")
def help_team(ctx: Ctx = need("help.use")) -> dict:
    return helpdesk.ask_team(ctx)


@r.post("/help/dex")
def help_dex(ctx: Ctx = need("help.use")) -> dict:
    return helpdesk.back_to_dex(ctx)


@r.post("/help/close")
def help_close(body: Done, ctx: Ctx = need("help.use")) -> dict:
    return helpdesk.finish(ctx, body.solved)


@r.post("/help/seen")
def help_seen(body: Seen, ctx: Ctx = need("help.use")) -> dict:
    return helpdesk.seen(ctx, body.chat, body.up_to)


@r.get("/help/requests")
def help_requests(ctx: Ctx = need("help.answer", home=True)) -> list[dict]:
    return helpdesk.requests(ctx)


@r.get("/help/requests/{tenant}/{chat}")
def help_request(tenant: UUID, chat: UUID, ctx: Ctx = need("help.answer", home=True)) -> dict:
    return helpdesk.read(ctx, tenant, chat)


class Join(In):
    take_over: bool = False


@r.post("/help/requests/{tenant}/{chat}/join")
def help_join(tenant: UUID, chat: UUID, body: Join, ctx: Ctx = need("help.answer", home=True)) -> dict:
    return helpdesk.join(ctx, tenant, chat, body.take_over)


@r.post("/help/requests/{tenant}/{chat}/reply")
def help_reply(tenant: UUID, chat: UUID, body: Message, ctx: Ctx = need("help.answer", home=True)) -> dict:
    return helpdesk.reply(ctx, tenant, chat, body.body)


@r.post("/help/requests/{tenant}/{chat}/close")
def help_end(tenant: UUID, chat: UUID, body: Done, ctx: Ctx = need("help.answer", home=True)) -> dict:
    return helpdesk.end(ctx, tenant, chat, body.solved)
