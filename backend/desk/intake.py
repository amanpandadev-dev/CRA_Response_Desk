"""What the company feeds the Desk with, for the Data page: an overview, its own vulnerability list and its customers.

An entry of the vulnerability list becomes a signal, whichever way it came in. It never becomes a case by itself, and never an
entry in the public advisory list, which all companies share. One id is one entry, so a file and the ERP do not count it twice."""

import re
from datetime import date

from . import cases, clock, registry, unitfile
from .db import Ctx
from .errors import Conflict, DeskError
from .ledger import sha256

LIST = ("erp", "company")  # the two ways an entry of the vulnerability list comes in: the ERP, or a person with a form or a file
NEEDED = ("id", "title")
COLUMNS = (*NEEDED, "cve", "product", "version", "component", "details", "found_by", "found_on")
LONGEST = {"id": 100, "title": 250, "cve": 30, "product": 80, "version": 80, "component": 200, "details": 10_000, "found_by": 100, "found_on": 10}
FACTS = (("id", "Entry"), ("where", "Product"), ("component", "Part"), ("found_by", "Found by"), ("found_on", "Found on"))
MAX_ROWS, SHOWN = 1_000, 300
NO_PRODUCT = "No product has this code. Add the product first, or leave it empty."


# ---------------------------------------------------------------- overview
def overview(ctx: Ctx) -> dict:
    ways = {"customers": ctx.all("SELECT source, count(*)::int AS n FROM installed_base GROUP BY source ORDER BY n DESC"),
            "vulnerabilities": ctx.all("SELECT source, count(*)::int AS n FROM signals WHERE source = ANY(%s) GROUP BY source ORDER BY n DESC", list(LIST))}
    erp = ctx.one("SELECT config, enabled FROM integrations WHERE kind='supabase'")
    return {
        "products": ctx.one("SELECT count(*)::int AS n, (SELECT count(*)::int FROM product_versions) AS versions, max(created_at) AS at FROM products"),
        "parts": ctx.one("""SELECT count(*)::int AS n, coalesce(sum(component_count),0)::int AS parts, max(created_at) AS at,
                              (SELECT count(*)::int FROM product_versions v WHERE NOT EXISTS (SELECT 1 FROM sboms x WHERE x.product_version_id=v.id)) AS missing FROM sboms WHERE is_current"""),
        "customers": ctx.one("SELECT count(*)::int AS n, coalesce(sum(units),0)::bigint AS units, count(DISTINCT country)::int AS countries, max(updated_at) AS at FROM installed_base"),
        "vulnerabilities": ctx.one("""SELECT count(*)::int AS n, count(*) FILTER (WHERE status='new')::int AS new, count(*) FILTER (WHERE status='in_case')::int AS in_case, max(received_at) AS at
                                      FROM signals WHERE source = ANY(%s)""", list(LIST)),
        "messages": ctx.one("""SELECT count(*)::int AS n, max(received_at) AS at, (SELECT count(*)::int FROM documents WHERE signal_id IS NULL) AS in_cases
                               FROM signals WHERE source IN ('ticket','customer','threat_intel','analyst')"""),
        "public": ctx.one("""SELECT count(*)::int AS n, count(*) FILTER (WHERE exploited_kev IS NOT NULL OR exploited_euvd IS NOT NULL)::int AS exploited, max(fetched_at) AS at,
                               (SELECT count(*)::int FROM signals WHERE source IN ('kev','euvd','github','osv')) AS yours FROM advisories"""),
        "ways": ways, "erp": {"enabled": bool(erp and erp["enabled"]), "last": erp["config"].get("last") if erp else None},
    }


# ---------------------------------------------------------------- the vulnerability list
def save_entry(ctx: Ctx, source: str, e: dict) -> dict | None:
    """Returns None when an entry with this id is there already. That one stays as it is, because it may be evidence in a case."""
    line = {k: " ".join(str(e.get(k) or "").split())[:n] for k, n in LONGEST.items() if k != "details"}
    line["where"] = " ".join(x for x in (line["product"], line["version"]) if x)
    details = str(e.get("details") or "").strip()[:LONGEST["details"]]
    body = "\n".join([details, "", *(f"{label}: {line[k]}" for k, label in FACTS if line[k])]).strip()
    return cases.add_signal(ctx, source=source, key=_key(line["id"]), title=line["title"], body=body, cve=line["cve"] or None, reporter="Company vulnerability list")


def _key(ref: str) -> str:
    return f"erp:{ref}"  # from the time when only the ERP had such a list


def read_entry(body: str) -> dict:
    """The facts that save_entry wrote under the text."""
    text, _, last = body.rpartition("\n\n")
    names = {label: k for k, label in FACTS}
    found = {names[k]: v for k, mark, v in (x.partition(": ") for x in last.split("\n")) if mark and k in names}
    return {k: found.get(k) for k, _ in FACTS} | {"details": text.strip()}


def problem(r: dict, too_many: bool) -> str | None:
    if why := unitfile.common(r, NEEDED, too_many):
        return why
    if long := next((k for k, n in LONGEST.items() if len(r.get(k) or "") > n), None):
        return f"Too long: {long.replace('_', ' ')} may have {LONGEST[long]:,} characters."
    if r.get("cve") and not re.fullmatch(r"CVE-\d{4}-\d{4,}", r["cve"].upper(), re.ASCII):
        return "Write the CVE identifier as CVE-2021-44228, or leave it empty."
    if day := r.get("found_on"):
        try:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day, re.ASCII) or date.fromisoformat(day) > clock.now().date():
                raise ValueError
        except ValueError:
            return "Write the day it was found as 2026-12-31. It cannot be in the future."
    return None


def add_entry(ctx: Ctx, e: dict) -> dict:
    r = {k: str(e.get(k) or "").strip() for k in COLUMNS}
    if why := problem(r, False):
        raise DeskError(why)
    if r["product"] and not ctx.one("SELECT 1 FROM products WHERE code=%s", r["product"]):
        raise DeskError(NO_PRODUCT)
    s = save_entry(ctx, "company", r | {"cve": r["cve"].upper()})
    if not s:
        raise Conflict("Your list already has an entry with this id.")
    return s


def upload_entries(ctx: Ctx, raw: bytes, check: bool) -> dict:
    """A CSV file. check: say what would happen, save nothing."""
    f = unitfile.read(raw, COLUMNS, NEEDED, problem, MAX_ROWS)
    codes = {p["code"] for p in ctx.all("SELECT code FROM products")}
    good = [r for r in f["rows"] if not r.get("product") or r["product"] in codes]
    refused = sorted(f["refused"] + [{"line": r["line"], "id": r["id"], "why": NO_PRODUCT} for r in f["rows"] if r.get("product") and r["product"] not in codes], key=lambda x: x["line"])
    have = {s["dedupe_key"] for s in ctx.all("SELECT dedupe_key FROM signals WHERE dedupe_key = ANY(%s)", [_key(r["id"]) for r in good])}
    new = [r for r in good if _key(r["id"]) not in have]
    if not check:
        if not good:
            raise DeskError("No line of this file can be used, so nothing was saved.")
        new = [r for r in new if save_entry(ctx, "company", r | {"cve": (r.get("cve") or "").upper()})]
        ctx.log("vulnerability_list.uploaded", "signal", "csv", rows=len(good) + len(refused), new=len(new), refused=len(refused), file_sha256=sha256(raw))
    return {"added": len(new), "same": len(good) - len(new), "refused": refused[:100], "refused_count": len(refused), "with_cve": sum(bool(r.get("cve")) for r in new),
            "titles": [r["title"] for r in new[:3]], "ignored": f["ignored"][:20]}


def entries(ctx: Ctx, text: str) -> dict:
    where, find = "s.source = ANY(%s) AND (s.title ILIKE %s OR s.cve ILIKE %s OR s.body ILIKE %s)", _like(text)
    rows = ctx.all(f"""SELECT s.id AS signal_id, s.title, s.cve, s.body, s.source, s.received_at, s.status, s.dismissed_reason, u.name AS added_by_name, d.case_id, c.ref AS case_ref
                       FROM signals s LEFT JOIN users u ON u.id=s.added_by LEFT JOIN documents d ON d.signal_id=s.id LEFT JOIN cases c ON c.id=d.case_id
                       WHERE {where} ORDER BY s.received_at DESC, s.dedupe_key LIMIT {SHOWN}""", list(LIST), find, find, find)
    return {"total": ctx.one(f"SELECT count(*)::int AS n FROM signals s WHERE {where}", list(LIST), find, find, find)["n"],
            "rows": [{k: v for k, v in r.items() if k != "body"} | read_entry(r["body"]) for r in rows]}


# ---------------------------------------------------------------- customers and units
def customers(ctx: Ctx, text: str) -> dict:
    table, find = "installed_base i JOIN products p ON p.id=i.product_id WHERE i.external_id ILIKE %s OR i.customer_name ILIKE %s OR p.code ILIKE %s", _like(text)
    rows = ctx.all(f"""SELECT i.external_id AS id, i.customer_name AS customer, i.customer_contact AS contact, i.country, p.code AS product, i.version, i.units, i.confidence, i.source, i.updated_at
                       FROM {table} ORDER BY i.customer_name, i.external_id LIMIT {SHOWN}""", find, find, find)
    return {"total": ctx.one(f"SELECT count(*)::int AS n FROM {table}", find, find, find)["n"], "rows": rows}


def add_customer(ctx: Ctx, r: dict) -> None:
    r = {k: str(r.get(k) if r.get(k) is not None else "").strip() for k in unitfile.COLUMNS}
    if why := unitfile.problem(r, False):
        raise DeskError(why)
    if ctx.one("SELECT 1 FROM installed_base WHERE external_id=%s", r["id"]):
        raise Conflict("There is already a record with this id.")
    if registry.import_installed(ctx, "manual", [unitfile.row(r)])["refused"]:
        raise DeskError("No product has this code. Add it under Products first.")


def _like(text: str) -> str:
    return "%" + re.sub(r"([\\%_])", r"\\\1", text.strip()) + "%"
