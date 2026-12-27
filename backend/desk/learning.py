"""Corrections. Fixing a case happens at once; teaching the matcher needs a second person and a passed test.
Everything stays inside the tenant, because the table does."""

import json
from functools import lru_cache
from uuid import UUID

from . import clock, matching
from .config import settings
from .db import Ctx, j
from .errors import Conflict, DeskError

TEACHABLE = ("not_same", "same_as")


@lru_cache
def gold() -> list[dict]:
    return json.loads((settings().synthetic_dir / "gold" / "matches.json").read_text())["cases"]


def _rule(r: dict) -> dict:
    p = r["payload"]  # a rejection says nothing about other versions unless the person said it is a different part
    return {"kind": r["kind"], "component": p["component"], "package": p["package"], "scope": p.get("scope", "version"), "version": p.get("version")}


def live_rules(ctx: Ctx) -> list[dict]:
    return [_rule(r)
            for r in ctx.all("SELECT kind, payload FROM corrections WHERE status='live' AND kind=ANY(%s)", list(TEACHABLE))]


def capture(ctx: Ctx, case_id: UUID, kind: str, payload: dict, statement: str, reason: str) -> None:
    row = ctx.one("INSERT INTO corrections (case_id, kind, payload, statement, reason, made_by, created_at) VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                  case_id, kind, j(payload), statement, reason, ctx.actor_id, clock.now())
    ctx.log("learning.captured", "correction", row["id"], case_id, kind=kind, statement=statement, reason=reason)


def predict(case: dict, rules: list[dict]) -> set[str]:
    """What the matcher would show an analyst: rule hits, plus leftovers the offline ranker finds likely."""
    from .ai.offline import match

    found = matching.evaluate(case["components"], case["packages"], rules)
    ranked = match({"parts": [p | {"component_id": p["id"]} for p in found["leftovers"]]}, [])["candidates"]
    return {m["id"] for m in found["matches"]} | {c["component_id"] for c in ranked if c["likely_same"]}


def score(cases: list[dict], rules: list[dict]) -> dict:
    tp = fp = fn = 0
    for c in cases:
        got, want = predict(c, rules), set(c["expected"])
        tp, fp, fn = tp + len(got & want), fp + len(got - want), fn + len(want - got)
    return {"cases": len(cases), "precision": round(tp / (tp + fp), 4) if tp + fp else 1.0, "recall": round(tp / (tp + fn), 4) if tp + fn else 1.0, "wrong_suggestions": fp, "missed": fn}


def _as_case(c: dict) -> dict:
    p = c["payload"]
    eco = p.get("ecosystem") or "maven"
    return {"components": [{"id": "x", "product_version_id": "x", "ecosystem": eco, "name": p["component"], "version": p.get("version") or (None if c["kind"] == "not_same" else "1.0")}],
            "packages": [{"ecosystem": eco, "name": p["package"], "range": ">= 0"}], "expected": ["x"] if c["kind"] == "same_as" else []}


def against(ctx: Ctx, c: dict) -> list[str]:
    """Cases where a person confirmed the very part this correction would hide. The reviewer has to see them."""
    if c["kind"] != "not_same":
        return []
    r = _rule(c)
    return [f"{x['ref']} ({x['code']} {x['version']})" for x in ctx.all("""SELECT DISTINCT c.ref, p.code, pv.version FROM matches m JOIN cases c ON c.id=m.case_id JOIN product_versions pv ON pv.id=m.product_version_id
        JOIN products p ON p.id=pv.product_id WHERE m.status='confirmed' AND m.component_name=%s AND m.package_name=%s AND (%s OR m.component_version IS NOT DISTINCT FROM %s) ORDER BY 1,2,3 LIMIT 10""",
        r["component"], r["package"], r["scope"] != "version", r["version"])]


def review(ctx: Ctx, correction_id: UUID, accept: bool, reason: str) -> dict:
    ctx.run("SELECT 1 FROM cases WHERE id=(SELECT case_id FROM corrections WHERE id=%s) FOR UPDATE", correction_id)
    c = ctx.get("The correction", "SELECT * FROM corrections WHERE id=%s FOR UPDATE", correction_id)
    if c["status"] != "proposed":
        raise Conflict("This correction was already reviewed.")
    if c["made_by"] == ctx.actor_id:
        raise DeskError("A second person has to review a correction.")
    if not accept and len(reason.strip()) < 5:
        raise DeskError("Say why the system should not learn this, in at least 5 characters.")
    now = clock.now()
    ctx.run("UPDATE corrections SET status=%s, reviewed_by=%s, reviewed_at=%s, review_reason=%s WHERE id=%s", "accepted" if accept else "refused", ctx.actor_id, now, reason.strip() or None, correction_id)
    ctx.log("learning.accepted" if accept else "learning.refused", "correction", correction_id, c["case_id"], statement=c["statement"], reason=reason.strip())
    if accept and c["kind"] in TEACHABLE:
        _test(ctx, c)
    return ctx.one("SELECT * FROM corrections WHERE id=%s", correction_id)


def _test(ctx: Ctx, c: dict) -> None:
    """Goes live only if old and new examples both hold: nothing found before is lost, and no new wrong suggestion appears."""
    rules = live_rules(ctx)
    new = _rule(c)
    taught = [_as_case(x) for x in ctx.all("SELECT kind, payload FROM corrections WHERE status IN ('accepted','live') AND kind=ANY(%s)", list(TEACHABLE))]
    cases = gold() + taught
    before, after = score(cases, rules), score(cases, [*rules, new])
    learned = score([_as_case(c)], [*rules, new])
    ok = after["recall"] >= before["recall"] and after["precision"] >= before["precision"] and learned["wrong_suggestions"] == learned["missed"] == 0
    ctx.run("UPDATE corrections SET status=%s, metric_before=%s, metric_after=%s, tested_at=%s WHERE id=%s", "live" if ok else "failed_test", j(before), j(after), clock.now(), c["id"])
    ctx.log("learning.live" if ok else "learning.failed_test", "correction", c["id"], c["case_id"], before=before, after=after)
