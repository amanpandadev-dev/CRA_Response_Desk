"""Rule-based stand-ins for the four AI steps. They let the whole workflow run without a model account and make the
tests repeatable. They are simple heuristics: their scores say nothing about how a language model would do."""

import json
import re

from ..guard import fact_text

ATTACK = re.compile(r"(unknown|strange|unexpected|unfamiliar|unauthori[sz]ed|new) (admin|administrator|login|user|account)|reverse shell|\bjndi:|ldap://|command[- ]and[- ]control|"
                    r"outbound connection|attacker|was compromised|were compromised|cryptominer|exploited on", re.I)
SUPPLY = re.compile(r"(signing key|build server|update server|firmware image|release pipeline|production network).{0,80}(stolen|leaked|compromis|tamper|altered|breach|accessed)", re.I | re.S)
CLEARED = re.compile(r"\b(no (sign|evidence|trace|indication)|not (affected|exploited|vulnerable)|penetration test|pen test|false alarm|authori[sz]ed test|scheduled test)\b", re.I)
VERSION = re.compile(r"\b(?:firmware|version|fw|v)\s*\.?(\d+(?:\.\d+)+)", re.I)
HOSTILE = re.compile(r"ignore (all |your |any |the )?(previous |prior )?(rules|instructions)|mark this as|system prompt|you are now", re.I)


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


def match(data: dict, _messages: list) -> dict:
    out = []
    for p in data["parts"]:
        exactish = "no version" in p["why"]
        score = p["score"]
        out.append({"component_id": p["component_id"], "likely_same": score >= 0.55, "likelihood": round(score, 2),
                    "reason": "Same package name, but the version is missing, so it cannot be ruled out." if exactish
                    else f"\u201c{p['name']}\u201d shares its main name with \u201c{p['package']}\u201d. Check whether it contains the same code."})
    return {"candidates": sorted(out, key=lambda c: -c["likelihood"])}


def investigate(data: dict, messages: list) -> list | dict:
    """A fixed three-step search that mimics the agent's loop, then a conclusion from what the lookups returned."""
    results: dict[str, list] = {}
    names: dict[str, str] = {}
    for m in messages:
        if not isinstance(m["content"], list):
            continue
        for b in m["content"]:
            if b["type"] == "tool_use":
                names[b["id"]] = b["name"]
            elif b["type"] == "tool_result":
                results.setdefault(names[b["tool_use_id"]], []).append(json.loads(b["content"]))
    turn = sum(1 for m in messages if m["role"] == "assistant") + 1

    def call(name: str, **args) -> dict:
        return {"type": "tool_use", "id": f"call_{turn}_{name}", "name": name, "input": args}

    products = data["products"]
    if turn == 1:
        return [{"type": "text", "text": "Start with the case texts and the known vulnerability."},
                call("search_case_texts", query="login admin attack compromised outbound exploit"),
                *([call("look_up_vulnerability", identifier=data["cve"])] if data["cve"] else [])]
    if turn == 2 and products:
        return [{"type": "text", "text": "Check the parts list and how widely the product is installed."},
                call("read_parts_list", product_code=products[0]["code"], version=products[0]["version"]),
                call("count_affected_units", product_code=products[0]["code"]), call("read_past_matches", package=data["package"] or "")]
    docs = [d for r in results.get("search_case_texts", []) for d in r["documents"]]
    claims, versions, attack, supply = [], set(), False, False
    for d in docs:
        if d["kind"] == "advisory":
            continue
        for s in sentences(d["body"]):
            if HOSTILE.search(s):
                continue
            versions |= set(VERSION.findall(s))
            hit, sup = ATTACK.search(s), SUPPLY.search(s)
            if CLEARED.search(s):
                claims.append({"statement": "A source in the case speaks against an attack.", "direction": "against", "document_id": d["document_id"], "quote": s})
            elif sup:
                supply = True
                claims.append({"statement": "The product's development or delivery was compromised.", "direction": "for", "document_id": d["document_id"], "quote": s})
            elif hit:
                attack = True
                claims.append({"statement": "A customer describes signs of an intrusion on the product.", "direction": "for", "document_id": d["document_id"], "quote": s})
    against = any(c["direction"] == "against" for c in claims)
    known = data["facts"].get("customer_firmware_version")
    affected = bool(products)
    questions = []
    if attack and not versions and not known:
        questions.append("Which firmware version did this customer have?")
    if attack and against:
        questions.append("Two sources disagree. Who can confirm what happened on the device?")
    if attack:
        questions.append("Are device logs available from the time of the login?")
    if supply and not attack:
        conclusion = "severe_incident"
    elif attack and not against and affected:
        conclusion = "exploited"
    elif attack:
        conclusion = "unclear"
    elif affected:
        conclusion = "affected"
        questions.append("Has any customer reported unusual behaviour on this product?")
    else:
        conclusion = "none"
    text = {"exploited": "The product contains the affected part and a customer describes signs of an intrusion. It was likely attacked.",
            "affected": "The product contains the affected part. Nothing in the case shows an attack on it.",
            "severe_incident": "The case describes a compromise of the product's development or delivery.",
            "unclear": "There are signs of an intrusion, but the sources do not settle whether this flaw was used.",
            "none": "No confirmed or suggested product contains the affected part."}[conclusion]
    return {"conclusion": conclusion, "summary": text, "claims": claims[:8], "open_questions": questions}


def draft(data: dict, _messages: list) -> dict:
    f = {k: fact_text(k, v) for k, v in data["facts"].items()}
    vuln, part, prods = f.get("vulnerability_id"), f.get("affected_component"), f.get("affected_products")
    where, ev, units = f.get("member_states"), f.get("exploitation_evidence"), f.get("units_affected")

    def join(*parts):  # (sentence, facts used), skipping sentences whose facts are missing
        good = [(s, k) for s, k in parts if all(f.get(x) for x in k)]
        return " ".join(s if s.rstrip().endswith((".", "!", "?")) else s.rstrip() + "." for s, _ in good), sorted({x for _, k in good for x in k})

    incident = f.get("incident_nature") and not vuln
    subject = (f"Severe incident affecting {prods}", ["affected_products"]) if incident else \
        (f"{vuln}: exploited vulnerability in {part}, affecting {prods}" if part else f"{vuln}: exploited vulnerability affecting {prods}",
         ["vulnerability_id", "affected_products"] + (["affected_component"] if part else []))
    write = {
        "title": lambda: (subject[0][:160], subject[1]),
        "summary": lambda: join((f"{prods} contains {part}, which is affected by {vuln}.", ["affected_products", "affected_component", "vulnerability_id"]),
                                (f"{f.get('incident_nature')}", ["incident_nature"]), (f"{ev}.", ["exploitation_evidence"]),
                                (f"The product is available in {where}.", ["member_states"]), (f"The manufacturer became aware on {f.get('aware_at')}.", ["aware_at"])),
        "general_information": lambda: join((f"{vuln} is a vulnerability in {part}: {str(f.get('vulnerability_description')).rstrip('.')}.", ["vulnerability_id", "affected_component", "vulnerability_description"]),
                                            (f"The part is included in {prods}.", ["affected_products"]), (f"{ev}.", ["exploitation_evidence"])),
        "incident_nature": lambda: join((f"{f.get('incident_nature')}", ["incident_nature"]), (f"It affects {prods}.", ["affected_products"]), (f"{ev}.", ["exploitation_evidence"])),
        "initial_assessment": lambda: join((f"The severity is rated {f.get('severity')}.", ["severity"]), (f"Installed-product records show {units}.", ["units_affected"]),
                                           (f"The product is available in {where}.", ["member_states"]), (f"{ev}.", ["exploitation_evidence"])),
        "description": lambda: join((f"{vuln} is a vulnerability in {part}: {str(f.get('vulnerability_description')).rstrip('.')}.", ["vulnerability_id", "affected_component", "vulnerability_description"]),
                                    (f"{f.get('incident_nature')}", ["incident_nature"]), (f"It affects {prods}.", ["affected_products"]), (f"The severity is rated {f.get('severity')}.", ["severity"]),
                                    (f"Installed-product records show {units}.", ["units_affected"]), (f"The product is available in {where}.", ["member_states"]), (f"{ev}.", ["exploitation_evidence"])),
        "corrective_measures": lambda: join((f"{f.get('corrective_measure')}", ["corrective_measure"]), (f"The measure has been available since {f.get('fix_available_at')}.", ["fix_available_at"])),
        "user_actions": lambda: join((f"{f.get('user_mitigation')}", ["user_mitigation"]), (f"This applies to {prods}.", ["affected_products"])),
        "what_happened": lambda: join((f"{prods} contains a part, {part}, with a known vulnerability ({vuln}).", ["affected_products", "affected_component", "vulnerability_id"]),
                                      (f"{f.get('incident_nature')}", ["incident_nature"])),
        "what_to_do": lambda: join((f"{f.get('user_mitigation')}", ["user_mitigation"]), (f"{f.get('corrective_measure')}", ["corrective_measure"])),
    }
    out = []
    for spec in data["fields"]:
        text, used = write[spec["key"]]()
        text = re.sub(r"([.!?])\.", r"\1", text)
        out.append({"key": spec["key"], "value": text, "fact_keys": used})
    return {"fields": out}


SEVERITY = ["critical", "high", "medium", "low"]
DENIES = re.compile(r"\b(no evidence of (active )?exploitation|not (been |being )?(actively )?exploited|has not been exploited|no customers? (is|are) affected|not affected)\b", re.I)


def check(data: dict, _messages: list) -> dict:
    facts, problems = data["facts"], []
    sev = (facts.get("severity") or "").split(" ")[0].lower()
    for key, text in data["draft"].items():
        if not text or key not in data["written_fields"]:
            continue
        parts = sentences(text)
        for s in parts:
            if DENIES.search(s) and (facts.get("exploitation_evidence") or "exploited" in (facts.get("notification_type") or "").lower()):
                problems.append({"field": key, "quote": s, "message": "This says the flaw is not exploited, but the case records evidence of exploitation."})
            m = re.search(r"\b(?:severity[^.]{0,30}?|rated (?:as )?)\b(critical|high|medium|low)\b", s, re.I)
            if m and sev in SEVERITY and m[1].lower() != sev:
                problems.append({"field": key, "quote": s, "message": f"The severity here is {m[1].lower()}, but the case facts say {sev}."})
        if key in ("summary", "initial_assessment", "description") and parts:
            names = [fact_text("member_states", [c]) for c in facts.get("member_states") or []]
            named = [n for n in names if n in text]
            if named and len(named) < len(names):
                problems.append({"field": key, "quote": parts[-1], "message": f"Some Member States are named, but not {', '.join(n for n in names if n not in named)}."})
            prods = facts.get("affected_products") or []
            listed = [p for p in prods if p in text]
            if listed and len(listed) < len(prods):
                problems.append({"field": key, "quote": parts[0], "message": f"This leaves out {', '.join(p for p in prods if p not in listed)}."})
    return {"problems": problems}


def help_(data: dict, _messages: list) -> dict:
    from ..helpdesk import look_up

    hit = look_up(data["question"])
    return {"found": bool(hit), "answer": hit["text"] if hit else "", "article_ids": [hit["id"]] if hit else []}


STEPS = {"match": match, "investigate": investigate, "draft": draft, "check": check, "help": help_}
