"""One fact base per case. Every change gives the case a new version and touches only what used that fact."""

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from . import clock
from .db import Ctx, j
from .errors import DeskError
from .ledger import canonical
from .library import COUNTRIES, FACTS


def current(ctx: Ctx, case_id: UUID) -> dict[str, dict]:
    rows = ctx.all("""SELECT f.*, u.name AS entered_by_name, d.title AS document_title FROM facts f
                      LEFT JOIN users u ON u.id=f.entered_by LEFT JOIN documents d ON d.id=f.document_id
                      WHERE f.case_id=%s AND f.superseded_at IS NULL""", case_id)
    return {r["key"]: r for r in rows}


INVESTIGATED = {"customer_firmware_version", "incident_nature", "vulnerability_id"}  # facts a finding rests on


def bump(ctx: Ctx, case_id: UUID, new_evidence: bool = False) -> int:
    """new_evidence: something the investigator read has changed, so its open finding no longer counts."""
    v = ctx.get("The case", "UPDATE cases SET version=version+1 WHERE id=%s RETURNING version", case_id)["version"]
    if new_evidence:
        ctx.run("UPDATE findings SET stale=true WHERE case_id=%s AND status='proposed' AND case_version < %s", case_id, v)
    return v


def clean(key: str, value: Any) -> Any:
    spec = FACTS.get(key)
    if not spec:
        raise DeskError("That is not a fact the reports use.")
    kind = spec["type"]
    if kind == "countries":
        codes = sorted({str(v).upper() for v in value}) if isinstance(value, list) else []
        if not codes or any(c not in COUNTRIES for c in codes):
            raise DeskError("Choose at least one EU Member State.")
        return codes
    if kind == "datetime":
        try:
            at = datetime.fromisoformat(str(value))
        except ValueError:
            raise DeskError("Enter a date and time.") from None
        if at.tzinfo is None:
            raise DeskError("The time needs a time zone.")
        return clock.iso(at)
    if kind == "choice" and value not in spec["options"]:
        raise DeskError(f"Choose one of: {', '.join(spec['options'])}.")
    if kind == "list":
        return [str(v) for v in value]
    text = str(value).strip()
    if not text or len(text) > 4000:
        raise DeskError("Enter between 1 and 4,000 characters.")
    return text


def _write(ctx: Ctx, case_id: UUID, key: str, value: Any, *, source: str, origin: str, document_id=None, reason=None,
           confidence="confirmed") -> bool:
    old = ctx.one("SELECT id, value FROM facts WHERE case_id=%s AND key=%s AND superseded_at IS NULL FOR UPDATE", case_id, key)
    if old and canonical(old["value"]) == canonical(value):
        return False
    now = clock.now()
    if old:
        ctx.run("UPDATE facts SET superseded_at=%s WHERE id=%s", now, old["id"])
    if value is not None:
        ctx.run("""INSERT INTO facts (case_id, key, value, source, origin, confidence, document_id, entered_by, reason, created_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                case_id, key, j(value), source, origin, confidence, document_id, ctx.actor_id if origin == "person" else None, reason, now)
    ctx.log("fact.changed" if old else "fact.added", "fact", key, case_id, old=old["value"] if old else None, new=value,
            source=source, origin=origin, reason=reason)
    return True


def set_by_person(ctx: Ctx, case_id: UUID, key: str, value: Any, *, source: str, document_id=None, reason=None) -> set[str]:
    spec = FACTS.get(key)
    if not spec or spec["by"] == "rule":
        raise DeskError("The rules fill this in from products, installed units and the awareness record. Change it there.")
    if not source.strip():
        raise DeskError("Say where this comes from. A comment without proof is not a fact.")
    value = clean(key, value)
    if key == "fix_available_at":
        if datetime.fromisoformat(value) > clock.now():
            raise DeskError("A fix cannot be available in the future. Record it when it is released.")
        if datetime.fromisoformat(value) < clock.now() - timedelta(days=3652):
            raise DeskError("This is more than ten years ago. Check the year.")
    if document_id and not ctx.one("SELECT 1 FROM documents WHERE id=%s AND case_id=%s", document_id, case_id):
        raise DeskError("This source is not part of the case. Add it under Evidence first.")
    old = ctx.one("SELECT origin FROM facts WHERE case_id=%s AND key=%s AND superseded_at IS NULL", case_id, key)
    if old and old["origin"] == "person" and not (reason or "").strip():
        raise DeskError("Say why this fact changes.")
    changed = {key} if _write(ctx, case_id, key, value, source=source.strip(), origin="person", document_id=document_id, reason=reason) else set()
    return changed | sync(ctx, case_id, touched=changed)


def usage(ctx: Ctx, product_versions: list[dict]) -> list[dict]:
    """Installed units for the given (product_id, version) pairs. Unknown versions are kept apart, never hidden."""
    out = []
    for pv in product_versions:
        out += ctx.all("""SELECT %s::text AS code, country, coalesce(version,'unknown') AS version, confidence, sum(units)::int AS units
                          FROM installed_base WHERE product_id=%s AND (version=%s OR version IS NULL)
                          GROUP BY country, version, confidence ORDER BY country""", pv["code"], pv["product_id"], pv["version"])
    seen, rows = set(), []
    for r in out:  # an unknown-version row would otherwise repeat for each affected version of one product
        k = (r["code"], r["country"], r["version"], r["confidence"])
        if k not in seen:
            seen.add(k)
            rows.append(r)
    return rows


def confirmed_versions(ctx: Ctx, case_id: UUID) -> list[dict]:
    return ctx.all("""SELECT DISTINCT p.id AS product_id, p.code, p.name, pv.id AS product_version_id, pv.version
                      FROM matches m JOIN product_versions pv ON pv.id=m.product_version_id JOIN products p ON p.id=pv.product_id
                      WHERE m.case_id=%s AND m.status='confirmed' ORDER BY p.code, pv.version""", case_id)


def sync(ctx: Ctx, case_id: UUID, touched: set[str] = frozenset()) -> set[str]:
    """Rebuild the facts that rules own, then tell clocks and reports what changed. The single path for every change."""
    from . import clocks, reports

    case = ctx.get("The case", "SELECT * FROM cases WHERE id=%s", case_id)
    tenant = ctx.get("The tenant", "SELECT * FROM tenants WHERE id=%s", ctx.tenant_id)
    have = current(ctx, case_id)
    versions = confirmed_versions(ctx, case_id)
    use = usage(ctx, versions)
    adv = ctx.one("SELECT * FROM advisories WHERE id=%s", case["cve"]) if case["cve"] else None
    parts = ctx.all("SELECT DISTINCT component_name, component_version FROM matches WHERE case_id=%s AND status='confirmed' ORDER BY 1,2", case_id)
    aware = clocks.effective_awareness(ctx, case_id)

    countries = {r["country"] for r in use if r["country"] in COUNTRIES} | set((have.get("member_states_added") or {}).get("value") or [])
    known = sum(r["units"] for r in use if r["version"] != "unknown")
    unknown = sum(r["units"] for r in use if r["version"] == "unknown")
    units = None
    if use:
        units = f"{known} units on an affected version" + (f", and {unknown} units whose version is unknown" if unknown else "")
    kinds = {"vulnerability": "Actively exploited vulnerability", "incident": "Severe incident"}
    wanted: dict[str, tuple[Any, str]] = {
        "manufacturer": (", ".join(x for x in (tenant["legal_name"] or tenant["name"], tenant["address"]) if x), "Organisation profile"),
        "notification_type": (kinds.get(case["kind"] or ""), "Confirmed classification"),
        "vulnerability_id": (case["cve"], "Case record"),
        "affected_component": (", ".join(sorted({" ".join(filter(None, (p["component_name"].split(":")[-1], p["component_version"]))) for p in parts})) or None, "Confirmed matches"),
        "affected_products": ([f"{v['code']} firmware {v['version']}" for v in versions] or None, "Confirmed matches"),
        "member_states": (sorted(countries) or None, "Installed-product records and Member States added by hand"),
        "units_affected": (units, "Installed-product records"),
        "aware_at": (clock.iso(aware) if aware else None, "Awareness record"),
    }
    if adv:
        for key, value in (("vulnerability_description", adv["title"]), ("severity", _severity(adv))):
            if (have.get(key) or {}).get("origin") != "person":
                wanted[key] = (value, f"Advisory {adv['ghsa_id'] or adv['id']}")
        since = adv["exploited_kev"] or adv["exploited_euvd"]
        if since and (have.get("exploitation_evidence") or {}).get("origin") != "person":
            feed = "the CISA KEV list" if adv["exploited_kev"] else "the ENISA EUVD"
            wanted["exploitation_evidence"] = (f"{adv['id']} is on {feed} of exploited vulnerabilities since {since.isoformat()}", "Advisory feeds")
    changed = set(touched)
    for key, (value, source) in wanted.items():
        if value is None and key not in have:
            continue
        if _write(ctx, case_id, key, value, source=source, origin="rule"):
            changed.add(key)
    if changed:
        bump(ctx, case_id, bool(changed & INVESTIGATED))
        clocks.recompute(ctx, case_id)
        reports.on_facts_changed(ctx, case_id, changed)
    return changed


def _severity(adv: dict) -> str | None:
    if not adv["severity"]:
        return None
    return adv["severity"].capitalize() + (f" (CVSS {adv['cvss']})" if adv["cvss"] else "")
