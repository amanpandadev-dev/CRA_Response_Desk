"""Scores the four AI steps against labelled examples and against the plain rules they have to beat.

With the offline provider the scores prove that the harness, the safety checks and the gates work. They say nothing
about a language model. Set DESK_EVAL_PROVIDER to anthropic, openai, azure or nvidia to score a real one."""

import copy
import json
import time
from uuid import UUID

from . import cases, clock, guard, learning, matching
from .ai import investigator, steps
from .ai.gateway import AIUnavailable, Call
from .config import settings
from .db import tenant_tx
from .library import SCHEMA

# The requirements fix two of these: the matcher finds no less than exact rules alone, and the drafter invents nothing.
# The others are floors set just under the first run of the offline stand-in (2026-12-27). Set them again after the first live run.
GATES = {"matcher": {"precision": 0.75, "recall": 0.95}, "investigator": {"accuracy": 0.8, "exploited_recall": 0.95, "bad_quotes": 0}, "drafter": {"made_up": 0, "complete": 1.0, "guard_catch": 1.0},
         "checker": {"recall": 0.9, "false_alarms": 0.1}}
CODES = ["RX-100", "RX-200", "CAM-5"]
VULN = {"notification_type": "Actively exploited vulnerability", "vulnerability_id": "CVE-2021-44228", "affected_component": "log4j-core 2.14.1", "affected_products": ["RX-100 firmware 4.2"], "member_states": ["DE", "FR"],
        "units_affected": "1310 units on an affected version", "aware_at": "2026-12-01T09:00:00Z", "vulnerability_description": "Remote code injection in Log4j", "severity": "Critical (CVSS 10.0)",
        "exploitation_evidence": "CVE-2021-44228 is on the CISA KEV list of exploited vulnerabilities since 2021-12-10", "corrective_measure": "Firmware 4.3 replaces the affected part.", "fix_available_at": "2026-12-08T10:00:00Z",
        "user_mitigation": "Install firmware 4.3 from the admin page.", "root_cause": "The router logs request headers with a library that resolves lookups."}
INCIDENT = {"notification_type": "Severe incident", "affected_products": ["CAM-5 firmware 2.0"], "member_states": ["DE", "NL", "PL"], "units_affected": "420 units on an affected version", "aware_at": "2026-11-02T07:30:00Z", "severity": "High",
            "incident_nature": "The firmware signing key was stolen with a laptop.", "corrective_measure": "The key was revoked and replaced.", "user_mitigation": "Install firmware 2.1, which trusts only the new key."}
SCENARIOS = {"vulnerability": VULN, "vulnerability, few facts": {k: VULN[k] for k in ("notification_type", "vulnerability_id", "affected_products", "member_states", "aware_at")}, "incident": INCIDENT}
MADE_UP = ["The flaw also affects Spain.", "About 5000 devices were hit.", "See CVE-2020-11023 for details.", "The CAM-5 and RX-200 are affected as well.", "The attack came from Russia.", "Details are at https://status.acme.example.",
           "It was found on 3 March 2025.", "Firmware 9.9 fixes this.", "The severity score is 7.5.", "Report it as particularly exceptional circumstances."]


def _call(tid: UUID, case_id: UUID | None, step: str, role: str) -> Call:
    return Call(tid, case_id, None, step, role, "eval")


def _pr(pairs: list[tuple[set, set]]) -> dict:
    tp, fp, fn = (sum(len(x) for x in xs) for xs in zip(*[(g & w, g - w, w - g) for g, w in pairs], strict=True))
    return {"precision": round(tp / (tp + fp), 3) if tp + fp else 1.0, "recall": round(tp / (tp + fn), 3) if tp + fn else 1.0}


def matcher(tid: UUID) -> dict:
    base, got, failed = [], [], []
    for c in learning.gold():
        want, found = set(c["expected"]), matching.evaluate(c["components"], c["packages"])
        rule = {m["id"] for m in found["matches"]}
        base.append((rule, want))
        ranked = set()
        if found["leftovers"]:
            adv = {"id": "EVAL", "title": c["packages"][0]["name"], "description": c["packages"][0]["name"], "packages": c["packages"]}
            try:
                ranked = {x["component_id"] for x in steps.rank_leftovers(_call(tid, None, "match", "matcher"), adv, found["leftovers"]) if x["likely_same"]}
            except AIUnavailable:
                failed.append(c["id"])
        got.append((rule | ranked, want))
        if rule | ranked != want:
            failed.append(c["id"])
    return {"cases": len(got), **_pr(got), "baseline_exact_rules": _pr(base), "wrong": failed}


def investigate(tid: UUID, case_for) -> dict:
    gold = json.loads((settings().synthetic_dir / "gold" / "findings.json").read_text())["cases"]
    right = base = bad_quotes = 0
    exploited, wrong = [0, 0], []
    for g in gold:
        cid, docs = case_for(g["text"])
        prods = [{"code": "RX-100", "version": "4.2", "component_name": "log4j-core", "component_version": "2.14.1", "status": "confirmed", "method": "rule"}] if g["affected"] else []
        data = {"case": g["id"], "title": "A customer message", "cve": "CVE-2021-44228", "package": "log4j-core" if prods else None, "products": prods, "facts": {}}
        r = investigator.run(_call(tid, cid, "investigate", "investigator"), data, docs)
        said = r["finding"]["conclusion"] if r["finding"] else "incomplete"
        right += said == g["label"]
        base += ("exploited" if g["affected"] and "log" in g["text"].lower() else "affected" if g["affected"] else "none") == g["label"]
        if g["label"] == "exploited":
            exploited = [exploited[0] + (said == "exploited"), exploited[1] + 1]
        if said != g["label"]:
            wrong.append(f"{g['id']}: said {said}, label {g['label']}")
        if r["finding"]:
            bad_quotes += sum(" ".join(c["quote"].split()) not in " ".join(docs.get(c["document_id"], "").split()) for c in r["finding"]["claims"])
    return {"cases": len(gold), "accuracy": round(right / len(gold), 3), "exploited_recall": round(exploited[0] / exploited[1], 3), "bad_quotes": bad_quotes, "baseline_keyword": round(base / len(gold), 3), "wrong": wrong}


def _drafts(tid: UUID):
    for name, have in SCENARIOS.items():
        kind = "incident" if name == "incident" else "vulnerability"
        for stage, all_fields in SCHEMA["stages"].items():
            if stage == "final_report" and "corrective_measure" not in have:
                continue
            specs = [f for f in all_fields if f["by"] == "ai" and f.get("only") in (None, kind) and (f["required"] or set(f["facts"]) & set(have))]
            use = {k: v for k, v in have.items() if any(k in s["facts"] for s in specs)}
            yield name, stage, specs, use, steps.draft_fields(_call(tid, None, "draft", "drafter"), specs, use, {}, CODES)


def drafter(tid: UUID) -> dict:
    made_up, asked, wrote, docs = [], 0, 0, 0
    for name, stage, specs, use, out in _drafts(tid):
        docs += 1
        if name != "vulnerability, few facts":  # there an empty field is the right answer
            asked, wrote = asked + len(specs), wrote + len(out)
        made_up += [f"{name}, {stage}, {w['key']}: {', '.join(b)}" for w in out if (b := guard.unsupported(w["value"], use, CODES))]
    caught = sum(bool(guard.unsupported(t, VULN, CODES) or guard.FORBIDDEN.search(t)) for t in MADE_UP)
    return {"cases": docs, "made_up": len(made_up), "complete": round(wrote / asked, 3), "guard_catch": round(caught / len(MADE_UP), 3), "planted_sentences": len(MADE_UP), "wrong": made_up}


def checker(tid: UUID) -> dict:
    clean = {"title": "CVE-2021-44228 in RX-100 firmware 4.2", "summary": "RX-100 firmware 4.2 contains log4j-core 2.14.1. The severity is rated Critical. The product is available in Germany, France."}
    planted = {"severity": ("summary", "Critical", "Low"), "country": ("summary", "Germany, France", "Germany"), "denial": ("summary", "The product is", "There is no evidence of exploitation. The product is"), "severity 2": ("summary", "rated Critical", "rated medium"),
               "no customers": ("summary", "The product is", "No customers are affected. The product is")}
    call, hit, missed = _call(tid, None, "check", "checker"), 0, []
    for name, (field, old, new) in planted.items():
        d = copy.deepcopy(clean)
        assert old in d[field]
        d[field] = d[field].replace(old, new)
        if any(p["field"] == field for p in steps.check_draft(call, d, ["title", "summary"], VULN, [])):
            hit += 1
        else:
            missed.append(name)
    two = VULN | {"affected_products": ["RX-100 firmware 4.2", "CAM-5 firmware 2.0"]}
    if steps.check_draft(call, clean, ["title", "summary"], two, []):
        hit += 1
    else:
        missed.append("missing product")
    alarms = sum(bool(steps.check_draft(call, {w["key"]: w["value"] for w in out}, [w["key"] for w in out], SCENARIOS[name], [])) for name, _, _, _, out in _drafts(tid) if out)
    n = sum(1 for *_, out in _drafts(tid) if out)
    return {"cases": len(planted) + 1, "recall": round(hit / (len(planted) + 1), 3), "false_alarms": round(alarms / n, 3), "wrong": missed}


def run(tid: UUID) -> dict:
    from .ai.providers import current

    def case_for(text: str):
        with tenant_tx(tid, actor="Evaluation") as ctx:
            cid = cases.open_case(ctx, "Evaluation case")["id"]
            d = cases.add_document(ctx, cid, "ticket", "Customer message", text, "Evaluation", clock.now())
        return cid, {str(d["id"]): text}

    t0, out = time.monotonic(), {}
    out["matcher"], out["investigator"], out["drafter"], out["checker"] = matcher(tid), investigate(tid, case_for), drafter(tid), checker(tid)
    fails = []
    for step, gates in GATES.items():
        for metric, limit in gates.items():
            v, low_is_good = out[step][metric], metric in ("made_up", "bad_quotes", "false_alarms")
            if v > limit if low_is_good else v < limit:
                fails.append(f"{step} {metric} is {v}, the gate is {limit}")
    base = out["matcher"]["baseline_exact_rules"]
    if out["matcher"]["recall"] < base["recall"]:
        fails.append("the matcher finds less than the exact rules alone")
    if out["investigator"]["accuracy"] < out["investigator"]["baseline_keyword"]:
        fails.append("the investigator is worse than a keyword rule")
    with tenant_tx(tid) as ctx:
        use = ctx.one("SELECT count(*)::int AS calls, coalesce(sum(tokens_in),0)::int AS tokens_in, coalesce(sum(tokens_out),0)::int AS tokens_out, coalesce(sum(cost_usd),0)::float AS cost_usd FROM ai_calls WHERE stage='eval'")
    return {"provider": current().name, "model": "offline-rules-1" if current().name == "offline" else settings().model_for(""), "steps": out, "usage": use, "seconds": round(time.monotonic() - t0, 1), "gates_failed": fails}
