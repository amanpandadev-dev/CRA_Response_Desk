"""AI work as rows in the database. A job reads the case, lets go of the database while the model thinks, then saves
its answer only if the case has not changed meanwhile. Clocks and approvals never wait for a job."""

import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from uuid import UUID

from . import clock, facts, reports
from .ai import investigator, steps
from .ai.gateway import AIUnavailable, Call
from .config import settings
from .db import Ctx, j, tenant_tx
from .ledger import canonical, sha256
from .library import OBLIGATIONS, SCHEMA, fields_for

log = logging.getLogger("desk.jobs")
ROLE = {"match": "matcher", "investigate": "investigator", "draft": "drafter", "check": "checker"}
MAX_ATTEMPTS = 3
BEAT, SILENT = 10, 45  # seconds between two signs of life, and after how many without one a job counts as cut off


def enqueue(ctx: Ctx, case_id: UUID, step: str, stage: str = "", params: dict | None = None) -> bool:
    """False when AI is switched off, so the caller can carry on by hand. One open job per case, step and stage."""
    if not ctx.get("The tenant", "SELECT ai_enabled FROM tenants WHERE id=%s", ctx.tenant_id)["ai_enabled"]:
        return False
    row = ctx.one("""INSERT INTO ai_jobs (case_id, step, stage, params, requested_by, created_at) VALUES (%s,%s,%s,%s,%s,%s)
                     ON CONFLICT (tenant_id, case_id, step, stage) WHERE status IN ('queued','running')
                     DO UPDATE SET params=CASE WHEN ai_jobs.status='queued' THEN excluded.params ELSE ai_jobs.params END RETURNING id""",
                  case_id, step, stage, j(params or {}), ctx.actor_id, clock.now())
    tenant_id, job_id = ctx.tenant_id, row["id"]
    ctx.after_commit.append(lambda: dispatch(tenant_id, job_id))
    return True


def is_open(ctx: Ctx, case_id: UUID, step: str, stage: str = "") -> bool:
    return bool(ctx.one("SELECT 1 FROM ai_jobs WHERE case_id=%s AND step=%s AND stage=%s AND status IN ('queued','running')", case_id, step, stage))


def dispatch(tenant_id: UUID, job_id: UUID) -> None:
    if settings().jobs_inline:
        run(tenant_id, job_id)
    else:
        from .worker import defer_job

        defer_job(tenant_id, job_id)


@contextmanager
def _alive(tenant_id: UUID, job_id: UUID) -> Iterator[None]:
    """Says every few seconds that this job is still worked on."""
    stop = threading.Event()

    def beat() -> None:
        while not stop.wait(BEAT):
            try:
                with tenant_tx(tenant_id) as ctx:
                    ctx.run("UPDATE ai_jobs SET heartbeat_at=%s WHERE id=%s AND status='running'", clock.now(), job_id)
            except Exception:
                log.exception("a sign of life could not be saved")

    t = threading.Thread(target=beat, daemon=True)
    t.start()
    try:
        yield
    finally:
        stop.set()


def _mine(ctx: Ctx, job: dict) -> bool:
    """The case is locked first, as everywhere. False when this run was given up for dead and another one took over."""
    ctx.run("SELECT 1 FROM cases WHERE id=%s FOR UPDATE", job["case_id"])
    now = ctx.one("SELECT status, attempts FROM ai_jobs WHERE id=%s FOR UPDATE", job["id"])
    return now["status"] == "running" and now["attempts"] == job["attempts"]


def run(tenant_id: UUID, job_id: UUID) -> None:
    with tenant_tx(tenant_id) as ctx:
        job = ctx.one("UPDATE ai_jobs SET status='running', message=NULL, started_at=%s, heartbeat_at=%s, attempts=attempts+1 WHERE id=%s AND status='queued' RETURNING *", clock.now(), clock.now(), job_id)
        if not job:
            return  # already done or running: a repeated delivery does nothing
        case = ctx.get("The case", "SELECT * FROM cases WHERE id=%s", job["case_id"])
        inputs = LOAD[job["step"]](ctx, case, job["params"])
    call = Call(tenant_id, case["id"], case["version"], job["step"], ROLE[job["step"]], job["stage"])
    try:
        with _alive(tenant_id, job_id):
            result = THINK[job["step"]](call, inputs) if inputs is not None else None
    except AIUnavailable as e:
        with tenant_tx(tenant_id) as ctx:
            if _mine(ctx, job):
                _finish(ctx, job, "failed", str(e))
                FAILED[job["step"]](ctx, case, job, str(e))
        return
    except Exception as e:
        log.exception("AI job crashed")
        with tenant_tx(tenant_id) as ctx:
            if not _mine(ctx, job):
                return
            if job["attempts"] < MAX_ATTEMPTS:
                ctx.run("UPDATE ai_jobs SET status='queued', message=%s WHERE id=%s", AGAIN, job_id)
            else:
                ctx.run("INSERT INTO dead_letters (kind, ref, error, created_at) VALUES ('ai_job',%s,%s,%s)", str(job_id), type(e).__name__, clock.now())
                FAILED[job["step"]](ctx, case, job, "The step stopped because of an error.")
                _finish(ctx, job, "failed", "The step stopped because of an error. Continue by hand.")
        return
    with tenant_tx(tenant_id, actor=f"AI {ROLE[job['step']]}", role="ai") as ctx:
        if not _mine(ctx, job):
            return
        now_v = ctx.get("The case", "SELECT version FROM cases WHERE id=%s", case["id"])["version"]
        if now_v != case["version"]:
            ctx.log("ai.answer_discarded", "ai_job", job_id, case["id"], step=job["step"], read_version=case["version"], case_version=now_v)
            again = job["step"] != "investigate"  # an investigation is one of three, so a person decides about the next one
            _finish(ctx, job, "stale", "The case changed while the assistant was working, so its answer was not used. " + ("It is working on it again." if again else "Run it again when you are ready."))
            if again:
                enqueue(ctx, case["id"], job["step"], job["stage"], job["params"])
            return
        _finish(ctx, job, "done", None)  # closed first, so that saving can queue the next step of the same kind
        if result is not None:
            SAVE[job["step"]](ctx, case, job, result)


AGAIN = "The step was interrupted. It starts again by itself within two minutes."
GIVEN_UP = "The step was interrupted several times. Continue by hand."


def _finish(ctx: Ctx, job: dict, status: str, message: str | None) -> None:
    ctx.run("UPDATE ai_jobs SET status=%s, message=%s, finished_at=%s WHERE id=%s", status, message, clock.now(), job["id"])


def recover(ctx: Ctx) -> int:
    """After a restart: put back what was running, and send out what was never delivered."""
    now, tid = clock.now(), ctx.tenant_id
    silent = "FROM ai_jobs WHERE status='running' AND coalesce(heartbeat_at, started_at) < %s"
    if ctx.one(f"SELECT 1 {silent} LIMIT 1", now - timedelta(seconds=SILENT)):
        ctx.all(f"SELECT 1 FROM cases WHERE id IN (SELECT case_id {silent}) ORDER BY id FOR UPDATE", now - timedelta(seconds=SILENT))
        for job in ctx.all(f"SELECT * {silent} ORDER BY id FOR UPDATE", now - timedelta(seconds=SILENT)):
            if job["attempts"] < MAX_ATTEMPTS:
                ctx.run("UPDATE ai_jobs SET status='queued', message=%s WHERE id=%s", AGAIN, job["id"])
                continue
            _finish(ctx, job, "failed", GIVEN_UP)
            FAILED[job["step"]](ctx, ctx.get("The case", "SELECT * FROM cases WHERE id=%s", job["case_id"]), job, GIVEN_UP)
    rows = ctx.all("SELECT id FROM ai_jobs WHERE status='queued' AND created_at < %s", now - timedelta(seconds=60))
    for r in rows:
        ctx.after_commit.append(lambda jid=r["id"]: dispatch(tid, jid))
    return len(rows)


# ---------------------------------------------------------------- match
def _load_match(ctx: Ctx, case: dict, params: dict):
    from . import cases

    found = cases.evaluate(ctx, case)
    return (found["advisory"], found["leftovers"]) if found and found["leftovers"] else None


def _save_match(ctx: Ctx, case: dict, job: dict, ranked: list[dict]) -> None:
    from . import cases

    found = cases.evaluate(ctx, case)
    left = {str(p["id"]): p for p in found["leftovers"]} if found else {}
    n = 0
    for c in ranked:
        p = left.get(c["component_id"])
        if p and c["likely_same"]:
            n += cases.add_match(ctx, case["id"], p, "ai", c["reason"], c["likelihood"])
    ctx.log("match.ranked", "case", case["id"], case["id"], suggested=n, considered=len(ranked))


# ---------------------------------------------------------------- investigate
def _load_investigate(ctx: Ctx, case: dict, params: dict):
    docs = ctx.all("SELECT id, body FROM documents WHERE case_id=%s", case["id"])
    prods = ctx.all("""SELECT DISTINCT p.code, pv.version, m.component_name, m.component_version, m.status, m.method FROM matches m
                       JOIN product_versions pv ON pv.id=m.product_version_id JOIN products p ON p.id=pv.product_id
                       WHERE m.case_id=%s AND m.status<>'rejected' ORDER BY m.status, m.method DESC, p.code""", case["id"])
    pkg = ctx.one("SELECT package_name FROM matches WHERE case_id=%s ORDER BY method DESC LIMIT 1", case["id"])
    have = facts.current(ctx, case["id"])
    data = {"case": case["ref"], "title": case["title"], "cve": case["cve"], "package": pkg["package_name"] if pkg else None, "products": prods,
            "facts": {k: f["value"] for k, f in have.items() if k != "manufacturer"}}
    return data, {str(d["id"]): d["body"] for d in docs}


def _save_investigate(ctx: Ctx, case: dict, job: dict, r: dict) -> None:
    run_no = ctx.one("SELECT count(*) AS n FROM findings WHERE case_id=%s", case["id"])["n"] + 1
    f = r["finding"] or {"conclusion": "unclear", "summary": f"The investigation is incomplete. {r['stopped']}", "claims": [], "open_questions": []}
    ctx.run("UPDATE findings SET stale=true WHERE case_id=%s AND status='proposed'", case["id"])
    row = ctx.one("""INSERT INTO findings (case_id, case_version, run_no, conclusion, summary, claims, questions, trace, complete, created_at)
                     VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id, summary, claims""", case["id"], case["version"], run_no, f["conclusion"], f["summary"], j(f["claims"]),
                  j(f["open_questions"]), j(r["trace"]), r["finding"] is not None, clock.now())
    ctx.log("finding.proposed", "finding", row["id"], case["id"], conclusion=f["conclusion"], complete=r["finding"] is not None, turns=r["turns"], questions=f["open_questions"],
            summary_sha256=sha256(row["summary"]), claims_sha256=sha256(canonical(row["claims"])))


# ---------------------------------------------------------------- draft
def _load_draft(ctx: Ctx, case: dict, params: dict):
    r = reports.load(ctx, UUID(params["report_id"]))
    want = set(params["fields"]) & set(reports.ai_todo(ctx, r))
    if not want or r["status"] not in ("draft", "rejected"):
        return None
    specs = [f for f in fields_for(r["stage"], case["kind"]) if f["key"] in want and f["by"] == "ai"]
    have = facts.current(ctx, case["id"])
    keys = {k for s in specs for k in s["facts"]}
    comment = ctx.one("SELECT reason, fields FROM approvals WHERE report_id=%s AND decision='rejected' AND reason_kind='unclear' ORDER BY decided_at DESC LIMIT 1", r["id"])
    comments = {k: comment["reason"] for k in comment["fields"]} if comment else {}
    return specs, {k: have[k]["value"] for k in sorted(keys) if k in have}, comments, [p["code"] for p in ctx.all("SELECT code FROM products")]


def _save_draft(ctx: Ctx, case: dict, job: dict, written: list[dict]) -> None:
    reports.apply_draft(ctx, UUID(job["params"]["report_id"]), written)


def _draft_failed(ctx: Ctx, case: dict, job: dict, why: str) -> None:
    rid = UUID(job["params"]["report_id"])
    ctx.run("UPDATE reports SET ai_drafts=ai_drafts+1, status_note=%s WHERE id=%s", f"{why} The known facts are filled in. Write the rest by hand.", rid)
    ctx.log("report.draft_failed", "report", rid, case["id"], reason=why)
    reports.run_checks(ctx, rid)


# ---------------------------------------------------------------- check
def _load_check(ctx: Ctx, case: dict, params: dict):
    r = reports.load(ctx, UUID(params["report_id"]))
    if r["status"] in ("approved", "filed"):
        return None
    rows = reports.fields(ctx, r["id"])
    have = facts.current(ctx, case["id"])
    prose = [f["key"] for f in SCHEMA["stages"][r["stage"]] if f["by"] == "ai"]
    earlier = [{"stage": e["stage"], "fields": e["locked_content"]["fields"]} for e in ctx.all("SELECT stage, locked_content FROM reports WHERE case_id=%s AND status='filed' ORDER BY created_at", case["id"])]
    return {k: f["value"] for k, f in rows.items()}, prose, {k: f["value"] for k, f in have.items()}, earlier, reports.content_hash(ctx, r)


def _think_check(call: Call, x: tuple) -> tuple:
    return x[4], steps.check_draft(call, x[0], x[1], x[2], x[3])


def _save_check(ctx: Ctx, case: dict, job: dict, result: tuple) -> None:
    rid = UUID(job["params"]["report_id"])
    if reports.apply_check(ctx, rid, *result):
        if job["params"].get("then_return"):
            reports.return_to_approver(ctx, rid)
    else:
        enqueue(ctx, case["id"], "check", job["stage"], job["params"])


def _check_failed(ctx: Ctx, case: dict, job: dict, why: str) -> None:
    if job["params"].get("then_return"):
        reports.return_to_approver(ctx, UUID(job["params"]["report_id"]))  # rule checks still ran; the approver sees that the AI check did not


def _nothing(ctx: Ctx, case: dict, job: dict, why: str) -> None:
    ctx.log(f"ai.{job['step']}_failed", "ai_job", job["id"], case["id"], reason=why)


LOAD = {"match": _load_match, "investigate": _load_investigate, "draft": _load_draft, "check": _load_check}
THINK = {"match": lambda c, x: steps.rank_leftovers(c, *x), "investigate": lambda c, x: investigator.run(c, *x), "draft": lambda c, x: steps.draft_fields(c, *x), "check": _think_check}
SAVE = {"match": _save_match, "investigate": _save_investigate, "draft": _save_draft, "check": _save_check}
FAILED = {"match": _nothing, "investigate": _nothing, "draft": _draft_failed, "check": _check_failed}
MAX_RUNS = OBLIGATIONS["max_investigations_per_case"]
