"""Read CycloneDX JSON first and SPDX JSON second. Anything malformed is refused with a reason a person can act on."""

import json
from urllib.parse import unquote

from .errors import DeskError

MAX_BYTES, MAX_COMPONENTS = 20 * 1024 * 1024, 50_000
ECOSYSTEMS = {"pypi": "pip", "golang": "go", "cargo": "rust", "gem": "rubygems"}


def parse_purl(purl: str) -> tuple[str, str, str | None] | None:
    if not purl.startswith("pkg:"):
        return None
    body = purl[4:].split("#")[0].split("?")[0]
    kind, _, rest = body.partition("/")
    version = None
    at = rest.rfind("@")
    if at > 0:
        rest, version = rest[:at], unquote(rest[at + 1:]) or None
    parts = [unquote(p) for p in rest.strip("/").split("/") if p]
    if not kind or not parts:
        return None
    name = ":".join(parts) if kind == "maven" else "/".join(parts)
    return ECOSYSTEMS.get(kind.lower(), kind.lower()), name, version


def _text(value: object, limit: int = 300) -> str | None:
    return value.strip()[:limit] or None if isinstance(value, str) else None


def parse(raw: bytes) -> dict:
    if len(raw) > MAX_BYTES:
        raise DeskError("This file is over 20 MB. Upload the parts list for one product version at a time.")
    try:
        doc = json.loads(raw)
    except (ValueError, RecursionError):
        raise DeskError("This is not valid JSON. Export the parts list as CycloneDX JSON or SPDX JSON.") from None
    if not isinstance(doc, dict):
        raise DeskError("This JSON is not a parts list.")
    if doc.get("bomFormat") == "CycloneDX":
        fmt, spec, rows = "CycloneDX", str(doc.get("specVersion", "unknown")), _cyclonedx(doc)
    elif "spdxVersion" in doc:
        fmt, spec, rows = "SPDX", str(doc["spdxVersion"]).removeprefix("SPDX-"), _spdx(doc)
    else:
        raise DeskError("This is neither CycloneDX nor SPDX JSON. Look for 'bomFormat' or 'spdxVersion' at the top of the file.")
    if len(rows) > MAX_COMPONENTS:
        raise DeskError(f"This parts list has more than {MAX_COMPONENTS} parts.")
    good, seen, skipped = [], set(), 0
    for r in rows:
        if not r or not r["name"]:
            skipped += 1
            continue
        k = (r["ecosystem"], r["name"].lower(), r["version"])
        if k not in seen:
            seen.add(k)
            good.append(r)
    if not good:
        raise DeskError("No readable parts were found in this file.")
    return {"format": fmt, "spec_version": spec, "components": good, "skipped": skipped}


def _row(name, version, purl, supplier, licence) -> dict:
    parsed = parse_purl(purl) if purl else None
    return {"ecosystem": parsed[0] if parsed else None, "name": parsed[1] if parsed else name,
            "version": version or (parsed[2] if parsed else None), "purl": purl, "supplier": supplier, "licence": licence}


def _cyclonedx(doc: dict) -> list[dict | None]:
    out: list[dict | None] = []
    items = doc.get("components", [])
    if not isinstance(items, list):
        raise DeskError("'components' must be a list.")
    stack = list(reversed(items))
    while stack:
        c = stack.pop()
        if not isinstance(c, dict):
            out.append(None)
            continue
        nested = c.get("components")
        if isinstance(nested, list):
            stack.extend(nested)
        name, group = _text(c.get("name")), _text(c.get("group"))
        supplier = c.get("supplier")
        lic = next((e.get("license", {}).get("id") for e in c.get("licenses") or []
                    if isinstance(e, dict) and isinstance(e.get("license"), dict)), None)
        out.append(_row(f"{group}:{name}" if group and name else name, _text(c.get("version"), 100), _text(c.get("purl"), 500),
                        _text(supplier.get("name")) if isinstance(supplier, dict) else None, _text(lic)))
        if len(out) > MAX_COMPONENTS:
            break
    return out


def _spdx(doc: dict) -> list[dict | None]:
    packages = doc.get("packages", [])
    if not isinstance(packages, list):
        raise DeskError("'packages' must be a list.")
    out: list[dict | None] = []
    for p in packages:
        if not isinstance(p, dict):
            out.append(None)
            continue
        refs = [r for r in p.get("externalRefs") or [] if isinstance(r, dict)]
        purl = next((_text(r.get("referenceLocator"), 500) for r in refs if r.get("referenceType") == "purl"), None)
        out.append(_row(_text(p.get("name")), _text(p.get("versionInfo"), 100), purl, _text(p.get("supplier")), _text(p.get("licenseConcluded"))))
    return out
