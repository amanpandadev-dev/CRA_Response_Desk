"""Products, parts lists and who has which product installed."""

from uuid import UUID

from . import clock, sbom, storage
from .cases import CATEGORIES
from .db import Ctx
from .errors import Conflict, DeskError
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
    products = {p["code"]: p["id"] for p in ctx.all("SELECT id, code FROM products")}
    known = {(v["product_id"], v["version"]) for v in ctx.all("SELECT product_id, version FROM product_versions")}
    saved, refused = 0, []
    for r in rows:
        pid = products.get(r.get("product"))
        if not pid or r.get("country") not in COUNTRIES and len(str(r.get("country"))) != 2 or not isinstance(r.get("units"), int) or r["units"] < 0 or not r.get("id"):
            refused.append(str(r.get("id") or "no id"))
            continue
        version = r.get("version") if (pid, r.get("version")) in known else None
        confidence = r.get("confidence", "likely") if version else "unknown"
        saved += ctx.run("""INSERT INTO installed_base (external_id, product_id, version, customer_name, customer_contact, country, units, source, confidence, updated_at)
                            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (tenant_id, source, external_id) DO UPDATE SET product_id=excluded.product_id, version=excluded.version,
                              customer_name=excluded.customer_name, customer_contact=excluded.customer_contact, country=excluded.country, units=excluded.units, confidence=excluded.confidence, updated_at=excluded.updated_at
                            WHERE (installed_base.version, installed_base.units, installed_base.country, installed_base.customer_name, installed_base.customer_contact) IS DISTINCT FROM (excluded.version, excluded.units, excluded.country, excluded.customer_name, excluded.customer_contact)""",
                         str(r["id"]), pid, version, str(r.get("customer", "Unknown"))[:200], r.get("contact"), r["country"], r["units"], source, confidence, clock.now())
    ctx.log("installed_base.imported", "installed_base", source, rows=len(rows), changed=saved, refused=len(refused))
    from . import facts

    for c in ctx.all("SELECT id FROM cases WHERE status='open'"):
        facts.sync(ctx, c["id"])
    return {"changed": saved, "refused": refused}
