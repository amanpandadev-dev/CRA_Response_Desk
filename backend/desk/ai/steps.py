"""The four single-call steps: matcher, drafter, checker, helper."""

from .. import guard
from .gateway import Call, ask
from .prompts import CHECKER, DRAFTER, HELPER, MATCHER, wrap
from .schemas import CheckOut, DraftOut, HelpOut, MatchOut


def rank_leftovers(call: Call, advisory: dict, leftovers: list[dict]) -> list[dict]:
    parts = [{"component_id": str(p["id"]), "name": p["name"], "version": p.get("version"), "ecosystem": p.get("ecosystem"), "package": p["package"], "score": p["score"], "why": p["why"]} for p in leftovers]
    ids = {p["component_id"] for p in parts}

    def check(out: MatchOut) -> list[str]:
        got = [c.component_id for c in out.candidates]
        bad = [f"component_id {i} was not in the list." for i in got if i not in ids]
        if len(got) != len(set(got)):
            bad.append("A part appears twice.")
        bad += ["A likelihood is outside 0 to 1."] if any(not 0 <= c.likelihood <= 1 for c in out.candidates) else []
        return bad

    data = {"advisory": {"id": advisory["id"], "title": advisory["title"], "description": advisory["description"][:4000], "packages": advisory["packages"][:30]}, "parts": parts}
    _, out = ask(call, system=MATCHER, messages=[{"role": "user", "content": wrap(data)}], data=data, schema=MatchOut, check=check)
    return [c.model_dump() for c in out.candidates]


def draft_fields(call: Call, specs: list[dict], facts: dict, comments: dict[str, str], codes: list[str]) -> list[dict]:
    """specs: field definitions. facts: key -> value, already limited to what these fields may use."""
    fields = [{"key": s["key"], "label": s["label"], "guidance": s["help"], "max_length": s["max"], "allowed_facts": [k for k in s["facts"] if k in facts]}
              | ({"approver_comment": comments[s["key"]]} if s["key"] in comments else {}) for s in specs]
    by_key = {f["key"]: f for f in fields}

    def check(out: DraftOut) -> list[str]:
        bad = [f"{k} is missing." for k in by_key if k not in {f.key for f in out.fields}]
        for f in out.fields:
            spec = by_key.get(f.key)
            if not spec:
                bad.append(f"{f.key} was not asked for.")
                continue
            if f.value and not f.fact_keys:
                bad.append(f"{f.key} names no fact.")
            if extra := [k for k in f.fact_keys if k not in spec["allowed_facts"]]:
                bad.append(f"{f.key} cites facts it may not use: {', '.join(extra)}.")
            if len(f.value) > spec["max_length"]:
                bad.append(f"{f.key} is over {spec['max_length']} characters.")
            cited = {k: facts[k] for k in f.fact_keys if k in facts}
            if made_up := guard.unsupported(f.value, cited, codes):
                bad.append(f"{f.key} states things no cited fact supports: {', '.join(made_up)}.")
            if guard.FORBIDDEN.search(f.value):
                bad.append(f"{f.key} mentions a legal route the Desk never suggests.")
        return bad

    data = {"fields": fields, "facts": facts, "facts_as_text": {k: guard.fact_text(k, v) for k, v in facts.items()}}
    _, out = ask(call, system=DRAFTER, messages=[{"role": "user", "content": wrap(data)}], data=data, schema=DraftOut, check=check)
    return [f.model_dump() for f in out.fields if f.value.strip()]


def check_draft(call: Call, draft: dict[str, str | None], written: list[str], facts: dict, earlier: list[dict]) -> list[dict]:
    def check(out: CheckOut) -> list[str]:
        bad = []
        for p in out.problems:
            if not draft.get(p.field):
                bad.append(f"{p.field} is not a field in this draft.")
            elif p.quote.strip() not in draft[p.field]:  # type: ignore[operator]
                bad.append(f"The quote \u201c{p.quote[:60]}\u201d is not in {p.field}.")
        return bad

    data = {"draft": draft, "written_fields": written, "facts": facts, "facts_as_text": {k: guard.fact_text(k, v) for k, v in facts.items()}, "earlier_reports": earlier}
    _, out = ask(call, system=CHECKER, messages=[{"role": "user", "content": wrap(data)}], data=data, schema=CheckOut, check=check)
    return [p.model_dump() for p in out.problems]


def answer_help(call: Call, question: str, earlier: list[dict], articles: list[dict]) -> HelpOut:
    """earlier: what was said before in this chat. articles: everything the helper may say."""
    by_id = {a["id"]: a for a in articles}

    def check(out: HelpOut) -> list[str]:
        if not out.found:
            return []
        bad = [f"There is no article {i}." for i in out.article_ids if i not in by_id]
        if not out.answer.strip() or not out.article_ids:
            bad.append("An answer needs text and the ids of its articles.")
        if len(out.answer) > 900:
            bad.append("The answer is over 900 characters.")
        said = {i: f"{by_id[i]['title']} {by_id[i]['text']}" for i in out.article_ids if i in by_id}
        if made_up := guard.unsupported(out.answer, said | {"question": question}):
            bad.append(f"The articles named do not say this: {', '.join(made_up)}.")
        if guard.FORBIDDEN.search(out.answer):
            bad.append("It mentions a legal route the Desk never suggests.")
        return bad

    data = {"question": question, "earlier": earlier, "articles": [{k: a[k] for k in ("id", "title", "text")} for a in articles]}
    _, out = ask(call, system=HELPER, messages=[{"role": "user", "content": wrap(data)}], data=data, schema=HelpOut, check=check)
    return out  # type: ignore[return-value]
