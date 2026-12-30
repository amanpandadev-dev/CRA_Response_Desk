"""Products, parts lists and who has which product installed."""

from uuid import UUID

from . import clock, sbom, storage, unitfile
from .cases import CATEGORIES
from .db import Ctx
from .errors import Conflict, DeskError
from .ledger import sha256
from .library import COUNTRIES


def add_product(ctx: Ctx, code: str, name: str, category: str, description: str = "") -> dict:
    if not code.strip() or not name.strip() or category not in CATEGORIES:
        raise DeskError("A product needs a code, a name and a category.")
    row = ctx.one("INSERT INTO products (code, name, category, description) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING *", code.strip(), name.strip(), category, description.strip())
    if not row:
        raise Conflict("A product with this code already exists.")
    ctx.log("product.added", "product", row["id"], code=row["code"], category=category)
    return row


def add_version(ctx: Ctx, product_id: UUID, version: str, released_on=None) -> dict:
    p = ctx.get("The product", "SELECT * FROM products WHERE id=%s", product_id)
    if not version.strip():
        raise DeskError("Enter the version.")
    row = ctx.one("INSERT INTO product_versions (product_id, version, released_on) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING RETURNING *", product_id, version.strip(), released_on)
    if not row:
        raise Conflict("This version already exists.")
    ctx.log("product.version_added", "product_version", row["id"], product=p["code"], version=row["version"])
    return row


def load_sbom(ctx: Ctx, version_id: UUID, filename: str, raw: bytes) -> dict:
    v = ctx.get("The product version", "SELECT pv.*, p.code FROM product_versions pv JOIN products p ON p.id=pv.product_id WHERE pv.id=%s", version_id)
    doc = sbom.parse(raw)
    f = storage.save(ctx, filename, "application/json", raw)
    ctx.run("UPDATE sboms SET is_current=false WHERE product_version_id=%s", version_id)
    s = ctx.one("""INSERT INTO sboms (product_version_id, file_id, format, spec_version, component_count, skipped, uploaded_by, created_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""", version_id, f["id"], doc["format"], doc["spec_version"], len(doc["components"]), doc["skipped"], ctx.actor_id, clock.now())
    with ctx.conn.cursor() as cur:
        cur.executemany("INSERT INTO components (sbom_id, product_version_id, ecosystem, name, version, purl, supplier, licence) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                        [(s["id"], version_id, c["ecosystem"], c["name"], c["version"], c["purl"], c["supplier"], c["licence"]) for c in doc["components"]])
    ctx.log("sbom.loaded", "sbom", s["id"], product=v["code"], version=v["version"], format=doc["format"], parts=len(doc["components"]), skipped=doc["skipped"], sha256=f["sha256"])
    return s | {"without_version": sum(1 for c in doc["components"] if not c["version"])}


def import_installed(ctx: Ctx, source: str, rows: list[dict]) -> dict:
    """Records from an ERP, CRM or device-management connector. Repeating an import changes nothing."""
    done = _save_installed(ctx, source, rows)
    _installed_changed(ctx, source, len(rows), done)
    return {"changed": done["added"] + done["changed"], "refused": [x["id"] for x in done["refused"]]}


def sync_installed(ctx: Ctx, source: str, rows: list[dict], keep: list[str]) -> dict:
    """The whole list of a connected ERP. Records that came from it and are gone there end here too. An empty list ends nothing."""
    done = _save_installed(ctx, source, rows)
    done["removed"] = ctx.run("DELETE FROM installed_base WHERE source=%s AND NOT external_id = ANY(%s)", source, keep) if rows else 0
    if done["added"] or done["changed"] or done["removed"]:
        _installed_changed(ctx, source, len(rows), done)
    return done


def upload_installed(ctx: Ctx, raw: bytes, whole: bool, check: bool) -> dict:
    """A CSV file. whole: it holds every customer, so records that are not in it end. check: say what would happen, save nothing."""
    f = unitfile.parse(raw)
    keep = [r["id"] for r in f["rows"]] + [x["id"] for x in f["refused"]]  # a line with a mistake never ends a record
    with ctx.conn.transaction(force_rollback=check):
        done = _save_installed(ctx, "csv", f["rows"])
        gone = ctx.run("DELETE FROM installed_base WHERE NOT external_id = ANY(%s)", keep) if whole and f["rows"] else 0
    refused = sorted(f["refused"] + done["refused"], key=lambda x: x["line"])
    if not check:
        if not f["rows"] or len(done["refused"]) == len(f["rows"]):
            raise DeskError("No line of this file can be used, so nothing was saved.")
        _installed_changed(ctx, "csv", len(f["rows"]) + len(f["refused"]), done | {"refused": refused, "removed": gone}, file_sha256=sha256(raw))
    good = [r for r in f["rows"] if r["id"] not in {x["id"] for x in done["refused"]}]
    return {"added": done["added"], "changed": done["changed"], "same": len(good) - done["added"] - done["changed"], "removed": gone, "refused": refused[:100], "refused_count": len(refused),
            "no_version": done["no_version"], "units": sum(r["units"] for r in good), "countries": sorted({r["country"] for r in good}), "customers": [r["customer"] for r in good[:3]], "ignored": f["ignored"][:20]}


def _save_installed(ctx: Ctx, source: str, rows: list[dict]) -> dict:
    ctx.conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 12))", (str(ctx.tenant_id),))
    products = {p["code"]: p["id"] for p in ctx.all("SELECT id, code FROM products")}
    known = {(v["product_id"], v["version"]) for v in ctx.all("SELECT product_id, version FROM product_versions")}
    # One record per id: the newest source takes it over, so the same customer in two sources is not counted twice.
    ctx.run("UPDATE installed_base SET source=%s WHERE external_id = ANY(%s) AND source<>%s", source, [str(r["id"]) for r in rows if r.get("id") and r.get("product") in products], source)
    good, refused, no_version, now = {}, [], 0, clock.now()
    for r in rows:
        pid = products.get(r.get("product"))
        if not pid or r.get("country") not in COUNTRIES and len(str(r.get("country"))) != 2 or not isinstance(r.get("units"), int) or r["units"] < 0 or not r.get("id"):
            refused.append({"line": r.get("line", 0), "id": str(r.get("id") or "no id"), "why": "No product has this code. Add it under Products first." if not pid else "The country, units or id is not right."})
            continue
        version = r.get("version") if (pid, r.get("version")) in known else None
        no_version += version is None
        good[str(r["id"])] = (str(r["id"]), pid, version, str(r.get("customer", "Unknown"))[:200], r.get("contact"), r["country"], r["units"], r.get("confidence", "likely") if version else "unknown")
    columns = [list(c) for c in zip(*good.values(), strict=True)] or [[] for _ in range(8)]
    # One statement for the whole file: a row at a time takes half a minute for a large one.
    new = ctx.all("""INSERT INTO installed_base (external_id, product_id, version, customer_name, customer_contact, country, units, confidence, source, updated_at)
                     SELECT x.*, %s, %s FROM unnest(%s::text[], %s::uuid[], %s::text[], %s::text[], %s::text[], %s::text[], %s::int[], %s::text[]) AS x
                     ON CONFLICT (tenant_id, source, external_id) DO UPDATE SET product_id=excluded.product_id, version=excluded.version, customer_name=excluded.customer_name,
                       customer_contact=excluded.customer_contact, country=excluded.country, units=excluded.units, confidence=excluded.confidence, updated_at=excluded.updated_at
                     WHERE (installed_base.product_id, installed_base.version, installed_base.units, installed_base.country, installed_base.customer_name, installed_base.customer_contact, installed_base.confidence)
                       IS DISTINCT FROM (excluded.product_id, excluded.version, excluded.units, excluded.country, excluded.customer_name, excluded.customer_contact, excluded.confidence)
                     RETURNING (xmax = 0) AS new""", source, now, *columns)
    added = sum(x["new"] for x in new)
    return {"added": added, "changed": len(new) - added, "no_version": no_version, "refused": refused}


def _installed_changed(ctx: Ctx, source: str, rows: int, done: dict, **more: str) -> None:
    ctx.log("installed_base.imported", "installed_base", source, rows=rows, changed=done["added"] + done["changed"], removed=done.get("removed", 0), refused=len(done["refused"]), **more)
    from . import facts

    for c in ctx.all("SELECT id FROM cases WHERE status='open'"):
        facts.sync(ctx, c["id"])
