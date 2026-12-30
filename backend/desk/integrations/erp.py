"""Reads a manufacturer's ERP tables from a Supabase project: products, parts lists, installed units and its vulnerability list.

The tables are in supabase/01-tables.sql. Everything here only reads. A vulnerability becomes a signal, never a case and never
an entry in the public advisory list, which all companies share."""

import json
import re
import time
from uuid import UUID

import httpx

from .. import cases, clock, registry, security, unitfile
from ..config import settings
from ..db import Ctx, j, tenant_tx
from ..errors import DeskError

PAGE, MAX_BYTES, SECONDS = 1000, 25 * 1024 * 1024, 60
MAX_ROWS = {"erp_products": 2_000, "erp_versions": 5_000, "erp_units": unitfile.MAX_ROWS, "erp_vulnerabilities": 5_000}
transport_for_tests: httpx.BaseTransport | None = None


def address(url: str) -> str:
    """Only a Supabase project or the mock this server was started with, so nobody can point the Desk at an internal address."""
    url, mock = url.strip().rstrip("/"), settings().erp_mock_url.rstrip("/")
    if mock and url == mock:
        return url
    if re.fullmatch(r"https://[a-z0-9]{8,40}\.supabase\.co", url):
        return url + "/rest/v1"
    raise DeskError("Enter the address of a Supabase project, such as https://abcdefghijklmnopqrst.supabase.co.")


class Source:
    def __init__(self, url: str, key: str):
        self.end = time.monotonic() + SECONDS
        self.http = httpx.Client(base_url=address(url), timeout=httpx.Timeout(15, connect=8), transport=transport_for_tests, follow_redirects=False,
                                 headers={"apikey": key, "Authorization": f"Bearer {key}", "Accept": "application/json", "User-Agent": "cra-response-desk"})

    def ask(self, table: str, **params: str | int) -> list[dict]:
        try:
            with self.http.stream("GET", f"/{table}", params=params) as r:
                if r.status_code in (401, 403):
                    raise DeskError("The ERP refused the key, or the key may not read these tables.")
                if r.status_code == 404:
                    raise DeskError(f"The ERP has no table {table}. Run supabase/01-tables.sql there first.")
                if r.status_code not in (200, 206):
                    raise DeskError(f"The ERP answered with status {r.status_code}.")
                raw = b""
                for piece in r.iter_bytes():
                    raw += piece
                    if len(raw) > MAX_BYTES or time.monotonic() > self.end:
                        raise DeskError("The ERP sent too much, or too slowly. Nothing was saved.")
            rows = json.loads(raw)
        except httpx.HTTPError as e:
            raise DeskError("The ERP could not be reached. Try again later.") from e
        except ValueError as e:
            raise DeskError("The ERP did not answer with data the Desk can read.") from e
        if not isinstance(rows, list) or not all(isinstance(x, dict) for x in rows):
            raise DeskError("The ERP did not answer with data the Desk can read.")
        return rows

    def table(self, name: str, select: str, order: str, **where: str) -> list[dict]:
        rows: list[dict] = []
        while True:
            page = self.ask(name, select=select, order=order, limit=PAGE, offset=len(rows), **where)
            rows += page
            if len(rows) > MAX_ROWS[name]:
                raise DeskError(f"The table {name} has more than {MAX_ROWS[name]:,} rows. Nothing was saved.")
            if not page:  # a project may allow fewer rows a page than asked for, so only an empty page is the end
                return rows


def configure(ctx: Ctx, enabled: bool, url: str, key: str | None) -> None:
    url, key = url.strip().rstrip("/"), (key or "").strip()
    old = ctx.one("SELECT config, token_encrypted FROM integrations WHERE kind='supabase'")
    if enabled:
        address(url)
    if key and not re.fullmatch(r"[\w.\-]{20,2000}", key, re.ASCII):
        raise DeskError("This does not look like a Supabase key.")
    moved = bool(old) and old["config"].get("url") != url
    if enabled and not key and (not old or not old["token_encrypted"] or moved):
        raise DeskError("Enter the key for this address." if moved else "Enter the key.")  # a stored key never goes to a new address
    ctx.run("""INSERT INTO integrations (kind, config, token_encrypted, enabled, updated_by, updated_at) VALUES ('supabase',%s,%s,%s,%s,%s)
               ON CONFLICT (tenant_id, kind) DO UPDATE SET config=excluded.config, enabled=excluded.enabled, updated_by=excluded.updated_by, updated_at=excluded.updated_at,
                 token_encrypted=CASE WHEN %s THEN excluded.token_encrypted ELSE coalesce(excluded.token_encrypted, integrations.token_encrypted) END""",
            j({"url": url} | ({} if moved or not old else {k: v for k, v in old["config"].items() if k == "last"})), security.encrypt(key) if key else None, enabled, ctx.actor_id, clock.now(), moved)
    ctx.log("integration.configured", "integration", "supabase", enabled=enabled, url=url or None, token_changed=bool(key))


def sync(ctx: Ctx) -> dict:
    """Read everything first, then save it in this transaction. Repeating it changes nothing."""
    i = ctx.one("SELECT config, token_encrypted FROM integrations WHERE kind='supabase' AND enabled")
    if not i or not i["token_encrypted"]:
        raise DeskError("The ERP connection is not switched on. Set it up under Settings.")
    src = Source(i["config"].get("url", ""), security.decrypt(i["token_encrypted"]))
    with src.http:
        products = src.table("erp_products", "code,name,category", "code")
        versions = src.table("erp_versions", "product_code,version,sbom_md5", "product_code,version")
        units = src.table("erp_units", "id,product_code,version,customer,contact,country,units,confidence", "id")
        listed = src.table("erp_vulnerabilities", "id,cve,product_code,version,component,title,details,found_by,found_on", "id", status="eq.open")
        if not products:
            raise DeskError("The ERP answered, but without any product. Check that the key is the secret key and that the tables have data.")
        ctx.conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 13))", (str(ctx.tenant_id),))
        problems: list[str] = []
        done = {"products": 0, "versions": 0, "parts_lists": 0} | _products(ctx, src, products, versions, problems)
    done |= _units(ctx, units, problems)
    done["vulnerabilities"] = sum(_vulnerability(ctx, v) for v in listed)
    done["from_public_lists"] = cases.scan_feeds(ctx) if done["parts_lists"] else 0
    last = {"at": clock.iso(clock.now()), "ok": True, "new": done, "problems": problems[:20], "problem_count": len(problems)}
    ctx.run("UPDATE integrations SET config = config || %s WHERE kind='supabase'", j({"last": last}))
    if any(done.values()):
        ctx.log("erp.read", "integration", "supabase", **done, problems=len(problems))
    return last


def _text(row: dict, key: str, limit: int) -> str:
    return str(row.get(key) or "").replace("\x00", "").strip()[:limit]


def _products(ctx: Ctx, src: Source, products: list[dict], versions: list[dict], problems: list[str]) -> dict:
    added = {"products": 0, "versions": 0, "parts_lists": 0}
    ids = {p["code"]: p["id"] for p in ctx.all("SELECT id, code FROM products")}
    for p in products:
        code = _text(p, "code", 80)
        if code and code not in ids:
            try:
                ids[code] = registry.add_product(ctx, code, _text(p, "name", 200), _text(p, "category", 40))["id"]
                added["products"] += 1
            except DeskError as e:
                problems.append(f"Product {code}: {e.message}")
    known = {(v["product_id"], v["version"]): v["id"] for v in ctx.all("SELECT id, product_id, version FROM product_versions")}
    have = {(x["product_version_id"], x["name"]) for x in ctx.all("SELECT s.product_version_id, f.name FROM sboms s JOIN files f ON f.id=s.file_id")}
    for v in versions:
        code, version, mark = _text(v, "product_code", 80), _text(v, "version", 80), _text(v, "sbom_md5", 40)
        if code not in ids or not version:
            problems.append(f"Version {version or '(empty)'}: product {code or '(empty)'} is not known.")
            continue
        k = (ids[code], version)
        if k not in known:
            known[k] = registry.add_version(ctx, *k)["id"]
            added["versions"] += 1
        name = f"erp-{mark}.json"
        if not re.fullmatch(r"[0-9a-f]{32}", mark) or (known[k], name) in have:
            continue
        found = src.ask("erp_versions", select="sbom", product_code=f"eq.{v['product_code']}", version=f"eq.{v['version']}")
        try:
            with ctx.conn.transaction():
                registry.load_sbom(ctx, known[k], name, json.dumps(found[0].get("sbom") if found else None).encode())
            added["parts_lists"] += 1
        except DeskError as e:
            problems.append(f"Parts list of {code} {version}: {e.message}")
    return added


def _units(ctx: Ctx, units: list[dict], problems: list[str]) -> dict:
    good, keep = [], []
    for u in units:
        r = {k: str(u.get("product_code" if k == "product" else k) if u.get("product_code" if k == "product" else k) is not None else "").strip() for k in unitfile.COLUMNS}
        keep.append(r["id"])
        if why := unitfile.problem(r, False):
            problems.append(f"Units {r['id'][:100]}: {why}")
        else:
            good.append(unitfile.row(r))
    done = registry.sync_installed(ctx, "supabase", good, keep)
    problems += [f"Units {x['id']}: {x['why']}" for x in done["refused"]]
    return {"customers": done["added"], "customers_changed": done["changed"], "customers_removed": done["removed"]}


def _vulnerability(ctx: Ctx, v: dict) -> bool:
    ref, title = _text(v, "id", 100), _text(v, "title", 250)
    if not ref or not title:
        return False
    cve = _text(v, "cve", 30).upper()
    cve = cve if re.fullmatch(r"CVE-\d{4}-\d{4,}", cve) else None
    where = " ".join(x for x in (_text(v, "product_code", 80), _text(v, "version", 80)) if x)
    facts = [("Entry", ref), ("Product", where), ("Part", _text(v, "component", 200)), ("Found by", _text(v, "found_by", 100)), ("Found on", _text(v, "found_on", 10))]
    body = "\n".join([_text(v, "details", 10_000), "", *(f"{k}: {x}" for k, x in facts if x)]).strip()
    return bool(cases.add_signal(ctx, source="erp", key=f"erp:{ref}", title=title, body=body, cve=cve, reporter="Company vulnerability list"))


def sync_tenant(tenant_id: UUID) -> None:
    """The regular run. A failure is kept for the admin to see, and the last good data stays."""
    with tenant_tx(tenant_id) as ctx:
        if not ctx.one("SELECT 1 FROM integrations WHERE kind='supabase' AND enabled"):
            return
    try:
        with tenant_tx(tenant_id, actor="ERP connection") as ctx:
            sync(ctx)
    except DeskError as e:
        with tenant_tx(tenant_id) as ctx:
            ctx.run("UPDATE integrations SET config = config || %s WHERE kind='supabase'", j({"last": {"at": clock.iso(clock.now()), "ok": False, "message": e.message}}))
