"""The one real agent. LangGraph runs its loop: think, look something up, think again, stop.
It has five lookups, all read-only. The server adds the tenant, so the agent cannot ask for another company's data."""

import json
import re
import time
from typing import Any, TypedDict
from uuid import UUID

from langgraph.graph import END, START, StateGraph

from ..db import Ctx, tenant_tx
from .gateway import AIUnavailable, Call, ask
from .prompts import INVESTIGATOR, wrap
from .schemas import FindingOut

MAX_TURNS, MAX_SECONDS = 8, 180


def _tool(name: str, description: str, **props: str) -> dict:
    return {"name": name, "description": description, "strict": True,
            "input_schema": {"type": "object", "additionalProperties": False, "required": list(props),
                             "properties": {k: {"type": "string", "description": v} for k, v in props.items()}}}


TOOLS = [
    _tool("search_case_texts", "Search this case's reports, tickets and notes. Returns whole documents, best match first.", query="Words to look for"),
    _tool("read_parts_list", "Read the parts list (SBOM) of one product version, and which versions exist.", product_code="Product code", version="Firmware version"),
    _tool("look_up_vulnerability", "Look up a known vulnerability in the saved copies of the public feeds.", identifier="CVE identifier"),
    _tool("count_affected_units", "Count installed units of a product by version and country. No customer names.", product_code="Product code"),
    _tool("read_past_matches", "Read component matches that people already confirmed or rejected.", package="Package name"),
]


def lookup(ctx: Ctx, case_id: UUID, name: str, args: dict) -> dict:
    if name == "search_case_texts":
        words = {w for w in re.findall(r"\w{3,}", str(args["query"]).lower())}
        docs = ctx.all("SELECT id, kind, title, body, origin, occurred_at FROM documents WHERE case_id=%s ORDER BY occurred_at LIMIT 200", case_id)
        docs.sort(key=lambda d: -sum(w in (d["title"] + " " + d["body"]).lower() for w in words))
        return {"documents": [{"document_id": str(d["id"]), "kind": d["kind"], "title": d["title"], "body": d["body"][:6000], "date": d["occurred_at"].isoformat()} for d in docs[:8]]}
    if name == "read_parts_list":
        versions = ctx.all("""SELECT pv.id, pv.version, s.component_count FROM product_versions pv JOIN products p ON p.id=pv.product_id
                              LEFT JOIN sboms s ON s.product_version_id=pv.id AND s.is_current WHERE p.code=%s ORDER BY pv.version""", args["product_code"])
        hit = next((v for v in versions if v["version"] == args["version"]), None)
        parts = ctx.all("""SELECT c.name, c.version FROM components c JOIN sboms s ON s.id=c.sbom_id AND s.is_current
                           WHERE c.product_version_id=%s ORDER BY c.name LIMIT 300""", hit["id"]) if hit else []
        return {"versions": [{"version": v["version"], "has_parts_list": v["component_count"] is not None} for v in versions], "parts": parts}
    if name == "look_up_vulnerability":
        a = ctx.one("SELECT * FROM advisories WHERE id=%s OR ghsa_id=%s OR euvd_id=%s", *[str(args["identifier"]).upper()] * 3)
        return {"found": False} if not a else {"found": True, "id": a["id"], "title": a["title"], "description": a["description"][:3000], "severity": a["severity"], "packages": a["packages"][:20],
                                               "exploited_since": str(a["exploited_kev"] or a["exploited_euvd"] or "")}
    if name == "count_affected_units":
        return {"units": ctx.all("""SELECT coalesce(i.version,'unknown') AS version, i.country, i.confidence, sum(i.units)::int AS units FROM installed_base i
                                    JOIN products p ON p.id=i.product_id WHERE p.code=%s GROUP BY 1,2,3 ORDER BY 1,2""", args["product_code"])}
    if name == "read_past_matches":
        return {"matches": ctx.all("""SELECT m.component_name, m.package_name, m.status, m.decision_reason FROM matches m
                                      WHERE m.status<>'suggested' AND m.package_name ILIKE %s ORDER BY m.decided_at DESC LIMIT 20""", f"%{args['package']}%")}
    raise ValueError("unknown lookup")


def check_quotes(documents: dict[str, str], cve: str | None):
    def squash(s: str) -> str:
        return re.sub(r"\s+", " ", s).strip()

    def check(out: FindingOut) -> list[str]:
        bad = []
        for c in out.claims:
            if c.document_id not in documents:
                bad.append(f"Claim \u201c{c.statement[:80]}\u201d cites a document that is not in the case.")
            elif len(c.quote.strip()) < 8 or squash(c.quote) not in squash(documents[c.document_id]):
                bad.append(f"The quote \u201c{c.quote[:80]}\u201d is not in the document it cites.")
        if out.conclusion in ("exploited", "severe_incident") and not any(c.direction == "for" for c in out.claims):
            bad.append(f"The conclusion \u201c{out.conclusion}\u201d has no quoted evidence.")
        text = " ".join([out.summary, *out.open_questions, *(c.statement for c in out.claims)])
        known = " ".join([cve or "", *documents.values()]).upper()
        bad += [f"{i} appears nowhere in the case." for i in re.findall(r"\bCVE-\d{4}-\d{4,}\b", text, re.I) if i.upper() not in known]
        if "exceptional circumstances" in text.lower():
            bad.append("It must not mention that route.")
        return bad

    return check


class State(TypedDict):
    messages: list[dict]
    trace: list[dict]
    turns: int
    finding: dict | None
    stopped: str


def run(call: Call, data: dict, documents: dict[str, str]) -> dict:
    began = time.monotonic()

    def think(s: State) -> dict:
        if s["turns"] >= MAX_TURNS or time.monotonic() - began > MAX_SECONDS:
            return {"stopped": f"It reached its limit of {MAX_TURNS} turns or {MAX_SECONDS // 60} minutes."}
        try:
            reply, out = ask(call, system=INVESTIGATOR, messages=s["messages"], data=data, schema=FindingOut, tools=TOOLS, check=check_quotes(documents, data["cve"]))
        except AIUnavailable as e:
            return {"stopped": str(e), "turns": s["turns"] + 1}
        return {"messages": [*s["messages"], {"role": "assistant", "content": reply.content}], "turns": s["turns"] + 1, "finding": out.model_dump() if out else None}

    def look(s: State) -> dict:
        results, trace = [], list(s["trace"])
        for b in s["messages"][-1]["content"]:
            if b["type"] != "tool_use":
                continue
            block: dict[str, Any] = {"type": "tool_result", "tool_use_id": b["id"]}
            try:
                spec = next(t for t in TOOLS if t["name"] == b["name"])["input_schema"]
                args = {k: b["input"][k] for k in spec["required"]}
                with tenant_tx(call.tenant_id, actor="AI investigator", role="ai") as ctx:
                    found = lookup(ctx, call.case_id, b["name"], args)  # type: ignore[arg-type]
                    ctx.log("ai.lookup", "lookup", b["name"], call.case_id, arguments=args)
                block["content"] = json.dumps(found, default=str, ensure_ascii=False)
                trace.append({"turn": s["turns"], "lookup": b["name"], "arguments": args, "results": len(next((v for v in found.values() if isinstance(v, list)), []) or [1])})
            except (KeyError, StopIteration, TypeError):
                block |= {"content": json.dumps({"error": "That lookup needs different arguments."}), "is_error": True}
            results.append(block)
        return {"messages": [*s["messages"], {"role": "user", "content": results}], "trace": trace}

    g = StateGraph(State)
    g.add_node("think", think)
    g.add_node("look", look)
    g.add_edge(START, "think")
    g.add_conditional_edges("think", lambda s: END if s["finding"] or s["stopped"] else "look", {END: END, "look": "look"})
    g.add_edge("look", "think")
    end = g.compile().invoke({"messages": [{"role": "user", "content": wrap(data)}], "trace": [], "turns": 0, "finding": None, "stopped": ""},
                             {"recursion_limit": 2 * MAX_TURNS + 5})
    return {"finding": end["finding"], "trace": end["trace"], "turns": end["turns"], "stopped": end["stopped"]}
